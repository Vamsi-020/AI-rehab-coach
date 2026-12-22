"""Patient registration triage and approval service (SQLAlchemy 2.x Async PostgreSQL).

Enforces:
- Admin clinic-wide visibility and approval/rejection of patient registrations.
- Strict physiotherapist scoping: clinicians see/review ONLY registrations assigned
  to them by an Admin OR submitted with their valid clinic referral code.
- Unassigned registrations without referral codes remain invisible to clinicians.
- Neither role can approve or reject Admin or clinician accounts via this workflow.
- Uses PostgreSQL `app_private.review_patient_registration` (SECURITY DEFINER + FOR UPDATE)
  when installed, with equivalent transactional ORM fallback for SQLite unit tests.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
import uuid

from fastapi import HTTPException, status
from sqlalchemy import and_, or_, select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database.pg_helpers import (
    ensure_aware_utc,
    escape_like,
    has_pg_private_function,
    is_valid_entity_id,
    open_pg_session,
    parse_uuid,
    resolve_orm_by_id,
    resolve_user_orm,
)
from backend.app.models.notification import NotificationType
from backend.app.models.patient import AffectedSide
from backend.app.models.sql_models import PatientORM, TherapistORM, UserORM
from backend.app.models.user import UserRole, UserStatus
from backend.app.schemas.patient_approval import (
    PatientApprovalDecisionResponse,
    PatientRegistrationItem,
    PatientRegistrationListResponse,
    TherapistRegistrationListResponse,
)
from backend.app.services import notification_service

_CLINICIAN_ROLES = {UserRole.PHYSIOTHERAPIST.value, UserRole.THERAPIST.value}
_ALLOWED_STATUS_FILTERS = {
    UserStatus.PENDING.value,
    UserStatus.ACTIVE.value,
    UserStatus.INACTIVE.value,
    UserStatus.REJECTED.value,
    "all",
}


def _normalize_status_filter(status_filter: Optional[str]) -> str:
    val = str(status_filter or UserStatus.PENDING.value).strip().lower()
    if val not in _ALLOWED_STATUS_FILTERS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Invalid status filter '{status_filter}'. "
                "Expected one of: pending, active, inactive, rejected, all."
            ),
        )
    return val


async def _load_user_names(db: AsyncSession, raw_ids: List[Optional[uuid.UUID]]) -> Dict[str, str]:
    ids = list({uid for uid in raw_ids if uid is not None})
    if not ids:
        return {}
    rows = (
        await db.execute(
            select(UserORM.id, UserORM.full_name, UserORM.name).where(UserORM.id.in_(ids))
        )
    ).all()
    return {str(uid): (full_name or name or "Clinician") for uid, full_name, name in rows}


def _to_minimal_registration_item(
    user_row: UserORM,
    patient_row: Optional[PatientORM],
    name_map: Dict[str, str],
) -> PatientRegistrationItem:
    req_uid = patient_row.requested_therapist_user_id if patient_row else None
    asgn_uid = patient_row.assigned_therapist_user_id if patient_row else None
    rev_uid = user_row.approval_reviewed_by_user_id

    return PatientRegistrationItem(
        user_id=str(user_row.id),
        patient_profile_id=str(patient_row.id) if patient_row else None,
        full_name=user_row.full_name or user_row.name or "Patient",
        email=user_row.email or "",
        status=str(user_row.status or UserStatus.PENDING.value),
        is_active=bool(user_row.is_active),
        injury_condition=patient_row.injury_condition if patient_row else None,
        requested_therapist_user_id=str(req_uid) if req_uid else None,
        requested_therapist_name=name_map.get(str(req_uid)) if req_uid else None,
        assigned_therapist_user_id=str(asgn_uid) if asgn_uid else None,
        assigned_therapist_name=name_map.get(str(asgn_uid)) if asgn_uid else None,
        clinic_organization=patient_row.clinic_organization if patient_row else None,
        created_at=ensure_aware_utc(user_row.created_at),
        approval_reviewed_by_user_id=str(rev_uid) if rev_uid else None,
        approval_reviewed_at=ensure_aware_utc(user_row.approval_reviewed_at),
        approval_rejection_reason=user_row.approval_rejection_reason,
    )


async def _resolve_patient_target(
    db: AsyncSession,
    patient_id: str,
) -> Tuple[UserORM, Optional[PatientORM]]:
    if not is_valid_entity_id(patient_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid patient ID format.",
        )

    patient_row = await resolve_orm_by_id(db, PatientORM, patient_id)
    if patient_row is not None:
        user_row = (
            await db.execute(select(UserORM).where(UserORM.id == patient_row.user_id))
        ).scalar_one_or_none()
    else:
        user_row = await resolve_user_orm(db, patient_id)
        if user_row is not None:
            patient_row = (
                await db.execute(select(PatientORM).where(PatientORM.user_id == user_row.id))
            ).scalar_one_or_none()

    if user_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Patient registration '{patient_id}' not found.",
        )

    if str(user_row.role or "").strip().lower() != UserRole.PATIENT.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only patient registrations can be approved or rejected.",
        )

    return user_row, patient_row


async def list_admin_registrations(
    status_filter: str = "pending",
    search: Optional[str] = None,
    unassigned_only: bool = False,
) -> PatientRegistrationListResponse:
    """List patient registrations clinic-wide for Admin triage."""
    norm_status = _normalize_status_filter(status_filter)

    async with open_pg_session() as db:
        conditions = [UserORM.role == UserRole.PATIENT.value]
        if norm_status != "all":
            conditions.append(UserORM.status == norm_status)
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
        if unassigned_only:
            conditions.append(PatientORM.assigned_therapist_user_id.is_(None))

        stmt = (
            select(UserORM, PatientORM)
            .outerjoin(PatientORM, PatientORM.user_id == UserORM.id)
            .where(*conditions)
            .order_by(UserORM.created_at.desc())
            .limit(200)
        )
        rows = (await db.execute(stmt)).all()

        clinician_ids: List[Optional[uuid.UUID]] = []
        for _, p_row in rows:
            if p_row is not None:
                clinician_ids.extend([p_row.requested_therapist_user_id, p_row.assigned_therapist_user_id])
        name_map = await _load_user_names(db, clinician_ids)

        items = [_to_minimal_registration_item(u_row, p_row, name_map) for u_row, p_row in rows]
        return PatientRegistrationListResponse(registrations=items, total=len(items))


async def list_therapist_registrations(
    therapist_user_id: str,
    status_filter: str = "pending",
    search: Optional[str] = None,
) -> TherapistRegistrationListResponse:
    """List patient registrations strictly within this physiotherapist's authorized scope."""
    norm_status = _normalize_status_filter(status_filter)
    therapist_uid = parse_uuid(therapist_user_id)
    if therapist_uid is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid physiotherapist identity.",
        )

    async with open_pg_session() as db:
        therapist_profile = (
            await db.execute(select(TherapistORM).where(TherapistORM.user_id == therapist_uid))
        ).scalar_one_or_none()
        clinic_org = therapist_profile.clinic_organization if therapist_profile else None
        referral_code = therapist_profile.referral_code if therapist_profile else None

        if therapist_profile is not None:
            referral_scope = and_(
                PatientORM.assigned_therapist_user_id.is_(None),
                PatientORM.requested_therapist_user_id == therapist_uid,
                or_(
                    PatientORM.clinic_organization.is_(None),
                    PatientORM.clinic_organization == clinic_org,
                ),
            )
            scope_clause = or_(
                PatientORM.assigned_therapist_user_id == therapist_uid,
                referral_scope,
            )
        else:
            # Clinicians without a TherapistORM profile see only explicit Admin assignments.
            scope_clause = PatientORM.assigned_therapist_user_id == therapist_uid

        conditions = [UserORM.role == UserRole.PATIENT.value, scope_clause]
        if norm_status != "all":
            conditions.append(UserORM.status == norm_status)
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

        stmt = (
            select(UserORM, PatientORM)
            .join(PatientORM, PatientORM.user_id == UserORM.id)
            .where(*conditions)
            .order_by(UserORM.created_at.desc())
            .limit(200)
        )
        rows = (await db.execute(stmt)).all()

        clinician_ids: List[Optional[uuid.UUID]] = []
        for _, p_row in rows:
            clinician_ids.extend([p_row.requested_therapist_user_id, p_row.assigned_therapist_user_id])
        name_map = await _load_user_names(db, clinician_ids)

        items = [_to_minimal_registration_item(u_row, p_row, name_map) for u_row, p_row in rows]
        return TherapistRegistrationListResponse(
            registrations=items,
            total=len(items),
            referral_code=referral_code,
        )


async def _resolve_active_clinician_user(db: AsyncSession, clinician_id: str) -> UserORM:
    if not is_valid_entity_id(clinician_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid therapist ID format.",
        )
    clinician_user = await resolve_user_orm(db, clinician_id)
    if clinician_user is None:
        t_prof = await resolve_orm_by_id(db, TherapistORM, clinician_id)
        if t_prof is not None:
            clinician_user = (
                await db.execute(select(UserORM).where(UserORM.id == t_prof.user_id))
            ).scalar_one_or_none()
    if clinician_user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Physiotherapist '{clinician_id}' not found.",
        )
    if str(clinician_user.role or "").strip().lower() not in _CLINICIAN_ROLES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Target clinician must have a 'physiotherapist' or 'therapist' role.",
        )
    if not clinician_user.is_active or str(clinician_user.status or "").strip().lower() != UserStatus.ACTIVE.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot assign patients to an inactive physiotherapist account.",
        )
    return clinician_user


async def review_patient_registration(
    *,
    patient_id: str,
    decision: str,
    actor_user: Dict[str, Any],
    reason: Optional[str] = None,
    assign_therapist_id: Optional[str] = None,
) -> PatientApprovalDecisionResponse:
    """Approve or reject a pending patient registration within the caller's role & scope."""
    norm_decision = str(decision or "").strip().lower()
    if norm_decision not in {"approve", "reject"}:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Decision must be 'approve' or 'reject'.",
        )

    actor_role = str(actor_user.get("role", "")).strip().lower()
    actor_uid = parse_uuid(actor_user.get("_id") or actor_user.get("id"))
    is_admin = actor_role == UserRole.ADMIN.value
    is_physio = actor_role in _CLINICIAN_ROLES

    if actor_uid is None or (not is_admin and not is_physio):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: Clinician or administrator role required.",
        )

    if assign_therapist_id and not is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only administrators can assign a registration to another physiotherapist.",
        )

    clean_reason = reason.strip()[:400] if isinstance(reason, str) and reason.strip() else None

    try:
        async with open_pg_session() as db:
            patient_user, patient_row = await _resolve_patient_target(db, patient_id)

            if str(patient_user.status or "").strip().lower() != UserStatus.PENDING.value:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Only pending patient registrations can be reviewed.",
                )

            if not is_admin:
                therapist_profile = (
                    await db.execute(select(TherapistORM).where(TherapistORM.user_id == actor_uid))
                ).scalar_one_or_none()
                if patient_row is None:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="You are not authorized to review this patient registration.",
                    )
                assigned_match = patient_row.assigned_therapist_user_id == actor_uid
                referral_match = (
                    patient_row.assigned_therapist_user_id is None
                    and patient_row.requested_therapist_user_id == actor_uid
                    and therapist_profile is not None
                    and (
                        patient_row.clinic_organization is None
                        or patient_row.clinic_organization == therapist_profile.clinic_organization
                    )
                )
                if not assigned_match and not referral_match:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="You are not authorized to review this patient registration.",
                    )

            target_clinician_uid: Optional[uuid.UUID] = None
            if is_admin and norm_decision == "approve" and assign_therapist_id:
                clinician_user = await _resolve_active_clinician_user(db, assign_therapist_id)
                target_clinician_uid = clinician_user.id

            now = datetime.now(timezone.utc)
            if await has_pg_private_function(db, "review_patient_registration"):
                try:
                    reviewed_row = (
                        await db.execute(
                            text(
                                "SELECT id, email, full_name, name, role, status, is_active, "
                                "approval_reviewed_by_user_id, approval_reviewed_at, "
                                "approval_rejection_reason, assigned_therapist_user_id, updated_at "
                                "FROM app_private.review_patient_registration(:p_pid, :p_decision, :p_reason)"
                            ),
                            {
                                "p_pid": patient_user.id,
                                "p_decision": norm_decision,
                                "p_reason": clean_reason if norm_decision == "reject" else None,
                            },
                        )
                    ).mappings().first()
                except Exception as exc:
                    await db.rollback()
                    msg = str(exc).lower()
                    if "42501" in msg or "unauthorized" in msg or "only patient" in msg or "permission" in msg:
                        raise HTTPException(
                            status_code=status.HTTP_403_FORBIDDEN,
                            detail="You are not authorized to review this patient registration.",
                        ) from exc
                    if "p0002" in msg or "not found" in msg:
                        raise HTTPException(
                            status_code=status.HTTP_404_NOT_FOUND,
                            detail=f"Patient registration '{patient_id}' not found.",
                        ) from exc
                    if "22023" in msg or "only pending" in msg:
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Only pending patient registrations can be reviewed.",
                        ) from exc
                    raise

                if reviewed_row is None:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail=f"Patient registration '{patient_id}' not found.",
                    )

                if target_clinician_uid is not None:
                    if patient_row is not None:
                        patient_row.assigned_therapist_user_id = target_clinician_uid
                        if patient_row.protocol_stage == "Pending Review":
                            patient_row.protocol_stage = "Week 1 Protocol"
                        patient_row.updated_at = now
                    else:
                        patient_row = PatientORM(
                            id=uuid.uuid4(),
                            user_id=patient_user.id,
                            assigned_therapist_user_id=target_clinician_uid,
                            injury_condition="General Physical Rehabilitation",
                            affected_side=AffectedSide.RIGHT.value,
                            protocol_stage="Week 1 Protocol",
                            baseline_rom_degrees=90.0,
                            target_rom_degrees=135.0,
                            created_at=now,
                            updated_at=now,
                        )
                        db.add(patient_row)
                    await db.flush()
                elif norm_decision == "approve" and is_admin and patient_row is not None and patient_row.protocol_stage == "Pending Review":
                    patient_row.protocol_stage = "Week 1 Protocol"
                    patient_row.updated_at = now
                    await db.flush()

                # Refresh ORM instances to reflect SECURITY DEFINER updates accurately
                await db.refresh(patient_user)
                if patient_row is not None:
                    await db.refresh(patient_row)
            else:
                if norm_decision == "approve":
                    patient_user.status = UserStatus.ACTIVE.value
                    patient_user.is_active = True
                    patient_user.approval_reviewed_by_user_id = actor_uid
                    patient_user.approval_reviewed_at = now
                    patient_user.approval_rejection_reason = None
                    patient_user.updated_at = now

                    assigned_uid = target_clinician_uid or (actor_uid if (is_physio and not is_admin) else None)
                    if patient_row is not None:
                        if assigned_uid is not None and patient_row.assigned_therapist_user_id is None:
                            patient_row.assigned_therapist_user_id = assigned_uid
                        elif target_clinician_uid is not None:
                            patient_row.assigned_therapist_user_id = target_clinician_uid
                        if patient_row.protocol_stage == "Pending Review":
                            patient_row.protocol_stage = "Week 1 Protocol"
                        patient_row.updated_at = now
                    elif assigned_uid is not None:
                        patient_row = PatientORM(
                            id=uuid.uuid4(),
                            user_id=patient_user.id,
                            assigned_therapist_user_id=assigned_uid,
                            injury_condition="General Physical Rehabilitation",
                            affected_side=AffectedSide.RIGHT.value,
                            protocol_stage="Week 1 Protocol",
                            baseline_rom_degrees=90.0,
                            target_rom_degrees=135.0,
                            created_at=now,
                            updated_at=now,
                        )
                        db.add(patient_row)
                else:
                    patient_user.status = UserStatus.REJECTED.value
                    patient_user.is_active = False
                    patient_user.approval_reviewed_by_user_id = actor_uid
                    patient_user.approval_reviewed_at = now
                    patient_user.approval_rejection_reason = clean_reason
                    patient_user.updated_at = now

                try:
                    await db.flush()
                    await db.refresh(patient_user)
                    if patient_row is not None:
                        await db.refresh(patient_row)
                except IntegrityError:
                    await db.rollback()
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Conflicting update while reviewing patient registration.",
                    )

            if norm_decision == "approve":
                try:
                    await notification_service.create_notification(
                        recipient_user_id=str(patient_user.id),
                        notification_type=NotificationType.SYSTEM,
                        title="Registration Approved",
                        message="Your AI Rehabilitation Coach account has been approved. You can now sign in.",
                        action_url="#patient-dashboard",
                        event_key=f"registration-approved:{patient_user.id}",
                        session=db,
                    )
                except Exception:
                    pass

            clinician_ids: List[Optional[uuid.UUID]] = []
            if patient_row is not None:
                clinician_ids.extend([patient_row.requested_therapist_user_id, patient_row.assigned_therapist_user_id])
            name_map = await _load_user_names(db, clinician_ids)

            item = _to_minimal_registration_item(patient_user, patient_row, name_map)
            msg = (
                "Patient registration approved."
                if norm_decision == "approve"
                else "Patient registration rejected."
            )
            return PatientApprovalDecisionResponse(message=msg, registration=item)
    except HTTPException:
        raise
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database error while reviewing patient registration. Please try again.",
        )
