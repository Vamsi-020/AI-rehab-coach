"""Rehabilitation session service layer (SQLAlchemy 2.x Async PostgreSQL).

Handles creating and retrieving session records for patients with:
- Patient ownership verification (patient role + assignment ownership when linked)
- Exercise reference validation against the exercises catalog when seeded
- Empty / zero-movement rejection (never saves fabricated scores)
- Idempotency key deduplication (prevents duplicate submissions)
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database.pg_helpers import (
    ensure_aware_utc,
    is_valid_entity_id,
    open_pg_session,
    resolve_orm_by_id,
    resolve_user_orm,
)
from backend.app.models.notification import NotificationType
from backend.app.models.sql_models import (
    ExerciseAssignmentORM,
    ExerciseORM,
    PatientORM,
    RehabilitationSessionORM,
    UserORM,
)
from backend.app.models.user import UserRole
from backend.app.schemas.session import SessionCreateRequest, SessionResponse
from backend.app.services import notification_service
from backend.app.services.exercise_service import (
    INACTIVE_EXERCISE_SLUGS,
    find_exercise_orm,
    is_exercise_active,
)


def _session_orm_to_response(row: RehabilitationSessionORM) -> SessionResponse:
    """Convert a RehabilitationSessionORM row to :class:`SessionResponse`."""
    raw_acc = row.average_form_accuracy_pct
    exercise_ref = str(row.exercise_id) if row.exercise_id else str(row.exercise_slug or "")
    return SessionResponse(
        id=str(row.id),
        patient_id=str(row.patient_user_id),
        exercise_id=exercise_ref,
        exercise_slug=row.exercise_slug,
        exercise_name=row.exercise_name or "",
        assignment_id=str(row.assignment_id) if row.assignment_id else None,
        sets_completed=int(row.sets_completed or 0),
        reps_completed=int(row.reps_completed or 0),
        duration_seconds=int(row.duration_seconds or 0),
        average_form_accuracy_pct=round(float(raw_acc), 1) if raw_acc is not None else None,
        peak_angle_degrees=row.peak_angle_degrees,
        compensation_flags=list(row.compensation_flags or []),
        client_session_id=row.client_session_id,
        notes=row.notes,
        created_at=ensure_aware_utc(row.created_at) or datetime.now(timezone.utc),
    )


async def _validate_exercise_reference(
    db: AsyncSession,
    payload: SessionCreateRequest,
) -> Optional[ExerciseORM]:
    """Resolve and validate the referenced exercise against active catalog records."""
    raw_slug = str(payload.exercise_slug or "").strip().lower()
    raw_id = str(payload.exercise_id or "").strip().lower()

    total_catalog = int((await db.execute(select(func.count(ExerciseORM.id)))).scalar_one() or 0)
    if total_catalog == 0:
        if raw_slug in INACTIVE_EXERCISE_SLUGS or raw_id in INACTIVE_EXERCISE_SLUGS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Exercise '{payload.exercise_slug or payload.exercise_id}' is currently inactive and cannot start new sessions.",
            )
        return None

    ex_row = await find_exercise_orm(db, payload.exercise_id)
    if ex_row is None and payload.exercise_slug:
        ex_row = await find_exercise_orm(db, payload.exercise_slug)

    if ex_row is None:
        if raw_slug in INACTIVE_EXERCISE_SLUGS or raw_id in INACTIVE_EXERCISE_SLUGS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Exercise '{payload.exercise_slug or payload.exercise_id}' is currently inactive and cannot start new sessions.",
            )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Referenced exercise '{payload.exercise_slug or payload.exercise_id}' was not found in the active exercise catalog.",
        )

    if not is_exercise_active(ex_row, payload.exercise_slug or payload.exercise_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Exercise '{ex_row.name or payload.exercise_slug or payload.exercise_id}' is currently inactive and cannot start new sessions.",
        )
    return ex_row


async def _validate_assignment_ownership(
    db: AsyncSession,
    patient_uuid: uuid.UUID,
    assignment_id: str,
) -> ExerciseAssignmentORM:
    """Verify a linked assignment exists and belongs to the authenticated patient."""
    if not is_valid_entity_id(assignment_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid assignment_id format.",
        )

    asgn_row = await resolve_orm_by_id(db, ExerciseAssignmentORM, assignment_id)
    if asgn_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Referenced exercise assignment was not found.",
        )

    if asgn_row.patient_user_id != patient_uuid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: You cannot log a session against another patient's prescription.",
        )
    return asgn_row


async def _emit_session_notifications(
    db: AsyncSession,
    patient_uuid: uuid.UUID,
    session_row: RehabilitationSessionORM,
) -> None:
    """Safely send deduplicated session completion alerts and evaluate milestones."""
    try:
        ex_name = session_row.exercise_name or session_row.exercise_slug or "Rehabilitation Exercise"
        reps = int(session_row.reps_completed or 0)
        sets = int(session_row.sets_completed or 0)
        sid = str(session_row.id)
        patient_uid_str = str(patient_uuid)

        if reps > 0:
            await notification_service.create_notification(
                recipient_user_id=patient_uid_str,
                notification_type=NotificationType.SESSION_COMPLETED,
                title=f"Session Recorded — {ex_name}",
                message=f"Completed {sets} set(s) and {reps} repetition(s) for {ex_name}.",
                action_url="#progress",
                event_key=f"session:{sid}:completed:patient",
                session=db,
            )

            patient_profile = (
                await db.execute(
                    select(PatientORM).where(PatientORM.user_id == patient_uuid)
                )
            ).scalar_one_or_none()
            if (
                patient_profile is not None
                and patient_profile.assigned_therapist_user_id is not None
                and patient_profile.assigned_therapist_user_id != patient_uuid
            ):
                p_user = (
                    await db.execute(
                        select(UserORM).where(UserORM.id == patient_uuid)
                    )
                ).scalar_one_or_none()
                p_name = p_user.full_name if p_user and p_user.full_name else "Assigned Patient"
                await notification_service.create_notification(
                    recipient_user_id=str(patient_profile.assigned_therapist_user_id),
                    notification_type=NotificationType.SESSION_COMPLETED,
                    title=f"Patient Session Completed — {p_name}",
                    message=f"{p_name} logged {ex_name}: {sets} set(s), {reps} rep(s).",
                    action_url="#physio-dashboard",
                    event_key=f"session:{sid}:completed:therapist",
                    session=db,
                )

        await notification_service.evaluate_recovery_milestones(
            patient_uid_str,
            session_row,
            session=db,
        )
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
        resolved_patient_id = str(current_user.get("_id") or current_user.get("id"))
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
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Cannot save an empty session with no repetitions or movement metrics detected.",
        )

    async with open_pg_session() as db:
        patient_user = await resolve_user_orm(db, resolved_patient_id)
        if patient_user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Patient user account not found.",
            )
        patient_uuid = patient_user.id

        # Idempotency deduplication by client_session_id
        if payload.client_session_id:
            existing = (
                await db.execute(
                    select(RehabilitationSessionORM).where(
                        RehabilitationSessionORM.patient_user_id == patient_uuid,
                        RehabilitationSessionORM.client_session_id == payload.client_session_id,
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                return _session_orm_to_response(existing)

        # Validate exercise reference against catalog when seeded
        ex_row = await _validate_exercise_reference(db, payload)

        # Validate assignment ownership if linked (honoring DB catalog active status)
        asgn_row: Optional[ExerciseAssignmentORM] = None
        if payload.assignment_id:
            asgn_row = await _validate_assignment_ownership(db, patient_uuid, payload.assignment_id)
            if asgn_row.exercise_slug and not is_exercise_active(ex_row, asgn_row.exercise_slug):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="This prescribed exercise is currently inactive and cannot start new sessions.",
                )

        resolved_exercise_uuid = ex_row.id if ex_row is not None else None
        resolved_exercise_slug = ex_row.slug if ex_row is not None else (payload.exercise_slug or payload.exercise_id)
        resolved_exercise_name = ex_row.name if ex_row is not None else payload.exercise_name

        now = datetime.now(timezone.utc)
        session_row = RehabilitationSessionORM(
            id=uuid.uuid4(),
            patient_user_id=patient_uuid,
            exercise_id=resolved_exercise_uuid,
            assignment_id=asgn_row.id if asgn_row is not None else None,
            exercise_slug=resolved_exercise_slug,
            exercise_name=resolved_exercise_name or "",
            started_at=now,
            completed_at=now,
            sets_completed=int(payload.sets_completed),
            reps_completed=int(payload.reps_completed),
            duration_seconds=int(payload.duration_seconds),
            average_form_accuracy_pct=payload.average_form_accuracy_pct,
            peak_angle_degrees=payload.peak_angle_degrees,
            max_angle_achieved=float(payload.peak_angle_degrees or 0.0),
            min_angle_achieved=0.0,
            compensation_flags=list(payload.compensation_flags or []),
            is_completed=int(payload.reps_completed) > 0,
            client_session_id=payload.client_session_id,
            notes=payload.notes,
            created_at=now,
            updated_at=now,
        )
        try:
            async with db.begin_nested():
                db.add(session_row)
                await db.flush()
            await db.refresh(session_row)
        except IntegrityError:
            if payload.client_session_id:
                existing = (
                    await db.execute(
                        select(RehabilitationSessionORM).where(
                            RehabilitationSessionORM.patient_user_id == patient_uuid,
                            RehabilitationSessionORM.client_session_id == payload.client_session_id,
                        )
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    return _session_orm_to_response(existing)
            raise

        await _emit_session_notifications(db, patient_uuid, session_row)
        return _session_orm_to_response(session_row)


async def list_sessions(patient_id: str, limit: int = 20) -> List[SessionResponse]:
    """Return the most recent sessions for a given patient."""
    async with open_pg_session() as db:
        user = await resolve_user_orm(db, patient_id)
        if user is None:
            return []

        rows = (
            await db.execute(
                select(RehabilitationSessionORM)
                .where(RehabilitationSessionORM.patient_user_id == user.id)
                .order_by(RehabilitationSessionORM.created_at.desc())
                .limit(limit)
            )
        ).scalars().all()
        return [_session_orm_to_response(row) for row in rows]
