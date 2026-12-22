"""Progress / analytics service layer (SQLAlchemy 2.x Async PostgreSQL).

Aggregates rehabilitation sessions to compute recovery metrics for a patient.
"""

from datetime import datetime, timedelta, timezone
from typing import List

from sqlalchemy import select

from backend.app.database.pg_helpers import ensure_aware_utc, open_pg_session
from backend.app.models.sql_models import RehabilitationSessionORM
from backend.app.schemas.progress import ProgressSummaryResponse
from backend.app.schemas.session import SessionResponse
from backend.app.services.analytics_service import (
    _has_valid_measured_accuracy,
    _has_valid_measured_angle,
    _is_active_catalog_session,
    load_exercise_catalog_map,
    resolve_patient_user_uuid_and_profile,
    session_orm_to_dict,
)
from backend.app.services.session_service import _session_orm_to_response


def _compute_streak(docs: list) -> int:
    """Count consecutive calendar days (UTC) with at least one workout session."""
    if not docs:
        return 0

    session_dates = sorted(
        {
            dt.date()
            for d in docs
            if (dt := ensure_aware_utc(d.get("created_at"))) is not None
        },
        reverse=True,
    )

    today = datetime.now(timezone.utc).date()
    streak = 0
    expected = today

    for dt in session_dates:
        if dt == expected:
            streak += 1
            expected = expected - timedelta(days=1)
        elif dt < expected:
            break

    return streak


async def get_progress_summary(patient_id: str) -> ProgressSummaryResponse:
    """Aggregate session data into a recovery dashboard summary."""
    async with open_pg_session() as db:
        patient_uuid, _, _ = await resolve_patient_user_uuid_and_profile(db, patient_id)
        if patient_uuid is None:
            return ProgressSummaryResponse(
                patient_id=patient_id,
                session_count=0,
                avg_form_accuracy_pct=0.0,
                peak_angle_degrees=None,
                total_reps_completed=0,
                weekly_adherence_pct=0.0,
                active_streak_days=0,
                overall_recovery_score=0.0,
                recent_sessions=[],
            )

        rows = (
            await db.execute(
                select(RehabilitationSessionORM)
                .where(RehabilitationSessionORM.patient_user_id == patient_uuid)
                .order_by(RehabilitationSessionORM.created_at.desc())
                .limit(1000)
            )
        ).scalars().all()

        ex_catalog = await load_exercise_catalog_map(db)
        pairs = [(r, session_orm_to_dict(r)) for r in rows]
        workout_pairs = [
            (r, d)
            for r, d in pairs
            if _is_active_catalog_session(d, exercise_catalog=ex_catalog)
            and int(d.get("reps_completed", 0) or 0) > 0
        ]
        session_count = len(workout_pairs)

        if session_count == 0:
            return ProgressSummaryResponse(
                patient_id=patient_id,
                session_count=0,
                avg_form_accuracy_pct=0.0,
                peak_angle_degrees=None,
                total_reps_completed=0,
                weekly_adherence_pct=0.0,
                active_streak_days=0,
                overall_recovery_score=0.0,
                recent_sessions=[],
            )

        workout_docs = [d for _, d in workout_pairs]
        accuracy_values = [
            float(d["average_form_accuracy_pct"])
            for d in workout_docs
            if _has_valid_measured_accuracy(d)
        ]
        avg_accuracy = (sum(accuracy_values) / len(accuracy_values)) if accuracy_values else 0.0

        angles = [
            d["peak_angle_degrees"]
            for d in workout_docs
            if _has_valid_measured_angle(d) and d.get("peak_angle_degrees") is not None
        ]
        peak_angle = max(angles) if angles else None
        total_reps = sum(int(d.get("reps_completed", 0) or 0) for d in workout_docs)

        week_ago = datetime.now(timezone.utc) - timedelta(days=7)
        sessions_this_week = sum(
            1
            for d in workout_docs
            if (dt := ensure_aware_utc(d.get("created_at"))) is not None and dt >= week_ago
        )
        weekly_adherence = min(round((sessions_this_week / 7) * 100, 1), 100.0)

        streak = _compute_streak(workout_docs)
        overall_score = round(0.6 * avg_accuracy + 0.4 * weekly_adherence, 1)

        recent_sessions: List[SessionResponse] = [
            _session_orm_to_response(r) for r, _ in workout_pairs[:5]
        ]

        return ProgressSummaryResponse(
            patient_id=patient_id,
            session_count=session_count,
            avg_form_accuracy_pct=round(avg_accuracy, 1),
            peak_angle_degrees=peak_angle,
            total_reps_completed=total_reps,
            weekly_adherence_pct=weekly_adherence,
            active_streak_days=streak,
            overall_recovery_score=overall_score,
            recent_sessions=recent_sessions,
        )
