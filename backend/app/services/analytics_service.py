"""Phase 11 & Phase 15 — Rehabilitation Analytics Service (SQLAlchemy 2.x Async PostgreSQL).

Computes real PostgreSQL-backed analytics across reporting periods (daily, weekly, monthly, all):
- Completed vs. incomplete sessions and missed scheduled routines (neutral framing)
- Prescribed vs. completed repetitions & sets
- Per-exercise performance breakdowns preserving active and historical exercises
- Measured vs. unavailable metric distinction (never fabricates scores)
- Patient ownership scoping and single-patient PDF report assembly
"""

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database.pg_helpers import (
    ensure_aware_utc,
    escape_like,
    open_pg_session,
    parse_uuid,
    resolve_user_orm,
)
from backend.app.models.exercise_assignment import AssignmentStatus
from backend.app.models.sql_models import (
    ExerciseAssignmentORM,
    ExerciseORM,
    PatientORM,
    RehabilitationSessionORM,
    UserORM,
)
from backend.app.schemas.progress import (
    AnalyticsTrendPoint,
    DetailedProgressResponse,
    ExerciseAnalyticsSummary,
    SessionHistoryItem,
    SessionHistoryResponse,
)
from backend.app.services.exercise_service import INACTIVE_EXERCISE_SLUGS, is_exercise_active


def session_orm_to_dict(row: RehabilitationSessionORM) -> Dict[str, Any]:
    """Convert RehabilitationSessionORM to normalized analytics dictionary."""
    return {
        "_id": str(row.id),
        "id": str(row.id),
        "patient_id": str(row.patient_user_id),
        "patient_user_id": str(row.patient_user_id),
        "exercise_id": str(row.exercise_id) if row.exercise_id else str(row.exercise_slug or ""),
        "assignment_id": str(row.assignment_id) if row.assignment_id else None,
        "exercise_slug": row.exercise_slug,
        "exercise_name": row.exercise_name or "",
        "started_at": ensure_aware_utc(row.started_at),
        "completed_at": ensure_aware_utc(row.completed_at),
        "duration_seconds": int(row.duration_seconds or 0),
        "sets_completed": int(row.sets_completed or 0),
        "reps_completed": int(row.reps_completed or 0),
        "average_form_accuracy_pct": row.average_form_accuracy_pct,
        "peak_angle_degrees": row.peak_angle_degrees,
        "max_angle_achieved": row.max_angle_achieved,
        "min_angle_achieved": row.min_angle_achieved,
        "compensation_flags": list(row.compensation_flags or []),
        "is_completed": bool(row.is_completed),
        "client_session_id": row.client_session_id,
        "notes": row.notes,
        "created_at": ensure_aware_utc(row.created_at),
        "updated_at": ensure_aware_utc(row.updated_at),
    }


def assignment_orm_to_dict(row: ExerciseAssignmentORM) -> Dict[str, Any]:
    """Convert ExerciseAssignmentORM to normalized analytics dictionary."""
    return {
        "_id": str(row.id),
        "id": str(row.id),
        "patient_id": str(row.patient_user_id),
        "therapist_id": str(row.therapist_user_id),
        "exercise_id": str(row.exercise_id),
        "exercise_name": row.exercise_name,
        "exercise_slug": row.exercise_slug,
        "target_joint": row.target_joint,
        "affected_side": row.affected_side,
        "prescribed_sets": int(row.prescribed_sets or 0),
        "prescribed_reps": int(row.prescribed_reps or 0),
        "frequency_per_week": int(row.frequency_per_week or 5),
        "target_rom_degrees": row.target_rom_degrees,
        "custom_instructions": row.custom_instructions,
        "start_date": row.start_date.isoformat() if isinstance(row.start_date, date) else row.start_date,
        "end_date": row.end_date.isoformat() if isinstance(row.end_date, date) else row.end_date,
        "status": row.status,
        "created_at": ensure_aware_utc(row.created_at),
        "updated_at": ensure_aware_utc(row.updated_at),
    }


def resolve_period_window(
    period: Optional[str],
    now: Optional[datetime] = None,
) -> Tuple[str, str, Optional[datetime], int]:
    """Return normalized (period_key, date_range_label, cutoff_dt, window_days)."""
    ref = ensure_aware_utc(now) or datetime.now(timezone.utc)
    raw = str(period.value if hasattr(period, "value") else (period or "all")).strip().lower()
    if raw == "daily":
        return ("daily", "Last 24 Hours", ref - timedelta(days=1), 1)
    if raw == "weekly":
        return ("weekly", "Last 7 Days", ref - timedelta(days=7), 7)
    if raw == "monthly":
        return ("monthly", "Last 30 Days", ref - timedelta(days=30), 30)
    return ("all", "All Time", None, 7)


def _performance_label(accuracy: float) -> str:
    if accuracy >= 95:
        return "Excellent"
    if accuracy >= 85:
        return "Good"
    if accuracy >= 70:
        return "Fair"
    return "Needs Improvement"


def _doc_created_at(doc: dict) -> Optional[datetime]:
    val = doc.get("created_at") or doc.get("started_at")
    if isinstance(val, datetime):
        return ensure_aware_utc(val)
    if isinstance(val, str):
        try:
            parsed = datetime.fromisoformat(val.replace("Z", "+00:00"))
            return ensure_aware_utc(parsed)
        except ValueError:
            return None
    return None


def _has_valid_measured_accuracy(doc: dict) -> bool:
    return (
        doc.get("average_form_accuracy_pct") is not None
        and int(doc.get("reps_completed", 0) or 0) > 0
    )


def _has_valid_measured_angle(doc: dict) -> bool:
    return (
        _session_peak_angle(doc) is not None
        and int(doc.get("reps_completed", 0) or 0) > 0
    )


async def load_exercise_catalog_map(db: AsyncSession) -> Dict[str, ExerciseORM]:
    """Load exercises indexed by lowercase slug, UUID string, and legacy ID for live active checks."""
    rows = (await db.execute(select(ExerciseORM).limit(500))).scalars().all()
    catalog: Dict[str, ExerciseORM] = {}
    for ex in rows:
        if ex.slug:
            catalog[str(ex.slug).strip().lower()] = ex
        catalog[str(ex.id)] = ex
        if ex.legacy_mongo_id:
            catalog[str(ex.legacy_mongo_id).strip().lower()] = ex
    return catalog


def _resolve_catalog_entry(
    record: dict,
    exercise_catalog: Optional[Dict[str, ExerciseORM]] = None,
) -> Optional[ExerciseORM]:
    if not exercise_catalog:
        return None
    slug = str(record.get("exercise_slug") or "").strip().lower()
    if slug and slug in exercise_catalog:
        return exercise_catalog[slug]
    ex_id = str(record.get("exercise_id") or "").strip()
    if ex_id:
        return exercise_catalog.get(ex_id) or exercise_catalog.get(ex_id.lower())
    return None


def _is_active_catalog_session(
    doc: dict,
    exercise_catalog: Optional[Dict[str, ExerciseORM]] = None,
) -> bool:
    slug = str(doc.get("exercise_slug") or "").strip().lower()
    ex_orm = _resolve_catalog_entry(doc, exercise_catalog)
    if ex_orm is not None:
        return is_exercise_active(ex_orm, slug or None)
    if slug and slug in INACTIVE_EXERCISE_SLUGS:
        return False
    return True


def _session_peak_angle(doc: dict) -> Optional[float]:
    val = doc.get("peak_angle_degrees")
    if val is None:
        fallback = doc.get("max_angle_achieved")
        if fallback is not None and float(fallback) > 0:
            val = fallback
    return round(float(val), 1) if val is not None else None


def is_session_incomplete(
    doc: dict,
    assignments_by_id: Optional[Dict[str, dict]] = None,
) -> bool:
    if doc.get("is_completed") is False:
        return True
    reps = int(doc.get("reps_completed", 0) or 0)
    sets = int(doc.get("sets_completed", 0) or 0)
    if reps <= 0 or sets <= 0:
        return True
    asgn_id = str(doc.get("assignment_id") or "")
    if assignments_by_id and asgn_id in assignments_by_id:
        asgn = assignments_by_id[asgn_id]
        target_total = int(asgn.get("prescribed_sets", 0) or 0) * int(asgn.get("prescribed_reps", 0) or 0)
        if target_total > 0 and reps < target_total:
            return True
    notes = str(doc.get("notes") or "").lower()
    if "exited early" in notes or "incomplete" in notes:
        return True
    return False


def _filter_sessions_by_cutoff(docs: List[dict], cutoff: Optional[datetime]) -> List[dict]:
    if cutoff is None:
        return list(docs)
    cutoff_utc = ensure_aware_utc(cutoff)
    filtered: List[dict] = []
    for doc in docs:
        dt = _doc_created_at(doc)
        if dt is not None and cutoff_utc is not None and dt >= cutoff_utc:
            filtered.append(doc)
    return filtered


def _is_valid_assignment_doc(doc: Any) -> bool:
    return isinstance(doc, dict) and (
        "prescribed_reps" in doc or "prescribed_sets" in doc
    )


def _is_active_assignment_for_schedule(
    asgn: dict,
    cutoff_date: Optional[date] = None,
    exercise_catalog: Optional[Dict[str, ExerciseORM]] = None,
) -> bool:
    if not _is_valid_assignment_doc(asgn):
        return False
    status_val = str(asgn.get("status", AssignmentStatus.ACTIVE.value)).strip().lower()
    if status_val != AssignmentStatus.ACTIVE.value:
        return False
    slug = str(asgn.get("exercise_slug") or "").strip().lower()
    ex_orm = _resolve_catalog_entry(asgn, exercise_catalog)
    if ex_orm is not None:
        if not is_exercise_active(ex_orm, slug or None):
            return False
    elif slug in INACTIVE_EXERCISE_SLUGS:
        return False
    if cutoff_date is not None and asgn.get("end_date"):
        try:
            end_d = date.fromisoformat(str(asgn["end_date"])[:10])
            if end_d < cutoff_date:
                return False
        except ValueError:
            pass
    return True


def _expected_days_in_window(asgn: dict, period_key: str, window_days: int) -> int:
    freq = max(1, min(7, int(asgn.get("frequency_per_week", 5) or 5)))
    today = datetime.now(timezone.utc).date()
    win_start = today - timedelta(days=max(0, window_days - 1))

    eff_start = win_start
    if asgn.get("start_date"):
        try:
            s_date = date.fromisoformat(str(asgn["start_date"])[:10])
            if s_date > today:
                return 0
            eff_start = max(win_start, s_date)
        except ValueError:
            pass

    eff_end = today
    if asgn.get("end_date"):
        try:
            e_date = date.fromisoformat(str(asgn["end_date"])[:10])
            eff_end = min(today, e_date)
        except ValueError:
            pass

    if eff_end < eff_start:
        return 0

    active_span_days = (eff_end - eff_start).days + 1
    if period_key == "daily":
        return 1
    if period_key in ("weekly", "all"):
        return min(freq, active_span_days)
    return max(1, min(active_span_days, round((freq / 7.0) * active_span_days)))


def _compute_missed_and_prescribed(
    period_docs: List[dict],
    assignments: List[dict],
    period_key: str,
    window_days: int,
    exercise_catalog: Optional[Dict[str, ExerciseORM]] = None,
) -> Tuple[int, int, int, Optional[float], Optional[float]]:
    cutoff_date = datetime.now(timezone.utc).date() - timedelta(days=window_days) if period_key != "all" else None
    active_schedules = [
        a for a in assignments if _is_active_assignment_for_schedule(a, cutoff_date, exercise_catalog)
    ]

    prescribed_reps_total = 0
    prescribed_sets_total = 0
    expected_sessions_max = 0

    for asgn in active_schedules:
        exp_sessions = _expected_days_in_window(asgn, period_key, window_days)
        if exp_sessions <= 0:
            continue
        p_sets = max(0, int(asgn.get("prescribed_sets", 0) or 0))
        p_reps = max(0, int(asgn.get("prescribed_reps", 0) or 0))
        prescribed_sets_total += exp_sessions * p_sets
        prescribed_reps_total += exp_sessions * p_sets * p_reps
        expected_sessions_max = max(expected_sessions_max, exp_sessions)

    active_docs = [d for d in period_docs if _is_active_catalog_session(d, exercise_catalog)]
    workout_docs = [d for d in active_docs if int(d.get("reps_completed", 0) or 0) > 0]
    total_reps_completed = sum(int(d.get("reps_completed", 0) or 0) for d in active_docs)

    unique_days = {
        dt.date()
        for d in workout_docs
        if (dt := _doc_created_at(d)) is not None
    }

    if expected_sessions_max > 0:
        expected_days = min(window_days, expected_sessions_max)
        missed_routines = max(0, expected_days - len(unique_days))
        consistency_pct = min(100.0, round((len(unique_days) / expected_days) * 100, 1))
    else:
        missed_routines = 0
        consistency_pct = (
            min(100.0, round((len(unique_days) / max(1, window_days)) * 100, 1))
            if workout_docs
            else None
        )

    reps_completion_pct = (
        round((total_reps_completed / prescribed_reps_total) * 100, 1)
        if prescribed_reps_total > 0
        else None
    )

    return (
        prescribed_reps_total,
        prescribed_sets_total,
        missed_routines,
        consistency_pct,
        reps_completion_pct,
    )


def _doc_to_history_item(
    doc: dict,
    assignments_by_id: Optional[Dict[str, dict]] = None,
) -> SessionHistoryItem:
    has_measured = _has_valid_measured_accuracy(doc)
    measured_acc = round(float(doc["average_form_accuracy_pct"]), 1) if has_measured else None
    accuracy = measured_acc if measured_acc is not None else 0.0
    created_at = _doc_created_at(doc) or datetime.now(timezone.utc)
    return SessionHistoryItem(
        id=str(doc["_id"]),
        exercise_name=doc.get("exercise_name", ""),
        exercise_slug=doc.get("exercise_slug"),
        sets_completed=int(doc.get("sets_completed", 0) or 0),
        reps_completed=int(doc.get("reps_completed", 0) or 0),
        duration_seconds=int(doc.get("duration_seconds", 0) or 0),
        average_form_accuracy_pct=accuracy,
        measured_accuracy_pct=measured_acc,
        peak_angle_degrees=_session_peak_angle(doc) if _has_valid_measured_angle(doc) else None,
        is_incomplete=is_session_incomplete(doc, assignments_by_id),
        notes=doc.get("notes"),
        created_at=created_at.isoformat() if isinstance(created_at, datetime) else str(created_at),
        performance_label=_performance_label(measured_acc) if measured_acc is not None else "Unavailable",
    )


def _compute_streak(docs: list) -> int:
    if not docs:
        return 0
    session_dates = sorted(
        {dt.date() for d in docs if (dt := _doc_created_at(d)) is not None},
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


def build_exercise_breakdown(
    all_docs: list,
    assignments: Optional[List[dict]] = None,
    period: str = "all",
    window_days: int = 7,
    exercise_catalog: Optional[Dict[str, ExerciseORM]] = None,
) -> List[ExerciseAnalyticsSummary]:
    assignments = [a for a in (assignments or []) if _is_valid_assignment_doc(a)]
    assignments_by_id = {str(a["_id"]): a for a in assignments if a.get("_id")}

    prescribed_by_name: Dict[str, Dict[str, Any]] = {}
    for asgn in assignments:
        if not _is_active_assignment_for_schedule(asgn, exercise_catalog=exercise_catalog):
            continue
        name = asgn.get("exercise_name") or asgn.get("exercise_slug") or "Unknown"
        slug = asgn.get("exercise_slug")
        exp_sessions = _expected_days_in_window(asgn, period, window_days)
        if exp_sessions <= 0:
            continue
        p_sets = int(asgn.get("prescribed_sets", 0) or 0)
        p_reps = int(asgn.get("prescribed_reps", 0) or 0)
        entry = prescribed_by_name.setdefault(
            name,
            {
                "slug": slug,
                "prescribed_sets": 0,
                "prescribed_reps": 0,
                "expected_days": 0,
            },
        )
        entry["prescribed_sets"] += exp_sessions * p_sets
        entry["prescribed_reps"] += exp_sessions * p_sets * p_reps
        entry["expected_days"] = max(entry["expected_days"], min(window_days, exp_sessions))

    grouped: Dict[str, List[dict]] = {}
    slug_by_name: Dict[str, Optional[str]] = {}
    for doc in all_docs:
        name = doc.get("exercise_name") or "Unknown"
        grouped.setdefault(name, []).append(doc)
        if not slug_by_name.get(name) and doc.get("exercise_slug"):
            slug_by_name[name] = doc.get("exercise_slug")

    all_names = list(grouped.keys())
    for p_name in prescribed_by_name:
        if p_name not in grouped:
            all_names.append(p_name)

    if not all_names:
        return []

    summaries: List[ExerciseAnalyticsSummary] = []
    for name in all_names:
        docs = grouped.get(name, [])
        slug = slug_by_name.get(name) or prescribed_by_name.get(name, {}).get("slug")
        norm_slug = str(slug or "").strip().lower()
        ex_orm = exercise_catalog.get(norm_slug) if (exercise_catalog and norm_slug) else None
        if ex_orm is not None:
            is_active = is_exercise_active(ex_orm, norm_slug)
        else:
            is_active = is_exercise_active(None, slug) if slug else True

        accuracies = [
            float(d["average_form_accuracy_pct"])
            for d in docs
            if _has_valid_measured_accuracy(d)
        ]
        measured_acc = round(sum(accuracies) / len(accuracies), 1) if accuracies else None
        avg_ex_acc = measured_acc if measured_acc is not None else 0.0
        best_ex_acc = round(max(accuracies), 1) if accuracies else 0.0

        angles = [
            ang
            for d in docs
            if _has_valid_measured_angle(d) and (ang := _session_peak_angle(d)) is not None
        ]

        total_reps = sum(int(d.get("reps_completed", 0) or 0) for d in docs)
        total_sets = sum(int(d.get("sets_completed", 0) or 0) for d in docs)
        total_duration = sum(int(d.get("duration_seconds", 0) or 0) for d in docs)
        avg_duration = round(total_duration / len(docs)) if docs else 0

        incomplete_count = sum(1 for d in docs if is_session_incomplete(d, assignments_by_id))
        completed_count = len(docs) - incomplete_count

        rx = prescribed_by_name.get(name)
        p_reps = rx["prescribed_reps"] if rx else None
        p_sets = rx["prescribed_sets"] if rx else None
        completion_rate = (
            round((total_reps / p_reps) * 100, 1)
            if p_reps and p_reps > 0
            else None
        )
        unique_days = {
            dt.date()
            for d in docs
            if int(d.get("reps_completed", 0) or 0) > 0 and (dt := _doc_created_at(d)) is not None
        }
        missed = max(0, rx["expected_days"] - len(unique_days)) if rx else 0

        dates = [dt for d in docs if (dt := _doc_created_at(d)) is not None]
        last_performed = max(dates).isoformat() if dates else None

        summaries.append(
            ExerciseAnalyticsSummary(
                exercise_name=name,
                exercise_slug=slug,
                is_active=is_active,
                session_count=len(docs),
                completed_sessions_count=completed_count,
                incomplete_sessions_count=incomplete_count,
                missed_routines_count=missed,
                total_sets=total_sets,
                total_reps=total_reps,
                prescribed_reps_total=p_reps,
                prescribed_sets_total=p_sets,
                completion_rate_pct=completion_rate,
                total_duration_seconds=total_duration,
                avg_duration_seconds=avg_duration,
                avg_form_accuracy_pct=avg_ex_acc,
                measured_form_accuracy_pct=measured_acc,
                best_form_accuracy_pct=best_ex_acc,
                peak_angle_degrees=round(max(angles), 1) if angles else None,
                measured_quality_count=len(accuracies),
                measured_angle_count=len(angles),
                last_performed=last_performed,
            )
        )

    summaries.sort(key=lambda s: (s.is_active, s.session_count, s.total_reps), reverse=True)
    return summaries


def evaluate_patient_review_status(
    period_docs: List[dict],
    assignments: List[dict],
    period_key: str = "weekly",
    window_days: int = 7,
    exercise_catalog: Optional[Dict[str, ExerciseORM]] = None,
) -> Dict[str, Any]:
    assignments_by_id = {str(a["_id"]): a for a in assignments if _is_valid_assignment_doc(a) and a.get("_id")}
    incomplete_count = sum(1 for d in period_docs if is_session_incomplete(d, assignments_by_id))
    (
        prescribed_reps,
        _,
        missed_routines,
        consistency_pct,
        _,
    ) = _compute_missed_and_prescribed(
        period_docs,
        assignments,
        period_key,
        window_days,
        exercise_catalog=exercise_catalog,
    )

    reasons: List[str] = []
    if missed_routines > 0:
        reasons.append(f"{missed_routines} missed scheduled day(s) in period")
    if incomplete_count > 0:
        reasons.append(f"{incomplete_count} incomplete session(s) recorded")
    if prescribed_reps > 0 and len(period_docs) == 0:
        reasons.append("No sessions logged against active prescription in period")
    if any(bool(d.get("compensation_flags")) for d in period_docs):
        reasons.append("Posture/compensation notes recorded during movement")

    return {
        "needs_review": len(reasons) > 0,
        "review_reasons": reasons,
        "incomplete_sessions_count": incomplete_count,
        "missed_routines_count": missed_routines,
        "prescribed_reps_total": prescribed_reps,
        "consistency_pct": consistency_pct,
    }


def summarize_sessions_analytics(
    patient_id: str,
    all_docs: list,
    period: Optional[str] = None,
    assignments: Optional[List[dict]] = None,
    exercise_catalog: Optional[Dict[str, ExerciseORM]] = None,
) -> DetailedProgressResponse:
    period_key, date_range_label, cutoff, window_days = resolve_period_window(period)
    valid_assignments = [a for a in (assignments or []) if _is_valid_assignment_doc(a)]
    assignments_by_id = {str(a["_id"]): a for a in valid_assignments if a.get("_id")}

    period_docs = _filter_sessions_by_cutoff(all_docs, cutoff)
    active_period_docs = [d for d in period_docs if _is_active_catalog_session(d, exercise_catalog)]
    inactive_period_docs = [d for d in period_docs if not _is_active_catalog_session(d, exercise_catalog)]
    session_count = len(active_period_docs)

    (
        prescribed_reps_total,
        prescribed_sets_total,
        missed_routines_count,
        consistency_pct,
        reps_completion_pct,
    ) = _compute_missed_and_prescribed(
        period_docs,
        valid_assignments,
        period_key,
        window_days,
        exercise_catalog=exercise_catalog,
    )

    unavailable_notices: List[str] = []
    if inactive_period_docs:
        unavailable_notices.append(
            f"{len(inactive_period_docs)} historical session(s) from temporarily inactive exercises are preserved in history and excluded from active performance metrics."
        )

    if session_count == 0:
        if prescribed_reps_total > 0 and missed_routines_count > 0:
            unavailable_notices.append(
                f"{missed_routines_count} scheduled day(s) have no logged workout repetitions in this {date_range_label.lower()} window."
            )
        else:
            unavailable_notices.append(f"No active-exercise sessions recorded in {date_range_label.lower()}.")
        unavailable_notices.append("Movement quality and joint-angle metrics are unavailable without recorded repetitions.")

        return DetailedProgressResponse(
            patient_id=patient_id,
            period=period_key,
            date_range_label=date_range_label,
            session_count=0,
            completed_sessions_count=0,
            incomplete_sessions_count=0,
            missed_routines_count=missed_routines_count,
            total_sets_completed=0,
            total_reps_completed=0,
            prescribed_reps_total=prescribed_reps_total,
            prescribed_sets_total=prescribed_sets_total,
            reps_completion_pct=reps_completion_pct,
            consistency_pct=consistency_pct,
            total_duration_seconds=0,
            avg_duration_seconds=0,
            avg_form_accuracy_pct=0.0,
            measured_form_accuracy_pct=None,
            measured_quality_sessions_count=0,
            measured_angle_sessions_count=0,
            peak_angle_degrees=None,
            weekly_adherence_pct=0.0,
            active_streak_days=_compute_streak([d for d in all_docs if int(d.get("reps_completed", 0) or 0) > 0]),
            overall_score=0.0,
            quality_trend=[],
            reps_trend=[],
            exercise_breakdown=build_exercise_breakdown(
                period_docs,
                valid_assignments,
                period=period_key,
                window_days=window_days,
                exercise_catalog=exercise_catalog,
            ),
            recent_sessions=[_doc_to_history_item(doc, assignments_by_id) for doc in period_docs[:10]],
            unavailable_notices=unavailable_notices,
            metrics_availability={
                "movement_quality": "unavailable",
                "peak_angle": "unavailable",
                "prescribed_target": "available" if prescribed_reps_total > 0 else "unavailable",
            },
        )

    accuracies = [
        float(d["average_form_accuracy_pct"])
        for d in active_period_docs
        if _has_valid_measured_accuracy(d)
    ]
    measured_acc = round(sum(accuracies) / len(accuracies), 1) if accuracies else None
    avg_accuracy = measured_acc if measured_acc is not None else 0.0

    angles = [
        ang
        for d in active_period_docs
        if _has_valid_measured_angle(d) and (ang := _session_peak_angle(d)) is not None
    ]
    peak_angle = round(max(angles), 1) if angles else None
    total_reps = sum(int(d.get("reps_completed", 0) or 0) for d in active_period_docs)
    total_sets = sum(int(d.get("sets_completed", 0) or 0) for d in active_period_docs)
    total_duration = sum(int(d.get("duration_seconds", 0) or 0) for d in active_period_docs)
    avg_duration = round(total_duration / session_count) if session_count > 0 else 0

    incomplete_count = sum(1 for d in active_period_docs if is_session_incomplete(d, assignments_by_id))
    completed_count = session_count - incomplete_count

    zero_rep_sessions = sum(1 for d in active_period_docs if int(d.get("reps_completed", 0) or 0) <= 0)
    if len(accuracies) == 0:
        if zero_rep_sessions > 0:
            unavailable_notices.append(
                "Stored sessions with 0 completed repetitions do not provide valid repetition-backed movement quality (marked Unavailable)."
            )
        else:
            unavailable_notices.append("Movement quality scores were not recorded in these sessions (marked Unavailable).")
    elif len(accuracies) < session_count:
        unscored = session_count - len(accuracies)
        unavailable_notices.append(
            f"{unscored} session(s) did not record repetition-backed movement quality and are excluded from quality averages/trends."
        )
    if len(angles) == 0:
        unavailable_notices.append("Peak joint-angle measurements were unavailable for these sessions.")
    if incomplete_count > 0:
        unavailable_notices.append(
            f"{incomplete_count} incomplete/partial session(s) recorded and included separately from full completions."
        )
    if missed_routines_count > 0:
        unavailable_notices.append(
            f"{missed_routines_count} scheduled day(s) without logged repetitions in {date_range_label.lower()}."
        )

    week_ago = datetime.now(timezone.utc) - timedelta(days=7)
    sessions_this_week = sum(
        1 for d in all_docs
        if int(d.get("reps_completed", 0) or 0) > 0 and (dt := _doc_created_at(d)) is not None and dt >= week_ago
    )
    weekly_adherence = min(round((sessions_this_week / 7) * 100, 1), 100.0)

    streak = _compute_streak([d for d in all_docs if int(d.get("reps_completed", 0) or 0) > 0])
    effective_adherence = consistency_pct if consistency_pct is not None else weekly_adherence
    overall_score = round(0.6 * avg_accuracy + 0.4 * effective_adherence, 1)
    overall_score = max(0.0, min(100.0, overall_score))

    trend_docs = list(reversed(active_period_docs[:30]))
    quality_trend: List[AnalyticsTrendPoint] = []
    reps_trend: List[AnalyticsTrendPoint] = []

    for i, doc in enumerate(trend_docs):
        created = _doc_created_at(doc)
        date_str = created.strftime("%Y-%m-%d") if created else f"Session {i + 1}"
        label = f"{doc.get('exercise_name', 'Session')} #{i + 1}"
        if _has_valid_measured_accuracy(doc):
            quality_trend.append(
                AnalyticsTrendPoint(
                    date=date_str,
                    value=round(float(doc["average_form_accuracy_pct"]), 1),
                    label=label,
                )
            )
        reps_trend.append(
            AnalyticsTrendPoint(
                date=date_str,
                value=float(doc.get("reps_completed", 0) or 0),
                label=label,
            )
        )

    return DetailedProgressResponse(
        patient_id=patient_id,
        period=period_key,
        date_range_label=date_range_label,
        session_count=session_count,
        completed_sessions_count=completed_count,
        incomplete_sessions_count=incomplete_count,
        missed_routines_count=missed_routines_count,
        total_sets_completed=total_sets,
        total_reps_completed=total_reps,
        prescribed_reps_total=prescribed_reps_total,
        prescribed_sets_total=prescribed_sets_total,
        reps_completion_pct=reps_completion_pct,
        consistency_pct=consistency_pct,
        total_duration_seconds=total_duration,
        avg_duration_seconds=avg_duration,
        avg_form_accuracy_pct=avg_accuracy,
        measured_form_accuracy_pct=measured_acc,
        measured_quality_sessions_count=len(accuracies),
        measured_angle_sessions_count=len(angles),
        peak_angle_degrees=peak_angle,
        weekly_adherence_pct=weekly_adherence,
        active_streak_days=streak,
        overall_score=overall_score,
        quality_trend=quality_trend,
        reps_trend=reps_trend,
        exercise_breakdown=build_exercise_breakdown(
            period_docs,
            valid_assignments,
            period=period_key,
            window_days=window_days,
            exercise_catalog=exercise_catalog,
        ),
        recent_sessions=[_doc_to_history_item(doc, assignments_by_id) for doc in period_docs[:10]],
        unavailable_notices=unavailable_notices,
        metrics_availability={
            "movement_quality": "measured" if len(accuracies) > 0 else "unavailable",
            "peak_angle": "measured" if len(angles) > 0 else "unavailable",
            "prescribed_target": "available" if prescribed_reps_total > 0 else "unavailable",
        },
    )


async def resolve_patient_user_uuid_and_profile(
    db: AsyncSession,
    patient_id: str,
) -> Tuple[Optional[uuid.UUID], Optional[PatientORM], Optional[UserORM]]:
    """Resolve patient user UUID, PatientORM profile, and UserORM from either user ID or profile ID."""
    uid = parse_uuid(patient_id)
    user_row = await resolve_user_orm(db, patient_id)
    if user_row is not None:
        profile = (
            await db.execute(select(PatientORM).where(PatientORM.user_id == user_row.id))
        ).scalar_one_or_none()
        return user_row.id, profile, user_row

    if uid is not None:
        profile = (
            await db.execute(select(PatientORM).where(PatientORM.id == uid))
        ).scalar_one_or_none()
        if profile is not None:
            user_row = (
                await db.execute(select(UserORM).where(UserORM.id == profile.user_id))
            ).scalar_one_or_none()
            return profile.user_id, profile, user_row

    profile = (
        await db.execute(
            select(PatientORM).where(PatientORM.legacy_mongo_id == str(patient_id).strip().lower())
        )
    ).scalar_one_or_none()
    if profile is not None:
        user_row = (
            await db.execute(select(UserORM).where(UserORM.id == profile.user_id))
        ).scalar_one_or_none()
        return profile.user_id, profile, user_row

    return None, None, None


async def _fetch_patient_sessions_and_assignments(
    db: AsyncSession,
    patient_id: str,
    exercise_filter: Optional[str] = None,
) -> Tuple[List[dict], List[dict], Optional[PatientORM], Optional[UserORM]]:
    patient_uuid, profile, user_row = await resolve_patient_user_uuid_and_profile(db, patient_id)
    if patient_uuid is None:
        return [], [], profile, user_row

    stmt = (
        select(RehabilitationSessionORM)
        .where(RehabilitationSessionORM.patient_user_id == patient_uuid)
        .order_by(RehabilitationSessionORM.created_at.desc())
    )
    if exercise_filter:
        term = escape_like(exercise_filter.strip())
        stmt = stmt.where(RehabilitationSessionORM.exercise_name.ilike(f"%{term}%", escape="\\"))

    session_rows = (await db.execute(stmt.limit(1000))).scalars().all()
    assignment_rows = (
        await db.execute(
            select(ExerciseAssignmentORM)
            .where(ExerciseAssignmentORM.patient_user_id == patient_uuid)
            .order_by(ExerciseAssignmentORM.created_at.desc())
            .limit(100)
        )
    ).scalars().all()

    return (
        [session_orm_to_dict(r) for r in session_rows],
        [assignment_orm_to_dict(r) for r in assignment_rows],
        profile,
        user_row,
    )


async def get_session_history(
    patient_id: str,
    page: int = 1,
    page_size: int = 20,
    exercise_filter: Optional[str] = None,
) -> SessionHistoryResponse:
    """Return paginated session history scoped to the authenticated patient."""
    page = max(1, page)
    page_size = max(1, min(50, page_size))
    offset = (page - 1) * page_size

    async with open_pg_session() as db:
        patient_uuid, _, _ = await resolve_patient_user_uuid_and_profile(db, patient_id)
        if patient_uuid is None:
            return SessionHistoryResponse(
                sessions=[],
                total=0,
                page=page,
                page_size=page_size,
                exercise_filter=exercise_filter,
            )

        conditions = [RehabilitationSessionORM.patient_user_id == patient_uuid]
        if exercise_filter:
            term = escape_like(exercise_filter.strip())
            conditions.append(RehabilitationSessionORM.exercise_name.ilike(f"%{term}%", escape="\\"))

        total = int(
            (await db.execute(select(func.count(RehabilitationSessionORM.id)).where(*conditions))).scalar_one()
            or 0
        )
        rows = (
            await db.execute(
                select(RehabilitationSessionORM)
                .where(*conditions)
                .order_by(RehabilitationSessionORM.created_at.desc())
                .offset(offset)
                .limit(page_size)
            )
        ).scalars().all()

        asgn_rows = (
            await db.execute(
                select(ExerciseAssignmentORM)
                .where(ExerciseAssignmentORM.patient_user_id == patient_uuid)
                .limit(100)
            )
        ).scalars().all()
        assignments_by_id = {str(a.id): assignment_orm_to_dict(a) for a in asgn_rows}

        sessions = [
            _doc_to_history_item(session_orm_to_dict(r), assignments_by_id)
            for r in rows
        ]
        return SessionHistoryResponse(
            sessions=sessions,
            total=total,
            page=page,
            page_size=page_size,
            exercise_filter=exercise_filter,
        )


async def get_exercise_progress(
    patient_id: str,
    exercise_name: Optional[str] = None,
    period: Optional[str] = None,
) -> List[ExerciseAnalyticsSummary]:
    """Return per-exercise performance breakdowns for the authenticated patient."""
    async with open_pg_session() as db:
        all_docs, assignments, _, _ = await _fetch_patient_sessions_and_assignments(
            db, patient_id, exercise_filter=exercise_name
        )
        ex_catalog = await load_exercise_catalog_map(db)
        period_key, _, cutoff, window_days = resolve_period_window(period)
        period_docs = _filter_sessions_by_cutoff(all_docs, cutoff)
        return build_exercise_breakdown(
            period_docs,
            assignments,
            period=period_key,
            window_days=window_days,
            exercise_catalog=ex_catalog,
        )


async def get_detailed_analytics(
    patient_id: str,
    period: Optional[str] = None,
) -> DetailedProgressResponse:
    """Compute the full analytics summary for the authenticated patient."""
    async with open_pg_session() as db:
        all_docs, assignments, _, _ = await _fetch_patient_sessions_and_assignments(db, patient_id)
        ex_catalog = await load_exercise_catalog_map(db)
        return summarize_sessions_analytics(
            patient_id=patient_id,
            all_docs=all_docs,
            period=period,
            assignments=assignments,
            exercise_catalog=ex_catalog,
        )


async def build_patient_report_payload(
    patient_id: str,
    period: Optional[str] = "weekly",
    patient_name: Optional[str] = None,
    condition: Optional[str] = None,
) -> Dict[str, Any]:
    """Assemble strict single-patient dictionary passed to PDF report generation."""
    async with open_pg_session() as db:
        all_docs, assignments, profile, user_row = await _fetch_patient_sessions_and_assignments(
            db, patient_id
        )
        ex_catalog = await load_exercise_catalog_map(db)
        summary = summarize_sessions_analytics(
            patient_id=patient_id,
            all_docs=all_docs,
            period=period or "weekly",
            assignments=assignments,
            exercise_catalog=ex_catalog,
        )

        resolved_name = patient_name or (user_row.full_name or user_row.name if user_row else None)
        resolved_condition = condition or (profile.injury_condition if profile else None)

        return {
            "patient_id": patient_id,
            "patient_name": resolved_name or "Patient",
            "condition": resolved_condition or "Rehabilitation Program",
            "period": summary.period,
            "date_range_label": summary.date_range_label,
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            "completed_sessions_count": summary.completed_sessions_count,
            "incomplete_sessions_count": summary.incomplete_sessions_count,
            "missed_routines_count": summary.missed_routines_count,
            "total_reps_completed": summary.total_reps_completed,
            "prescribed_reps_total": summary.prescribed_reps_total,
            "consistency_pct": summary.consistency_pct,
            "avg_form_accuracy_pct": summary.measured_form_accuracy_pct,
            "peak_angle_degrees": summary.peak_angle_degrees,
            "total_duration_seconds": summary.total_duration_seconds,
            "exercise_breakdown": [ex.model_dump() for ex in summary.exercise_breakdown],
            "sessions": [s.model_dump() for s in summary.recent_sessions],
            "unavailable_notices": summary.unavailable_notices,
        }
