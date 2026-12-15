"""Administrator service layer (Step 2).

All operations query real MongoDB collections via db_manager and never fabricate
metrics or expose sensitive credential fields.
"""

from datetime import datetime
import re
from typing import Any, Dict, List, Optional

from bson import ObjectId
from fastapi import HTTPException, status

from backend.app.database.collections import Collections
from backend.app.database.connection import db_manager
from backend.app.models.exercise_assignment import AssignmentStatus
from backend.app.models.patient import AffectedSide
from backend.app.models.user import UserRole, UserStatus
from backend.app.schemas.admin import (
    AdminActivityItem,
    AdminActivityResponse,
    AdminAssignPatientRequest,
    AdminOverviewResponse,
    AdminPatientItem,
    AdminPatientListResponse,
    AdminTherapistItem,
    AdminTherapistListResponse,
    AdminUserListResponse,
    AdminUserUpdateRequest,
)
from backend.app.schemas.auth import UserResponse
from backend.app.services.auth_service import _user_doc_to_response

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
        acc = round(float(s.get("average_form_accuracy_pct", 0)), 1)
        items.append(
            AdminActivityItem(
                id=f"session-{s['_id']}",
                event_type="session_logged",
                title=f"Session completed: {ex_name}",
                description=f"{p_name} completed {reps} reps ({acc}% form accuracy)",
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

    # 1. Resolve patient record (supports either patients._id or users._id)
    if not ObjectId.is_valid(patient_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid patient ID format.",
        )

    p_oid = ObjectId(patient_id)
    patient_doc = await patients_col.find_one({"$or": [{"_id": p_oid}, {"user_id": p_oid}, {"user_id": patient_id}]})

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
            tu_oid = t_profile["user_id"] if isinstance(t_profile["user_id"], ObjectId) else ObjectId(str(t_profile["user_id"]))
            therapist_user = await users_col.find_one({"_id": tu_oid}, {"hashed_password": 0})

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
    if payload.injury_condition:
        set_fields["injury_condition"] = payload.injury_condition.strip()
    if payload.protocol_stage:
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
        await patients_col.insert_one(new_profile)
        updated_patient_doc = new_profile

    t_name = therapist_user.get("full_name") or therapist_user.get("name") or "Physiotherapist"
    return _format_patient_item(patient_user, updated_patient_doc, t_name)
