"""Phase 11 & Phase 15 — Rehabilitation Analytics Service.

Computes real MongoDB-backed analytics across reporting periods (daily, weekly, monthly, all):
- Completed vs. incomplete sessions and missed scheduled routines (neutral framing)
- Prescribed vs. completed repetitions & sets
- Per-exercise performance breakdowns preserving active and historical exercises
- Measured vs. unavailable metric distinction (never fabricates zero or 90% scores)
- Patient ownership scoping and single-patient PDF report assembly

Disclaimers:
- Metrics are application-defined performance indicators derived from stored records.
- They do NOT constitute medical diagnoses or clinical recovery scores.
"""

from datetime import date, datetime, timedelta
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

from bson import ObjectId
from fastapi import HTTPException, status

from backend.app.database.collections import Collections
from backend.app.database.connection import db_manager
from backend.app.models.exercise_assignment import AssignmentStatus
from backend.app.schemas.progress import (
    AnalyticsTrendPoint,
    DetailedProgressResponse,
    ExerciseAnalyticsSummary,
    SessionHistoryItem,
    SessionHistoryResponse,
)
from backend.app.services.exercise_service import INACTIVE_EXERCISE_SLUGS, is_exercise_active


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _require_sessions_collection():
    """Return the rehabilitation_sessions collection or raise HTTP 503."""
    col = db_manager.get_collection(Collections.REHABILITATION_SESSIONS)
    if col is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is currently unavailable. Please try again later.",
        )
    return col


def resolve_period_window(
    period: Optional[str],
    now: Optional[datetime] = None,
) -> Tuple[str, str, Optional[datetime], int]:
    """Return normalized (period_key, date_range_label, cutoff_dt, window_days)."""
    ref = now or datetime.utcnow()
    raw = str(period.value if hasattr(period, "value") else (period or "all")).strip().lower()
    if raw == "daily":
        return ("daily", "Last 24 Hours", ref - timedelta(days=1), 1)
    if raw == "weekly":
        return ("weekly", "Last 7 Days", ref - timedelta(days=7), 7)
    if raw == "monthly":
        return ("monthly", "Last 30 Days", ref - timedelta(days=30), 30)
    return ("all", "All Time", None, 7)


def _performance_label(accuracy: float) -> str:
    """Return a plain-language performance label from a form-accuracy percentage."""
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
        return val
    if isinstance(val, str):
        try:
            return datetime.fromisoformat(val.replace("Z", "+00:00")).replace(tzinfo=None)
        except ValueError:
            return None
    return None


def _has_valid_measured_accuracy(doc: dict) -> bool:
    """Measured form quality requires both a non-null score and at least 1 recorded repetition."""
    return (
        doc.get("average_form_accuracy_pct") is not None
        and int(doc.get("reps_completed", 0) or 0) > 0
    )


def _has_valid_measured_angle(doc: dict) -> bool:
    """Measured peak joint angle requires a recorded value and at least 1 recorded repetition."""
    return (
        _session_peak_angle(doc) is not None
        and int(doc.get("reps_completed", 0) or 0) > 0
    )


def _is_active_catalog_session(doc: dict) -> bool:
    """Return False when a historical session belongs to a deactivated exercise slug."""
    slug = str(doc.get("exercise_slug") or "").strip().lower()
    if slug and slug in INACTIVE_EXERCISE_SLUGS:
        return False
    return True


def _session_peak_angle(doc: dict) -> Optional[float]:
    val = doc.get("peak_angle_degrees")
    if val is None:
        val = doc.get("max_angle_achieved")
    return round(float(val), 1) if val is not None else None


def is_session_incomplete(
    doc: dict,
    assignments_by_id: Optional[Dict[str, dict]] = None,
) -> bool:
    """Identify incomplete or partial sessions neutrally from stored session & prescription fields."""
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
    filtered: List[dict] = []
    for doc in docs:
        dt = _doc_created_at(doc)
        if dt is not None and dt >= cutoff:
            filtered.append(doc)
    return filtered


def _is_valid_assignment_doc(doc: Any) -> bool:
    return isinstance(doc, dict) and (
        "prescribed_reps" in doc or "prescribed_sets" in doc
    )


def _is_active_assignment_for_schedule(asgn: dict, cutoff_date: Optional[date] = None) -> bool:
    if not _is_valid_assignment_doc(asgn):
        return False
    status_val = str(asgn.get("status", AssignmentStatus.ACTIVE.value)).strip().lower()
    if status_val != AssignmentStatus.ACTIVE.value:
        return False
    slug = str(asgn.get("exercise_slug") or "").strip().lower()
    if slug in INACTIVE_EXERCISE_SLUGS:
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
    """Compute scheduled sessions/days inside the window, clipped to assignment start/end dates."""
    freq = max(1, min(7, int(asgn.get("frequency_per_week", 5) or 5)))
    today = datetime.utcnow().date()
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
    # Monthly (30 days) scaled by active elapsed days
    return max(1, min(active_span_days, round((freq / 7.0) * active_span_days)))


def _compute_missed_and_prescribed(
    period_docs: List[dict],
    assignments: List[dict],
    period_key: str,
    window_days: int,
) -> Tuple[int, int, int, Optional[float], Optional[float]]:
    """Return (prescribed_reps_total, prescribed_sets_total, missed_routines_count, consistency_pct, reps_completion_pct)."""
    cutoff_date = datetime.utcnow().date() - timedelta(days=window_days) if period_key != "all" else None
    active_schedules = [a for a in assignments if _is_active_assignment_for_schedule(a, cutoff_date)]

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

    active_docs = [d for d in period_docs if _is_active_catalog_session(d)]
    # Only sessions where at least 1 repetition was performed count toward active workout days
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
    """Convert a raw MongoDB session document to a SessionHistoryItem."""
    has_measured = _has_valid_measured_accuracy(doc)
    measured_acc = round(float(doc["average_form_accuracy_pct"]), 1) if has_measured else None
    accuracy = measured_acc if measured_acc is not None else 0.0
    created_at = _doc_created_at(doc) or datetime.utcnow()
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
    """Count consecutive calendar days (UTC) that have at least one session."""
    if not docs:
        return 0
    session_dates = sorted(
        {dt.date() for d in docs if (dt := _doc_created_at(d)) is not None},
        reverse=True,
    )
    today = datetime.utcnow().date()
    streak = 0
    expected = today
    for dt in session_dates:
        if dt == expected:
            streak += 1
            expected = expected - timedelta(days=1)
        elif dt < expected:
            break
    return streak


async def _resolve_patient_id_variants_and_profile(
    patient_user_id: str,
) -> Tuple[List[Any], Optional[dict]]:
    """Safely resolve both string/ObjectId variants across users._id and patients._id."""
    variants: List[Any] = [patient_user_id]
    if ObjectId.is_valid(patient_user_id):
        variants.append(ObjectId(patient_user_id))

    patient_doc: Optional[dict] = None
    patients_col = db_manager.get_collection(Collections.PATIENTS)
    if patients_col is not None and hasattr(patients_col, "find_one"):
        try:
            p_filters: List[Dict[str, Any]] = [{"user_id": patient_user_id}]
            if ObjectId.is_valid(patient_user_id):
                oid = ObjectId(patient_user_id)
                p_filters.append({"user_id": oid})
                p_filters.append({"_id": oid})
            candidate = await patients_col.find_one({"$or": p_filters})
            if isinstance(candidate, dict) and ("user_id" in candidate or "assigned_therapist_id" in candidate):
                patient_doc = candidate
                for key in ("_id", "user_id"):
                    val = candidate.get(key)
                    if val is not None:
                        if val not in variants:
                            variants.append(val)
                        val_str = str(val)
                        if val_str not in variants:
                            variants.append(val_str)
                        if ObjectId.is_valid(val_str) and ObjectId(val_str) not in variants:
                            variants.append(ObjectId(val_str))
        except Exception:
            patient_doc = None
    return variants, patient_doc


async def _fetch_patient_assignments(id_variants: List[Any]) -> List[dict]:
    """Safely fetch assignments scoped strictly to the resolved patient ID variants."""
    assignments_col = db_manager.get_collection(Collections.EXERCISE_ASSIGNMENTS)
    if assignments_col is None:
        return []
    try:
        cursor = assignments_col.find({"patient_id": {"$in": id_variants}})
        if hasattr(cursor, "sort"):
            cursor = cursor.sort("created_at", -1)
        raw_docs = await cursor.to_list(length=100)
        return [d for d in (raw_docs or []) if _is_valid_assignment_doc(d)]
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Public aggregation helpers (reused by patient, clinician, and PDF report flows)
# ---------------------------------------------------------------------------

def build_exercise_breakdown(
    all_docs: list,
    assignments: Optional[List[dict]] = None,
    period: str = "all",
    window_days: int = 7,
) -> List[ExerciseAnalyticsSummary]:
    """Compute per-exercise summaries from session & prescription docs sorted newest-first."""
    assignments = [a for a in (assignments or []) if _is_valid_assignment_doc(a)]
    assignments_by_id = {str(a["_id"]): a for a in assignments if a.get("_id")}

    # Group prescribed volume by exercise_name / slug
    prescribed_by_name: Dict[str, Dict[str, Any]] = {}
    for asgn in assignments:
        if not _is_active_assignment_for_schedule(asgn):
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
) -> Dict[str, Any]:
    """Determine neutrally whether an assigned patient may need a physiotherapist progress review."""
    assignments_by_id = {str(a["_id"]): a for a in assignments if _is_valid_assignment_doc(a) and a.get("_id")}
    incomplete_count = sum(1 for d in period_docs if is_session_incomplete(d, assignments_by_id))
    (
        prescribed_reps,
        _,
        missed_routines,
        consistency_pct,
        _,
    ) = _compute_missed_and_prescribed(period_docs, assignments, period_key, window_days)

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
) -> DetailedProgressResponse:
    """Compute aggregated progress analytics and chart series from stored session docs."""
    period_key, date_range_label, cutoff, window_days = resolve_period_window(period)
    valid_assignments = [a for a in (assignments or []) if _is_valid_assignment_doc(a)]
    assignments_by_id = {str(a["_id"]): a for a in valid_assignments if a.get("_id")}

    period_docs = _filter_sessions_by_cutoff(all_docs, cutoff)
    active_period_docs = [d for d in period_docs if _is_active_catalog_session(d)]
    inactive_period_docs = [d for d in period_docs if not _is_active_catalog_session(d)]
    session_count = len(active_period_docs)

    (
        prescribed_reps_total,
        prescribed_sets_total,
        missed_routines_count,
        consistency_pct,
        reps_completion_pct,
    ) = _compute_missed_and_prescribed(period_docs, valid_assignments, period_key, window_days)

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

    week_ago = datetime.utcnow() - timedelta(days=7)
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
        ),
        recent_sessions=[_doc_to_history_item(doc, assignments_by_id) for doc in period_docs[:10]],
        unavailable_notices=unavailable_notices,
        metrics_availability={
            "movement_quality": "measured" if len(accuracies) > 0 else "unavailable",
            "peak_angle": "measured" if len(angles) > 0 else "unavailable",
            "prescribed_target": "available" if prescribed_reps_total > 0 else "unavailable",
        },
    )


# ---------------------------------------------------------------------------
# Public service endpoints
# ---------------------------------------------------------------------------

async def get_session_history(
    patient_id: str,
    page: int = 1,
    page_size: int = 20,
    exercise_filter: Optional[str] = None,
) -> SessionHistoryResponse:
    """Return paginated session history scoped to the authenticated patient."""
    collection = _require_sessions_collection()
    id_variants, _ = await _resolve_patient_id_variants_and_profile(patient_id)
    assignments = await _fetch_patient_assignments(id_variants)
    assignments_by_id = {str(a["_id"]): a for a in assignments if a.get("_id")}

    page = max(1, page)
    page_size = max(1, min(50, page_size))
    skip = (page - 1) * page_size

    id_query: Any = patient_id if len(id_variants) <= 2 else {"$in": id_variants}
    query: dict = {"patient_id": id_query if isinstance(id_query, dict) else {"$in": id_variants}}
    if exercise_filter:
        query["exercise_name"] = {"$regex": re.escape(exercise_filter.strip()), "$options": "i"}

    total = await collection.count_documents(query)

    cursor = collection.find(query).sort("created_at", -1).skip(skip).limit(page_size)
    docs = await cursor.to_list(length=page_size)

    sessions = [_doc_to_history_item(doc, assignments_by_id) for doc in docs]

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
    collection = _require_sessions_collection()
    id_variants, _ = await _resolve_patient_id_variants_and_profile(patient_id)
    assignments = await _fetch_patient_assignments(id_variants)

    query: dict = {"patient_id": {"$in": id_variants}}
    if exercise_name:
        query["exercise_name"] = {"$regex": re.escape(exercise_name.strip()), "$options": "i"}

    cursor = collection.find(query).sort("created_at", -1)
    all_docs = await cursor.to_list(length=1000)

    period_key, _, cutoff, window_days = resolve_period_window(period)
    period_docs = _filter_sessions_by_cutoff(all_docs, cutoff)
    return build_exercise_breakdown(
        period_docs,
        assignments,
        period=period_key,
        window_days=window_days,
    )


async def get_detailed_analytics(
    patient_id: str,
    period: Optional[str] = None,
) -> DetailedProgressResponse:
    """Compute the full analytics summary for the authenticated patient."""
    collection = _require_sessions_collection()
    id_variants, _ = await _resolve_patient_id_variants_and_profile(patient_id)
    assignments = await _fetch_patient_assignments(id_variants)

    cursor = collection.find({"patient_id": {"$in": id_variants}}).sort("created_at", -1)
    all_docs = await cursor.to_list(length=1000)
    return summarize_sessions_analytics(
        patient_id=patient_id,
        all_docs=all_docs,
        period=period,
        assignments=assignments,
    )


async def build_patient_report_payload(
    patient_id: str,
    period: Optional[str] = "weekly",
    patient_name: Optional[str] = None,
    condition: Optional[str] = None,
) -> Dict[str, Any]:
    """Assemble strict single-patient dictionary passed to PDF report generation."""
    summary = await get_detailed_analytics(patient_id=patient_id, period=period or "weekly")
    _, patient_doc = await _resolve_patient_id_variants_and_profile(patient_id)

    resolved_name = patient_name
    if not resolved_name:
        users_col = db_manager.get_collection(Collections.USERS)
        if users_col is not None and ObjectId.is_valid(patient_id):
            u_doc = await users_col.find_one({"_id": ObjectId(patient_id)}, {"full_name": 1, "name": 1})
            if isinstance(u_doc, dict):
                resolved_name = u_doc.get("full_name") or u_doc.get("name")

    resolved_condition = condition or (
        patient_doc.get("injury_condition") if isinstance(patient_doc, dict) else None
    )

    return {
        "patient_id": patient_id,
        "patient_name": resolved_name or "Patient",
        "condition": resolved_condition or "Rehabilitation Program",
        "period": summary.period,
        "date_range_label": summary.date_range_label,
        "generated_at": datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),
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
