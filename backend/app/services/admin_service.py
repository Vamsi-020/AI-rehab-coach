"""Administrator service layer (SQLAlchemy 2.x Async PostgreSQL).

All operations query real PostgreSQL tables via open_pg_session and never
fabricate metrics or expose sensitive credential fields.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database.pg_helpers import (
    ensure_aware_utc,
    escape_like,
    is_valid_entity_id,
    open_pg_session,
    parse_uuid,
    resolve_orm_by_id,
    resolve_user_orm,
)
from backend.app.models.exercise_assignment import AssignmentStatus
from backend.app.models.notification import NotificationType
from backend.app.models.patient import AffectedSide
from backend.app.models.sql_models import (
    ExerciseAssignmentORM,
    ExerciseORM,
    PatientORM,
    RehabilitationSessionORM,
    TherapistORM,
    UserORM,
)
from backend.app.models.user import UserRole, UserStatus
from backend.app.schemas.admin import (
    AdminActivityItem,
    AdminActivityResponse,
    AdminAnalyticsResponse,
    AdminAssignPatientRequest,
    AdminExerciseUsageItem,
    AdminOverviewResponse,
    AdminPatientItem,
    AdminPatientListResponse,
    AdminPatientUpdateRequest,
    AdminSessionItem,
    AdminSessionListResponse,
    AdminTherapistActivityItem,
    AdminTherapistItem,
    AdminTherapistListResponse,
    AdminTherapistUpdateRequest,
    AdminUserListResponse,
    AdminUserUpdateRequest,
)
from backend.app.schemas.auth import UserResponse
from backend.app.services import notification_service
from backend.app.services.analytics_service import (
    _doc_created_at,
    _has_valid_measured_accuracy,
    _has_valid_measured_angle,
    _session_peak_angle,
    is_session_incomplete,
    resolve_period_window,
    session_orm_to_dict,
)
from backend.app.services.auth_service import _user_doc_to_response
from backend.app.services.exercise_service import is_exercise_active

_CLINICIAN_ROLES = [UserRole.PHYSIOTHERAPIST.value, UserRole.THERAPIST.value]


async def _build_user_name_map(
    db: AsyncSession,
    raw_ids: List[Any],
) -> Dict[str, str]:
    """Resolve user UUIDs to safe display names."""
    uuids: List[uuid.UUID] = []
    for raw in raw_ids:
        uid = parse_uuid(raw)
        if uid is not None:
            uuids.append(uid)

    if not uuids:
        return {}

    unique_uuids = list(dict.fromkeys(uuids))
    rows = (
        await db.execute(
            select(UserORM.id, UserORM.full_name, UserORM.name).where(UserORM.id.in_(unique_uuids))
        )
    ).all()

    return {
        str(uid): (full_name or name or "User")
        for uid, full_name, name in rows
    }


async def _fetch_recent_activity(db: AsyncSession, limit: int = 20) -> List[AdminActivityItem]:
    """Assemble chronological recent activity from real stored PostgreSQL records."""
    recent_users = (
        await db.execute(select(UserORM).order_by(UserORM.created_at.desc()).limit(limit))
    ).scalars().all()
    recent_sessions = (
        await db.execute(
            select(RehabilitationSessionORM)
            .order_by(RehabilitationSessionORM.created_at.desc())
            .limit(limit)
        )
    ).scalars().all()
    recent_assignments = (
        await db.execute(
            select(ExerciseAssignmentORM)
            .order_by(ExerciseAssignmentORM.created_at.desc())
            .limit(limit)
        )
    ).scalars().all()

    lookup_ids: List[Any] = [s.patient_user_id for s in recent_sessions]
    for a in recent_assignments:
        lookup_ids.append(a.patient_user_id)
        lookup_ids.append(a.therapist_user_id)
    name_map = await _build_user_name_map(db, lookup_ids)

    items: List[AdminActivityItem] = []

    for u in recent_users:
        full_name = u.full_name or u.name or "User"
        role_val = str(u.role or "patient")
        items.append(
            AdminActivityItem(
                id=f"user-{u.id}",
                event_type="user_registered",
                title=f"Account registered ({role_val})",
                description=f"{full_name} ({u.email or ''})",
                actor_name=full_name,
                role=role_val,
                timestamp=ensure_aware_utc(u.created_at),
            )
        )

    for s in recent_sessions:
        p_name = name_map.get(str(s.patient_user_id), "Patient")
        ex_name = s.exercise_name or "Rehabilitation Exercise"
        reps = int(s.reps_completed or 0)
        raw_acc = s.average_form_accuracy_pct
        acc_text = f"{round(float(raw_acc), 1)}% form accuracy" if raw_acc is not None else "accuracy unavailable"
        items.append(
            AdminActivityItem(
                id=f"session-{s.id}",
                event_type="session_logged",
                title=f"Session completed: {ex_name}",
                description=f"{p_name} completed {reps} reps ({acc_text})",
                actor_name=p_name,
                role="patient",
                timestamp=ensure_aware_utc(s.created_at),
            )
        )

    for a in recent_assignments:
        t_name = name_map.get(str(a.therapist_user_id), "Clinician")
        ex_name = a.exercise_name or "Exercise Routine"
        items.append(
            AdminActivityItem(
                id=f"assignment-{a.id}",
                event_type="prescription_created",
                title=f"Prescription {a.status or 'active'}: {ex_name}",
                description=f"Prescribed by {t_name} ({a.prescribed_sets or 3} sets × {a.prescribed_reps or 10} reps)",
                actor_name=t_name,
                role="physiotherapist",
                timestamp=ensure_aware_utc(a.created_at),
            )
        )

    min_dt = datetime.min.replace(tzinfo=timezone.utc)
    items.sort(key=lambda item: ensure_aware_utc(item.timestamp) or min_dt, reverse=True)
    return items[:limit]


async def get_clinic_overview() -> AdminOverviewResponse:
    """Compute real clinic-wide metrics and recent activity from PostgreSQL."""
    async with open_pg_session() as db:
        total_users = int((await db.execute(select(func.count(UserORM.id)))).scalar_one() or 0)
        active_users = int(
            (await db.execute(select(func.count(UserORM.id)).where(UserORM.is_active.is_(True)))).scalar_one()
            or 0
        )
        total_patients = int(
            (
                await db.execute(
                    select(func.count(UserORM.id)).where(UserORM.role == UserRole.PATIENT.value)
                )
            ).scalar_one()
            or 0
        )
        total_physiotherapists = int(
            (
                await db.execute(
                    select(func.count(UserORM.id)).where(UserORM.role.in_(_CLINICIAN_ROLES))
                )
            ).scalar_one()
            or 0
        )
        total_sessions = int(
            (await db.execute(select(func.count(RehabilitationSessionORM.id)))).scalar_one() or 0
        )
        active_prescriptions = int(
            (
                await db.execute(
                    select(func.count(ExerciseAssignmentORM.id)).where(
                        ExerciseAssignmentORM.status == AssignmentStatus.ACTIVE.value
                    )
                )
            ).scalar_one()
            or 0
        )
        assigned_profiles_count = int(
            (
                await db.execute(
                    select(func.count(PatientORM.id)).where(
                        PatientORM.assigned_therapist_user_id.is_not(None)
                    )
                )
            ).scalar_one()
            or 0
        )
        unassigned_patients = max(0, total_patients - assigned_profiles_count)
        recent_activity = await _fetch_recent_activity(db, limit=8)

        return AdminOverviewResponse(
            total_users=total_users,
            active_users=active_users,
            total_patients=total_patients,
            unassigned_patients=unassigned_patients,
            total_physiotherapists=total_physiotherapists,
            total_sessions=total_sessions,
            active_prescriptions=active_prescriptions,
            recent_activity=recent_activity,
        )


async def get_clinic_activity(limit: int = 20) -> AdminActivityResponse:
    """Return recent clinic activity derived from real stored records."""
    safe_limit = max(1, min(100, limit))
    async with open_pg_session() as db:
        activities = await _fetch_recent_activity(db, limit=safe_limit)
        return AdminActivityResponse(activities=activities, total=len(activities))


async def list_users(
    page: int = 1,
    page_size: int = 20,
    role: Optional[UserRole] = None,
    is_active: Optional[bool] = None,
    search: Optional[str] = None,
) -> AdminUserListResponse:
    """List user accounts with pagination and safe filtering (never returns password hashes)."""
    page = max(1, page)
    page_size = max(1, min(100, page_size))
    offset = (page - 1) * page_size

    async with open_pg_session() as db:
        conditions = []
        if role is not None:
            conditions.append(UserORM.role == role.value)
        if is_active is not None:
            conditions.append(UserORM.is_active.is_(is_active))
        if search and search.strip():
            term = escape_like(search.strip())
            pattern = f"%{term}%"
            conditions.append(
                or_(
                    UserORM.full_name.ilike(pattern, escape="\\"),
                    UserORM.name.ilike(pattern, escape="\\"),
                    UserORM.email.ilike(pattern, escape="\\"),
                )
            )

        total = int(
            (await db.execute(select(func.count(UserORM.id)).where(*conditions))).scalar_one() or 0
        )
        rows = (
            await db.execute(
                select(UserORM)
                .where(*conditions)
                .order_by(UserORM.created_at.desc())
                .offset(offset)
                .limit(page_size)
            )
        ).scalars().all()

        return AdminUserListResponse(
            users=[_user_doc_to_response(u) for u in rows],
            total=total,
            page=page,
            page_size=page_size,
        )


def _resolve_status_fields(
    is_active: Optional[bool],
    user_status: Optional[UserStatus],
) -> Dict[str, Any]:
    """Validate and resolve consistent is_active/status update pairs."""
    if is_active is not None and user_status is not None:
        if is_active and user_status != UserStatus.ACTIVE:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Conflicting account status: is_active cannot be true when status is {user_status.value}.",
            )
        if not is_active and user_status == UserStatus.ACTIVE:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Conflicting account status: is_active cannot be false when status is active.",
            )

    fields: Dict[str, Any] = {}
    if is_active is not None:
        fields["is_active"] = is_active
        if user_status is None:
            fields["status"] = UserStatus.ACTIVE.value if is_active else UserStatus.INACTIVE.value
    if user_status is not None:
        fields["status"] = user_status.value
        if is_active is None:
            fields["is_active"] = user_status == UserStatus.ACTIVE
    return fields


async def update_user_account(
    user_id: str,
    payload: AdminUserUpdateRequest,
    acting_admin_id: str,
) -> UserResponse:
    """Safely update permitted user details and account status without privilege escalation."""
    if not is_valid_entity_id(user_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid user ID format.",
        )

    async with open_pg_session() as db:
        target = await resolve_user_orm(db, user_id)
        if target is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"User '{user_id}' not found.",
            )

        if str(target.id) == acting_admin_id:
            if payload.is_active is False or payload.status == UserStatus.INACTIVE:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Administrators cannot deactivate their own active account.",
                )

        status_updates = _resolve_status_fields(payload.is_active, payload.status)
        changed = False
        if payload.full_name is not None:
            target.full_name = payload.full_name
            target.name = payload.full_name
            changed = True
        if status_updates:
            if "is_active" in status_updates:
                target.is_active = status_updates["is_active"]
            if "status" in status_updates:
                target.status = status_updates["status"]
            changed = True

        if not changed:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No permitted fields provided for update.",
            )

        target.updated_at = datetime.now(timezone.utc)
        await db.flush()
        await db.refresh(target)
        return _user_doc_to_response(target)


def _format_patient_item(
    user_row: UserORM,
    patient_row: Optional[PatientORM],
    therapist_name: Optional[str],
    sessions_count: int = 0,
    active_assignments_count: int = 0,
) -> AdminPatientItem:
    full_name = user_row.full_name or user_row.name or "Patient"
    assigned_raw = patient_row.assigned_therapist_user_id if patient_row else None
    assigned_str = str(assigned_raw) if assigned_raw else None
    profile_id = str(patient_row.id) if patient_row else None

    return AdminPatientItem(
        id=profile_id or str(user_row.id),
        user_id=str(user_row.id),
        patient_profile_id=profile_id,
        full_name=full_name,
        email=user_row.email or "",
        is_active=bool(user_row.is_active),
        status=str(user_row.status or UserStatus.ACTIVE.value),
        injury_condition=patient_row.injury_condition if patient_row else None,
        affected_side=str(patient_row.affected_side) if patient_row and patient_row.affected_side else None,
        protocol_stage=patient_row.protocol_stage if patient_row else None,
        assigned_therapist_id=assigned_str,
        assigned_therapist_name=therapist_name if assigned_str else None,
        sessions_count=sessions_count,
        active_assignments_count=active_assignments_count,
        created_at=ensure_aware_utc(user_row.created_at),
    )


async def list_patients(search: Optional[str] = None) -> AdminPatientListResponse:
    """List all patient accounts joined with their clinical profile and assigned clinician."""
    async with open_pg_session() as db:
        conditions = [UserORM.role == UserRole.PATIENT.value]
        if search and search.strip():
            term = escape_like(search.strip())
            pattern = f"%{term}%"
            conditions.append(
                or_(
                    UserORM.full_name.ilike(pattern, escape="\\"),
                    UserORM.name.ilike(pattern, escape="\\"),
                    UserORM.email.ilike(pattern, escape="\\"),
                )
            )

        patient_users = (
            await db.execute(
                select(UserORM).where(*conditions).order_by(UserORM.created_at.desc()).limit(200)
            )
        ).scalars().all()

        all_profiles = (await db.execute(select(PatientORM).limit(500))).scalars().all()
        profile_by_user: Dict[uuid.UUID, PatientORM] = {p.user_id: p for p in all_profiles}

        clinicians = (
            await db.execute(select(UserORM).where(UserORM.role.in_(_CLINICIAN_ROLES)).limit(200))
        ).scalars().all()
        therapist_name_by_uid: Dict[uuid.UUID, str] = {
            c.id: (c.full_name or c.name or "Physiotherapist") for c in clinicians
        }

        items: List[AdminPatientItem] = []
        for u in patient_users:
            p_row = profile_by_user.get(u.id)
            sessions_count = int(
                (
                    await db.execute(
                        select(func.count(RehabilitationSessionORM.id)).where(
                            RehabilitationSessionORM.patient_user_id == u.id
                        )
                    )
                ).scalar_one()
                or 0
            )
            active_assignments = int(
                (
                    await db.execute(
                        select(func.count(ExerciseAssignmentORM.id)).where(
                            ExerciseAssignmentORM.patient_user_id == u.id,
                            ExerciseAssignmentORM.status == AssignmentStatus.ACTIVE.value,
                        )
                    )
                ).scalar_one()
                or 0
            )
            t_name = (
                therapist_name_by_uid.get(p_row.assigned_therapist_user_id)
                if p_row and p_row.assigned_therapist_user_id
                else None
            )
            items.append(_format_patient_item(u, p_row, t_name, sessions_count, active_assignments))

        return AdminPatientListResponse(patients=items, total=len(items))


async def list_therapists(search: Optional[str] = None) -> AdminTherapistListResponse:
    """List all physiotherapist/therapist accounts with profile details and patient counts."""
    async with open_pg_session() as db:
        conditions = [UserORM.role.in_(_CLINICIAN_ROLES)]
        if search and search.strip():
            term = escape_like(search.strip())
            pattern = f"%{term}%"
            conditions.append(
                or_(
                    UserORM.full_name.ilike(pattern, escape="\\"),
                    UserORM.name.ilike(pattern, escape="\\"),
                    UserORM.email.ilike(pattern, escape="\\"),
                )
            )

        clinicians = (
            await db.execute(
                select(UserORM).where(*conditions).order_by(UserORM.created_at.desc()).limit(200)
            )
        ).scalars().all()
        therapist_profiles = (await db.execute(select(TherapistORM).limit(200))).scalars().all()
        profile_by_user: Dict[uuid.UUID, TherapistORM] = {tp.user_id: tp for tp in therapist_profiles}

        items: List[AdminTherapistItem] = []
        for c in clinicians:
            t_row = profile_by_user.get(c.id)
            assigned_count = int(
                (
                    await db.execute(
                        select(func.count(PatientORM.id)).where(
                            PatientORM.assigned_therapist_user_id == c.id
                        )
                    )
                ).scalar_one()
                or 0
            )
            items.append(
                AdminTherapistItem(
                    id=str(c.id),
                    user_id=str(c.id),
                    therapist_profile_id=str(t_row.id) if t_row else None,
                    full_name=c.full_name or c.name or "Physiotherapist",
                    email=c.email or "",
                    role=UserRole(str(c.role or UserRole.PHYSIOTHERAPIST.value).lower()),
                    is_active=bool(c.is_active),
                    status=str(c.status or UserStatus.ACTIVE.value),
                    license_number=t_row.license_number if t_row else None,
                    specialty=t_row.specialty if t_row else None,
                    clinic_organization=t_row.clinic_organization if t_row else None,
                    referral_code=t_row.referral_code if t_row else None,
                    is_accepting_patients=bool(t_row.is_accepting_patients) if t_row else True,
                    assigned_patients_count=assigned_count,
                    created_at=ensure_aware_utc(c.created_at),
                )
            )

        return AdminTherapistListResponse(therapists=items, total=len(items))


async def _resolve_patient_user_and_profile(
    db: AsyncSession,
    patient_id: str,
) -> Tuple[Optional[UserORM], Optional[PatientORM]]:
    """Resolve patient UserORM + optional PatientORM from either profile ID or user ID."""
    patient_row = await resolve_orm_by_id(db, PatientORM, patient_id)
    if patient_row is not None:
        user_row = (
            await db.execute(select(UserORM).where(UserORM.id == patient_row.user_id))
        ).scalar_one_or_none()
        return user_row, patient_row

    user_row = await resolve_user_orm(db, patient_id)
    if user_row is not None:
        patient_row = (
            await db.execute(select(PatientORM).where(PatientORM.user_id == user_row.id))
        ).scalar_one_or_none()
        return user_row, patient_row

    return None, None


async def assign_patient_to_therapist(
    patient_id: str,
    payload: AdminAssignPatientRequest,
) -> AdminPatientItem:
    """Assign a patient to a valid active physiotherapist/therapist."""
    if not is_valid_entity_id(patient_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid patient ID format.",
        )

    t_input = payload.therapist_user_id.strip()
    if not is_valid_entity_id(t_input):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid therapist ID format.",
        )

    try:
        async with open_pg_session() as db:
            patient_user, patient_row = await _resolve_patient_user_and_profile(db, patient_id)
            if patient_user is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Patient '{patient_id}' not found.",
                )

            if str(patient_user.role or "").lower() != UserRole.PATIENT.value:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Target account does not have the 'patient' role.",
                )

            patient_status = str(patient_user.status or "active").strip().lower()
            if patient_status in {"inactive", "rejected", "disabled", "suspended"} or (
                patient_status != UserStatus.PENDING.value and not patient_user.is_active
            ):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot assign an inactive or rejected patient account.",
                )

            therapist_user = await resolve_user_orm(db, t_input)
            if therapist_user is None:
                t_profile = await resolve_orm_by_id(db, TherapistORM, t_input)
                if t_profile is not None:
                    therapist_user = (
                        await db.execute(select(UserORM).where(UserORM.id == t_profile.user_id))
                    ).scalar_one_or_none()

            if therapist_user is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Physiotherapist '{t_input}' not found.",
                )

            if str(therapist_user.role or "").lower() not in _CLINICIAN_ROLES:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Target clinician must have a 'physiotherapist' or 'therapist' role.",
                )

            if not therapist_user.is_active or str(therapist_user.status or "active").lower() == "inactive":
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot assign patients to an inactive physiotherapist account.",
                )

            now = datetime.now(timezone.utc)
            if patient_row is not None:
                patient_row.assigned_therapist_user_id = therapist_user.id
                if payload.injury_condition and payload.injury_condition.strip():
                    patient_row.injury_condition = payload.injury_condition.strip()
                if payload.protocol_stage and payload.protocol_stage.strip():
                    patient_row.protocol_stage = payload.protocol_stage.strip()
                patient_row.updated_at = now
                await db.flush()
                await db.refresh(patient_row)
                updated_patient_row = patient_row
            else:
                updated_patient_row = PatientORM(
                    id=uuid.uuid4(),
                    user_id=patient_user.id,
                    assigned_therapist_user_id=therapist_user.id,
                    injury_condition=(payload.injury_condition or "General Rehabilitation").strip(),
                    affected_side=AffectedSide.RIGHT.value,
                    protocol_stage=(payload.protocol_stage or "Phase 1 Protocol").strip(),
                    baseline_rom_degrees=90.0,
                    target_rom_degrees=135.0,
                    medical_notes=None,
                    created_at=now,
                    updated_at=now,
                )
                db.add(updated_patient_row)
                try:
                    await db.flush()
                    await db.refresh(updated_patient_row)
                except IntegrityError:
                    await db.rollback()
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Conflicting patient profile record detected while saving assignment.",
                    )

            sessions_count = int(
                (
                    await db.execute(
                        select(func.count(RehabilitationSessionORM.id)).where(
                            RehabilitationSessionORM.patient_user_id == patient_user.id
                        )
                    )
                ).scalar_one()
                or 0
            )
            active_assignments = int(
                (
                    await db.execute(
                        select(func.count(ExerciseAssignmentORM.id)).where(
                            ExerciseAssignmentORM.patient_user_id == patient_user.id,
                            ExerciseAssignmentORM.status == AssignmentStatus.ACTIVE.value,
                        )
                    )
                ).scalar_one()
                or 0
            )

            t_name = therapist_user.full_name or therapist_user.name or "Physiotherapist"
            p_name = patient_user.full_name or patient_user.name or "Patient"

            try:
                stamp_key = now.isoformat()
                if str(patient_user.status or "").strip().lower() == UserStatus.ACTIVE.value and patient_user.is_active:
                    await notification_service.create_notification(
                        recipient_user_id=str(patient_user.id),
                        notification_type=NotificationType.PATIENT_ASSIGNED,
                        title=f"Physiotherapist Assigned — {t_name}",
                        message=f"You have been assigned to {t_name} for your rehabilitation care.",
                        action_url="#patient-dashboard",
                        event_key=f"care-team:{patient_user.id}:{therapist_user.id}:patient:{stamp_key}",
                        session=db,
                    )
                await notification_service.create_notification(
                    recipient_user_id=str(therapist_user.id),
                    notification_type=NotificationType.PATIENT_ASSIGNED,
                    title=f"New Patient Assigned — {p_name}",
                    message=(
                        f"{p_name} has been assigned to you for registration review."
                        if str(patient_user.status or "").strip().lower() == UserStatus.PENDING.value
                        else f"{p_name} has been added to your physiotherapy caseload."
                    ),
                    action_url="#physio-dashboard",
                    event_key=f"care-team:{patient_user.id}:{therapist_user.id}:therapist:{stamp_key}",
                    session=db,
                )
            except Exception:
                pass

            return _format_patient_item(
                patient_user,
                updated_patient_row,
                t_name,
                sessions_count=sessions_count,
                active_assignments_count=active_assignments,
            )
    except HTTPException:
        raise
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database error while saving patient assignment. Please try again.",
        )


async def get_clinic_analytics(period: str = "weekly") -> AdminAnalyticsResponse:
    """Compute clinic-wide analytics across patients, physiotherapists, exercises, and sessions."""
    period_key, date_range_label, cutoff, _ = resolve_period_window(
        "weekly" if not period or period == "all" else period
    )

    try:
        async with open_pg_session() as db:
            total_users = int((await db.execute(select(func.count(UserORM.id)))).scalar_one() or 0)
            active_users = int(
                (await db.execute(select(func.count(UserORM.id)).where(UserORM.is_active.is_(True)))).scalar_one()
                or 0
            )
            total_patients = int(
                (
                    await db.execute(
                        select(func.count(UserORM.id)).where(UserORM.role == UserRole.PATIENT.value)
                    )
                ).scalar_one()
                or 0
            )
            unassigned_patients = int(
                (
                    await db.execute(
                        select(func.count(PatientORM.id)).where(
                            PatientORM.assigned_therapist_user_id.is_(None)
                        )
                    )
                ).scalar_one()
                or 0
            )

            therapist_users = (
                await db.execute(
                    select(UserORM).where(UserORM.role.in_(_CLINICIAN_ROLES)).limit(200)
                )
            ).scalars().all()
            patient_profiles = (await db.execute(select(PatientORM).limit(500))).scalars().all()
            exercises = (await db.execute(select(ExerciseORM).limit(100))).scalars().all()
            active_assignments = (
                await db.execute(
                    select(ExerciseAssignmentORM)
                    .where(ExerciseAssignmentORM.status == AssignmentStatus.ACTIVE.value)
                    .limit(500)
                )
            ).scalars().all()

            sess_stmt = select(RehabilitationSessionORM).order_by(
                RehabilitationSessionORM.created_at.desc()
            )
            if cutoff is not None:
                sess_stmt = sess_stmt.where(RehabilitationSessionORM.created_at >= cutoff)
            session_rows = (await db.execute(sess_stmt.limit(1000))).scalars().all()
            period_sessions = [session_orm_to_dict(s) for s in session_rows]

            active_patient_ids_in_period = {
                str(s["patient_id"]) for s in period_sessions if s.get("patient_id")
            }

            therapist_for_patient_uid: Dict[str, str] = {}
            patients_count_by_therapist: Dict[str, int] = {}
            for p in patient_profiles:
                if p.assigned_therapist_user_id:
                    t_key = str(p.assigned_therapist_user_id)
                    patients_count_by_therapist[t_key] = patients_count_by_therapist.get(t_key, 0) + 1
                    therapist_for_patient_uid[str(p.user_id)] = t_key

            sessions_by_therapist: Dict[str, int] = {}
            for s in period_sessions:
                t_key = therapist_for_patient_uid.get(str(s.get("patient_id")))
                if t_key:
                    sessions_by_therapist[t_key] = sessions_by_therapist.get(t_key, 0) + 1

            prescriptions_by_therapist: Dict[str, int] = {}
            prescriptions_by_ex: Dict[str, int] = {}
            for a in active_assignments:
                t_key = str(a.therapist_user_id)
                prescriptions_by_therapist[t_key] = prescriptions_by_therapist.get(t_key, 0) + 1
                ex_key = str(a.exercise_slug or a.exercise_name or "")
                if ex_key:
                    prescriptions_by_ex[ex_key] = prescriptions_by_ex.get(ex_key, 0) + 1

            therapist_activity: List[AdminTherapistActivityItem] = []
            active_therapists_in_period = 0
            for tu in therapist_users:
                uid_str = str(tu.id)
                caseload = patients_count_by_therapist.get(uid_str, 0)
                rx_cnt = prescriptions_by_therapist.get(uid_str, 0)
                sess_cnt = sessions_by_therapist.get(uid_str, 0)
                if sess_cnt > 0 or rx_cnt > 0:
                    active_therapists_in_period += 1

                therapist_activity.append(
                    AdminTherapistActivityItem(
                        therapist_user_id=uid_str,
                        full_name=tu.full_name or tu.name or "Physiotherapist",
                        email=tu.email or "",
                        role=tu.role or UserRole.PHYSIOTHERAPIST.value,
                        is_active=bool(tu.is_active),
                        assigned_patients_count=caseload,
                        active_prescriptions_count=rx_cnt,
                        sessions_in_period=sess_cnt,
                    )
                )

            usage_groups: Dict[str, Dict[str, Any]] = {}
            for ex in exercises:
                usage_groups[ex.slug] = {
                    "name": ex.name or ex.slug,
                    "slug": ex.slug,
                    "is_active": is_exercise_active(ex, ex.slug),
                    "docs": [],
                }

            for s in period_sessions:
                slug = str(s.get("exercise_slug") or "")
                name = s.get("exercise_name") or slug or "Unknown Exercise"
                key = slug if slug in usage_groups else (slug or name)
                if key not in usage_groups:
                    usage_groups[key] = {
                        "name": name,
                        "slug": slug or None,
                        "is_active": is_exercise_active(None, slug) if slug else True,
                        "docs": [],
                    }
                usage_groups[key]["docs"].append(s)

            exercise_usage: List[AdminExerciseUsageItem] = []
            for grp in usage_groups.values():
                docs = grp["docs"]
                slug = grp["slug"]
                inc_cnt = sum(1 for d in docs if is_session_incomplete(d))
                comp_cnt = len(docs) - inc_cnt
                accs = [
                    float(d["average_form_accuracy_pct"])
                    for d in docs
                    if _has_valid_measured_accuracy(d)
                ]
                angs = [
                    ang
                    for d in docs
                    if _has_valid_measured_angle(d) and (ang := _session_peak_angle(d)) is not None
                ]
                rx_count = prescriptions_by_ex.get(str(slug or ""), 0) or prescriptions_by_ex.get(grp["name"], 0)
                exercise_usage.append(
                    AdminExerciseUsageItem(
                        exercise_name=grp["name"],
                        exercise_slug=slug,
                        is_active=grp["is_active"],
                        completed_sessions=comp_cnt,
                        incomplete_sessions=inc_cnt,
                        total_reps=sum(int(d.get("reps_completed", 0) or 0) for d in docs),
                        total_sets=sum(int(d.get("sets_completed", 0) or 0) for d in docs),
                        total_duration_seconds=sum(int(d.get("duration_seconds", 0) or 0) for d in docs),
                        measured_form_accuracy_pct=round(sum(accs) / len(accs), 1) if accs else None,
                        peak_angle_degrees=round(max(angs), 1) if angs else None,
                        active_prescriptions_count=rx_count,
                    )
                )
            exercise_usage.sort(
                key=lambda item: (item.is_active, item.completed_sessions + item.incomplete_sessions),
                reverse=True,
            )

            total_incomplete = sum(1 for d in period_sessions if is_session_incomplete(d))
            total_completed = len(period_sessions) - total_incomplete
            all_accs = [
                float(d["average_form_accuracy_pct"])
                for d in period_sessions
                if _has_valid_measured_accuracy(d)
            ]
            all_angs = [
                ang
                for d in period_sessions
                if _has_valid_measured_angle(d) and (ang := _session_peak_angle(d)) is not None
            ]

            notices: List[str] = []
            if len(period_sessions) == 0:
                notices.append(f"No clinic sessions recorded in {date_range_label.lower()}.")
            elif len(all_accs) == 0:
                notices.append("Movement quality scores were not recorded in sessions for this period (marked Unavailable).")

            return AdminAnalyticsResponse(
                period=period_key,
                date_range_label=date_range_label,
                total_users=total_users,
                active_users=active_users,
                total_patients=total_patients,
                active_patients_in_period=len(active_patient_ids_in_period),
                unassigned_patients=unassigned_patients,
                total_physiotherapists=len(therapist_users),
                active_physiotherapists_in_period=active_therapists_in_period,
                completed_sessions_count=total_completed,
                incomplete_sessions_count=total_incomplete,
                total_reps_completed=sum(int(d.get("reps_completed", 0) or 0) for d in period_sessions),
                total_sets_completed=sum(int(d.get("sets_completed", 0) or 0) for d in period_sessions),
                total_duration_seconds=sum(int(d.get("duration_seconds", 0) or 0) for d in period_sessions),
                active_prescriptions_count=len(active_assignments),
                measured_form_accuracy_pct=round(sum(all_accs) / len(all_accs), 1) if all_accs else None,
                peak_angle_degrees=round(max(all_angs), 1) if all_angs else None,
                exercise_usage=exercise_usage,
                therapist_activity=therapist_activity,
                unavailable_notices=notices,
            )
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database error while loading clinic analytics.",
        )


async def update_patient_account(
    patient_id: str,
    payload: AdminPatientUpdateRequest,
) -> AdminPatientItem:
    """Safely update permitted patient user/profile details without privilege changes."""
    if not is_valid_entity_id(patient_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid patient ID format.",
        )

    async with open_pg_session() as db:
        patient_user, patient_row = await _resolve_patient_user_and_profile(db, patient_id)
        if patient_user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Patient '{patient_id}' not found.",
            )
        if str(patient_user.role or "").lower() != UserRole.PATIENT.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Target account does not have the 'patient' role.",
            )

        status_updates = _resolve_status_fields(payload.is_active, payload.status)
        has_user_updates = payload.full_name is not None or bool(status_updates)

        profile_updates: Dict[str, Any] = {}
        if payload.injury_condition is not None and payload.injury_condition != "":
            profile_updates["injury_condition"] = payload.injury_condition
        if payload.affected_side is not None:
            profile_updates["affected_side"] = payload.affected_side.value
        if payload.protocol_stage is not None and payload.protocol_stage != "":
            profile_updates["protocol_stage"] = payload.protocol_stage

        if not has_user_updates and not profile_updates:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No permitted fields provided for patient update.",
            )

        now = datetime.now(timezone.utc)
        if has_user_updates:
            if payload.full_name is not None:
                patient_user.full_name = payload.full_name
                patient_user.name = payload.full_name
            if "is_active" in status_updates:
                patient_user.is_active = status_updates["is_active"]
            if "status" in status_updates:
                patient_user.status = status_updates["status"]
            patient_user.updated_at = now

        if profile_updates:
            if patient_row is not None:
                for k, v in profile_updates.items():
                    setattr(patient_row, k, v)
                patient_row.updated_at = now
            else:
                patient_row = PatientORM(
                    id=uuid.uuid4(),
                    user_id=patient_user.id,
                    assigned_therapist_user_id=None,
                    injury_condition=profile_updates.get("injury_condition", "General Rehabilitation"),
                    affected_side=profile_updates.get("affected_side", AffectedSide.RIGHT.value),
                    protocol_stage=profile_updates.get("protocol_stage", "Phase 1 Protocol"),
                    baseline_rom_degrees=90.0,
                    target_rom_degrees=135.0,
                    medical_notes=None,
                    created_at=now,
                    updated_at=now,
                )
                db.add(patient_row)

        await db.flush()
        await db.refresh(patient_user)
        if patient_row is not None:
            await db.refresh(patient_row)

        therapist_name = None
        if patient_row and patient_row.assigned_therapist_user_id:
            name_map = await _build_user_name_map(db, [patient_row.assigned_therapist_user_id])
            therapist_name = name_map.get(str(patient_row.assigned_therapist_user_id))

        sessions_count = int(
            (
                await db.execute(
                    select(func.count(RehabilitationSessionORM.id)).where(
                        RehabilitationSessionORM.patient_user_id == patient_user.id
                    )
                )
            ).scalar_one()
            or 0
        )
        active_assignments = int(
            (
                await db.execute(
                    select(func.count(ExerciseAssignmentORM.id)).where(
                        ExerciseAssignmentORM.patient_user_id == patient_user.id,
                        ExerciseAssignmentORM.status == AssignmentStatus.ACTIVE.value,
                    )
                )
            ).scalar_one()
            or 0
        )
        return _format_patient_item(
            patient_user,
            patient_row,
            therapist_name,
            sessions_count=sessions_count,
            active_assignments_count=active_assignments,
        )


async def update_therapist_account(
    therapist_id: str,
    payload: AdminTherapistUpdateRequest,
    acting_admin_id: str,
) -> AdminTherapistItem:
    """Safely update permitted clinician account and profile details."""
    if not is_valid_entity_id(therapist_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid clinician ID format.",
        )

    async with open_pg_session() as db:
        therapist_row = await resolve_orm_by_id(db, TherapistORM, therapist_id)
        if therapist_row is not None:
            clinician_user = (
                await db.execute(select(UserORM).where(UserORM.id == therapist_row.user_id))
            ).scalar_one_or_none()
        else:
            clinician_user = await resolve_user_orm(db, therapist_id)
            if clinician_user is not None:
                therapist_row = (
                    await db.execute(
                        select(TherapistORM).where(TherapistORM.user_id == clinician_user.id)
                    )
                ).scalar_one_or_none()

        if clinician_user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Physiotherapist '{therapist_id}' not found.",
            )
        if str(clinician_user.role or "").lower() not in _CLINICIAN_ROLES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Target account does not have a physiotherapist or therapist role.",
            )

        if str(clinician_user.id) == acting_admin_id and (
            payload.is_active is False or payload.status == UserStatus.INACTIVE
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Administrators cannot deactivate their own active account.",
            )

        status_updates = _resolve_status_fields(payload.is_active, payload.status)
        has_user_updates = payload.full_name is not None or bool(status_updates)

        profile_updates: Dict[str, Any] = {}
        if payload.license_number is not None:
            profile_updates["license_number"] = payload.license_number or "Pending Verification"
        if payload.specialty is not None and payload.specialty != "":
            profile_updates["specialty"] = payload.specialty
        if payload.clinic_organization is not None:
            profile_updates["clinic_organization"] = payload.clinic_organization or "AI Rehab Clinic"
        if payload.referral_code is not None:
            dup_ref = (
                await db.execute(
                    select(TherapistORM).where(
                        func.upper(func.trim(TherapistORM.referral_code)) == payload.referral_code,
                        TherapistORM.user_id != clinician_user.id,
                    )
                )
            ).scalar_one_or_none()
            if dup_ref is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="That physiotherapist referral code is already assigned to another clinician.",
                )
            profile_updates["referral_code"] = payload.referral_code
        if payload.is_accepting_patients is not None:
            profile_updates["is_accepting_patients"] = payload.is_accepting_patients

        if not has_user_updates and not profile_updates:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No permitted fields provided for clinician update.",
            )

        now = datetime.now(timezone.utc)
        if has_user_updates:
            if payload.full_name is not None:
                clinician_user.full_name = payload.full_name
                clinician_user.name = payload.full_name
            if "is_active" in status_updates:
                clinician_user.is_active = status_updates["is_active"]
            if "status" in status_updates:
                clinician_user.status = status_updates["status"]
            clinician_user.updated_at = now

        if profile_updates:
            if therapist_row is not None:
                for k, v in profile_updates.items():
                    setattr(therapist_row, k, v)
                therapist_row.updated_at = now
            else:
                therapist_row = TherapistORM(
                    id=uuid.uuid4(),
                    user_id=clinician_user.id,
                    license_number=profile_updates.get("license_number") or "Pending Verification",
                    specialty=profile_updates.get("specialty") or "Orthopedic & Sports Physical Therapy",
                    clinic_organization=profile_updates.get("clinic_organization") or "AI Rehab Clinic",
                    referral_code=profile_updates.get("referral_code"),
                    is_accepting_patients=profile_updates.get("is_accepting_patients", True),
                    created_at=now,
                    updated_at=now,
                )
                db.add(therapist_row)

        await db.flush()
        await db.refresh(clinician_user)
        if therapist_row is not None:
            await db.refresh(therapist_row)

        assigned_count = int(
            (
                await db.execute(
                    select(func.count(PatientORM.id)).where(
                        PatientORM.assigned_therapist_user_id == clinician_user.id
                    )
                )
            ).scalar_one()
            or 0
        )

        return AdminTherapistItem(
            id=str(clinician_user.id),
            user_id=str(clinician_user.id),
            therapist_profile_id=str(therapist_row.id) if therapist_row else None,
            full_name=clinician_user.full_name or clinician_user.name or "Physiotherapist",
            email=clinician_user.email or "",
            role=UserRole(str(clinician_user.role or UserRole.PHYSIOTHERAPIST.value).lower()),
            is_active=bool(clinician_user.is_active),
            status=str(clinician_user.status or UserStatus.ACTIVE.value),
            license_number=therapist_row.license_number if therapist_row else None,
            specialty=therapist_row.specialty if therapist_row else None,
            clinic_organization=therapist_row.clinic_organization if therapist_row else None,
            referral_code=therapist_row.referral_code if therapist_row else None,
            is_accepting_patients=bool(therapist_row.is_accepting_patients) if therapist_row else True,
            assigned_patients_count=assigned_count,
            created_at=ensure_aware_utc(clinician_user.created_at),
        )


async def list_clinic_sessions(
    patient_id: Optional[str] = None,
    exercise_slug: Optional[str] = None,
    status_filter: Optional[str] = None,
    limit: int = 50,
) -> AdminSessionListResponse:
    """List clinic-wide rehabilitation sessions for admin monitoring (never alters clinical data)."""
    safe_limit = max(1, min(200, limit))

    async with open_pg_session() as db:
        conditions = []
        if patient_id and patient_id.strip():
            patient_user, _ = await _resolve_patient_user_and_profile(db, patient_id.strip())
            if patient_user is None:
                return AdminSessionListResponse(sessions=[], total=0)
            conditions.append(RehabilitationSessionORM.patient_user_id == patient_user.id)

        if exercise_slug and exercise_slug.strip():
            conditions.append(RehabilitationSessionORM.exercise_slug == exercise_slug.strip())

        rows = (
            await db.execute(
                select(RehabilitationSessionORM)
                .where(*conditions)
                .order_by(RehabilitationSessionORM.created_at.desc())
                .limit(safe_limit)
            )
        ).scalars().all()

        patient_profiles = (await db.execute(select(PatientORM).limit(500))).scalars().all()
        patient_therapist_map: Dict[uuid.UUID, uuid.UUID] = {}
        lookup_ids: List[Any] = [r.patient_user_id for r in rows]
        for p in patient_profiles:
            if p.assigned_therapist_user_id:
                patient_therapist_map[p.user_id] = p.assigned_therapist_user_id
                lookup_ids.append(p.assigned_therapist_user_id)

        name_map = await _build_user_name_map(db, lookup_ids)

        items: List[AdminSessionItem] = []
        for s_row in rows:
            s_dict = session_orm_to_dict(s_row)
            inc = is_session_incomplete(s_dict)
            if status_filter == "completed" and inc:
                continue
            if status_filter == "incomplete" and not inc:
                continue

            tid = patient_therapist_map.get(s_row.patient_user_id)
            raw_acc = (
                float(s_row.average_form_accuracy_pct)
                if _has_valid_measured_accuracy(s_dict) and s_row.average_form_accuracy_pct is not None
                else None
            )
            peak_ang = _session_peak_angle(s_dict) if _has_valid_measured_angle(s_dict) else None

            items.append(
                AdminSessionItem(
                    id=str(s_row.id),
                    patient_id=str(s_row.patient_user_id),
                    patient_name=name_map.get(str(s_row.patient_user_id), "Patient"),
                    therapist_name=name_map.get(str(tid)) if tid else None,
                    exercise_name=s_row.exercise_name or s_row.exercise_slug or "Rehabilitation Exercise",
                    exercise_slug=s_row.exercise_slug,
                    reps_completed=int(s_row.reps_completed or 0),
                    sets_completed=int(s_row.sets_completed or 0),
                    duration_seconds=int(s_row.duration_seconds or 0),
                    is_incomplete=inc,
                    average_form_accuracy_pct=round(raw_acc, 1) if raw_acc is not None else None,
                    peak_angle_degrees=round(float(peak_ang), 1) if peak_ang is not None else None,
                    created_at=ensure_aware_utc(s_row.created_at),
                )
            )

        return AdminSessionListResponse(sessions=items, total=len(items))
