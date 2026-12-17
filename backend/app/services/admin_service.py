"""Administrator service layer (Step 2).

All operations query real MongoDB collections via db_manager and never fabricate
metrics or expose sensitive credential fields.
"""

from datetime import datetime
import re
from typing import Any, Dict, List, Optional

from bson import ObjectId
from fastapi import HTTPException, status
from pymongo.errors import DuplicateKeyError, PyMongoError

from backend.app.database.collections import Collections
from backend.app.database.connection import db_manager
from backend.app.models.exercise_assignment import AssignmentStatus
from backend.app.models.notification import NotificationType
from backend.app.models.patient import AffectedSide
from backend.app.models.user import UserRole, UserStatus
from backend.app.services import notification_service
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
from backend.app.services.analytics_service import (
    _doc_created_at,
    _has_valid_measured_accuracy,
    _has_valid_measured_angle,
    _session_peak_angle,
    is_session_incomplete,
    resolve_period_window,
)
from backend.app.services.auth_service import _user_doc_to_response
from backend.app.services.exercise_service import is_exercise_active

_CLINICIAN_ROLES = [UserRole.PHYSIOTHERAPIST.value, UserRole.THERAPIST.value]


def _get_col(name: str):
    """Retrieve a MongoDB collection or raise HTTP 503 when database is unavailable."""
    col = db_manager.get_collection(name)
    if col is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is currently unavailable. Please check MongoDB connectivity.",
        )
    return col


def _id_variants(id_str: str) -> List[Any]:
    variants: List[Any] = [id_str]
    if ObjectId.is_valid(id_str):
        variants.append(ObjectId(id_str))
    return variants


async def _build_user_name_map(users_col, raw_ids: List[Any]) -> Dict[str, str]:
    """Resolve user ObjectIds to safe display names."""
    oids: List[ObjectId] = []
    for raw in raw_ids:
        if raw is None:
            continue
        if isinstance(raw, ObjectId):
            oids.append(raw)
        elif ObjectId.is_valid(str(raw)):
            oids.append(ObjectId(str(raw)))

    if not oids:
        return {}

    unique_oids = list({oid for oid in oids})
    docs = await users_col.find(
        {"_id": {"$in": unique_oids}},
        {"full_name": 1, "name": 1},
    ).to_list(length=len(unique_oids))

    return {
        str(d["_id"]): (d.get("full_name") or d.get("name") or "User")
        for d in docs
    }


async def _fetch_recent_activity(limit: int = 20) -> List[AdminActivityItem]:
    """Assemble chronological recent activity from real stored DB records."""
    users_col = _get_col(Collections.USERS)
    sessions_col = _get_col(Collections.REHABILITATION_SESSIONS)
    assignments_col = _get_col(Collections.EXERCISE_ASSIGNMENTS)

    recent_users = await users_col.find(
        {},
        {"hashed_password": 0},
    ).sort("created_at", -1).limit(limit).to_list(length=limit)

    recent_sessions = await sessions_col.find({}).sort("created_at", -1).limit(limit).to_list(length=limit)
    recent_assignments = await assignments_col.find({}).sort("created_at", -1).limit(limit).to_list(length=limit)

    # Resolve patient/therapist names for sessions and assignments
    lookup_ids: List[Any] = []
    for s in recent_sessions:
        lookup_ids.append(s.get("patient_id"))
    for a in recent_assignments:
        lookup_ids.append(a.get("patient_id"))
        lookup_ids.append(a.get("therapist_id"))
    name_map = await _build_user_name_map(users_col, lookup_ids)

    items: List[AdminActivityItem] = []

    for u in recent_users:
        full_name = u.get("full_name") or u.get("name") or "User"
        role_val = str(u.get("role", "patient"))
        items.append(
            AdminActivityItem(
                id=f"user-{u['_id']}",
                event_type="user_registered",
                title=f"Account registered ({role_val})",
                description=f"{full_name} ({u.get('email', '')})",
                actor_name=full_name,
                role=role_val,
                timestamp=u.get("created_at"),
            )
        )

    for s in recent_sessions:
        p_name = name_map.get(str(s.get("patient_id")), "Patient")
        ex_name = s.get("exercise_name") or "Rehabilitation Exercise"
        reps = s.get("reps_completed", 0)
        raw_acc = s.get("average_form_accuracy_pct")
        acc_text = f"{round(float(raw_acc), 1)}% form accuracy" if raw_acc is not None else "accuracy unavailable"
        items.append(
            AdminActivityItem(
                id=f"session-{s['_id']}",
                event_type="session_logged",
                title=f"Session completed: {ex_name}",
                description=f"{p_name} completed {reps} reps ({acc_text})",
                actor_name=p_name,
                role="patient",
                timestamp=s.get("created_at"),
            )
        )

    for a in recent_assignments:
        t_name = name_map.get(str(a.get("therapist_id")), "Clinician")
        ex_name = a.get("exercise_name") or "Exercise Routine"
        items.append(
            AdminActivityItem(
                id=f"assignment-{a['_id']}",
                event_type="prescription_created",
                title=f"Prescription {a.get('status', 'active')}: {ex_name}",
                description=f"Prescribed by {t_name} ({a.get('prescribed_sets', 3)} sets × {a.get('prescribed_reps', 10)} reps)",
                actor_name=t_name,
                role="physiotherapist",
                timestamp=a.get("created_at"),
            )
        )

    items.sort(key=lambda item: item.timestamp or datetime.min, reverse=True)
    return items[:limit]


async def get_clinic_overview() -> AdminOverviewResponse:
    """Compute real clinic-wide metrics and recent activity from MongoDB."""
    users_col = _get_col(Collections.USERS)
    patients_col = _get_col(Collections.PATIENTS)
    sessions_col = _get_col(Collections.REHABILITATION_SESSIONS)
    assignments_col = _get_col(Collections.EXERCISE_ASSIGNMENTS)

    total_users = await users_col.count_documents({})
    active_users = await users_col.count_documents({"is_active": True})
    total_patients = await users_col.count_documents({"role": UserRole.PATIENT.value})
    total_physiotherapists = await users_col.count_documents({"role": {"$in": _CLINICIAN_ROLES}})
    total_sessions = await sessions_col.count_documents({})
    active_prescriptions = await assignments_col.count_documents({"status": AssignmentStatus.ACTIVE.value})

    assigned_profiles_count = await patients_col.count_documents(
        {"assigned_therapist_id": {"$nin": [None, ""]}}
    )
    unassigned_patients = max(0, total_patients - assigned_profiles_count)

    recent_activity = await _fetch_recent_activity(limit=8)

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
    activities = await _fetch_recent_activity(limit=safe_limit)
    return AdminActivityResponse(activities=activities, total=len(activities))


async def list_users(
    page: int = 1,
    page_size: int = 20,
    role: Optional[UserRole] = None,
    is_active: Optional[bool] = None,
    search: Optional[str] = None,
) -> AdminUserListResponse:
    """List user accounts with pagination and safe filtering (never returns password hashes)."""
    users_col = _get_col(Collections.USERS)

    page = max(1, page)
    page_size = max(1, min(100, page_size))
    skip = (page - 1) * page_size

    query: Dict[str, Any] = {}
    if role is not None:
        query["role"] = role.value
    if is_active is not None:
        query["is_active"] = is_active
    if search and search.strip():
        pattern = re.escape(search.strip())
        query["$or"] = [
            {"full_name": {"$regex": pattern, "$options": "i"}},
            {"name": {"$regex": pattern, "$options": "i"}},
            {"email": {"$regex": pattern, "$options": "i"}},
        ]

    total = await users_col.count_documents(query)
    docs = (
        await users_col.find(query, {"hashed_password": 0})
        .sort("created_at", -1)
        .skip(skip)
        .limit(page_size)
        .to_list(length=page_size)
    )

    return AdminUserListResponse(
        users=[_user_doc_to_response(doc) for doc in docs],
        total=total,
        page=page,
        page_size=page_size,
    )


async def update_user_account(
    user_id: str,
    payload: AdminUserUpdateRequest,
    acting_admin_id: str,
) -> UserResponse:
    """Safely update permitted user details and account status without privilege escalation."""
    if not ObjectId.is_valid(user_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid user ID format.",
        )

    users_col = _get_col(Collections.USERS)
    target_doc = await users_col.find_one({"_id": ObjectId(user_id)}, {"hashed_password": 0})
    if target_doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"User '{user_id}' not found.",
        )

    # Prevent an admin from deactivating their own account
    if str(target_doc["_id"]) == acting_admin_id:
        if payload.is_active is False or payload.status == UserStatus.INACTIVE:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Administrators cannot deactivate their own active account.",
            )

    if payload.is_active is not None and payload.status is not None:
        if payload.is_active and payload.status == UserStatus.INACTIVE:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Conflicting account status: is_active cannot be true when status is inactive.",
            )
        if not payload.is_active and payload.status == UserStatus.ACTIVE:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Conflicting account status: is_active cannot be false when status is active.",
            )

    update_fields: Dict[str, Any] = {"updated_at": datetime.utcnow()}
    if payload.full_name is not None:
        update_fields["full_name"] = payload.full_name
        update_fields["name"] = payload.full_name

    if payload.is_active is not None:
        update_fields["is_active"] = payload.is_active
        if payload.status is None:
            update_fields["status"] = (
                UserStatus.ACTIVE.value if payload.is_active else UserStatus.INACTIVE.value
            )

    if payload.status is not None:
        update_fields["status"] = payload.status.value
        if payload.is_active is None:
            update_fields["is_active"] = payload.status == UserStatus.ACTIVE

    if len(update_fields) == 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No permitted fields provided for update.",
        )

    await users_col.update_one({"_id": ObjectId(user_id)}, {"$set": update_fields})
    updated_doc = await users_col.find_one({"_id": ObjectId(user_id)}, {"hashed_password": 0})
    return _user_doc_to_response(updated_doc)


def _format_patient_item(
    user_doc: Dict[str, Any],
    patient_doc: Optional[Dict[str, Any]],
    therapist_name: Optional[str],
    sessions_count: int = 0,
    active_assignments_count: int = 0,
) -> AdminPatientItem:
    full_name = user_doc.get("full_name") or user_doc.get("name") or "Patient"
    assigned_raw = patient_doc.get("assigned_therapist_id") if patient_doc else None
    assigned_str = str(assigned_raw) if assigned_raw else None
    profile_id = str(patient_doc["_id"]) if patient_doc and patient_doc.get("_id") else None

    return AdminPatientItem(
        id=profile_id or str(user_doc["_id"]),
        user_id=str(user_doc["_id"]),
        patient_profile_id=profile_id,
        full_name=full_name,
        email=user_doc.get("email", ""),
        is_active=bool(user_doc.get("is_active", True)),
        status=str(user_doc.get("status", UserStatus.ACTIVE.value)),
        injury_condition=patient_doc.get("injury_condition") if patient_doc else None,
        affected_side=str(patient_doc.get("affected_side")) if patient_doc and patient_doc.get("affected_side") else None,
        protocol_stage=patient_doc.get("protocol_stage") if patient_doc else None,
        assigned_therapist_id=assigned_str,
        assigned_therapist_name=therapist_name if assigned_str else None,
        sessions_count=sessions_count,
        active_assignments_count=active_assignments_count,
        created_at=user_doc.get("created_at"),
    )


async def list_patients(search: Optional[str] = None) -> AdminPatientListResponse:
    """List all patient accounts joined with their clinical profile and assigned clinician."""
    users_col = _get_col(Collections.USERS)
    patients_col = _get_col(Collections.PATIENTS)
    therapists_col = _get_col(Collections.THERAPISTS)
    sessions_col = _get_col(Collections.REHABILITATION_SESSIONS)
    assignments_col = _get_col(Collections.EXERCISE_ASSIGNMENTS)

    user_query: Dict[str, Any] = {"role": UserRole.PATIENT.value}
    if search and search.strip():
        pattern = re.escape(search.strip())
        user_query["$or"] = [
            {"full_name": {"$regex": pattern, "$options": "i"}},
            {"name": {"$regex": pattern, "$options": "i"}},
            {"email": {"$regex": pattern, "$options": "i"}},
        ]

    patient_users = await users_col.find(user_query, {"hashed_password": 0}).sort("created_at", -1).to_list(length=200)
    all_profiles = await patients_col.find({}).to_list(length=500)
    profile_by_user: Dict[str, Dict[str, Any]] = {
        str(p.get("user_id")): p for p in all_profiles if p.get("user_id") is not None
    }

    # Map both clinician users._id and therapists._id to clinician display names
    clinician_users = await users_col.find(
        {"role": {"$in": _CLINICIAN_ROLES}},
        {"full_name": 1, "name": 1},
    ).to_list(length=200)
    therapist_name_by_id: Dict[str, str] = {
        str(c["_id"]): (c.get("full_name") or c.get("name") or "Physiotherapist")
        for c in clinician_users
    }
    therapist_profiles = await therapists_col.find({}).to_list(length=200)
    for tp in therapist_profiles:
        uid = str(tp.get("user_id", ""))
        if uid in therapist_name_by_id:
            therapist_name_by_id[str(tp["_id"])] = therapist_name_by_id[uid]

    items: List[AdminPatientItem] = []
    for u in patient_users:
        uid_str = str(u["_id"])
        p_doc = profile_by_user.get(uid_str)
        id_list = _id_variants(uid_str)
        if p_doc and p_doc.get("_id"):
            id_list.extend(_id_variants(str(p_doc["_id"])))

        sessions_count = await sessions_col.count_documents({"patient_id": {"$in": id_list}})
        active_assignments = await assignments_col.count_documents(
            {"patient_id": {"$in": id_list}, "status": AssignmentStatus.ACTIVE.value}
        )

        assigned_tid = str(p_doc.get("assigned_therapist_id")) if p_doc and p_doc.get("assigned_therapist_id") else None
        t_name = therapist_name_by_id.get(assigned_tid) if assigned_tid else None
        items.append(_format_patient_item(u, p_doc, t_name, sessions_count, active_assignments))

    return AdminPatientListResponse(patients=items, total=len(items))


async def list_therapists(search: Optional[str] = None) -> AdminTherapistListResponse:
    """List all physiotherapist/therapist accounts with profile details and patient counts."""
    users_col = _get_col(Collections.USERS)
    therapists_col = _get_col(Collections.THERAPISTS)
    patients_col = _get_col(Collections.PATIENTS)

    query: Dict[str, Any] = {"role": {"$in": _CLINICIAN_ROLES}}
    if search and search.strip():
        pattern = re.escape(search.strip())
        query["$or"] = [
            {"full_name": {"$regex": pattern, "$options": "i"}},
            {"name": {"$regex": pattern, "$options": "i"}},
            {"email": {"$regex": pattern, "$options": "i"}},
        ]

    clinicians = await users_col.find(query, {"hashed_password": 0}).sort("created_at", -1).to_list(length=200)
    therapist_profiles = await therapists_col.find({}).to_list(length=200)
    profile_by_user: Dict[str, Dict[str, Any]] = {
        str(tp.get("user_id")): tp for tp in therapist_profiles if tp.get("user_id") is not None
    }

    items: List[AdminTherapistItem] = []
    for c in clinicians:
        uid_str = str(c["_id"])
        t_doc = profile_by_user.get(uid_str)

        t_id_variants: List[Any] = _id_variants(uid_str)
        if t_doc and t_doc.get("_id"):
            t_id_variants.extend(_id_variants(str(t_doc["_id"])))

        assigned_count = await patients_col.count_documents(
            {"assigned_therapist_id": {"$in": t_id_variants}}
        )

        items.append(
            AdminTherapistItem(
                id=uid_str,
                user_id=uid_str,
                therapist_profile_id=str(t_doc["_id"]) if t_doc and t_doc.get("_id") else None,
                full_name=c.get("full_name") or c.get("name") or "Physiotherapist",
                email=c.get("email", ""),
                role=UserRole(str(c.get("role", UserRole.PHYSIOTHERAPIST.value)).lower()),
                is_active=bool(c.get("is_active", True)),
                status=str(c.get("status", UserStatus.ACTIVE.value)),
                license_number=t_doc.get("license_number") if t_doc else None,
                specialty=t_doc.get("specialty") if t_doc else None,
                clinic_organization=t_doc.get("clinic_organization") if t_doc else None,
                is_accepting_patients=bool(t_doc.get("is_accepting_patients", True)) if t_doc else True,
                assigned_patients_count=assigned_count,
                created_at=c.get("created_at"),
            )
        )

    return AdminTherapistListResponse(therapists=items, total=len(items))


async def assign_patient_to_therapist(
    patient_id: str,
    payload: AdminAssignPatientRequest,
) -> AdminPatientItem:
    """Assign a patient to a valid active physiotherapist/therapist."""
    users_col = _get_col(Collections.USERS)
    patients_col = _get_col(Collections.PATIENTS)
    therapists_col = _get_col(Collections.THERAPISTS)
    sessions_col = _get_col(Collections.REHABILITATION_SESSIONS)
    assignments_col = _get_col(Collections.EXERCISE_ASSIGNMENTS)

    # 1. Resolve patient record (supports either patients._id or users._id)
    if not ObjectId.is_valid(patient_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid patient ID format.",
        )

    try:
        p_oid = ObjectId(patient_id)
        patient_doc = await patients_col.find_one(
            {"$or": [{"_id": p_oid}, {"user_id": p_oid}, {"user_id": patient_id}]}
        )

        patient_user_id = patient_doc.get("user_id") if patient_doc else p_oid
        if isinstance(patient_user_id, str) and ObjectId.is_valid(patient_user_id):
            patient_user_id = ObjectId(patient_user_id)

        patient_user = await users_col.find_one({"_id": patient_user_id}, {"hashed_password": 0})
        if patient_user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Patient '{patient_id}' not found.",
            )

        if str(patient_user.get("role", "")).lower() != UserRole.PATIENT.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Target account does not have the 'patient' role.",
            )

        if not patient_user.get("is_active", True) or str(patient_user.get("status", "active")).lower() == "inactive":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot assign an inactive patient account.",
            )

        # 2. Resolve and validate target physiotherapist/therapist
        t_input = payload.therapist_user_id.strip()
        if not ObjectId.is_valid(t_input):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid therapist ID format.",
            )

        t_oid = ObjectId(t_input)
        therapist_user = await users_col.find_one({"_id": t_oid}, {"hashed_password": 0})
        if therapist_user is None:
            # Also allow passing therapists._id
            t_profile = await therapists_col.find_one({"_id": t_oid})
            if t_profile and t_profile.get("user_id"):
                raw_tu_id = str(t_profile["user_id"])
                if ObjectId.is_valid(raw_tu_id):
                    therapist_user = await users_col.find_one(
                        {"_id": ObjectId(raw_tu_id)},
                        {"hashed_password": 0},
                    )

        if therapist_user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Physiotherapist '{t_input}' not found.",
            )

        therapist_role = str(therapist_user.get("role", "")).lower()
        if therapist_role not in _CLINICIAN_ROLES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Target clinician must have a 'physiotherapist' or 'therapist' role.",
            )

        if not therapist_user.get("is_active", True) or str(therapist_user.get("status", "active")).lower() == "inactive":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot assign patients to an inactive physiotherapist account.",
            )

        # 3. Persist assignment on patients profile (create profile if patient registered without one)
        now = datetime.utcnow()
        set_fields: Dict[str, Any] = {
            "assigned_therapist_id": therapist_user["_id"],
            "updated_at": now,
        }
        if payload.injury_condition and payload.injury_condition.strip():
            set_fields["injury_condition"] = payload.injury_condition.strip()
        if payload.protocol_stage and payload.protocol_stage.strip():
            set_fields["protocol_stage"] = payload.protocol_stage.strip()

        if patient_doc:
            await patients_col.update_one({"_id": patient_doc["_id"]}, {"$set": set_fields})
            updated_patient_doc = await patients_col.find_one({"_id": patient_doc["_id"]})
        else:
            new_profile = {
                "_id": ObjectId(),
                "user_id": patient_user["_id"],
                "assigned_therapist_id": therapist_user["_id"],
                "injury_condition": (payload.injury_condition or "General Rehabilitation").strip(),
                "affected_side": AffectedSide.RIGHT.value,
                "protocol_stage": (payload.protocol_stage or "Phase 1 Protocol").strip(),
                "baseline_rom_degrees": 90.0,
                "target_rom_degrees": 135.0,
                "medical_notes": None,
                "created_at": now,
                "updated_at": now,
            }
            try:
                await patients_col.insert_one(new_profile)
                updated_patient_doc = new_profile
            except DuplicateKeyError:
                existing_profile = await patients_col.find_one(
                    {"$or": [{"user_id": patient_user["_id"]}, {"user_id": str(patient_user["_id"])}]}
                )
                if existing_profile is None:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Conflicting patient profile record detected while saving assignment.",
                    )
                await patients_col.update_one({"_id": existing_profile["_id"]}, {"$set": set_fields})
                updated_patient_doc = await patients_col.find_one({"_id": existing_profile["_id"]})

        id_list = _id_variants(str(patient_user["_id"]))
        if updated_patient_doc and updated_patient_doc.get("_id"):
            id_list.extend(_id_variants(str(updated_patient_doc["_id"])))
        sessions_count = await sessions_col.count_documents({"patient_id": {"$in": id_list}})
        active_assignments = await assignments_col.count_documents(
            {"patient_id": {"$in": id_list}, "status": AssignmentStatus.ACTIVE.value}
        )

        t_name = therapist_user.get("full_name") or therapist_user.get("name") or "Physiotherapist"
        p_name = patient_user.get("full_name") or patient_user.get("name") or "Patient"

        try:
            if db_manager.get_collection(Collections.NOTIFICATIONS) is not None:
                stamp_key = now.isoformat()
                await notification_service.create_notification(
                    recipient_user_id=str(patient_user["_id"]),
                    notification_type=NotificationType.PATIENT_ASSIGNED,
                    title=f"Physiotherapist Assigned — {t_name}",
                    message=f"You have been assigned to {t_name} for your rehabilitation care.",
                    action_url="#patient-dashboard",
                    event_key=f"care-team:{patient_user['_id']}:{therapist_user['_id']}:patient:{stamp_key}",
                )
                await notification_service.create_notification(
                    recipient_user_id=str(therapist_user["_id"]),
                    notification_type=NotificationType.PATIENT_ASSIGNED,
                    title=f"New Patient Assigned — {p_name}",
                    message=f"{p_name} has been added to your physiotherapy caseload.",
                    action_url="#physio-dashboard",
                    event_key=f"care-team:{patient_user['_id']}:{therapist_user['_id']}:therapist:{stamp_key}",
                )
        except Exception:
            pass

        return _format_patient_item(
            patient_user,
            updated_patient_doc,
            t_name,
            sessions_count=sessions_count,
            active_assignments_count=active_assignments,
        )
    except HTTPException:
        raise
    except PyMongoError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database error while saving patient assignment. Please try again.",
        )


async def get_clinic_analytics(period: str = "weekly") -> AdminAnalyticsResponse:
    """Compute clinic-wide analytics across patients, physiotherapists, exercises, and sessions."""
    period_key, date_range_label, cutoff, _ = resolve_period_window(
        "weekly" if not period or period == "all" else period
    )

    users_col = _get_col(Collections.USERS)
    patients_col = _get_col(Collections.PATIENTS)
    therapists_col = _get_col(Collections.THERAPISTS)
    exercises_col = _get_col(Collections.EXERCISES)
    sessions_col = _get_col(Collections.REHABILITATION_SESSIONS)
    assignments_col = _get_col(Collections.EXERCISE_ASSIGNMENTS)

    try:
        total_users = await users_col.count_documents({})
        active_users = await users_col.count_documents({"is_active": True})
        total_patients = await users_col.count_documents({"role": UserRole.PATIENT.value})
        unassigned_patients = await patients_col.count_documents(
            {"$or": [{"assigned_therapist_id": None}, {"assigned_therapist_id": {"$exists": False}}]}
        )

        therapist_users = await users_col.find(
            {"role": {"$in": _CLINICIAN_ROLES}},
            {"hashed_password": 0},
        ).to_list(length=200)
        therapist_profiles = await therapists_col.find({}).to_list(length=200)
        t_profile_by_uid = {str(t.get("user_id")): t for t in therapist_profiles}

        patient_profiles = await patients_col.find({}).to_list(length=500)
        exercises = await exercises_col.find({}).to_list(length=100)
        active_assignments = await assignments_col.find(
            {"status": AssignmentStatus.ACTIVE.value}
        ).to_list(length=500)

        session_query: Dict[str, Any] = {}
        if cutoff is not None:
            session_query["created_at"] = {"$gte": cutoff}
        period_sessions = await sessions_col.find(session_query).sort("created_at", -1).to_list(length=1000)

        # In case some test mocks return unfiltered lists without implementing $gte
        if cutoff is not None:
            period_sessions = [
                s for s in period_sessions
                if (_doc_created_at(s) is None or _doc_created_at(s) >= cutoff)
            ]

        active_patient_ids_in_period = {str(s.get("patient_id")) for s in period_sessions if s.get("patient_id")}

        # Map patient identifiers -> assigned_therapist_id string
        therapist_for_patient_id: Dict[str, str] = {}
        patients_count_by_therapist: Dict[str, int] = {}
        for p in patient_profiles:
            t_raw = p.get("assigned_therapist_id")
            if t_raw:
                t_key = str(t_raw)
                patients_count_by_therapist[t_key] = patients_count_by_therapist.get(t_key, 0) + 1
                if p.get("_id"):
                    therapist_for_patient_id[str(p["_id"])] = t_key
                if p.get("user_id"):
                    therapist_for_patient_id[str(p["user_id"])] = t_key

        sessions_by_therapist: Dict[str, int] = {}
        for s in period_sessions:
            t_key = therapist_for_patient_id.get(str(s.get("patient_id")))
            if t_key:
                sessions_by_therapist[t_key] = sessions_by_therapist.get(t_key, 0) + 1

        prescriptions_by_therapist: Dict[str, int] = {}
        prescriptions_by_ex: Dict[str, int] = {}
        for a in active_assignments:
            t_raw = str(a.get("therapist_id") or "")
            if t_raw:
                prescriptions_by_therapist[t_raw] = prescriptions_by_therapist.get(t_raw, 0) + 1
            ex_key = str(a.get("exercise_slug") or a.get("exercise_name") or "")
            if ex_key:
                prescriptions_by_ex[ex_key] = prescriptions_by_ex.get(ex_key, 0) + 1

        therapist_activity: List[AdminTherapistActivityItem] = []
        active_therapists_in_period = 0
        for tu in therapist_users:
            uid_str = str(tu["_id"])
            prof = t_profile_by_uid.get(uid_str)
            pid_str = str(prof["_id"]) if prof and prof.get("_id") else None

            caseload = patients_count_by_therapist.get(uid_str, 0) + (
                patients_count_by_therapist.get(pid_str, 0) if pid_str else 0
            )
            rx_cnt = prescriptions_by_therapist.get(uid_str, 0) + (
                prescriptions_by_therapist.get(pid_str, 0) if pid_str else 0
            )
            sess_cnt = sessions_by_therapist.get(uid_str, 0) + (
                sessions_by_therapist.get(pid_str, 0) if pid_str else 0
            )
            if sess_cnt > 0 or rx_cnt > 0:
                active_therapists_in_period += 1

            therapist_activity.append(
                AdminTherapistActivityItem(
                    therapist_user_id=uid_str,
                    full_name=tu.get("full_name") or tu.get("name") or "Physiotherapist",
                    email=tu.get("email", ""),
                    role=tu.get("role", UserRole.PHYSIOTHERAPIST.value),
                    is_active=bool(tu.get("is_active", True)),
                    assigned_patients_count=caseload,
                    active_prescriptions_count=rx_cnt,
                    sessions_in_period=sess_cnt,
                )
            )

        # Aggregate exercise usage (catalog exercises + any sessions matching names/slugs)
        ex_catalog_by_slug: Dict[str, dict] = {
            str(e.get("slug")): e for e in exercises if e.get("slug")
        }
        usage_groups: Dict[str, Dict[str, Any]] = {}
        for slug, ex_doc in ex_catalog_by_slug.items():
            usage_groups[slug] = {
                "name": ex_doc.get("name", slug),
                "slug": slug,
                "is_active": is_exercise_active(ex_doc, slug),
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
        exercise_usage.sort(key=lambda item: (item.is_active, item.completed_sessions + item.incomplete_sessions), reverse=True)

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
    except PyMongoError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database error while loading clinic analytics.",
        )


def _resolve_status_fields(is_active: Optional[bool], user_status: Optional[UserStatus]) -> Dict[str, Any]:
    """Validate and resolve consistent is_active/status update pairs."""
    if is_active is not None and user_status is not None:
        if is_active and user_status == UserStatus.INACTIVE:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Conflicting account status: is_active cannot be true when status is inactive.",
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


async def update_patient_account(
    patient_id: str,
    payload: AdminPatientUpdateRequest,
) -> AdminPatientItem:
    """Safely update permitted patient user/profile details without privilege changes."""
    if not ObjectId.is_valid(patient_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid patient ID format.",
        )

    users_col = _get_col(Collections.USERS)
    patients_col = _get_col(Collections.PATIENTS)
    sessions_col = _get_col(Collections.REHABILITATION_SESSIONS)
    assignments_col = _get_col(Collections.EXERCISE_ASSIGNMENTS)

    p_oid = ObjectId(patient_id)
    patient_doc = await patients_col.find_one(
        {"$or": [{"_id": p_oid}, {"user_id": p_oid}, {"user_id": patient_id}]}
    )
    patient_user_id = patient_doc.get("user_id") if patient_doc else p_oid
    if isinstance(patient_user_id, str) and ObjectId.is_valid(patient_user_id):
        patient_user_id = ObjectId(patient_user_id)

    patient_user = await users_col.find_one({"_id": patient_user_id}, {"hashed_password": 0})
    if patient_user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Patient '{patient_id}' not found.",
        )
    if str(patient_user.get("role", "")).lower() != UserRole.PATIENT.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Target account does not have the 'patient' role.",
        )

    now = datetime.utcnow()
    user_updates: Dict[str, Any] = _resolve_status_fields(payload.is_active, payload.status)
    if payload.full_name is not None:
        user_updates["full_name"] = payload.full_name
        user_updates["name"] = payload.full_name

    profile_updates: Dict[str, Any] = {}
    if payload.injury_condition is not None and payload.injury_condition != "":
        profile_updates["injury_condition"] = payload.injury_condition
    if payload.affected_side is not None:
        profile_updates["affected_side"] = payload.affected_side.value
    if payload.protocol_stage is not None and payload.protocol_stage != "":
        profile_updates["protocol_stage"] = payload.protocol_stage

    if not user_updates and not profile_updates:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No permitted fields provided for patient update.",
        )

    if user_updates:
        user_updates["updated_at"] = now
        await users_col.update_one({"_id": patient_user["_id"]}, {"$set": user_updates})
        patient_user = await users_col.find_one({"_id": patient_user["_id"]}, {"hashed_password": 0})

    updated_patient_doc = patient_doc
    if profile_updates:
        profile_updates["updated_at"] = now
        if patient_doc:
            await patients_col.update_one({"_id": patient_doc["_id"]}, {"$set": profile_updates})
            updated_patient_doc = await patients_col.find_one({"_id": patient_doc["_id"]})
        else:
            new_profile = {
                "_id": ObjectId(),
                "user_id": patient_user["_id"],
                "assigned_therapist_id": None,
                "injury_condition": profile_updates.get("injury_condition", "General Rehabilitation"),
                "affected_side": profile_updates.get("affected_side", AffectedSide.RIGHT.value),
                "protocol_stage": profile_updates.get("protocol_stage", "Phase 1 Protocol"),
                "baseline_rom_degrees": 90.0,
                "target_rom_degrees": 135.0,
                "medical_notes": None,
                "created_at": now,
                "updated_at": now,
            }
            await patients_col.insert_one(new_profile)
            updated_patient_doc = new_profile

    therapist_name = None
    if updated_patient_doc and updated_patient_doc.get("assigned_therapist_id"):
        name_map = await _build_user_name_map(users_col, [updated_patient_doc["assigned_therapist_id"]])
        therapist_name = name_map.get(str(updated_patient_doc["assigned_therapist_id"]))

    id_list = _id_variants(str(patient_user["_id"]))
    if updated_patient_doc and updated_patient_doc.get("_id"):
        id_list.extend(_id_variants(str(updated_patient_doc["_id"])))
    sessions_count = await sessions_col.count_documents({"patient_id": {"$in": id_list}})
    active_assignments = await assignments_col.count_documents(
        {"patient_id": {"$in": id_list}, "status": AssignmentStatus.ACTIVE.value}
    )
    return _format_patient_item(
        patient_user,
        updated_patient_doc,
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
    if not ObjectId.is_valid(therapist_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid clinician ID format.",
        )

    users_col = _get_col(Collections.USERS)
    therapists_col = _get_col(Collections.THERAPISTS)
    patients_col = _get_col(Collections.PATIENTS)

    t_oid = ObjectId(therapist_id)
    therapist_doc = await therapists_col.find_one(
        {"$or": [{"_id": t_oid}, {"user_id": t_oid}, {"user_id": therapist_id}]}
    )
    t_user_id = therapist_doc.get("user_id") if therapist_doc else t_oid
    if isinstance(t_user_id, str) and ObjectId.is_valid(t_user_id):
        t_user_id = ObjectId(t_user_id)

    clinician_user = await users_col.find_one({"_id": t_user_id}, {"hashed_password": 0})
    if clinician_user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Physiotherapist '{therapist_id}' not found.",
        )
    if str(clinician_user.get("role", "")).lower() not in _CLINICIAN_ROLES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Target account does not have a physiotherapist or therapist role.",
        )

    if str(clinician_user["_id"]) == acting_admin_id and (
        payload.is_active is False or payload.status == UserStatus.INACTIVE
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Administrators cannot deactivate their own active account.",
        )

    now = datetime.utcnow()
    user_updates: Dict[str, Any] = _resolve_status_fields(payload.is_active, payload.status)
    if payload.full_name is not None:
        user_updates["full_name"] = payload.full_name
        user_updates["name"] = payload.full_name

    profile_updates: Dict[str, Any] = {}
    if payload.license_number is not None:
        profile_updates["license_number"] = payload.license_number or None
    if payload.specialty is not None and payload.specialty != "":
        profile_updates["specialty"] = payload.specialty
    if payload.clinic_organization is not None:
        profile_updates["clinic_organization"] = payload.clinic_organization or None
    if payload.is_accepting_patients is not None:
        profile_updates["is_accepting_patients"] = payload.is_accepting_patients

    if not user_updates and not profile_updates:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No permitted fields provided for clinician update.",
        )

    if user_updates:
        user_updates["updated_at"] = now
        await users_col.update_one({"_id": clinician_user["_id"]}, {"$set": user_updates})
        clinician_user = await users_col.find_one({"_id": clinician_user["_id"]}, {"hashed_password": 0})

    updated_doc = therapist_doc
    if profile_updates:
        profile_updates["updated_at"] = now
        if therapist_doc:
            await therapists_col.update_one({"_id": therapist_doc["_id"]}, {"$set": profile_updates})
            updated_doc = await therapists_col.find_one({"_id": therapist_doc["_id"]})
        else:
            new_profile = {
                "_id": ObjectId(),
                "user_id": clinician_user["_id"],
                "license_number": profile_updates.get("license_number") or "Pending Verification",
                "specialty": profile_updates.get("specialty") or "Orthopedic & Sports Physical Therapy",
                "clinic_organization": profile_updates.get("clinic_organization") or "AI Rehab Clinic",
                "is_accepting_patients": profile_updates.get("is_accepting_patients", True),
                "created_at": now,
                "updated_at": now,
            }
            await therapists_col.insert_one(new_profile)
            updated_doc = new_profile

    t_id_variants: List[Any] = _id_variants(str(clinician_user["_id"]))
    if updated_doc and updated_doc.get("_id"):
        t_id_variants.extend(_id_variants(str(updated_doc["_id"])))
    assigned_count = await patients_col.count_documents({"assigned_therapist_id": {"$in": t_id_variants}})

    return AdminTherapistItem(
        id=str(clinician_user["_id"]),
        user_id=str(clinician_user["_id"]),
        therapist_profile_id=str(updated_doc["_id"]) if updated_doc and updated_doc.get("_id") else None,
        full_name=clinician_user.get("full_name") or clinician_user.get("name") or "Physiotherapist",
        email=clinician_user.get("email", ""),
        role=UserRole(str(clinician_user.get("role", UserRole.PHYSIOTHERAPIST.value)).lower()),
        is_active=bool(clinician_user.get("is_active", True)),
        status=str(clinician_user.get("status", UserStatus.ACTIVE.value)),
        license_number=updated_doc.get("license_number") if updated_doc else None,
        specialty=updated_doc.get("specialty") if updated_doc else None,
        clinic_organization=updated_doc.get("clinic_organization") if updated_doc else None,
        is_accepting_patients=bool(updated_doc.get("is_accepting_patients", True)) if updated_doc else True,
        assigned_patients_count=assigned_count,
        created_at=clinician_user.get("created_at"),
    )


async def list_clinic_sessions(
    patient_id: Optional[str] = None,
    exercise_slug: Optional[str] = None,
    status_filter: Optional[str] = None,
    limit: int = 50,
) -> AdminSessionListResponse:
    """List clinic-wide rehabilitation sessions for admin monitoring (never alters clinical data)."""
    users_col = _get_col(Collections.USERS)
    patients_col = _get_col(Collections.PATIENTS)
    sessions_col = _get_col(Collections.REHABILITATION_SESSIONS)

    safe_limit = max(1, min(200, limit))
    query: Dict[str, Any] = {}
    if patient_id and patient_id.strip():
        raw_pid = patient_id.strip()
        id_candidates = _id_variants(raw_pid)
        if ObjectId.is_valid(raw_pid):
            p_doc = await patients_col.find_one(
                {"$or": [{"_id": ObjectId(raw_pid)}, {"user_id": ObjectId(raw_pid)}, {"user_id": raw_pid}]}
            )
            if p_doc:
                if p_doc.get("_id"):
                    id_candidates.extend(_id_variants(str(p_doc["_id"])))
                if p_doc.get("user_id"):
                    id_candidates.extend(_id_variants(str(p_doc["user_id"])))
        query["patient_id"] = {"$in": list(dict.fromkeys(id_candidates))}

    if exercise_slug and exercise_slug.strip():
        query["exercise_slug"] = exercise_slug.strip()

    docs = await sessions_col.find(query).sort("created_at", -1).limit(safe_limit).to_list(length=safe_limit)
    patient_profiles = await patients_col.find({}).to_list(length=500)

    patient_therapist_map: Dict[str, str] = {}
    lookup_ids: List[Any] = [d.get("patient_id") for d in docs]
    for p in patient_profiles:
        tid = p.get("assigned_therapist_id")
        if tid:
            lookup_ids.append(tid)
            if p.get("user_id"):
                patient_therapist_map[str(p["user_id"])] = str(tid)
            if p.get("_id"):
                patient_therapist_map[str(p["_id"])] = str(tid)

    name_map = await _build_user_name_map(users_col, lookup_ids)

    items: List[AdminSessionItem] = []
    for s in docs:
        inc = is_session_incomplete(s)
        if status_filter == "completed" and inc:
            continue
        if status_filter == "incomplete" and not inc:
            continue

        pid_str = str(s.get("patient_id") or "")
        tid_str = patient_therapist_map.get(pid_str)
        raw_acc = float(s["average_form_accuracy_pct"]) if _has_valid_measured_accuracy(s) else None
        peak_ang = _session_peak_angle(s) if _has_valid_measured_angle(s) else None

        items.append(
            AdminSessionItem(
                id=str(s["_id"]),
                patient_id=pid_str,
                patient_name=name_map.get(pid_str, "Patient"),
                therapist_name=name_map.get(tid_str) if tid_str else None,
                exercise_name=s.get("exercise_name") or s.get("exercise_slug") or "Rehabilitation Exercise",
                exercise_slug=s.get("exercise_slug"),
                reps_completed=int(s.get("reps_completed", 0) or 0),
                sets_completed=int(s.get("sets_completed", 0) or 0),
                duration_seconds=int(s.get("duration_seconds", 0) or 0),
                is_incomplete=inc,
                average_form_accuracy_pct=round(raw_acc, 1) if raw_acc is not None else None,
                peak_angle_degrees=round(float(peak_ang), 1) if peak_ang is not None else None,
                created_at=s.get("created_at"),
            )
        )

    return AdminSessionListResponse(sessions=items, total=len(items))
