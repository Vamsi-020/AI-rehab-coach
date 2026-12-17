"""Rehabilitation session service layer.

Handles creating and retrieving session records for patients with:
- Patient ownership verification (patient role + assignment ownership when linked)
- Exercise reference validation against the exercises catalog when seeded
- Empty / zero-movement rejection (never saves fabricated scores)
- Idempotency key deduplication (prevents duplicate submissions)
"""

import asyncio
from datetime import datetime
from typing import Any, Dict, List, Optional

from bson import ObjectId
from fastapi import HTTPException, status

from backend.app.database.collections import Collections
from backend.app.database.connection import db_manager
from backend.app.models.notification import NotificationType
from backend.app.models.user import UserRole
from backend.app.schemas.session import SessionCreateRequest, SessionResponse
from backend.app.services import notification_service
from backend.app.services.exercise_service import INACTIVE_EXERCISE_SLUGS, is_exercise_active


def _session_doc_to_response(doc: dict) -> SessionResponse:
    """Convert a raw MongoDB session document to :class:`SessionResponse`."""
    raw_acc = doc.get("average_form_accuracy_pct")
    return SessionResponse(
        id=str(doc["_id"]),
        patient_id=str(doc["patient_id"]),
        exercise_id=str(doc["exercise_id"]),
        exercise_slug=doc.get("exercise_slug"),
        exercise_name=doc.get("exercise_name", ""),
        assignment_id=str(doc["assignment_id"]) if doc.get("assignment_id") else None,
        sets_completed=int(doc.get("sets_completed", 0) or 0),
        reps_completed=int(doc.get("reps_completed", 0) or 0),
        duration_seconds=int(doc.get("duration_seconds", 0) or 0),
        average_form_accuracy_pct=round(float(raw_acc), 1) if raw_acc is not None else None,
        peak_angle_degrees=doc.get("peak_angle_degrees"),
        compensation_flags=list(doc.get("compensation_flags") or []),
        client_session_id=doc.get("client_session_id"),
        notes=doc.get("notes"),
        created_at=doc["created_at"],
    )


def _require_collection():
    """Return sessions collection or raise HTTP 503."""
    col = db_manager.get_collection(Collections.REHABILITATION_SESSIONS)
    if col is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is currently unavailable. Please try again later.",
        )
    return col


def _patient_id_variants(patient_user_id: str, patient_doc: Optional[Dict[str, Any]] = None) -> List[Any]:
    variants: List[Any] = [patient_user_id]
    if ObjectId.is_valid(patient_user_id):
        variants.append(ObjectId(patient_user_id))
    if patient_doc and patient_doc.get("_id"):
        variants.append(patient_doc["_id"])
        variants.append(str(patient_doc["_id"]))
    return variants


async def _validate_exercise_reference(payload: SessionCreateRequest) -> Optional[Dict[str, Any]]:
    """Resolve and validate the referenced exercise against active catalog records."""
    raw_slug = str(payload.exercise_slug or "").strip().lower()
    raw_id = str(payload.exercise_id or "").strip().lower()

    exercises_col = db_manager.get_collection(Collections.EXERCISES)
    if exercises_col is None:
        if raw_slug in INACTIVE_EXERCISE_SLUGS or raw_id in INACTIVE_EXERCISE_SLUGS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Exercise '{payload.exercise_slug or payload.exercise_id}' is currently inactive and cannot start new sessions.",
            )
        return None

    total_catalog = await exercises_col.count_documents({})
    if total_catalog == 0:
        total_active = await exercises_col.count_documents({"is_active": True})
        if total_active == 0:
            if raw_slug in INACTIVE_EXERCISE_SLUGS or raw_id in INACTIVE_EXERCISE_SLUGS:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Exercise '{payload.exercise_slug or payload.exercise_id}' is currently inactive and cannot start new sessions.",
                )
            return None

    or_filters: List[Dict[str, Any]] = []
    if ObjectId.is_valid(payload.exercise_id):
        or_filters.append({"_id": ObjectId(payload.exercise_id)})
    or_filters.append({"slug": payload.exercise_id})
    if payload.exercise_slug:
        or_filters.append({"slug": payload.exercise_slug})

    ex_doc = await exercises_col.find_one({"$or": or_filters})
    if ex_doc is None:
        if raw_slug in INACTIVE_EXERCISE_SLUGS or raw_id in INACTIVE_EXERCISE_SLUGS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Exercise '{payload.exercise_slug or payload.exercise_id}' is currently inactive and cannot start new sessions.",
            )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Referenced exercise '{payload.exercise_slug or payload.exercise_id}' was not found in the active exercise catalog.",
        )
    if not is_exercise_active(ex_doc, payload.exercise_slug or payload.exercise_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Exercise '{ex_doc.get('name') or payload.exercise_slug or payload.exercise_id}' is currently inactive and cannot start new sessions.",
        )
    return ex_doc


async def _validate_assignment_ownership(patient_user_id: str, assignment_id: str) -> Optional[Dict[str, Any]]:
    """Verify a linked assignment exists and belongs to the authenticated patient."""
    if not ObjectId.is_valid(assignment_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid assignment_id format.",
        )
    assignments_col = db_manager.get_collection(Collections.EXERCISE_ASSIGNMENTS)
    if assignments_col is None:
        return None

    asgn_doc = await assignments_col.find_one({"_id": ObjectId(assignment_id)})
    if asgn_doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Referenced exercise assignment was not found.",
        )

    patients_col = db_manager.get_collection(Collections.PATIENTS)
    patient_doc = None
    if patients_col is not None:
        p_filter: List[Dict[str, Any]] = [{"user_id": patient_user_id}]
        if ObjectId.is_valid(patient_user_id):
            p_filter.append({"user_id": ObjectId(patient_user_id)})
        patient_doc = await patients_col.find_one({"$or": p_filter})

    allowed_ids = {str(v) for v in _patient_id_variants(patient_user_id, patient_doc)}
    if str(asgn_doc.get("patient_id")) not in allowed_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: You cannot log a session against another patient's prescription.",
        )
    return asgn_doc


async def _emit_session_notifications(patient_user_id: str, session_doc: Dict[str, Any]) -> None:
    """Safely send deduplicated session completion alerts and evaluate milestones."""
    try:
        if db_manager.get_collection(Collections.NOTIFICATIONS) is None:
            return
        ex_name = session_doc.get("exercise_name") or session_doc.get("exercise_slug") or "Rehabilitation Exercise"
        reps = int(session_doc.get("reps_completed", 0) or 0)
        sets = int(session_doc.get("sets_completed", 0) or 0)
        sid = str(session_doc["_id"])

        if reps > 0:
            await notification_service.create_notification(
                recipient_user_id=patient_user_id,
                notification_type=NotificationType.SESSION_COMPLETED,
                title=f"Session Recorded — {ex_name}",
                message=f"Completed {sets} set(s) and {reps} repetition(s) for {ex_name}.",
                action_url="#progress",
                event_key=f"session:{sid}:completed:patient",
            )

            patients_col = db_manager.get_collection(Collections.PATIENTS)
            if patients_col is not None:
                p_filter: List[Dict[str, Any]] = [{"user_id": patient_user_id}]
                if ObjectId.is_valid(patient_user_id):
                    p_filter.append({"user_id": ObjectId(patient_user_id)})
                patient_profile = await patients_col.find_one({"$or": p_filter})
                therapist_uid = str(patient_profile.get("assigned_therapist_id") or "") if patient_profile else ""
                if therapist_uid and therapist_uid != patient_user_id:
                    users_col = db_manager.get_collection(Collections.USERS)
                    p_name = "Assigned Patient"
                    if users_col is not None and ObjectId.is_valid(patient_user_id):
                        u_doc = await users_col.find_one({"_id": ObjectId(patient_user_id)}, {"full_name": 1})
                        if u_doc and u_doc.get("full_name"):
                            p_name = str(u_doc["full_name"])
                    await notification_service.create_notification(
                        recipient_user_id=therapist_uid,
                        notification_type=NotificationType.SESSION_COMPLETED,
                        title=f"Patient Session Completed — {p_name}",
                        message=f"{p_name} logged {ex_name}: {sets} set(s), {reps} rep(s).",
                        action_url="#physio-dashboard",
                        event_key=f"session:{sid}:completed:therapist",
                    )

        await notification_service.evaluate_recovery_milestones(patient_user_id, session_doc)
    except Exception:
        pass


async def create_session(
    payload: SessionCreateRequest,
    current_user: Optional[dict] = None,
    patient_id: Optional[str] = None,
) -> SessionResponse:
    """Validate ownership/metrics, prevent duplicates, and persist a rehabilitation session."""
    if current_user is not None:
        role = str(current_user.get("role", "")).strip().lower()
        if role != UserRole.PATIENT.value:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only patient accounts can log rehabilitation workout sessions.",
            )
        resolved_patient_id = str(current_user["_id"])
    elif patient_id:
        resolved_patient_id = patient_id
    else:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated patient context required.",
        )

    # Reject empty / zero-movement submissions (no fabricated metrics allowed)
    if (
        payload.reps_completed == 0
        and payload.average_form_accuracy_pct is None
        and payload.peak_angle_degrees is None
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Cannot save an empty session with no repetitions or movement metrics detected.",
        )

    collection = _require_collection()

    # Idempotency deduplication by client_session_id
    if payload.client_session_id:
        existing = await collection.find_one(
            {
                "patient_id": resolved_patient_id,
                "client_session_id": payload.client_session_id,
            }
        )
        if existing is not None:
            return _session_doc_to_response(existing)

    # Validate assignment ownership if linked
    if payload.assignment_id:
        asgn_doc = await _validate_assignment_ownership(resolved_patient_id, payload.assignment_id)
        if asgn_doc and not is_exercise_active(None, asgn_doc.get("exercise_slug")):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This prescribed exercise is currently inactive and cannot start new sessions.",
            )

    # Validate exercise reference against catalog when available
    ex_doc = await _validate_exercise_reference(payload)

    resolved_exercise_id = str(ex_doc["_id"]) if ex_doc else payload.exercise_id
    resolved_exercise_slug = ex_doc.get("slug") if ex_doc else (payload.exercise_slug or payload.exercise_id)
    resolved_exercise_name = ex_doc.get("name") if ex_doc else payload.exercise_name

    now = datetime.utcnow()
    doc = {
        "_id": ObjectId(),
        "patient_id": resolved_patient_id,
        "exercise_id": resolved_exercise_id,
        "exercise_slug": resolved_exercise_slug,
        "exercise_name": resolved_exercise_name,
        "assignment_id": payload.assignment_id,
        "sets_completed": payload.sets_completed,
        "reps_completed": payload.reps_completed,
        "duration_seconds": payload.duration_seconds,
        "average_form_accuracy_pct": payload.average_form_accuracy_pct,
        "peak_angle_degrees": payload.peak_angle_degrees,
        "compensation_flags": list(payload.compensation_flags or []),
        "client_session_id": payload.client_session_id,
        "notes": payload.notes,
        "created_at": now,
        "updated_at": now,
    }

    await collection.insert_one(doc)

    # Trigger session completion alerts & recovery milestone evaluation in background (non-blocking)
    try:
        asyncio.create_task(
            _emit_session_notifications(resolved_patient_id, doc)
        )
    except Exception:  # pragma: no cover
        pass

    return _session_doc_to_response(doc)


async def list_sessions(patient_id: str, limit: int = 20) -> List[SessionResponse]:
    """Return the most recent sessions for a given patient."""
    collection = _require_collection()

    cursor = (
        collection.find({"patient_id": patient_id})
        .sort("created_at", -1)
        .limit(limit)
    )
    docs = await cursor.to_list(length=limit)
    return [_session_doc_to_response(doc) for doc in docs]
