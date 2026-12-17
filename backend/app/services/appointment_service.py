"""Clinic & Physiotherapist Appointment Management service layer (Phase 20).

Responsibilities:
- Role-based appointment authorization:
  - Admin: clinic-wide scheduling, reassignment, rescheduling, cancellation, status updates, and stats
  - Physiotherapist: schedule management strictly scoped to own appointments & assigned patients
  - Patient: read-only access to own appointments (omitting internal clinical notes)
- Calendar date/time & timezone validation mapped cleanly to UTC timestamps
- Double-booking overlap protection for BOTH physiotherapist and patient
- Serialized async lock + optional MongoDB transaction wrapper to avoid concurrent race conditions
- Deduplicated notifications routed through notification_service
"""

import asyncio
from datetime import date, datetime, timedelta, timezone as dt_timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set, Tuple, TypeVar

from bson import ObjectId
from fastapi import HTTPException, status

from backend.app.database.collections import Collections
from backend.app.database.connection import db_manager
from backend.app.models.appointment import (
    AppointmentStatus,
    AppointmentType,
    BLOCKING_APPOINTMENT_STATUSES,
)
from backend.app.models.notification import NotificationType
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

T = TypeVar("T")

_PHYSIO_ROLES = {UserRole.THERAPIST.value, UserRole.PHYSIOTHERAPIST.value}
_SCHEDULING_LOCK = asyncio.Lock()


def _get_col(name: str):
    """Retrieve MongoDB collection or raise HTTP 503 if unavailable."""
    col = db_manager.get_collection(name)
    if col is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Database collection '{name}' is currently unavailable.",
        )
    return col


def _id_variants(id_str: str) -> List[Any]:
    """Return string and ObjectId variants for resilient MongoDB queries."""
    clean = str(id_str or "").strip()
    if not clean:
        return []
    variants: List[Any] = [clean]
    if ObjectId.is_valid(clean):
        variants.append(ObjectId(clean))
    return variants


def _is_account_active(user_doc: Dict[str, Any]) -> bool:
    """Return True only when user account is active and not suspended/disabled."""
    if not user_doc or not user_doc.get("is_active", True):
        return False
    status_val = str(user_doc.get("status", UserStatus.ACTIVE.value)).strip().lower()
    return status_val not in {"inactive", "disabled", "suspended"}


async def _run_atomic_write(fn: Callable[[Optional[Any]], Awaitable[T]]) -> T:
    """Execute conflict check + write inside an async lock (and MongoDB transaction when supported)."""
    async with _SCHEDULING_LOCK:
        client = getattr(db_manager, "client", None)
        if client is not None and callable(getattr(client, "start_session", None)):
            try:
                session_cm = await client.start_session()
                if hasattr(session_cm, "__aenter__"):
                    async with session_cm as mongo_session:
                        if hasattr(mongo_session, "start_transaction"):
                            async with mongo_session.start_transaction():
                                return await fn(mongo_session)
            except HTTPException:
                raise
            except Exception:
                # Standalone MongoDB or mocked test client without replica set transactions:
                # fall back cleanly while still holding _SCHEDULING_LOCK.
                pass
        return await fn(None)


async def _resolve_patient_record(
    patient_id_str: str,
    require_active: bool = True,
) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    """Resolve patient user + patient profile by users._id or patients._id."""
    clean_id = str(patient_id_str or "").strip()
    if not clean_id or not ObjectId.is_valid(clean_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid patient identifier.",
        )

    users_col = _get_col(Collections.USERS)
    patients_col = _get_col(Collections.PATIENTS)
    oid = ObjectId(clean_id)

    profile_doc = await patients_col.find_one(
        {"$or": [{"_id": oid}, {"user_id": oid}, {"user_id": clean_id}]}
    )

    user_doc = None
    if profile_doc and profile_doc.get("user_id"):
        p_uid = profile_doc["user_id"]
        if ObjectId.is_valid(str(p_uid)):
            user_doc = await users_col.find_one({"_id": ObjectId(str(p_uid))}, {"hashed_password": 0})
    if not user_doc:
        user_doc = await users_col.find_one({"_id": oid}, {"hashed_password": 0})

    if not user_doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Patient '{clean_id}' not found.",
        )
    if str(user_doc.get("role", "")).strip().lower() != UserRole.PATIENT.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Selected target account is not a patient.",
        )
    if require_active and not _is_account_active(user_doc):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot schedule appointments for an inactive patient account.",
        )

    if profile_doc is None:
        uid_str = str(user_doc["_id"])
        profile_doc = await patients_col.find_one(
            {"$or": [{"user_id": ObjectId(uid_str)}, {"user_id": uid_str}]}
        )

    return user_doc, profile_doc


async def _resolve_therapist_record(
    therapist_id_str: str,
    require_active: bool = True,
) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    """Resolve physiotherapist/therapist user + profile by users._id or therapists._id."""
    clean_id = str(therapist_id_str or "").strip()
    if not clean_id or not ObjectId.is_valid(clean_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid physiotherapist identifier.",
        )

    users_col = _get_col(Collections.USERS)
    therapists_col = _get_col(Collections.THERAPISTS)
    oid = ObjectId(clean_id)

    t_profile = await therapists_col.find_one(
        {"$or": [{"_id": oid}, {"user_id": oid}, {"user_id": clean_id}]}
    )

    user_doc = None
    if t_profile and t_profile.get("user_id"):
        t_uid = t_profile["user_id"]
        if ObjectId.is_valid(str(t_uid)):
            user_doc = await users_col.find_one({"_id": ObjectId(str(t_uid))}, {"hashed_password": 0})
    if not user_doc:
        user_doc = await users_col.find_one({"_id": oid}, {"hashed_password": 0})

    if not user_doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Physiotherapist '{clean_id}' not found.",
        )
    if str(user_doc.get("role", "")).strip().lower() not in _PHYSIO_ROLES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Assigned clinician must hold a physiotherapist or therapist role.",
        )
    if require_active and not _is_account_active(user_doc):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Selected physiotherapist account is inactive and cannot accept appointments.",
        )

    if t_profile is None:
        uid_str = str(user_doc["_id"])
        t_profile = await therapists_col.find_one(
            {"$or": [{"user_id": ObjectId(uid_str)}, {"user_id": uid_str}]}
        )

    return user_doc, t_profile


async def _get_therapist_id_variants(therapist_user_id: str) -> Set[str]:
    """Return both users._id and therapists._id string variants for assignment comparisons."""
    ids = {therapist_user_id}
    therapists_col = _get_col(Collections.THERAPISTS)
    t_doc = await therapists_col.find_one({"user_id": {"$in": _id_variants(therapist_user_id)}})
    if t_doc and t_doc.get("_id"):
        ids.add(str(t_doc["_id"]))
    return ids


async def _verify_patient_assigned_to_therapist(
    therapist_user_id: str,
    patient_profile_doc: Optional[Dict[str, Any]],
) -> None:
    """Enforce clinician-patient ownership strictly for physiotherapists."""
    if not patient_profile_doc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: Patient profile or clinician assignment is missing.",
        )
    assigned_raw = patient_profile_doc.get("assigned_therapist_id")
    if not assigned_raw:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: Patient is not assigned to any physiotherapist.",
        )
    allowed_ids = await _get_therapist_id_variants(therapist_user_id)
    if str(assigned_raw) not in allowed_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: This patient is not assigned to your clinical roster.",
        )


def _naive_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """Normalize datetime to naive UTC for reliable Motor/mock comparison."""
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(dt_timezone.utc).replace(tzinfo=None)
    return dt


async def _check_overlap_conflict(
    appointments_col,
    therapist_user_id: str,
    patient_user_id: str,
    start_at_utc: datetime,
    end_at_utc: datetime,
    exclude_appointment_id: Optional[str] = None,
    session: Optional[Any] = None,
) -> None:
    """Prevent overlapping non-cancelled/non-completed appointments for therapist or patient."""
    therapist_variants = _id_variants(therapist_user_id)
    patient_variants = _id_variants(patient_user_id)
    blocking_statuses = list(BLOCKING_APPOINTMENT_STATUSES)

    query: Dict[str, Any] = {
        "status": {"$in": blocking_statuses},
        "start_at_utc": {"$lt": end_at_utc},
        "end_at_utc": {"$gt": start_at_utc},
        "$or": [
            {"therapist_user_id": {"$in": therapist_variants}},
            {"patient_user_id": {"$in": patient_variants}},
            {"patient_id": {"$in": patient_variants}},
        ],
    }
    if exclude_appointment_id and ObjectId.is_valid(exclude_appointment_id):
        query["_id"] = {"$ne": ObjectId(exclude_appointment_id)}

    find_kwargs = {"session": session} if session is not None else {}
    candidates = await appointments_col.find(query, **find_kwargs).to_list(length=50)

    target_start = _naive_utc(start_at_utc)
    target_end = _naive_utc(end_at_utc)
    therapist_str = str(therapist_user_id)
    patient_str = str(patient_user_id)

    for existing in candidates:
        if exclude_appointment_id and str(existing.get("_id")) == str(exclude_appointment_id):
            continue
        ex_status = str(existing.get("status", "")).strip().lower()
        if ex_status not in BLOCKING_APPOINTMENT_STATUSES:
            continue
        ex_start = _naive_utc(existing.get("start_at_utc"))
        ex_end = _naive_utc(existing.get("end_at_utc"))
        if ex_start is None or ex_end is None:
            continue
        if not (ex_start < target_end and ex_end > target_start):
            continue

        ex_therapist = str(existing.get("therapist_user_id", ""))
        ex_patient = str(existing.get("patient_user_id") or existing.get("patient_id") or "")
        slot_desc = f"{existing.get('appointment_date', '')} ({existing.get('start_time', '')}–{existing.get('end_time', '')})".strip()

        if ex_therapist == therapist_str:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Scheduling conflict: Physiotherapist already has an overlapping appointment on {slot_desc}.",
            )
        if ex_patient == patient_str:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Scheduling conflict: Patient already has an overlapping appointment on {slot_desc}.",
            )


async def _build_user_info_map(raw_ids: List[Any]) -> Dict[str, Dict[str, str]]:
    """Lookup display name & email for a list of user ObjectIds cleanly."""
    clean_oids: List[ObjectId] = []
    seen: Set[str] = set()
    for raw in raw_ids:
        s = str(raw or "").strip()
        if s and s not in seen and ObjectId.is_valid(s):
            seen.add(s)
            clean_oids.append(ObjectId(s))

    if not clean_oids:
        return {}
    users_col = _get_col(Collections.USERS)
    docs = await users_col.find(
        {"_id": {"$in": clean_oids}},
        {"full_name": 1, "name": 1, "email": 1},
    ).to_list(length=len(clean_oids) + 10)

    out: Dict[str, Dict[str, str]] = {}
    for u in docs:
        out[str(u["_id"])] = {
            "name": u.get("full_name") or u.get("name") or "User",
            "email": u.get("email") or "",
        }
    return out


def _doc_to_response(
    doc: Dict[str, Any],
    user_map: Dict[str, Dict[str, str]],
) -> AppointmentResponse:
    """Serialize MongoDB appointment document into AppointmentResponse."""
    p_uid = str(doc.get("patient_user_id") or doc.get("patient_id") or "")
    t_uid = str(doc.get("therapist_user_id") or "")
    p_info = user_map.get(p_uid, {})
    t_info = user_map.get(t_uid, {})

    return AppointmentResponse(
        id=str(doc["_id"]),
        patient_id=str(doc.get("patient_id") or p_uid),
        patient_user_id=p_uid,
        patient_name=doc.get("patient_name") or p_info.get("name") or "Patient",
        patient_email=p_info.get("email") or doc.get("patient_email"),
        therapist_user_id=t_uid,
        therapist_name=doc.get("therapist_name") or t_info.get("name") or "Physiotherapist",
        appointment_date=str(doc.get("appointment_date", "")),
        start_time=str(doc.get("start_time", "")),
        end_time=str(doc.get("end_time", "")),
        duration_minutes=int(doc.get("duration_minutes", 30)),
        timezone=str(doc.get("timezone", "UTC")),
        timezone_offset_minutes=int(doc.get("timezone_offset_minutes", 0)),
        start_at_utc=doc["start_at_utc"],
        end_at_utc=doc["end_at_utc"],
        appointment_type=AppointmentType(str(doc.get("appointment_type", AppointmentType.REHAB_SESSION.value))),
        reason=str(doc.get("reason", "")),
        clinical_notes=doc.get("clinical_notes"),
        status=AppointmentStatus(str(doc.get("status", AppointmentStatus.SCHEDULED.value))),
        cancellation_reason=doc.get("cancellation_reason"),
        created_by_user_id=str(doc.get("created_by_user_id", "")),
        created_by_role=str(doc.get("created_by_role", "")),
        rescheduled_from_start_at_utc=doc.get("rescheduled_from_start_at_utc"),
        created_at=doc.get("created_at"),
        updated_at=doc.get("updated_at"),
    )


def _doc_to_patient_response(
    doc: Dict[str, Any],
    user_map: Dict[str, Dict[str, str]],
) -> PatientAppointmentResponse:
    """Serialize MongoDB appointment document into read-only PatientAppointmentResponse."""
    p_uid = str(doc.get("patient_user_id") or doc.get("patient_id") or "")
    t_uid = str(doc.get("therapist_user_id") or "")
    t_info = user_map.get(t_uid, {})

    return PatientAppointmentResponse(
        id=str(doc["_id"]),
        patient_id=str(doc.get("patient_id") or p_uid),
        therapist_user_id=t_uid,
        therapist_name=doc.get("therapist_name") or t_info.get("name") or "Physiotherapist",
        appointment_date=str(doc.get("appointment_date", "")),
        start_time=str(doc.get("start_time", "")),
        end_time=str(doc.get("end_time", "")),
        duration_minutes=int(doc.get("duration_minutes", 30)),
        timezone=str(doc.get("timezone", "UTC")),
        timezone_offset_minutes=int(doc.get("timezone_offset_minutes", 0)),
        start_at_utc=doc["start_at_utc"],
        end_at_utc=doc["end_at_utc"],
        appointment_type=AppointmentType(str(doc.get("appointment_type", AppointmentType.REHAB_SESSION.value))),
        reason=str(doc.get("reason", "")),
        status=AppointmentStatus(str(doc.get("status", AppointmentStatus.SCHEDULED.value))),
        cancellation_reason=doc.get("cancellation_reason"),
        created_at=doc.get("created_at"),
        updated_at=doc.get("updated_at"),
    )


def _compute_stats(docs: List[Dict[str, Any]]) -> AppointmentStatsResponse:
    """Calculate exact appointment statistics from stored documents."""
    now = datetime.utcnow()
    today_iso = date.today().isoformat()

    stats = AppointmentStatsResponse(total=len(docs))
    for doc in docs:
        st = str(doc.get("status", "")).strip().lower()
        appt_date = str(doc.get("appointment_date", ""))
        end_utc = _naive_utc(doc.get("end_at_utc"))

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
    doc: Dict[str, Any],
    notif_type: NotificationType,
    event_tag: str,
    title: str,
    patient_message: str,
    actor_user_id: str,
    therapist_name: str,
    patient_name: str,
    notify_therapist: bool = True,
) -> None:
    """Safely send deduplicated notifications for appointment lifecycle events."""
    appt_id = str(doc["_id"])
    stamp = doc.get("updated_at") or doc.get("created_at") or datetime.utcnow()
    stamp_key = stamp.isoformat() if hasattr(stamp, "isoformat") else str(stamp)
    patient_uid = str(doc.get("patient_user_id") or doc.get("patient_id") or "")
    therapist_uid = str(doc.get("therapist_user_id") or "")

    try:
        clinic_cfg = await clinic_service.get_effective_clinic_settings_safe()
        if clinic_cfg.notify_patient_on_appointment and patient_uid:
            await notification_service.create_notification(
                recipient_user_id=patient_uid,
                notification_type=notif_type,
                title=title,
                message=patient_message,
                action_url="#patient-dashboard",
                event_key=f"appt:{appt_id}:{event_tag}:patient:{stamp_key}",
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
                    f"{title}: {patient_name} on {doc.get('appointment_date')} "
                    f"({doc.get('start_time')}–{doc.get('end_time')}, {doc.get('timezone', 'UTC')})."
                ),
                action_url="#physio-appointments",
                event_key=f"appt:{appt_id}:{event_tag}:therapist:{stamp_key}",
            )
        if clinic_cfg.notify_therapist_on_appointment:
            users_col = db_manager.get_collection(Collections.USERS)
            if users_col is not None:
                admin_docs = await users_col.find(
                    {"role": UserRole.ADMIN.value, "is_active": True},
                    {"_id": 1},
                ).to_list(length=20)
                for adm in admin_docs:
                    adm_uid = str(adm.get("_id") or "")
                    if not adm_uid or adm_uid == actor_user_id or adm_uid in (patient_uid, therapist_uid):
                        continue
                    await notification_service.create_notification(
                        recipient_user_id=adm_uid,
                        notification_type=notif_type,
                        title=f"Clinic Appointment Update — {patient_name}",
                        message=(
                            f"{title}: {patient_name} with {therapist_name} on {doc.get('appointment_date')} "
                            f"({doc.get('start_time')}–{doc.get('end_time')}, {doc.get('timezone', 'UTC')})."
                        ),
                        action_url="#admin-appointments",
                        event_key=f"appt:{appt_id}:{event_tag}:admin:{adm_uid}:{stamp_key}",
                    )
    except Exception:
        # Never block core appointment writes if notifications fail transiently
        pass


async def _load_and_authorize_appointment(
    appointment_id: str,
    actor_user: Dict[str, Any],
    require_write: bool = False,
) -> Tuple[Dict[str, Any], str]:
    """Load an appointment and enforce Admin / owning Physiotherapist / Patient permissions."""
    clean_id = str(appointment_id or "").strip()
    if not clean_id or not ObjectId.is_valid(clean_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid appointment ID format.",
        )

    appointments_col = _get_col(Collections.APPOINTMENTS)
    doc = await appointments_col.find_one({"_id": ObjectId(clean_id)})
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Appointment not found.",
        )

    actor_id = str(actor_user["_id"])
    actor_role = str(actor_user.get("role", "")).strip().lower()

    if actor_role == UserRole.ADMIN.value:
        return doc, actor_role

    if actor_role in _PHYSIO_ROLES:
        if str(doc.get("therapist_user_id", "")) != actor_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access forbidden: You can only manage your own scheduled appointments.",
            )
        # Revalidate patient assignment against the live patients collection
        patient_uid = str(doc.get("patient_user_id") or doc.get("patient_id") or "")
        _, p_profile = await _resolve_patient_record(patient_uid, require_active=False)
        await _verify_patient_assigned_to_therapist(actor_id, p_profile)
        return doc, actor_role

    if actor_role == UserRole.PATIENT.value:
        if require_write:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Patients cannot create, modify, reschedule, or cancel appointments directly.",
            )
        p_uid = str(doc.get("patient_user_id") or doc.get("patient_id") or "")
        if p_uid != actor_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access forbidden: This appointment belongs to another patient.",
            )
        return doc, actor_role

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Access forbidden for this account role.",
    )


# ---------------------------------------------------------------------------
# Public Service Operations
# ---------------------------------------------------------------------------


async def create_appointment(
    actor_user: Dict[str, Any],
    payload: AppointmentCreateRequest,
) -> AppointmentResponse:
    """Create a new clinic or physiotherapy appointment with full conflict & RBAC checks."""
    actor_id = str(actor_user["_id"])
    actor_role = str(actor_user.get("role", "")).strip().lower()

    if actor_role not in {UserRole.ADMIN.value, *_PHYSIO_ROLES}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only administrators or physiotherapists can schedule appointments.",
        )

    patient_user, patient_profile = await _resolve_patient_record(payload.patient_id, require_active=True)
    patient_user_id = str(patient_user["_id"])
    patient_profile_id = patient_profile["_id"] if patient_profile and patient_profile.get("_id") else None

    if actor_role in _PHYSIO_ROLES:
        if payload.therapist_user_id and payload.therapist_user_id.strip():
            allowed_self = await _get_therapist_id_variants(actor_id)
            if payload.therapist_user_id.strip() not in allowed_self:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Physiotherapists can only schedule appointments for their own calendar.",
                )
        await _verify_patient_assigned_to_therapist(actor_id, patient_profile)
        therapist_user_id = actor_id
        therapist_user = actor_user
        therapist_profile_id = None
        t_col = _get_col(Collections.THERAPISTS)
        t_doc = await t_col.find_one({"user_id": {"$in": _id_variants(actor_id)}})
        if t_doc and t_doc.get("_id"):
            therapist_profile_id = t_doc["_id"]
    else:
        requested_tid = payload.therapist_user_id
        if not requested_tid and patient_profile and patient_profile.get("assigned_therapist_id"):
            requested_tid = str(patient_profile["assigned_therapist_id"])
        if not requested_tid:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Please assign or select an active physiotherapist for this appointment.",
            )
        therapist_user, therapist_profile = await _resolve_therapist_record(requested_tid, require_active=True)
        therapist_user_id = str(therapist_user["_id"])
        therapist_profile_id = therapist_profile["_id"] if therapist_profile and therapist_profile.get("_id") else None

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

    patient_name = patient_user.get("full_name") or patient_user.get("name") or "Patient"
    therapist_name = therapist_user.get("full_name") or therapist_user.get("name") or "Physiotherapist"
    now = datetime.utcnow()

    doc: Dict[str, Any] = {
        "_id": ObjectId(),
        "patient_id": patient_user["_id"],
        "patient_user_id": patient_user["_id"],
        "patient_profile_id": patient_profile_id,
        "patient_name": patient_name,
        "patient_email": patient_user.get("email"),
        "therapist_user_id": ObjectId(therapist_user_id) if ObjectId.is_valid(therapist_user_id) else therapist_user_id,
        "therapist_profile_id": therapist_profile_id,
        "therapist_name": therapist_name,
        "appointment_date": appt_date,
        "start_time": start_hm,
        "end_time": end_hm,
        "duration_minutes": duration_min,
        "timezone": tz_label,
        "timezone_offset_minutes": tz_offset_min,
        "start_at_utc": start_at_utc,
        "end_at_utc": end_at_utc,
        "appointment_type": payload.appointment_type.value,
        "reason": payload.reason.strip(),
        "clinical_notes": payload.clinical_notes.strip() if payload.clinical_notes else None,
        "status": AppointmentStatus.SCHEDULED.value,
        "cancellation_reason": None,
        "created_by_user_id": actor_user["_id"],
        "created_by_role": actor_role,
        "updated_by_user_id": actor_user["_id"],
        "rescheduled_from_start_at_utc": None,
        "created_at": now,
        "updated_at": now,
    }

    appointments_col = _get_col(Collections.APPOINTMENTS)

    async def _op(mongo_session):
        await _check_overlap_conflict(
            appointments_col,
            therapist_user_id=therapist_user_id,
            patient_user_id=patient_user_id,
            start_at_utc=start_at_utc,
            end_at_utc=end_at_utc,
            session=mongo_session,
        )
        if mongo_session is not None:
            await appointments_col.insert_one(doc, session=mongo_session)
        else:
            await appointments_col.insert_one(doc)
        return doc

    saved_doc = await _run_atomic_write(_op)

    await _emit_appointment_notifications(
        doc=saved_doc,
        notif_type=NotificationType.APPOINTMENT_CREATED,
        event_tag="created",
        title="New Appointment Scheduled",
        patient_message=(
            f"Appointment scheduled with {therapist_name} on {appt_date} "
            f"from {start_hm} to {end_hm} ({tz_label}). Reason: {saved_doc['reason']}"
        ),
        actor_user_id=actor_id,
        therapist_name=therapist_name,
        patient_name=patient_name,
    )

    user_map = await _build_user_info_map([patient_user_id, therapist_user_id])
    return _doc_to_response(saved_doc, user_map)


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
    actor_id = str(actor_user["_id"])
    actor_role = str(actor_user.get("role", "")).strip().lower()

    if actor_role not in {UserRole.ADMIN.value, *_PHYSIO_ROLES}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Use /appointments/my to read your personal appointments.",
        )

    appointments_col = _get_col(Collections.APPOINTMENTS)
    base_query: Dict[str, Any] = {}

    if actor_role in _PHYSIO_ROLES:
        base_query["therapist_user_id"] = {"$in": _id_variants(actor_id)}
        if patient_id and patient_id.strip():
            target_patient_user, p_profile = await _resolve_patient_record(patient_id.strip(), require_active=False)
            await _verify_patient_assigned_to_therapist(actor_id, p_profile)
            base_query["patient_user_id"] = {"$in": _id_variants(str(target_patient_user["_id"]))}
    else:
        if therapist_user_id and therapist_user_id.strip():
            base_query["therapist_user_id"] = {"$in": _id_variants(therapist_user_id.strip())}
        if patient_id and patient_id.strip():
            target_patient_user, _ = await _resolve_patient_record(patient_id.strip(), require_active=False)
            base_query["patient_user_id"] = {"$in": _id_variants(str(target_patient_user["_id"]))}

    all_role_docs = await appointments_col.find(base_query).sort("start_at_utc", 1).to_list(length=500)
    stats = _compute_stats(all_role_docs)

    user_ids: List[Any] = []
    for d in all_role_docs:
        user_ids.append(d.get("patient_user_id") or d.get("patient_id"))
        user_ids.append(d.get("therapist_user_id"))
    user_map = await _build_user_info_map(user_ids)

    normalized_status: Optional[str] = None
    if status_filter and status_filter.strip() and status_filter.strip().lower() != "all":
        normalized_status = normalize_appointment_status(status_filter).value

    search_term = search.strip().lower() if search and search.strip() else ""

    filtered_items: List[AppointmentResponse] = []
    for d in all_role_docs:
        if normalized_status and str(d.get("status", "")).lower() != normalized_status:
            continue
        appt_date = str(d.get("appointment_date", ""))
        if date_filter and date_filter.strip() and appt_date != date_filter.strip():
            continue
        if date_from and date_from.strip() and appt_date < date_from.strip():
            continue
        if date_to and date_to.strip() and appt_date > date_to.strip():
            continue

        item = _doc_to_response(d, user_map)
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
    """Return appointment KPI summary scoped by caller role."""
    actor_id = str(actor_user["_id"])
    actor_role = str(actor_user.get("role", "")).strip().lower()
    if actor_role not in {UserRole.ADMIN.value, *_PHYSIO_ROLES}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator or physiotherapist role required.",
        )
    appointments_col = _get_col(Collections.APPOINTMENTS)
    query: Dict[str, Any] = {}
    if actor_role in _PHYSIO_ROLES:
        query["therapist_user_id"] = {"$in": _id_variants(actor_id)}
    docs = await appointments_col.find(query).to_list(length=500)
    return _compute_stats(docs)


async def get_my_appointments(patient_user: Dict[str, Any]) -> PatientAppointmentListResponse:
    """Return upcoming and historical appointments strictly for the authenticated patient."""
    actor_id = str(patient_user["_id"])
    appointments_col = _get_col(Collections.APPOINTMENTS)
    docs = (
        await appointments_col.find(
            {"$or": [{"patient_user_id": {"$in": _id_variants(actor_id)}}, {"patient_id": {"$in": _id_variants(actor_id)}}]}
        )
        .sort("start_at_utc", 1)
        .to_list(length=200)
    )

    user_map = await _build_user_info_map([d.get("therapist_user_id") for d in docs])
    now = datetime.utcnow()
    items: List[PatientAppointmentResponse] = []
    upcoming: List[PatientAppointmentResponse] = []
    past: List[PatientAppointmentResponse] = []

    for d in docs:
        resp = _doc_to_patient_response(d, user_map)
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
    doc, actor_role = await _load_and_authorize_appointment(appointment_id, actor_user, require_write=False)
    user_map = await _build_user_info_map(
        [doc.get("patient_user_id") or doc.get("patient_id"), doc.get("therapist_user_id")]
    )
    if actor_role == UserRole.PATIENT.value:
        return _doc_to_patient_response(doc, user_map)
    return _doc_to_response(doc, user_map)


async def update_appointment(
    actor_user: Dict[str, Any],
    appointment_id: str,
    payload: AppointmentUpdateRequest,
) -> AppointmentResponse:
    """Update appointment metadata, clinician (Admin only), or schedule window atomically."""
    actor_id = str(actor_user["_id"])
    doc, actor_role = await _load_and_authorize_appointment(appointment_id, actor_user, require_write=True)

    current_status = str(doc.get("status", AppointmentStatus.SCHEDULED.value)).lower()
    if current_status == AppointmentStatus.COMPLETED.value and any(
        [payload.appointment_date, payload.start_time, payload.end_time, payload.duration_minutes, payload.therapist_user_id]
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Completed appointments cannot have their schedule time or clinician modified.",
        )

    updates: Dict[str, Any] = {}

    next_therapist_uid = str(doc.get("therapist_user_id"))
    next_therapist_name = doc.get("therapist_name") or "Physiotherapist"
    if payload.therapist_user_id and payload.therapist_user_id.strip():
        if actor_role != UserRole.ADMIN.value and payload.therapist_user_id.strip() != next_therapist_uid:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only clinic administrators can reassign appointments to another physiotherapist.",
            )
        t_user, t_prof = await _resolve_therapist_record(payload.therapist_user_id.strip(), require_active=True)
        next_therapist_uid = str(t_user["_id"])
        next_therapist_name = t_user.get("full_name") or t_user.get("name") or "Physiotherapist"
        updates["therapist_user_id"] = ObjectId(next_therapist_uid)
        updates["therapist_profile_id"] = t_prof["_id"] if t_prof and t_prof.get("_id") else None
        updates["therapist_name"] = next_therapist_name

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
    next_start_utc = doc["start_at_utc"]
    next_end_utc = doc["end_at_utc"]
    if time_fields_supplied:
        new_date = payload.appointment_date or doc["appointment_date"]
        new_start = payload.start_time or doc["start_time"]
        new_tz = payload.timezone or doc.get("timezone", "UTC")
        new_offset = (
            payload.timezone_offset_minutes
            if payload.timezone_offset_minutes is not None
            else doc.get("timezone_offset_minutes")
        )
        new_end = payload.end_time if payload.end_time is not None else (
            None if payload.duration_minutes is not None else doc.get("end_time")
        )
        if payload.start_time and payload.end_time is None and payload.duration_minutes is None:
            new_end = None
            new_dur = int(doc.get("duration_minutes", 30))
        else:
            new_dur = payload.duration_minutes if payload.duration_minutes is not None else doc.get("duration_minutes")

        (
            appt_date,
            start_hm,
            end_hm,
            dur_min,
            tz_label,
            tz_offset_min,
            next_start_utc,
            next_end_utc,
        ) = parse_appointment_window(
            new_date,
            new_start,
            end_time_str=new_end,
            duration_minutes=new_dur,
            timezone_name=new_tz,
            timezone_offset_minutes=new_offset,
        )
        updates.update(
            {
                "appointment_date": appt_date,
                "start_time": start_hm,
                "end_time": end_hm,
                "duration_minutes": dur_min,
                "timezone": tz_label,
                "timezone_offset_minutes": tz_offset_min,
                "start_at_utc": next_start_utc,
                "end_at_utc": next_end_utc,
            }
        )

    if payload.appointment_type is not None:
        updates["appointment_type"] = payload.appointment_type.value
    if payload.reason is not None:
        updates["reason"] = payload.reason.strip()
    if payload.clinical_notes is not None:
        updates["clinical_notes"] = payload.clinical_notes.strip() or None
    if payload.status is not None:
        updates["status"] = payload.status.value

    if not updates:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No valid appointment fields supplied for update.",
        )

    updates["updated_by_user_id"] = actor_user["_id"]
    updates["updated_at"] = datetime.utcnow()

    effective_status = str(updates.get("status", current_status)).lower()
    appointments_col = _get_col(Collections.APPOINTMENTS)
    patient_uid = str(doc.get("patient_user_id") or doc.get("patient_id") or "")

    async def _op(mongo_session):
        if effective_status in BLOCKING_APPOINTMENT_STATUSES and (time_fields_supplied or "therapist_user_id" in updates):
            await _check_overlap_conflict(
                appointments_col,
                therapist_user_id=next_therapist_uid,
                patient_user_id=patient_uid,
                start_at_utc=next_start_utc,
                end_at_utc=next_end_utc,
                exclude_appointment_id=str(doc["_id"]),
                session=mongo_session,
            )
        if mongo_session is not None:
            await appointments_col.update_one({"_id": doc["_id"]}, {"$set": updates}, session=mongo_session)
            return await appointments_col.find_one({"_id": doc["_id"]}, session=mongo_session)
        await appointments_col.update_one({"_id": doc["_id"]}, {"$set": updates})
        return await appointments_col.find_one({"_id": doc["_id"]})

    updated_doc = await _run_atomic_write(_op) or {**doc, **updates}

    await _emit_appointment_notifications(
        doc=updated_doc,
        notif_type=NotificationType.APPOINTMENT_UPDATED,
        event_tag="updated",
        title="Appointment Details Updated",
        patient_message=(
            f"Your appointment with {next_therapist_name} on {updated_doc.get('appointment_date')} "
            f"({updated_doc.get('start_time')}–{updated_doc.get('end_time')}) has been updated."
        ),
        actor_user_id=actor_id,
        therapist_name=next_therapist_name,
        patient_name=updated_doc.get("patient_name") or "Patient",
    )

    user_map = await _build_user_info_map([patient_uid, next_therapist_uid])
    return _doc_to_response(updated_doc, user_map)


async def reschedule_appointment(
    actor_user: Dict[str, Any],
    appointment_id: str,
    payload: AppointmentRescheduleRequest,
) -> AppointmentResponse:
    """Reschedule an existing appointment atomically, checking therapist & patient conflicts."""
    actor_id = str(actor_user["_id"])
    doc, _ = await _load_and_authorize_appointment(appointment_id, actor_user, require_write=True)

    current_status = str(doc.get("status", "")).lower()
    if current_status in {AppointmentStatus.COMPLETED.value, AppointmentStatus.CANCELLED.value}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{current_status.capitalize()} appointments cannot be rescheduled.",
        )

    duration_val = (
        payload.duration_minutes
        if payload.end_time is not None or payload.duration_minutes is not None
        else int(doc.get("duration_minutes", 30))
    )
    tz_name = payload.timezone or doc.get("timezone", "UTC")
    tz_offset = (
        payload.timezone_offset_minutes
        if payload.timezone_offset_minutes is not None
        else doc.get("timezone_offset_minutes")
    )

    (
        appt_date,
        start_hm,
        end_hm,
        dur_min,
        tz_label,
        tz_offset_min,
        next_start_utc,
        next_end_utc,
    ) = parse_appointment_window(
        payload.appointment_date,
        payload.start_time,
        end_time_str=payload.end_time,
        duration_minutes=duration_val,
        timezone_name=tz_name,
        timezone_offset_minutes=tz_offset,
    )

    now = datetime.utcnow()
    updates: Dict[str, Any] = {
        "appointment_date": appt_date,
        "start_time": start_hm,
        "end_time": end_hm,
        "duration_minutes": dur_min,
        "timezone": tz_label,
        "timezone_offset_minutes": tz_offset_min,
        "start_at_utc": next_start_utc,
        "end_at_utc": next_end_utc,
        "status": AppointmentStatus.RESCHEDULED.value,
        "rescheduled_from_start_at_utc": doc.get("start_at_utc"),
        "updated_by_user_id": actor_user["_id"],
        "updated_at": now,
    }
    if payload.reason:
        updates["reason"] = payload.reason.strip()
    if payload.clinical_notes is not None:
        updates["clinical_notes"] = payload.clinical_notes.strip() or None

    appointments_col = _get_col(Collections.APPOINTMENTS)
    patient_uid = str(doc.get("patient_user_id") or doc.get("patient_id") or "")
    therapist_uid = str(doc.get("therapist_user_id") or "")

    async def _op(mongo_session):
        await _check_overlap_conflict(
            appointments_col,
            therapist_user_id=therapist_uid,
            patient_user_id=patient_uid,
            start_at_utc=next_start_utc,
            end_at_utc=next_end_utc,
            exclude_appointment_id=str(doc["_id"]),
            session=mongo_session,
        )
        if mongo_session is not None:
            await appointments_col.update_one({"_id": doc["_id"]}, {"$set": updates}, session=mongo_session)
            return await appointments_col.find_one({"_id": doc["_id"]}, session=mongo_session)
        await appointments_col.update_one({"_id": doc["_id"]}, {"$set": updates})
        return await appointments_col.find_one({"_id": doc["_id"]})

    updated_doc = await _run_atomic_write(_op) or {**doc, **updates}
    user_map = await _build_user_info_map([patient_uid, therapist_uid])
    therapist_name = user_map.get(therapist_uid, {}).get("name") or updated_doc.get("therapist_name") or "Physiotherapist"
    patient_name = user_map.get(patient_uid, {}).get("name") or updated_doc.get("patient_name") or "Patient"

    await _emit_appointment_notifications(
        doc=updated_doc,
        notif_type=NotificationType.APPOINTMENT_RESCHEDULED,
        event_tag="rescheduled",
        title="Appointment Rescheduled",
        patient_message=(
            f"Your appointment with {therapist_name} has been rescheduled to "
            f"{appt_date} from {start_hm} to {end_hm} ({tz_label})."
        ),
        actor_user_id=actor_id,
        therapist_name=therapist_name,
        patient_name=patient_name,
    )

    return _doc_to_response(updated_doc, user_map)


async def cancel_appointment(
    actor_user: Dict[str, Any],
    appointment_id: str,
    payload: Optional[AppointmentCancelRequest] = None,
) -> AppointmentResponse:
    """Cancel an appointment and release its time slot for future bookings."""
    actor_id = str(actor_user["_id"])
    doc, _ = await _load_and_authorize_appointment(appointment_id, actor_user, require_write=True)

    current_status = str(doc.get("status", "")).lower()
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

    now = datetime.utcnow()
    reason_text = payload.cancellation_reason.strip() if payload and payload.cancellation_reason else None
    updates: Dict[str, Any] = {
        "status": AppointmentStatus.CANCELLED.value,
        "cancellation_reason": reason_text,
        "updated_by_user_id": actor_user["_id"],
        "updated_at": now,
    }

    appointments_col = _get_col(Collections.APPOINTMENTS)
    await appointments_col.update_one({"_id": doc["_id"]}, {"$set": updates})
    updated_doc = await appointments_col.find_one({"_id": doc["_id"]}) or {**doc, **updates}

    patient_uid = str(doc.get("patient_user_id") or doc.get("patient_id") or "")
    therapist_uid = str(doc.get("therapist_user_id") or "")
    user_map = await _build_user_info_map([patient_uid, therapist_uid])
    therapist_name = user_map.get(therapist_uid, {}).get("name") or updated_doc.get("therapist_name") or "Physiotherapist"
    patient_name = user_map.get(patient_uid, {}).get("name") or updated_doc.get("patient_name") or "Patient"

    reason_suffix = f" Reason: {reason_text}" if reason_text else ""
    await _emit_appointment_notifications(
        doc=updated_doc,
        notif_type=NotificationType.APPOINTMENT_CANCELLED,
        event_tag="cancelled",
        title="Appointment Cancelled",
        patient_message=(
            f"Your appointment with {therapist_name} on {updated_doc.get('appointment_date')} "
            f"({updated_doc.get('start_time')}–{updated_doc.get('end_time')}) has been cancelled.{reason_suffix}"
        ),
        actor_user_id=actor_id,
        therapist_name=therapist_name,
        patient_name=patient_name,
    )

    return _doc_to_response(updated_doc, user_map)


async def update_appointment_status(
    actor_user: Dict[str, Any],
    appointment_id: str,
    payload: AppointmentStatusUpdateRequest,
) -> AppointmentResponse:
    """Update appointment status (e.g., Confirmed, Completed, No-show, Cancelled)."""
    actor_id = str(actor_user["_id"])
    doc, _ = await _load_and_authorize_appointment(appointment_id, actor_user, require_write=True)

    current_status = str(doc.get("status", AppointmentStatus.SCHEDULED.value)).lower()
    target_status = payload.status.value

    if target_status == AppointmentStatus.CANCELLED.value:
        return await cancel_appointment(
            actor_user,
            appointment_id,
            AppointmentCancelRequest(cancellation_reason=payload.cancellation_reason),
        )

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

    now = datetime.utcnow()
    updates: Dict[str, Any] = {
        "status": target_status,
        "updated_by_user_id": actor_user["_id"],
        "updated_at": now,
    }
    if payload.clinical_notes is not None:
        updates["clinical_notes"] = payload.clinical_notes.strip() or None

    appointments_col = _get_col(Collections.APPOINTMENTS)
    await appointments_col.update_one({"_id": doc["_id"]}, {"$set": updates})
    updated_doc = await appointments_col.find_one({"_id": doc["_id"]}) or {**doc, **updates}

    patient_uid = str(doc.get("patient_user_id") or doc.get("patient_id") or "")
    therapist_uid = str(doc.get("therapist_user_id") or "")
    user_map = await _build_user_info_map([patient_uid, therapist_uid])
    therapist_name = user_map.get(therapist_uid, {}).get("name") or updated_doc.get("therapist_name") or "Physiotherapist"
    patient_name = user_map.get(patient_uid, {}).get("name") or updated_doc.get("patient_name") or "Patient"

    if target_status != current_status:
        if target_status == AppointmentStatus.CONFIRMED.value:
            notif_type = NotificationType.APPOINTMENT_CONFIRMED
            event_tag = "confirmed"
            title = "Appointment Confirmed"
            msg = (
                f"Your appointment with {therapist_name} on {updated_doc.get('appointment_date')} "
                f"from {updated_doc.get('start_time')} to {updated_doc.get('end_time')} is confirmed."
            )
        else:
            readable = target_status.replace("_", "-").title()
            notif_type = NotificationType.APPOINTMENT_UPDATED
            event_tag = f"status-{target_status}"
            title = f"Appointment Status: {readable}"
            msg = (
                f"Your appointment with {therapist_name} on {updated_doc.get('appointment_date')} "
                f"({updated_doc.get('start_time')}) is now marked as {readable}."
            )
        await _emit_appointment_notifications(
            doc=updated_doc,
            notif_type=notif_type,
            event_tag=event_tag,
            title=title,
            patient_message=msg,
            actor_user_id=actor_id,
            therapist_name=therapist_name,
            patient_name=patient_name,
        )

    return _doc_to_response(updated_doc, user_map)
