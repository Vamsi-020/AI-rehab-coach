"""Clinic & Physiotherapist Appointment Management service layer (SQLAlchemy 2.x Async PostgreSQL).

Responsibilities:
- Role-based appointment authorization:
  - Admin: clinic-wide scheduling, reassignment, rescheduling, cancellation, status updates, and stats
  - Physiotherapist: schedule management strictly scoped to own appointments & assigned patients
  - Patient: read-only access to own appointments (omitting internal clinical notes)
- Calendar date/time & timezone validation mapped cleanly to UTC timestamps
- Double-booking overlap protection for BOTH physiotherapist and patient inside serialized transactions
- Deduplicated notifications routed through notification_service
"""

import asyncio
from datetime import date, datetime, timezone as dt_timezone
from typing import Any, Dict, List, Optional, Set, Tuple
import uuid

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database.pg_helpers import (
    ensure_aware_utc,
    is_valid_entity_id,
    open_pg_session,
    parse_uuid,
    resolve_orm_by_id,
    resolve_user_orm,
)
from backend.app.models.appointment import (
    AppointmentStatus,
    AppointmentType,
    BLOCKING_APPOINTMENT_STATUSES,
)
from backend.app.models.notification import NotificationType
from backend.app.models.sql_models import (
    AppointmentORM,
    PatientORM,
    TherapistORM,
    UserORM,
)
from backend.app.models.user import UserRole, UserStatus
from backend.app.schemas.appointment import (
    AppointmentCancelRequest,
    AppointmentCreateRequest,
    AppointmentListResponse,
    AppointmentRescheduleRequest,
    AppointmentResponse,
    AppointmentStatsResponse,
    AppointmentStatusUpdateRequest,
    AppointmentUpdateRequest,
    PatientAppointmentListResponse,
    PatientAppointmentResponse,
    normalize_appointment_status,
    parse_appointment_window,
)
from backend.app.services import clinic_service, notification_service

_PHYSIO_ROLES = {UserRole.THERAPIST.value, UserRole.PHYSIOTHERAPIST.value}
_SCHEDULING_LOCK = asyncio.Lock()


def _is_account_active(user: UserORM) -> bool:
    if not user or not user.is_active:
        return False
    status_val = str(user.status or UserStatus.ACTIVE.value).strip().lower()
    return status_val not in {"inactive", "disabled", "suspended"}


async def _resolve_patient_record(
    db: AsyncSession,
    patient_id_str: str,
    require_active: bool = True,
) -> Tuple[UserORM, Optional[PatientORM]]:
    clean_id = str(patient_id_str or "").strip()
    if not clean_id or not is_valid_entity_id(clean_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid patient identifier.",
        )

    profile = await resolve_orm_by_id(db, PatientORM, clean_id)
    if profile is not None:
        user = (
            await db.execute(select(UserORM).where(UserORM.id == profile.user_id))
        ).scalar_one_or_none()
    else:
        user = await resolve_user_orm(db, clean_id)
        if user is not None:
            profile = (
                await db.execute(select(PatientORM).where(PatientORM.user_id == user.id))
            ).scalar_one_or_none()

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Patient '{clean_id}' not found.",
        )
    if str(user.role or "").strip().lower() != UserRole.PATIENT.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Selected target account is not a patient.",
        )
    if require_active and not _is_account_active(user):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot schedule appointments for an inactive patient account.",
        )
    return user, profile


async def _resolve_therapist_record(
    db: AsyncSession,
    therapist_id_str: str,
    require_active: bool = True,
) -> Tuple[UserORM, Optional[TherapistORM]]:
    clean_id = str(therapist_id_str or "").strip()
    if not clean_id or not is_valid_entity_id(clean_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid physiotherapist identifier.",
        )

    t_profile = await resolve_orm_by_id(db, TherapistORM, clean_id)
    if t_profile is not None:
        user = (
            await db.execute(select(UserORM).where(UserORM.id == t_profile.user_id))
        ).scalar_one_or_none()
    else:
        user = await resolve_user_orm(db, clean_id)
        if user is not None:
            t_profile = (
                await db.execute(select(TherapistORM).where(TherapistORM.user_id == user.id))
            ).scalar_one_or_none()

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Physiotherapist '{clean_id}' not found.",
        )
    if str(user.role or "").strip().lower() not in _PHYSIO_ROLES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Assigned clinician must hold a physiotherapist or therapist role.",
        )
    if require_active and not _is_account_active(user):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Selected physiotherapist account is inactive and cannot accept appointments.",
        )
    return user, t_profile


async def _verify_patient_assigned_to_therapist(
    therapist_uuid: uuid.UUID,
    patient_profile: Optional[PatientORM],
) -> None:
    if patient_profile is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: Patient profile or clinician assignment is missing.",
        )
    if patient_profile.assigned_therapist_user_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: Patient is not assigned to any physiotherapist.",
        )
    if patient_profile.assigned_therapist_user_id != therapist_uuid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: This patient is not assigned to your clinical roster.",
        )


def _naive_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(dt_timezone.utc).replace(tzinfo=None)
    return dt


async def _check_overlap_conflict(
    db: AsyncSession,
    therapist_uuid: uuid.UUID,
    patient_uuid: uuid.UUID,
    start_at_utc: datetime,
    end_at_utc: datetime,
    exclude_appointment_id: Optional[uuid.UUID] = None,
) -> None:
    """Prevent overlapping blocking appointments for therapist or patient."""
    start_aware = ensure_aware_utc(start_at_utc)
    end_aware = ensure_aware_utc(end_at_utc)
    blocking_statuses = list(BLOCKING_APPOINTMENT_STATUSES)

    conditions = [
        AppointmentORM.status.in_(blocking_statuses),
        AppointmentORM.start_at_utc < end_aware,
        AppointmentORM.end_at_utc > start_aware,
        or_(
            AppointmentORM.therapist_user_id == therapist_uuid,
            AppointmentORM.patient_user_id == patient_uuid,
        ),
    ]
    if exclude_appointment_id is not None:
        conditions.append(AppointmentORM.id != exclude_appointment_id)

    candidates = (
        await db.execute(select(AppointmentORM).where(*conditions).with_for_update())
    ).scalars().all()

    target_start = _naive_utc(start_aware)
    target_end = _naive_utc(end_aware)

    for existing in candidates:
        ex_start = _naive_utc(existing.start_at_utc)
        ex_end = _naive_utc(existing.end_at_utc)
        if ex_start is None or ex_end is None:
            continue
        if not (ex_start < target_end and ex_end > target_start):
            continue

        slot_desc = f"{existing.appointment_date} ({existing.start_time}–{existing.end_time})".strip()
        if existing.therapist_user_id == therapist_uuid:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Scheduling conflict: Physiotherapist already has an overlapping appointment on {slot_desc}.",
            )
        if existing.patient_user_id == patient_uuid:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Scheduling conflict: Patient already has an overlapping appointment on {slot_desc}.",
            )


async def _build_user_info_map(
    db: AsyncSession,
    raw_ids: List[Any],
) -> Dict[str, Dict[str, str]]:
    uuids: List[uuid.UUID] = []
    seen: Set[uuid.UUID] = set()
    for raw in raw_ids:
        uid = parse_uuid(raw)
        if uid is not None and uid not in seen:
            seen.add(uid)
            uuids.append(uid)

    if not uuids:
        return {}

    rows = (
        await db.execute(
            select(UserORM.id, UserORM.full_name, UserORM.name, UserORM.email).where(
                UserORM.id.in_(uuids)
            )
        )
    ).all()

    return {
        str(uid): {
            "name": full_name or name or "User",
            "email": email or "",
        }
        for uid, full_name, name, email in rows
    }


def _orm_to_response(
    row: AppointmentORM,
    user_map: Dict[str, Dict[str, str]],
) -> AppointmentResponse:
    p_uid = str(row.patient_user_id)
    t_uid = str(row.therapist_user_id)
    p_info = user_map.get(p_uid, {})
    t_info = user_map.get(t_uid, {})

    return AppointmentResponse(
        id=str(row.id),
        patient_id=p_uid,
        patient_user_id=p_uid,
        patient_name=p_info.get("name") or "Patient",
        patient_email=p_info.get("email") or None,
        therapist_user_id=t_uid,
        therapist_name=t_info.get("name") or "Physiotherapist",
        appointment_date=str(row.appointment_date),
        start_time=str(row.start_time),
        end_time=str(row.end_time),
        duration_minutes=int(row.duration_minutes or 30),
        timezone=str(row.timezone or "UTC"),
        timezone_offset_minutes=int(row.timezone_offset_minutes or 0),
        start_at_utc=ensure_aware_utc(row.start_at_utc),
        end_at_utc=ensure_aware_utc(row.end_at_utc),
        appointment_type=AppointmentType(str(row.appointment_type or AppointmentType.REHAB_SESSION.value)),
        reason=str(row.reason or ""),
        clinical_notes=row.clinical_notes,
        status=AppointmentStatus(str(row.status or AppointmentStatus.SCHEDULED.value)),
        cancellation_reason=row.cancellation_reason,
        created_by_user_id=str(row.created_by_user_id),
        created_by_role=str(row.created_by_role),
        rescheduled_from_start_at_utc=ensure_aware_utc(row.rescheduled_from_start_at_utc),
        created_at=ensure_aware_utc(row.created_at),
        updated_at=ensure_aware_utc(row.updated_at),
    )


def _orm_to_patient_response(
    row: AppointmentORM,
    user_map: Dict[str, Dict[str, str]],
) -> PatientAppointmentResponse:
    p_uid = str(row.patient_user_id)
    t_uid = str(row.therapist_user_id)
    t_info = user_map.get(t_uid, {})

    return PatientAppointmentResponse(
        id=str(row.id),
        patient_id=p_uid,
        therapist_user_id=t_uid,
        therapist_name=t_info.get("name") or "Physiotherapist",
        appointment_date=str(row.appointment_date),
        start_time=str(row.start_time),
        end_time=str(row.end_time),
        duration_minutes=int(row.duration_minutes or 30),
        timezone=str(row.timezone or "UTC"),
        timezone_offset_minutes=int(row.timezone_offset_minutes or 0),
        start_at_utc=ensure_aware_utc(row.start_at_utc),
        end_at_utc=ensure_aware_utc(row.end_at_utc),
        appointment_type=AppointmentType(str(row.appointment_type or AppointmentType.REHAB_SESSION.value)),
        reason=str(row.reason or ""),
        status=AppointmentStatus(str(row.status or AppointmentStatus.SCHEDULED.value)),
        cancellation_reason=row.cancellation_reason,
        created_at=ensure_aware_utc(row.created_at),
        updated_at=ensure_aware_utc(row.updated_at),
    )


def _compute_stats(rows: List[AppointmentORM]) -> AppointmentStatsResponse:
    now = datetime.utcnow()
    today_iso = date.today().isoformat()

    stats = AppointmentStatsResponse(total=len(rows))
    for row in rows:
        st = str(row.status or "").strip().lower()
        appt_date = str(row.appointment_date or "")
        end_utc = _naive_utc(row.end_at_utc)

        if appt_date == today_iso and st != AppointmentStatus.CANCELLED.value:
            stats.today_count += 1
        if st in BLOCKING_APPOINTMENT_STATUSES and (end_utc is None or end_utc >= now):
            stats.upcoming_count += 1

        if st == AppointmentStatus.SCHEDULED.value:
            stats.scheduled_count += 1
        elif st == AppointmentStatus.CONFIRMED.value:
            stats.confirmed_count += 1
        elif st == AppointmentStatus.RESCHEDULED.value:
            stats.rescheduled_count += 1
        elif st == AppointmentStatus.COMPLETED.value:
            stats.completed_count += 1
        elif st == AppointmentStatus.CANCELLED.value:
            stats.cancelled_count += 1
        elif st == AppointmentStatus.NO_SHOW.value:
            stats.no_show_count += 1

    return stats


async def _emit_appointment_notifications(
    db: AsyncSession,
    row: AppointmentORM,
    notif_type: NotificationType,
    event_tag: str,
    title: str,
    patient_message: str,
    actor_user_id: str,
    therapist_name: str,
    patient_name: str,
    notify_therapist: bool = True,
) -> None:
    appt_id = str(row.id)
    stamp = ensure_aware_utc(row.updated_at or row.created_at) or datetime.now(dt_timezone.utc)
    stamp_key = stamp.isoformat()
    patient_uid = str(row.patient_user_id)
    therapist_uid = str(row.therapist_user_id)

    try:
        clinic_cfg = await clinic_service.get_effective_clinic_settings_safe(session=db)
        if clinic_cfg.notify_patient_on_appointment and patient_uid:
            await notification_service.create_notification(
                recipient_user_id=patient_uid,
                notification_type=notif_type,
                title=title,
                message=patient_message,
                action_url="#patient-dashboard",
                event_key=f"appt:{appt_id}:{event_tag}:patient:{stamp_key}",
                session=db,
            )
        if (
            clinic_cfg.notify_therapist_on_appointment
            and notify_therapist
            and therapist_uid
            and therapist_uid != actor_user_id
        ):
            await notification_service.create_notification(
                recipient_user_id=therapist_uid,
                notification_type=notif_type,
                title=f"Schedule Update — {patient_name}",
                message=(
                    f"{title}: {patient_name} on {row.appointment_date} "
                    f"({row.start_time}–{row.end_time}, {row.timezone or 'UTC'})."
                ),
                action_url="#physio-appointments",
                event_key=f"appt:{appt_id}:{event_tag}:therapist:{stamp_key}",
                session=db,
            )
        if clinic_cfg.notify_therapist_on_appointment:
            admin_ids = (
                await db.execute(
                    select(UserORM.id).where(
                        UserORM.role == UserRole.ADMIN.value,
                        UserORM.is_active.is_(True),
                    ).limit(20)
                )
            ).scalars().all()
            for adm_id in admin_ids:
                adm_uid = str(adm_id)
                if adm_uid == actor_user_id or adm_uid in (patient_uid, therapist_uid):
                    continue
                await notification_service.create_notification(
                    recipient_user_id=adm_uid,
                    notification_type=notif_type,
                    title=f"Clinic Appointment Update — {patient_name}",
                    message=(
                        f"{title}: {patient_name} with {therapist_name} on {row.appointment_date} "
                        f"({row.start_time}–{row.end_time}, {row.timezone or 'UTC'})."
                    ),
                    action_url="#admin-appointments",
                    event_key=f"appt:{appt_id}:{event_tag}:admin:{adm_uid}:{stamp_key}",
                    session=db,
                )
    except Exception:
        pass


async def _load_and_authorize_appointment(
    db: AsyncSession,
    appointment_id: str,
    actor_user: Dict[str, Any],
    require_write: bool = False,
) -> Tuple[AppointmentORM, str, uuid.UUID]:
    clean_id = str(appointment_id or "").strip()
    if not clean_id or not is_valid_entity_id(clean_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid appointment ID format.",
        )

    row = await resolve_orm_by_id(db, AppointmentORM, clean_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Appointment not found.",
        )

    actor_id_str = str(actor_user.get("_id") or actor_user.get("id"))
    actor_uuid = parse_uuid(actor_id_str)
    if actor_uuid is None:
        actor_orm = await resolve_user_orm(db, actor_id_str)
        if actor_orm is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid actor user.")
        actor_uuid = actor_orm.id

    actor_role = str(actor_user.get("role", "")).strip().lower()

    if actor_role == UserRole.ADMIN.value:
        return row, actor_role, actor_uuid

    if actor_role in _PHYSIO_ROLES:
        if row.therapist_user_id != actor_uuid:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access forbidden: You can only manage your own scheduled appointments.",
            )
        _, p_profile = await _resolve_patient_record(db, str(row.patient_user_id), require_active=False)
        await _verify_patient_assigned_to_therapist(actor_uuid, p_profile)
        return row, actor_role, actor_uuid

    if actor_role == UserRole.PATIENT.value:
        if require_write:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Patients cannot create, modify, reschedule, or cancel appointments directly.",
            )
        if row.patient_user_id != actor_uuid:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access forbidden: This appointment belongs to another patient.",
            )
        return row, actor_role, actor_uuid

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Access forbidden for this account role.",
    )


async def create_appointment(
    actor_user: Dict[str, Any],
    payload: AppointmentCreateRequest,
) -> AppointmentResponse:
    """Create a new clinic or physiotherapy appointment with full conflict & RBAC checks."""
    actor_id = str(actor_user.get("_id") or actor_user.get("id"))
    actor_role = str(actor_user.get("role", "")).strip().lower()

    if actor_role not in {UserRole.ADMIN.value, *_PHYSIO_ROLES}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only administrators or physiotherapists can schedule appointments.",
        )

    async with _SCHEDULING_LOCK:
        async with open_pg_session() as db:
            actor_orm = await resolve_user_orm(db, actor_id)
            if actor_orm is None:
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Actor user not found.")
            actor_uuid = actor_orm.id

            patient_user, patient_profile = await _resolve_patient_record(
                db, payload.patient_id, require_active=True
            )
            patient_profile_id = patient_profile.id if patient_profile else None

            if actor_role in _PHYSIO_ROLES:
                t_profile = (
                    await db.execute(select(TherapistORM).where(TherapistORM.user_id == actor_uuid))
                ).scalar_one_or_none()
                if payload.therapist_user_id and payload.therapist_user_id.strip():
                    req_t = payload.therapist_user_id.strip()
                    allowed_self = {str(actor_uuid)}
                    if t_profile is not None:
                        allowed_self.add(str(t_profile.id))
                    if req_t not in allowed_self:
                        raise HTTPException(
                            status_code=status.HTTP_403_FORBIDDEN,
                            detail="Physiotherapists can only schedule appointments for their own calendar.",
                        )
                await _verify_patient_assigned_to_therapist(actor_uuid, patient_profile)
                therapist_user = actor_orm
                therapist_profile_id = t_profile.id if t_profile else None
            else:
                requested_tid = payload.therapist_user_id
                if not requested_tid and patient_profile and patient_profile.assigned_therapist_user_id:
                    requested_tid = str(patient_profile.assigned_therapist_user_id)
                if not requested_tid:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Please assign or select an active physiotherapist for this appointment.",
                    )
                therapist_user, t_profile = await _resolve_therapist_record(
                    db, requested_tid, require_active=True
                )
                therapist_profile_id = t_profile.id if t_profile else None

            duration = payload.duration_minutes if payload.end_time or payload.duration_minutes else 30
            (
                appt_date,
                start_hm,
                end_hm,
                duration_min,
                tz_label,
                tz_offset_min,
                start_at_utc,
                end_at_utc,
            ) = parse_appointment_window(
                payload.appointment_date,
                payload.start_time,
                end_time_str=payload.end_time,
                duration_minutes=duration,
                timezone_name=payload.timezone,
                timezone_offset_minutes=payload.timezone_offset_minutes,
            )

            start_aware = ensure_aware_utc(start_at_utc)
            end_aware = ensure_aware_utc(end_at_utc)

            await _check_overlap_conflict(
                db,
                therapist_uuid=therapist_user.id,
                patient_uuid=patient_user.id,
                start_at_utc=start_aware,
                end_at_utc=end_aware,
            )

            now = datetime.now(dt_timezone.utc)
            row = AppointmentORM(
                id=uuid.uuid4(),
                patient_user_id=patient_user.id,
                patient_profile_id=patient_profile_id,
                therapist_user_id=therapist_user.id,
                therapist_profile_id=therapist_profile_id,
                appointment_date=appt_date,
                start_time=start_hm,
                end_time=end_hm,
                duration_minutes=duration_min,
                timezone=tz_label,
                timezone_offset_minutes=tz_offset_min,
                start_at_utc=start_aware,
                end_at_utc=end_aware,
                appointment_type=payload.appointment_type.value,
                reason=payload.reason.strip(),
                clinical_notes=payload.clinical_notes.strip() if payload.clinical_notes else None,
                status=AppointmentStatus.SCHEDULED.value,
                cancellation_reason=None,
                created_by_user_id=actor_uuid,
                created_by_role=actor_role,
                updated_by_user_id=actor_uuid,
                rescheduled_from_start_at_utc=None,
                created_at=now,
                updated_at=now,
            )
            db.add(row)
            await db.flush()
            await db.refresh(row)

            patient_name = patient_user.full_name or patient_user.name or "Patient"
            therapist_name = therapist_user.full_name or therapist_user.name or "Physiotherapist"

            await _emit_appointment_notifications(
                db=db,
                row=row,
                notif_type=NotificationType.APPOINTMENT_CREATED,
                event_tag="created",
                title="New Appointment Scheduled",
                patient_message=(
                    f"Appointment scheduled with {therapist_name} on {appt_date} "
                    f"from {start_hm} to {end_hm} ({tz_label}). Reason: {row.reason}"
                ),
                actor_user_id=str(actor_uuid),
                therapist_name=therapist_name,
                patient_name=patient_name,
            )

            user_map = await _build_user_info_map(db, [patient_user.id, therapist_user.id])
            return _orm_to_response(row, user_map)


async def list_appointments(
    actor_user: Dict[str, Any],
    search: Optional[str] = None,
    status_filter: Optional[str] = None,
    date_filter: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    patient_id: Optional[str] = None,
    therapist_user_id: Optional[str] = None,
) -> AppointmentListResponse:
    """List appointments scoped strictly to Admin (all clinic) or Physiotherapist (own schedule)."""
    actor_id = str(actor_user.get("_id") or actor_user.get("id"))
    actor_role = str(actor_user.get("role", "")).strip().lower()

    if actor_role not in {UserRole.ADMIN.value, *_PHYSIO_ROLES}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Use /appointments/my to read your personal appointments.",
        )

    async with open_pg_session() as db:
        actor_orm = await resolve_user_orm(db, actor_id)
        if actor_orm is None:
            return AppointmentListResponse(appointments=[], stats=AppointmentStatsResponse(), total=0)

        conditions = []
        if actor_role in _PHYSIO_ROLES:
            conditions.append(AppointmentORM.therapist_user_id == actor_orm.id)
            if patient_id and patient_id.strip():
                target_patient_user, p_profile = await _resolve_patient_record(
                    db, patient_id.strip(), require_active=False
                )
                await _verify_patient_assigned_to_therapist(actor_orm.id, p_profile)
                conditions.append(AppointmentORM.patient_user_id == target_patient_user.id)
        else:
            if therapist_user_id and therapist_user_id.strip():
                t_user, _ = await _resolve_therapist_record(
                    db, therapist_user_id.strip(), require_active=False
                )
                conditions.append(AppointmentORM.therapist_user_id == t_user.id)
            if patient_id and patient_id.strip():
                target_patient_user, _ = await _resolve_patient_record(
                    db, patient_id.strip(), require_active=False
                )
                conditions.append(AppointmentORM.patient_user_id == target_patient_user.id)

        all_role_rows = (
            await db.execute(
                select(AppointmentORM)
                .where(*conditions)
                .order_by(AppointmentORM.start_at_utc.asc())
                .limit(500)
            )
        ).scalars().all()
        stats = _compute_stats(all_role_rows)

        user_ids: List[Any] = []
        for r in all_role_rows:
            user_ids.append(r.patient_user_id)
            user_ids.append(r.therapist_user_id)
        user_map = await _build_user_info_map(db, user_ids)

        normalized_status: Optional[str] = None
        if status_filter and status_filter.strip() and status_filter.strip().lower() != "all":
            normalized_status = normalize_appointment_status(status_filter).value

        search_term = search.strip().lower() if search and search.strip() else ""
        filtered_items: List[AppointmentResponse] = []

        for r in all_role_rows:
            if normalized_status and str(r.status or "").lower() != normalized_status:
                continue
            appt_date = str(r.appointment_date or "")
            if date_filter and date_filter.strip() and appt_date != date_filter.strip():
                continue
            if date_from and date_from.strip() and appt_date < date_from.strip():
                continue
            if date_to and date_to.strip() and appt_date > date_to.strip():
                continue

            item = _orm_to_response(r, user_map)
            if search_term:
                haystack = " ".join(
                    [
                        item.patient_name.lower(),
                        (item.patient_email or "").lower(),
                        item.therapist_name.lower(),
                        item.reason.lower(),
                        item.appointment_type.value.lower(),
                    ]
                )
                if search_term not in haystack:
                    continue
            filtered_items.append(item)

        return AppointmentListResponse(
            appointments=filtered_items,
            stats=stats,
            total=len(filtered_items),
        )


async def get_appointment_stats(actor_user: Dict[str, Any]) -> AppointmentStatsResponse:
    actor_id = str(actor_user.get("_id") or actor_user.get("id"))
    actor_role = str(actor_user.get("role", "")).strip().lower()
    if actor_role not in {UserRole.ADMIN.value, *_PHYSIO_ROLES}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator or physiotherapist role required.",
        )

    async with open_pg_session() as db:
        conditions = []
        if actor_role in _PHYSIO_ROLES:
            actor_orm = await resolve_user_orm(db, actor_id)
            if actor_orm is None:
                return AppointmentStatsResponse()
            conditions.append(AppointmentORM.therapist_user_id == actor_orm.id)

        rows = (
            await db.execute(select(AppointmentORM).where(*conditions).limit(500))
        ).scalars().all()
        return _compute_stats(rows)


async def get_my_appointments(patient_user: Dict[str, Any]) -> PatientAppointmentListResponse:
    """Return upcoming and historical appointments strictly for the authenticated patient."""
    actor_id = str(patient_user.get("_id") or patient_user.get("id"))
    async with open_pg_session() as db:
        p_user = await resolve_user_orm(db, actor_id)
        if p_user is None:
            return PatientAppointmentListResponse(appointments=[], upcoming=[], past=[], total=0)

        rows = (
            await db.execute(
                select(AppointmentORM)
                .where(AppointmentORM.patient_user_id == p_user.id)
                .order_by(AppointmentORM.start_at_utc.asc())
                .limit(200)
            )
        ).scalars().all()

        user_map = await _build_user_info_map(db, [r.therapist_user_id for r in rows])
        now = datetime.utcnow()
        items: List[PatientAppointmentResponse] = []
        upcoming: List[PatientAppointmentResponse] = []
        past: List[PatientAppointmentResponse] = []

        for r in rows:
            resp = _orm_to_patient_response(r, user_map)
            items.append(resp)
            end_utc = _naive_utc(resp.end_at_utc)
            if resp.status.value in BLOCKING_APPOINTMENT_STATUSES and (end_utc is None or end_utc >= now):
                upcoming.append(resp)
            else:
                past.append(resp)

        past.sort(key=lambda x: _naive_utc(x.start_at_utc) or datetime.min, reverse=True)
        return PatientAppointmentListResponse(
            appointments=items,
            upcoming=upcoming,
            past=past,
            total=len(items),
        )


async def get_appointment_by_id(
    actor_user: Dict[str, Any],
    appointment_id: str,
) -> AppointmentResponse | PatientAppointmentResponse:
    """Return details for a single appointment after strict role & ownership checks."""
    async with open_pg_session() as db:
        row, actor_role, _ = await _load_and_authorize_appointment(
            db, appointment_id, actor_user, require_write=False
        )
        user_map = await _build_user_info_map(db, [row.patient_user_id, row.therapist_user_id])
        if actor_role == UserRole.PATIENT.value:
            return _orm_to_patient_response(row, user_map)
        return _orm_to_response(row, user_map)


async def update_appointment(
    actor_user: Dict[str, Any],
    appointment_id: str,
    payload: AppointmentUpdateRequest,
) -> AppointmentResponse:
    """Update appointment metadata, clinician (Admin only), or schedule window atomically."""
    async with _SCHEDULING_LOCK:
        async with open_pg_session() as db:
            row, actor_role, actor_uuid = await _load_and_authorize_appointment(
                db, appointment_id, actor_user, require_write=True
            )

            current_status = str(row.status or AppointmentStatus.SCHEDULED.value).lower()
            if current_status == AppointmentStatus.COMPLETED.value and any(
                [payload.appointment_date, payload.start_time, payload.end_time, payload.duration_minutes, payload.therapist_user_id]
            ):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Completed appointments cannot have their schedule time or clinician modified.",
                )

            changed = False
            next_therapist_uuid = row.therapist_user_id
            if payload.therapist_user_id and payload.therapist_user_id.strip():
                if actor_role != UserRole.ADMIN.value and payload.therapist_user_id.strip() != str(row.therapist_user_id):
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Only clinic administrators can reassign appointments to another physiotherapist.",
                    )
                t_user, t_prof = await _resolve_therapist_record(
                    db, payload.therapist_user_id.strip(), require_active=True
                )
                next_therapist_uuid = t_user.id
                row.therapist_user_id = t_user.id
                row.therapist_profile_id = t_prof.id if t_prof else None
                changed = True

            time_fields_supplied = any(
                v is not None
                for v in (
                    payload.appointment_date,
                    payload.start_time,
                    payload.end_time,
                    payload.duration_minutes,
                    payload.timezone,
                    payload.timezone_offset_minutes,
                )
            )
            next_start_utc = ensure_aware_utc(row.start_at_utc)
            next_end_utc = ensure_aware_utc(row.end_at_utc)
            if time_fields_supplied:
                new_date = payload.appointment_date or row.appointment_date
                new_start = payload.start_time or row.start_time
                new_tz = payload.timezone or row.timezone or "UTC"
                new_offset = (
                    payload.timezone_offset_minutes
                    if payload.timezone_offset_minutes is not None
                    else row.timezone_offset_minutes
                )
                new_end = payload.end_time if payload.end_time is not None else (
                    None if payload.duration_minutes is not None else row.end_time
                )
                if payload.start_time and payload.end_time is None and payload.duration_minutes is None:
                    new_end = None
                    new_dur = int(row.duration_minutes or 30)
                else:
                    new_dur = payload.duration_minutes if payload.duration_minutes is not None else row.duration_minutes

                (
                    appt_date,
                    start_hm,
                    end_hm,
                    dur_min,
                    tz_label,
                    tz_offset_min,
                    parsed_start_utc,
                    parsed_end_utc,
                ) = parse_appointment_window(
                    new_date,
                    new_start,
                    end_time_str=new_end,
                    duration_minutes=new_dur,
                    timezone_name=new_tz,
                    timezone_offset_minutes=new_offset,
                )
                next_start_utc = ensure_aware_utc(parsed_start_utc)
                next_end_utc = ensure_aware_utc(parsed_end_utc)
                row.appointment_date = appt_date
                row.start_time = start_hm
                row.end_time = end_hm
                row.duration_minutes = dur_min
                row.timezone = tz_label
                row.timezone_offset_minutes = tz_offset_min
                row.start_at_utc = next_start_utc
                row.end_at_utc = next_end_utc
                changed = True

            if payload.appointment_type is not None:
                row.appointment_type = payload.appointment_type.value
                changed = True
            if payload.reason is not None:
                row.reason = payload.reason.strip()
                changed = True
            if payload.clinical_notes is not None:
                row.clinical_notes = payload.clinical_notes.strip() or None
                changed = True
            if payload.status is not None:
                row.status = payload.status.value
                changed = True

            if not changed:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="No valid appointment fields supplied for update.",
                )

            effective_status = str(row.status or current_status).lower()
            if effective_status in BLOCKING_APPOINTMENT_STATUSES and (
                time_fields_supplied or payload.therapist_user_id is not None
            ):
                await _check_overlap_conflict(
                    db,
                    therapist_uuid=next_therapist_uuid,
                    patient_uuid=row.patient_user_id,
                    start_at_utc=next_start_utc,
                    end_at_utc=next_end_utc,
                    exclude_appointment_id=row.id,
                )

            row.updated_by_user_id = actor_uuid
            row.updated_at = datetime.now(dt_timezone.utc)
            await db.flush()
            await db.refresh(row)

            user_map = await _build_user_info_map(db, [row.patient_user_id, row.therapist_user_id])
            therapist_name = user_map.get(str(row.therapist_user_id), {}).get("name") or "Physiotherapist"
            patient_name = user_map.get(str(row.patient_user_id), {}).get("name") or "Patient"

            await _emit_appointment_notifications(
                db=db,
                row=row,
                notif_type=NotificationType.APPOINTMENT_UPDATED,
                event_tag="updated",
                title="Appointment Details Updated",
                patient_message=(
                    f"Your appointment with {therapist_name} on {row.appointment_date} "
                    f"({row.start_time}–{row.end_time}) has been updated."
                ),
                actor_user_id=str(actor_uuid),
                therapist_name=therapist_name,
                patient_name=patient_name,
            )

            return _orm_to_response(row, user_map)


async def reschedule_appointment(
    actor_user: Dict[str, Any],
    appointment_id: str,
    payload: AppointmentRescheduleRequest,
) -> AppointmentResponse:
    """Reschedule an existing appointment atomically, checking therapist & patient conflicts."""
    async with _SCHEDULING_LOCK:
        async with open_pg_session() as db:
            row, _, actor_uuid = await _load_and_authorize_appointment(
                db, appointment_id, actor_user, require_write=True
            )

            current_status = str(row.status or "").lower()
            if current_status in {AppointmentStatus.COMPLETED.value, AppointmentStatus.CANCELLED.value}:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"{current_status.capitalize()} appointments cannot be rescheduled.",
                )

            duration_val = (
                payload.duration_minutes
                if payload.end_time is not None or payload.duration_minutes is not None
                else int(row.duration_minutes or 30)
            )
            tz_name = payload.timezone or row.timezone or "UTC"
            tz_offset = (
                payload.timezone_offset_minutes
                if payload.timezone_offset_minutes is not None
                else row.timezone_offset_minutes
            )

            (
                appt_date,
                start_hm,
                end_hm,
                dur_min,
                tz_label,
                tz_offset_min,
                parsed_start_utc,
                parsed_end_utc,
            ) = parse_appointment_window(
                payload.appointment_date,
                payload.start_time,
                end_time_str=payload.end_time,
                duration_minutes=duration_val,
                timezone_name=tz_name,
                timezone_offset_minutes=tz_offset,
            )
            next_start_utc = ensure_aware_utc(parsed_start_utc)
            next_end_utc = ensure_aware_utc(parsed_end_utc)

            await _check_overlap_conflict(
                db,
                therapist_uuid=row.therapist_user_id,
                patient_uuid=row.patient_user_id,
                start_at_utc=next_start_utc,
                end_at_utc=next_end_utc,
                exclude_appointment_id=row.id,
            )

            row.rescheduled_from_start_at_utc = ensure_aware_utc(row.start_at_utc)
            row.appointment_date = appt_date
            row.start_time = start_hm
            row.end_time = end_hm
            row.duration_minutes = dur_min
            row.timezone = tz_label
            row.timezone_offset_minutes = tz_offset_min
            row.start_at_utc = next_start_utc
            row.end_at_utc = next_end_utc
            row.status = AppointmentStatus.RESCHEDULED.value
            if payload.reason:
                row.reason = payload.reason.strip()
            if payload.clinical_notes is not None:
                row.clinical_notes = payload.clinical_notes.strip() or None
            row.updated_by_user_id = actor_uuid
            row.updated_at = datetime.now(dt_timezone.utc)

            await db.flush()
            await db.refresh(row)

            user_map = await _build_user_info_map(db, [row.patient_user_id, row.therapist_user_id])
            therapist_name = user_map.get(str(row.therapist_user_id), {}).get("name") or "Physiotherapist"
            patient_name = user_map.get(str(row.patient_user_id), {}).get("name") or "Patient"

            await _emit_appointment_notifications(
                db=db,
                row=row,
                notif_type=NotificationType.APPOINTMENT_RESCHEDULED,
                event_tag="rescheduled",
                title="Appointment Rescheduled",
                patient_message=(
                    f"Your appointment with {therapist_name} has been rescheduled to "
                    f"{appt_date} from {start_hm} to {end_hm} ({tz_label})."
                ),
                actor_user_id=str(actor_uuid),
                therapist_name=therapist_name,
                patient_name=patient_name,
            )

            return _orm_to_response(row, user_map)


async def cancel_appointment(
    actor_user: Dict[str, Any],
    appointment_id: str,
    payload: Optional[AppointmentCancelRequest] = None,
) -> AppointmentResponse:
    """Cancel an appointment and release its time slot for future bookings."""
    async with open_pg_session() as db:
        row, _, actor_uuid = await _load_and_authorize_appointment(
            db, appointment_id, actor_user, require_write=True
        )

        current_status = str(row.status or "").lower()
        if current_status == AppointmentStatus.COMPLETED.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Completed appointments cannot be cancelled.",
            )
        if current_status == AppointmentStatus.CANCELLED.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Appointment is already cancelled.",
            )

        reason_text = payload.cancellation_reason.strip() if payload and payload.cancellation_reason else None
        row.status = AppointmentStatus.CANCELLED.value
        row.cancellation_reason = reason_text
        row.updated_by_user_id = actor_uuid
        row.updated_at = datetime.now(dt_timezone.utc)
        await db.flush()
        await db.refresh(row)

        user_map = await _build_user_info_map(db, [row.patient_user_id, row.therapist_user_id])
        therapist_name = user_map.get(str(row.therapist_user_id), {}).get("name") or "Physiotherapist"
        patient_name = user_map.get(str(row.patient_user_id), {}).get("name") or "Patient"

        reason_suffix = f" Reason: {reason_text}" if reason_text else ""
        await _emit_appointment_notifications(
            db=db,
            row=row,
            notif_type=NotificationType.APPOINTMENT_CANCELLED,
            event_tag="cancelled",
            title="Appointment Cancelled",
            patient_message=(
                f"Your appointment with {therapist_name} on {row.appointment_date} "
                f"({row.start_time}–{row.end_time}) has been cancelled.{reason_suffix}"
            ),
            actor_user_id=str(actor_uuid),
            therapist_name=therapist_name,
            patient_name=patient_name,
        )

        return _orm_to_response(row, user_map)


async def update_appointment_status(
    actor_user: Dict[str, Any],
    appointment_id: str,
    payload: AppointmentStatusUpdateRequest,
) -> AppointmentResponse:
    """Update appointment status (Confirmed, Completed, No-show, Cancelled)."""
    target_status = payload.status.value
    if target_status == AppointmentStatus.CANCELLED.value:
        return await cancel_appointment(
            actor_user,
            appointment_id,
            AppointmentCancelRequest(cancellation_reason=payload.cancellation_reason),
        )

    async with open_pg_session() as db:
        row, _, actor_uuid = await _load_and_authorize_appointment(
            db, appointment_id, actor_user, require_write=True
        )

        current_status = str(row.status or AppointmentStatus.SCHEDULED.value).lower()
        if current_status == AppointmentStatus.COMPLETED.value and target_status != AppointmentStatus.COMPLETED.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Completed appointments cannot transition back to another active status.",
            )
        if current_status == AppointmentStatus.CANCELLED.value and target_status != AppointmentStatus.CANCELLED.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cancelled appointments cannot change status; schedule a new appointment instead.",
            )

        row.status = target_status
        if payload.clinical_notes is not None:
            row.clinical_notes = payload.clinical_notes.strip() or None
        row.updated_by_user_id = actor_uuid
        row.updated_at = datetime.now(dt_timezone.utc)
        await db.flush()
        await db.refresh(row)

        user_map = await _build_user_info_map(db, [row.patient_user_id, row.therapist_user_id])
        therapist_name = user_map.get(str(row.therapist_user_id), {}).get("name") or "Physiotherapist"
        patient_name = user_map.get(str(row.patient_user_id), {}).get("name") or "Patient"

        if target_status != current_status:
            if target_status == AppointmentStatus.CONFIRMED.value:
                notif_type = NotificationType.APPOINTMENT_CONFIRMED
                event_tag = "confirmed"
                title = "Appointment Confirmed"
                msg = (
                    f"Your appointment with {therapist_name} on {row.appointment_date} "
                    f"from {row.start_time} to {row.end_time} is confirmed."
                )
            else:
                readable = target_status.replace("_", "-").title()
                notif_type = NotificationType.APPOINTMENT_UPDATED
                event_tag = f"status-{target_status}"
                title = f"Appointment Status: {readable}"
                msg = (
                    f"Your appointment with {therapist_name} on {row.appointment_date} "
                    f"({row.start_time}) is now marked as {readable}."
                )
            await _emit_appointment_notifications(
                db=db,
                row=row,
                notif_type=notif_type,
                event_tag=event_tag,
                title=title,
                patient_message=msg,
                actor_user_id=str(actor_uuid),
                therapist_name=therapist_name,
                patient_name=patient_name,
            )

        return _orm_to_response(row, user_map)
