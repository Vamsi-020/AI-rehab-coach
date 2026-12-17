"""Exercise assignment and clinician management service layer (Phases 16–17).

Handles:
- Clinician dashboard metrics aggregation
- Assigned patient roster retrieval with kinematic telemetry
- Exercise prescription CRUD operations and clinical verification
- Clinician-patient data isolation and RBAC checks
- Patient self-service routine retrieval (Phase 17) — scoped to authenticated user
"""

from datetime import date, datetime
from typing import Any, Dict, List, Optional
from bson import ObjectId
from fastapi import HTTPException, status

from backend.app.database.collections import Collections
from backend.app.database.connection import db_manager
from backend.app.models.exercise_assignment import AssignmentStatus
from backend.app.models.notification import NotificationType
from backend.app.schemas.assignment import (
    AssignmentCreateRequest,
    AssignmentListResponse,
    AssignmentResponse,
    AssignmentUpdateRequest,
)
from backend.app.schemas.progress import AnalyticsPeriod
from backend.app.schemas.therapist import (
    ClinicianDashboardMetrics,
    ClinicianDashboardResponse,
    ClinicianFeedbackNoteItem,
    ClinicianPeriodAnalyticsResponse,
    ClinicianRecentSessionItem,
    PatientClinicalNoteRequest,
    PatientClinicalNoteResponse,
    PatientDetailProgressResponse,
    PatientProgressSummaryMetrics,
    PatientReviewAlertItem,
    PatientRosterItem,
    PatientRosterResponse,
    PatientSessionDetailItem,
)
from backend.app.services import notification_service
from backend.app.services.exercise_service import INACTIVE_EXERCISE_SLUGS, is_exercise_active
from backend.app.services.analytics_service import (
    _doc_created_at,
    _filter_sessions_by_cutoff,
    _performance_label,
    build_exercise_breakdown,
    evaluate_patient_review_status,
    resolve_period_window,
    summarize_sessions_analytics,
)
from backend.app.utils.pdf_report import build_patient_progress_pdf


def _get_col(name: str):
    """Retrieve collection from db_manager or raise HTTP 503."""
    col = db_manager.get_collection(name)
    if col is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Database collection '{name}' is currently unavailable.",
        )
    return col


async def _resolve_exercise_doc(exercise_id_or_slug: str) -> Dict[str, Any]:
    """Find an active exercise in catalog by ObjectId or slug."""
    col = _get_col(Collections.EXERCISES)
    query: Dict[str, Any] = {"$or": [{"slug": exercise_id_or_slug}, {"slug": str(exercise_id_or_slug or "").strip().lower()}]}
    if ObjectId.is_valid(exercise_id_or_slug):
        query["$or"].append({"_id": ObjectId(exercise_id_or_slug)})

    doc = await col.find_one(query)
    if not doc:
        normalized = str(exercise_id_or_slug or "").strip().lower()
        if normalized in INACTIVE_EXERCISE_SLUGS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Exercise '{exercise_id_or_slug}' is currently inactive and cannot be prescribed.",
            )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Exercise '{exercise_id_or_slug}' not found in exercise catalog.",
        )
    if not is_exercise_active(doc, exercise_id_or_slug):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Exercise '{doc.get('name') or exercise_id_or_slug}' is currently inactive and cannot be prescribed.",
        )
    return doc


def _assignment_doc_to_response(doc: Dict[str, Any], exercise_doc: Optional[Dict[str, Any]] = None) -> AssignmentResponse:
    """Format MongoDB assignment document into AssignmentResponse."""
    ex_name = doc.get("exercise_name")
    ex_slug = doc.get("exercise_slug")
    target_joint = doc.get("target_joint")

    if exercise_doc:
        ex_name = exercise_doc.get("name", ex_name)
        ex_slug = exercise_doc.get("slug", ex_slug)
        target_joint = exercise_doc.get("target_joint", target_joint)
    exercise_is_active = is_exercise_active(exercise_doc, ex_slug)

    start_date_val = doc.get("start_date")
    if isinstance(start_date_val, (date, datetime)):
        start_date_str = start_date_val.isoformat()
    else:
        start_date_str = str(start_date_val) if start_date_val else None

    end_date_val = doc.get("end_date")
    if isinstance(end_date_val, (date, datetime)):
        end_date_str = end_date_val.isoformat()
    else:
        end_date_str = str(end_date_val) if end_date_val else None

    return AssignmentResponse(
        id=str(doc["_id"]),
        patient_id=str(doc["patient_id"]),
        therapist_id=str(doc["therapist_id"]),
        exercise_id=str(doc["exercise_id"]),
        exercise_name=ex_name,
        exercise_slug=ex_slug,
        exercise_is_active=exercise_is_active,
        target_joint=target_joint,
        affected_side=str(doc["affected_side"]) if doc.get("affected_side") else None,
        prescribed_sets=int(doc.get("prescribed_sets", 3)),
        prescribed_reps=int(doc.get("prescribed_reps", 10)),
        frequency_per_week=int(doc.get("frequency_per_week", 5)),
        target_rom_degrees=doc.get("target_rom_degrees"),
        custom_instructions=doc.get("custom_instructions"),
        start_date=start_date_str,
        end_date=end_date_str,
        status=str(doc.get("status", "active")),
        created_at=doc.get("created_at"),
        updated_at=doc.get("updated_at"),
    )


def _patient_id_variants(patient_doc: Dict[str, Any], extra_id: Optional[str] = None) -> List[Any]:
    """Return unique string and ObjectId variants across patients._id and patients.user_id."""
    variants: List[Any] = []
    candidates: List[Any] = [patient_doc.get("_id"), patient_doc.get("user_id"), extra_id]
    for candidate in candidates:
        if candidate is None:
            continue
        if candidate not in variants:
            variants.append(candidate)
        c_str = str(candidate)
        if c_str and c_str not in variants:
            variants.append(c_str)
        if ObjectId.is_valid(c_str):
            c_oid = ObjectId(c_str)
            if c_oid not in variants:
                variants.append(c_oid)
    return variants


def _iso_or_none(val: Any) -> Optional[str]:
    if isinstance(val, datetime):
        return val.isoformat()
    if isinstance(val, date):
        return val.isoformat()
    return str(val) if val else None


def _session_peak_angle(doc: Dict[str, Any]) -> Optional[float]:
    val = doc.get("peak_angle_degrees")
    if val is None:
        val = doc.get("max_angle_achieved")
    return round(float(val), 1) if val is not None else None


def _build_patient_roster_item(
    p_doc: Dict[str, Any],
    user_doc: Optional[Dict[str, Any]],
    sessions: List[Dict[str, Any]],
    active_asgn_count: int,
) -> PatientRosterItem:
    """Build PatientRosterItem from real MongoDB patient, user, session, and assignment docs."""
    p_user_id = p_doc.get("user_id")
    name = (user_doc.get("full_name") or user_doc.get("name") or "Patient") if user_doc else "Patient"
    email = user_doc.get("email") if user_doc else None

    active_sessions = [s for s in sessions if int(s.get("reps_completed", 0) or 0) > 0]
    total_sessions = len(active_sessions)
    total_reps = sum(int(s.get("reps_completed", 0) or 0) for s in active_sessions)
    last_session_at = _iso_or_none(sessions[0].get("created_at") or sessions[0].get("started_at")) if sessions else None

    if active_sessions:
        acc_vals = [
            float(s["average_form_accuracy_pct"])
            for s in active_sessions
            if s.get("average_form_accuracy_pct") is not None
        ]
        avg_acc = round(sum(acc_vals) / len(acc_vals), 1) if acc_vals else 0.0
        comp_rate = min(100.0, round((len(active_sessions) / 12.0) * 100, 1))
    else:
        avg_acc = 0.0
        comp_rate = 0.0

    if avg_acc > 0 and avg_acc < 75.0:
        status_text = "Needs Form Review"
        status_type = "warning"
    elif comp_rate >= 80.0 and avg_acc >= 85.0:
        if "discharge" in p_doc.get("protocol_stage", "").lower() or "week 6" in p_doc.get("protocol_stage", "").lower():
            status_text = "Near Discharge"
        else:
            status_text = "On Track"
        status_type = "success"
    elif sessions:
        status_text = "On Track"
        status_type = "success"
    else:
        status_text = "New Patient"
        status_type = "info"

    return PatientRosterItem(
        id=str(p_doc["_id"]),
        patient_id=str(p_doc["_id"]),
        user_id=str(p_user_id or ""),
        name=name,
        email=email,
        condition=p_doc.get("injury_condition", "Rehabilitation Protocol"),
        stage=p_doc.get("protocol_stage", "Phase 1 Recovery"),
        affected_side=str(p_doc.get("affected_side", "right")),
        assignment_status="Assigned" if p_doc.get("assigned_therapist_id") else "Unassigned",
        compliance=f"{int(comp_rate)}%",
        compliance_rate=comp_rate,
        accuracy=f"{int(avg_acc)}%" if avg_acc > 0 else "--",
        accuracy_score=avg_acc,
        status=status_text,
        statusType=status_type,
        recent_sessions_count=total_sessions,
        active_assignments_count=active_asgn_count,
        total_sessions_count=total_sessions,
        total_reps_completed=total_reps,
        last_session_at=last_session_at,
        baseline_rom_degrees=p_doc.get("baseline_rom_degrees"),
        target_rom_degrees=p_doc.get("target_rom_degrees"),
        medical_notes=p_doc.get("medical_notes"),
    )


async def _get_allowed_therapist_ids(therapist_user_id: str) -> set[str]:
    """Return the set of valid therapist identifiers (users._id and therapists._id)."""
    allowed = {therapist_user_id}
    therapists_col = _get_col(Collections.THERAPISTS)
    t_filters: List[Dict[str, Any]] = [{"user_id": therapist_user_id}]
    if ObjectId.is_valid(therapist_user_id):
        t_filters.insert(0, {"user_id": ObjectId(therapist_user_id)})
    t_doc = await therapists_col.find_one({"$or": t_filters})
    if t_doc and t_doc.get("_id"):
        allowed.add(str(t_doc["_id"]))
    return allowed


async def _verify_patient_belongs_to_therapist(therapist_user_id: str, patient_id_str: str) -> Dict[str, Any]:
    """Verify that patient profile exists and is strictly assigned to the authenticated clinician.

    Supports patient_id as either patients._id or users._id.
    Never bypasses authorization when a patient profile or therapist assignment is missing.
    """
    if not patient_id_str or not str(patient_id_str).strip() or not ObjectId.is_valid(str(patient_id_str).strip()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid patient identifier.",
        )
    patient_id_str = str(patient_id_str).strip()

    patients_col = _get_col(Collections.PATIENTS)
    users_col = _get_col(Collections.USERS)

    patient_filters: List[Dict[str, Any]] = [{"user_id": patient_id_str}]
    if ObjectId.is_valid(patient_id_str):
        oid = ObjectId(patient_id_str)
        patient_filters.insert(0, {"_id": oid})
        patient_filters.append({"user_id": oid})

    patient_doc = await patients_col.find_one({"$or": patient_filters})

    if not patient_doc:
        user_doc = None
        if ObjectId.is_valid(patient_id_str):
            user_doc = await users_col.find_one({"_id": ObjectId(patient_id_str)}, {"hashed_password": 0})
        if not user_doc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Patient record '{patient_id_str}' not found.",
            )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: Patient profile or clinician assignment is missing.",
        )

    assigned_raw = patient_doc.get("assigned_therapist_id")
    if not assigned_raw:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: This patient is not assigned to any clinician.",
        )

    allowed_therapist_ids = await _get_allowed_therapist_ids(therapist_user_id)
    if str(assigned_raw) not in allowed_therapist_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: This patient is not assigned to your clinical roster.",
        )

    return patient_doc


async def _verify_clinician_assignment_access(
    therapist_user_id: str,
    assignment_doc: Dict[str, Any],
    forbidden_detail: str,
) -> None:
    """Verify clinician owns the prescription AND the patient is currently assigned to them."""
    therapist_id_raw = assignment_doc.get("therapist_id")
    if not therapist_id_raw:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=forbidden_detail,
        )

    allowed_therapist_ids = await _get_allowed_therapist_ids(therapist_user_id)
    if str(therapist_id_raw) not in allowed_therapist_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=forbidden_detail,
        )

    patient_id_raw = assignment_doc.get("patient_id")
    if not patient_id_raw:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: Assignment has no linked patient.",
        )
    await _verify_patient_belongs_to_therapist(therapist_user_id, str(patient_id_raw))



# ---------------------------------------------------------------------------
# Clinician Dashboard & Roster Logic
# ---------------------------------------------------------------------------

async def _load_roster_and_recent_sessions(
    therapist_user_id: str,
) -> tuple[List[PatientRosterItem], List[ClinicianRecentSessionItem]]:
    """Load assigned patients with real metrics plus recent sessions across the roster."""
    patients_col = _get_col(Collections.PATIENTS)
    users_col = _get_col(Collections.USERS)
    sessions_col = _get_col(Collections.REHABILITATION_SESSIONS)
    assignments_col = _get_col(Collections.EXERCISE_ASSIGNMENTS)
    therapists_col = _get_col(Collections.THERAPISTS)

    t_doc = None
    if ObjectId.is_valid(therapist_user_id):
        t_doc = await therapists_col.find_one({"user_id": ObjectId(therapist_user_id)})
    t_id_objs: List[Any] = [ObjectId(therapist_user_id)] if ObjectId.is_valid(therapist_user_id) else []
    if t_doc:
        t_id_objs.append(t_doc["_id"])
        t_id_objs.append(str(t_doc["_id"]))

    query = {"assigned_therapist_id": {"$in": t_id_objs + [therapist_user_id]}}
    patient_docs = await patients_col.find(query).to_list(length=200)

    roster_items: List[PatientRosterItem] = []
    combined_sessions: List[tuple[datetime, ClinicianRecentSessionItem]] = []

    for p_doc in patient_docs:
        p_user_id = p_doc.get("user_id")
        user_doc = await users_col.find_one({"_id": p_user_id}, {"hashed_password": 0}) if p_user_id else None
        p_id_variants = _patient_id_variants(p_doc)

        sessions = await (
            sessions_col.find({"patient_id": {"$in": p_id_variants}})
            .sort("created_at", -1)
            .to_list(length=100)
        )
        active_asgn_count = await assignments_col.count_documents(
            {
                "patient_id": {"$in": p_id_variants},
                "status": AssignmentStatus.ACTIVE.value,
                "exercise_slug": {"$nin": list(INACTIVE_EXERCISE_SLUGS)},
            }
        )

        item = _build_patient_roster_item(p_doc, user_doc, sessions, active_asgn_count)
        roster_items.append(item)

        for sess in sessions[:10]:
            created_raw = sess.get("created_at") or sess.get("started_at")
            sort_dt = created_raw if isinstance(created_raw, datetime) else datetime.min
            raw_acc = sess.get("average_form_accuracy_pct")
            combined_sessions.append(
                (
                    sort_dt,
                    ClinicianRecentSessionItem(
                        id=str(sess["_id"]),
                        patient_id=item.patient_id,
                        patient_name=item.name,
                        exercise_name=sess.get("exercise_name") or "Rehabilitation Exercise",
                        sets_completed=int(sess.get("sets_completed", 0) or 0),
                        reps_completed=int(sess.get("reps_completed", 0) or 0),
                        average_form_accuracy_pct=round(float(raw_acc), 1) if raw_acc is not None else None,
                        peak_angle_degrees=_session_peak_angle(sess),
                        notes=sess.get("notes"),
                        created_at=_iso_or_none(created_raw) or "",
                    ),
                )
            )

    combined_sessions.sort(key=lambda pair: pair[0], reverse=True)
    recent_sessions = [entry for _, entry in combined_sessions[:15]]
    return roster_items, recent_sessions


async def get_clinician_patient_roster(therapist_user_id: str) -> List[PatientRosterItem]:
    """Retrieve all assigned patients with computed compliance and AI kinematic form metrics."""
    roster, _ = await _load_roster_and_recent_sessions(therapist_user_id)
    return roster


async def get_clinician_dashboard(therapist_user_id: str) -> ClinicianDashboardResponse:
    """Compute aggregate high-level metrics and return assigned patient roster + recent sessions."""
    roster, recent_sessions = await _load_roster_and_recent_sessions(therapist_user_id)

    total_patients = len(roster)
    if total_patients > 0:
        avg_comp = round(sum(p.compliance_rate for p in roster) / total_patients, 1)
        alerts_count = sum(1 for p in roster if p.statusType == "warning")
        total_sessions = sum(p.total_sessions_count for p in roster)
        active_prescriptions = sum(p.active_assignments_count for p in roster)
        weekly_review_hrs = round(total_patients * 0.8, 1)
    else:
        avg_comp = 0.0
        alerts_count = 0
        total_sessions = 0
        active_prescriptions = 0
        weekly_review_hrs = 0.0

    metrics = ClinicianDashboardMetrics(
        active_patients_count=total_patients,
        average_compliance_rate=avg_comp,
        kinematic_form_alerts_count=alerts_count,
        weekly_review_hours=weekly_review_hrs,
        total_sessions_count=total_sessions,
        active_prescriptions_count=active_prescriptions,
    )

    return ClinicianDashboardResponse(
        metrics=metrics,
        patients=roster,
        total_patients=total_patients,
        recent_sessions=recent_sessions,
    )


async def get_patient_progress_review(
    therapist_user_id: str,
    patient_id: str,
    period: Optional[str] = None,
) -> PatientDetailProgressResponse:
    """Return full profile, charts, session history, prescriptions, and clinical notes for an assigned patient."""
    patient_doc = await _verify_patient_belongs_to_therapist(therapist_user_id, patient_id)

    users_col = _get_col(Collections.USERS)
    sessions_col = _get_col(Collections.REHABILITATION_SESSIONS)
    assignments_col = _get_col(Collections.EXERCISE_ASSIGNMENTS)
    ex_col = _get_col(Collections.EXERCISES)

    p_user_id = patient_doc.get("user_id")
    user_doc = await users_col.find_one({"_id": p_user_id}, {"hashed_password": 0}) if p_user_id else None
    p_id_variants = _patient_id_variants(patient_doc, patient_id)

    all_sessions = await (
        sessions_col.find({"patient_id": {"$in": p_id_variants}})
        .sort("created_at", -1)
        .to_list(length=500)
    )
    all_assignments = await (
        assignments_col.find({"patient_id": {"$in": p_id_variants}})
        .sort("created_at", -1)
        .to_list(length=100)
    )

    ex_cache: Dict[str, Any] = {}
    prescriptions: List[AssignmentResponse] = []
    for asgn_doc in all_assignments:
        ex_id = str(asgn_doc.get("exercise_id", ""))
        if ex_id not in ex_cache and ObjectId.is_valid(ex_id):
            ex_cache[ex_id] = await ex_col.find_one({"_id": ObjectId(ex_id)})
        prescriptions.append(_assignment_doc_to_response(asgn_doc, ex_cache.get(ex_id)))

    active_asgn_count = sum(
        1 for a in prescriptions
        if a.status == AssignmentStatus.ACTIVE.value and a.exercise_is_active
    )
    roster_item = _build_patient_roster_item(patient_doc, user_doc, all_sessions, active_asgn_count)

    period_key, date_range_label, cutoff, window_days = resolve_period_window(period)
    period_sessions = _filter_sessions_by_cutoff(all_sessions, cutoff) if period_key != "all" else all_sessions

    analytics = summarize_sessions_analytics(
        str(patient_doc["_id"]),
        all_sessions,
        period=period_key,
        assignments=all_assignments,
    )
    review_info = evaluate_patient_review_status(
        period_sessions,
        all_assignments,
        period_key=period_key if period_key != "all" else "weekly",
        window_days=window_days,
    )
    summary = PatientProgressSummaryMetrics(
        session_count=analytics.session_count,
        completed_sessions_count=analytics.completed_sessions_count,
        incomplete_sessions_count=analytics.incomplete_sessions_count,
        missed_routines_count=analytics.missed_routines_count,
        total_reps_completed=analytics.total_reps_completed,
        prescribed_reps_total=analytics.prescribed_reps_total,
        total_sets_completed=analytics.total_sets_completed,
        total_duration_seconds=analytics.total_duration_seconds,
        avg_form_accuracy_pct=analytics.avg_form_accuracy_pct,
        measured_form_accuracy_pct=analytics.measured_form_accuracy_pct,
        peak_angle_degrees=analytics.peak_angle_degrees,
        weekly_adherence_pct=analytics.weekly_adherence_pct,
        consistency_pct=analytics.consistency_pct,
        active_streak_days=analytics.active_streak_days,
        overall_score=analytics.overall_score,
    )

    session_items: List[PatientSessionDetailItem] = []
    for doc in period_sessions:
        raw_acc = doc.get("average_form_accuracy_pct")
        acc = round(float(raw_acc), 1) if raw_acc is not None else None
        created_raw = doc.get("created_at") or doc.get("started_at")
        session_items.append(
            PatientSessionDetailItem(
                id=str(doc["_id"]),
                exercise_name=doc.get("exercise_name") or "Rehabilitation Exercise",
                sets_completed=int(doc.get("sets_completed", 0) or 0),
                reps_completed=int(doc.get("reps_completed", 0) or 0),
                average_form_accuracy_pct=acc,
                peak_angle_degrees=_session_peak_angle(doc),
                duration_seconds=int(doc.get("duration_seconds", 0) or 0),
                compensation_flags=list(doc.get("compensation_flags") or []),
                notes=doc.get("notes"),
                created_at=_iso_or_none(created_raw) or "",
                performance_label=_performance_label(acc) if acc is not None else "Unavailable",
            )
        )

    feedback_notes: List[ClinicianFeedbackNoteItem] = []
    medical_notes = (patient_doc.get("medical_notes") or "").strip()
    if medical_notes:
        feedback_notes.append(
            ClinicianFeedbackNoteItem(
                id=f"profile-{patient_doc['_id']}",
                source="profile_note",
                title="Patient Profile Clinical Note",
                note=medical_notes,
                created_at=_iso_or_none(patient_doc.get("updated_at") or patient_doc.get("created_at")),
            )
        )

    for asgn in prescriptions:
        if asgn.custom_instructions and asgn.custom_instructions.strip():
            feedback_notes.append(
                ClinicianFeedbackNoteItem(
                    id=f"prescription-{asgn.id}",
                    source="prescription",
                    title=f"Prescription Note — {asgn.exercise_name or 'Exercise'}",
                    note=asgn.custom_instructions.strip(),
                    created_at=_iso_or_none(asgn.updated_at or asgn.created_at),
                )
            )

    notif_col = db_manager.get_collection(Collections.NOTIFICATIONS)
    if notif_col is not None and p_user_id is not None:
        notif_docs = await (
            notif_col.find(
                {
                    "recipient_user_id": {"$in": _patient_id_variants(patient_doc)},
                    "type": "clinical_feedback",
                }
            )
            .sort("created_at", -1)
            .to_list(length=20)
        )
        for n_doc in notif_docs:
            feedback_notes.append(
                ClinicianFeedbackNoteItem(
                    id=f"notif-{n_doc['_id']}",
                    source="clinical_feedback",
                    title=n_doc.get("title") or "Clinical Feedback",
                    note=n_doc.get("message") or "",
                    created_at=_iso_or_none(n_doc.get("created_at")),
                )
            )

    return PatientDetailProgressResponse(
        period=period_key,
        date_range_label=date_range_label,
        patient=roster_item,
        summary=summary,
        needs_review=review_info["needs_review"],
        review_reasons=review_info["review_reasons"],
        unavailable_notices=analytics.unavailable_notices,
        quality_trend=analytics.quality_trend,
        reps_trend=analytics.reps_trend,
        exercise_breakdown=analytics.exercise_breakdown,
        sessions=session_items,
        prescriptions=prescriptions,
        feedback_notes=feedback_notes,
    )


async def get_clinician_analytics(
    therapist_user_id: str,
    period: str = "weekly",
) -> ClinicianPeriodAnalyticsResponse:
    """Compute period analytics strictly across patients assigned to the authenticated physiotherapist."""
    period_key, date_range_label, cutoff, window_days = resolve_period_window(
        "weekly" if not period or period == "all" else period
    )
    patients_col = _get_col(Collections.PATIENTS)
    users_col = _get_col(Collections.USERS)
    sessions_col = _get_col(Collections.REHABILITATION_SESSIONS)
    assignments_col = _get_col(Collections.EXERCISE_ASSIGNMENTS)

    allowed_ids = await _get_allowed_therapist_ids(therapist_user_id)
    id_candidates: List[Any] = list(allowed_ids)
    for raw in list(allowed_ids):
        if ObjectId.is_valid(raw):
            oid = ObjectId(raw)
            if oid not in id_candidates:
                id_candidates.append(oid)

    assigned_patients = await patients_col.find(
        {"assigned_therapist_id": {"$in": id_candidates}}
    ).to_list(length=200)

    all_period_sessions: List[dict] = []
    all_assignments: List[dict] = []
    patient_alerts: List[PatientReviewAlertItem] = []
    active_patients_in_period = 0

    for p_doc in assigned_patients:
        p_user_id = p_doc.get("user_id")
        u_doc = await users_col.find_one({"_id": p_user_id}, {"full_name": 1, "name": 1}) if p_user_id else None
        p_name = (u_doc.get("full_name") or u_doc.get("name") or "Patient") if u_doc else "Patient"
        p_variants = _patient_id_variants(p_doc)

        p_sessions_raw = await (
            sessions_col.find({"patient_id": {"$in": p_variants}})
            .sort("created_at", -1)
            .to_list(length=300)
        )
        p_assignments = await (
            assignments_col.find({"patient_id": {"$in": p_variants}})
            .sort("created_at", -1)
            .to_list(length=100)
        )
        p_period_sessions = _filter_sessions_by_cutoff(p_sessions_raw, cutoff)
        if p_period_sessions:
            active_patients_in_period += 1

        all_period_sessions.extend(p_period_sessions)
        all_assignments.extend(p_assignments)

        analytics = summarize_sessions_analytics(
            str(p_doc["_id"]),
            p_sessions_raw,
            period=period_key,
            assignments=p_assignments,
        )
        review = evaluate_patient_review_status(
            p_period_sessions,
            p_assignments,
            period_key=period_key,
            window_days=window_days,
        )
        last_dt = _doc_created_at(p_sessions_raw[0]) if p_sessions_raw else None
        patient_alerts.append(
            PatientReviewAlertItem(
                patient_id=str(p_doc["_id"]),
                patient_name=p_name,
                condition=p_doc.get("injury_condition", "Rehabilitation Protocol"),
                needs_review=review["needs_review"],
                review_reasons=review["review_reasons"],
                completed_sessions_count=analytics.completed_sessions_count,
                incomplete_sessions_count=analytics.incomplete_sessions_count,
                missed_routines_count=analytics.missed_routines_count,
                prescribed_reps_total=analytics.prescribed_reps_total,
                completed_reps_total=analytics.total_reps_completed,
                consistency_pct=analytics.consistency_pct,
                measured_form_accuracy_pct=analytics.measured_form_accuracy_pct,
                last_session_at=last_dt.isoformat() if last_dt else None,
            )
        )

    patient_alerts.sort(
        key=lambda item: (item.needs_review, item.missed_routines_count + item.incomplete_sessions_count),
        reverse=True,
    )

    completed_count = sum(p.completed_sessions_count for p in patient_alerts)
    incomplete_count = sum(p.incomplete_sessions_count for p in patient_alerts)
    total_reps = sum(int(s.get("reps_completed", 0) or 0) for s in all_period_sessions)
    total_duration = sum(int(s.get("duration_seconds", 0) or 0) for s in all_period_sessions)

    return ClinicianPeriodAnalyticsResponse(
        period=period_key,
        date_range_label=date_range_label,
        assigned_patients_count=len(assigned_patients),
        active_patients_in_period=active_patients_in_period,
        patients_needing_review_count=sum(1 for p in patient_alerts if p.needs_review),
        completed_sessions_count=completed_count,
        incomplete_sessions_count=incomplete_count,
        total_reps_completed=total_reps,
        total_duration_seconds=total_duration,
        exercise_breakdown=build_exercise_breakdown(
            all_period_sessions,
            all_assignments,
            period=period_key,
            window_days=window_days,
        ),
        patients_attention=patient_alerts,
    )


async def generate_patient_pdf_report_for_clinician(
    therapist_user_id: str,
    patient_id: str,
    period: str = "weekly",
) -> bytes:
    """Generate a single-patient PDF progress report strictly for an assigned patient."""
    detail = await get_patient_progress_review(
        therapist_user_id=therapist_user_id,
        patient_id=patient_id,
        period=period or "weekly",
    )
    payload = {
        "patient_id": detail.patient.id,
        "patient_name": detail.patient.name,
        "condition": detail.patient.condition,
        "period": detail.period,
        "date_range_label": detail.date_range_label,
        "generated_at": datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),
        "completed_sessions_count": detail.summary.completed_sessions_count,
        "incomplete_sessions_count": detail.summary.incomplete_sessions_count,
        "missed_routines_count": detail.summary.missed_routines_count,
        "total_reps_completed": detail.summary.total_reps_completed,
        "prescribed_reps_total": detail.summary.prescribed_reps_total,
        "consistency_pct": detail.summary.consistency_pct,
        "avg_form_accuracy_pct": detail.summary.measured_form_accuracy_pct,
        "peak_angle_degrees": detail.summary.peak_angle_degrees,
        "total_duration_seconds": detail.summary.total_duration_seconds,
        "exercise_breakdown": [ex.model_dump() for ex in detail.exercise_breakdown],
        "sessions": [
            {
                "created_at": s.created_at,
                "exercise_name": s.exercise_name,
                "sets_completed": s.sets_completed,
                "reps_completed": s.reps_completed,
                "average_form_accuracy_pct": s.average_form_accuracy_pct,
                "peak_angle_degrees": s.peak_angle_degrees,
                "is_incomplete": s.reps_completed <= 0 or s.sets_completed <= 0,
            }
            for s in detail.sessions
        ],
        "unavailable_notices": detail.unavailable_notices,
    }
    return build_patient_progress_pdf(payload)


async def add_patient_clinical_note(
    therapist_user_id: str,
    therapist_name: str,
    patient_id: str,
    payload: PatientClinicalNoteRequest,
) -> PatientClinicalNoteResponse:
    """Update an assigned patient's clinical notes and optionally deliver feedback notification."""
    patient_doc = await _verify_patient_belongs_to_therapist(therapist_user_id, patient_id)
    patients_col = _get_col(Collections.PATIENTS)

    clean_note = payload.note.strip()
    if len(clean_note) < 2:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Clinical note must contain at least 2 characters.",
        )

    now = datetime.utcnow()
    await patients_col.update_one(
        {"_id": patient_doc["_id"]},
        {"$set": {"medical_notes": clean_note, "updated_at": now}},
    )

    notification_sent = False
    p_user_id = patient_doc.get("user_id")
    if payload.send_notification and p_user_id is not None:
        if db_manager.get_collection(Collections.NOTIFICATIONS) is not None:
            created = await notification_service.create_notification(
                recipient_user_id=str(p_user_id),
                notification_type=NotificationType.CLINICAL_FEEDBACK,
                title=f"Clinical Feedback from {therapist_name}",
                message=clean_note,
                action_url="#patient-dashboard",
                event_key=f"note:{patient_doc['_id']}:{now.isoformat()}",
            )
            notification_sent = created is not None

    return PatientClinicalNoteResponse(
        patient_id=str(patient_doc["_id"]),
        medical_notes=clean_note,
        notification_sent=notification_sent,
        updated_at=now.isoformat(),
    )


# ---------------------------------------------------------------------------
# Exercise Prescription CRUD Logic
# ---------------------------------------------------------------------------

async def create_prescription(therapist_user_id: str, payload: AssignmentCreateRequest) -> AssignmentResponse:
    """Prescribe a new exercise routine to an assigned patient."""
    # 1. Verify patient exists and is assigned
    patient_doc = await _verify_patient_belongs_to_therapist(therapist_user_id, payload.patient_id)

    if payload.start_date and payload.end_date and payload.end_date < payload.start_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="End date must be on or after the prescription start date.",
        )

    # 2. Verify exercise exists in catalog
    exercise_doc = await _resolve_exercise_doc(payload.exercise_id)

    # 3. Create assignment record
    col = _get_col(Collections.EXERCISE_ASSIGNMENTS)
    now = datetime.utcnow()

    p_id_val = ObjectId(payload.patient_id) if ObjectId.is_valid(payload.patient_id) else payload.patient_id
    t_id_val = ObjectId(therapist_user_id) if ObjectId.is_valid(therapist_user_id) else therapist_user_id
    affected_side_val = (
        payload.affected_side.value
        if payload.affected_side is not None
        else (str(patient_doc["affected_side"]) if patient_doc.get("affected_side") else None)
    )

    doc = {
        "patient_id": p_id_val,
        "therapist_id": t_id_val,
        "exercise_id": exercise_doc["_id"],
        "exercise_name": exercise_doc.get("name"),
        "exercise_slug": exercise_doc.get("slug"),
        "target_joint": exercise_doc.get("target_joint"),
        "affected_side": affected_side_val,
        "prescribed_sets": payload.prescribed_sets,
        "prescribed_reps": payload.prescribed_reps,
        "frequency_per_week": payload.frequency_per_week,
        "target_rom_degrees": payload.target_rom_degrees,
        "custom_instructions": payload.custom_instructions,
        "start_date": payload.start_date.isoformat() if payload.start_date else date.today().isoformat(),
        "end_date": payload.end_date.isoformat() if payload.end_date else None,
        "status": AssignmentStatus.ACTIVE.value,
        "created_at": now,
        "updated_at": now,
    }

    result = await col.insert_one(doc)
    doc["_id"] = result.inserted_id

    try:
        patient_uid = str(patient_doc.get("user_id") or payload.patient_id)
        if db_manager.get_collection(Collections.NOTIFICATIONS) is not None and patient_uid:
            ex_name = exercise_doc.get("name") or "Exercise Routine"
            await notification_service.create_notification(
                recipient_user_id=patient_uid,
                notification_type=NotificationType.PRESCRIPTION_ASSIGNED,
                title=f"New Exercise Prescribed — {ex_name}",
                message=(
                    f"Your physiotherapist prescribed {ex_name}: "
                    f"{payload.prescribed_sets} sets × {payload.prescribed_reps} reps "
                    f"({payload.frequency_per_week}x/week)."
                ),
                action_url="#exercises",
                event_key=f"rx:{doc['_id']}:created",
            )
    except Exception:
        pass

    return _assignment_doc_to_response(doc, exercise_doc)


async def get_prescriptions_for_patient(therapist_user_id: str, patient_id: str) -> List[AssignmentResponse]:
    """Retrieve all exercise prescriptions for a specific assigned patient."""
    patient_doc = await _verify_patient_belongs_to_therapist(therapist_user_id, patient_id)

    col = _get_col(Collections.EXERCISE_ASSIGNMENTS)
    p_query = {"patient_id": {"$in": _patient_id_variants(patient_doc, patient_id)}}

    docs = await col.find(p_query).sort("created_at", -1).to_list(length=100)

    ex_col = _get_col(Collections.EXERCISES)
    ex_cache: Dict[str, Any] = {}

    responses: List[AssignmentResponse] = []
    for doc in docs:
        ex_id = str(doc.get("exercise_id"))
        if ex_id not in ex_cache and ObjectId.is_valid(ex_id):
            ex_cache[ex_id] = await ex_col.find_one({"_id": ObjectId(ex_id)})
        responses.append(_assignment_doc_to_response(doc, ex_cache.get(ex_id)))

    return responses


async def get_prescription_by_id(therapist_user_id: str, assignment_id: str) -> AssignmentResponse:
    """Retrieve a single assignment ensuring clinician and patient ownership."""
    if not ObjectId.is_valid(assignment_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid assignment ID format.",
        )

    col = _get_col(Collections.EXERCISE_ASSIGNMENTS)
    doc = await col.find_one({"_id": ObjectId(assignment_id)})
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Exercise assignment not found.",
        )

    await _verify_clinician_assignment_access(
        therapist_user_id=therapist_user_id,
        assignment_doc=doc,
        forbidden_detail="Access forbidden: You are not authorized to view this prescription.",
    )

    ex_col = _get_col(Collections.EXERCISES)
    ex_doc = await ex_col.find_one({"_id": doc["exercise_id"]}) if ObjectId.is_valid(str(doc.get("exercise_id"))) else None
    return _assignment_doc_to_response(doc, ex_doc)


async def update_prescription(
    therapist_user_id: str,
    assignment_id: str,
    payload: AssignmentUpdateRequest,
) -> AssignmentResponse:
    """Update fields of an existing prescription."""
    if not ObjectId.is_valid(assignment_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid assignment ID format.",
        )

    col = _get_col(Collections.EXERCISE_ASSIGNMENTS)
    doc = await col.find_one({"_id": ObjectId(assignment_id)})
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Exercise assignment not found.",
        )

    await _verify_clinician_assignment_access(
        therapist_user_id=therapist_user_id,
        assignment_doc=doc,
        forbidden_detail="Access forbidden: You cannot modify another clinician's prescription.",
    )

    effective_start = payload.start_date.isoformat() if payload.start_date else doc.get("start_date")
    effective_end = payload.end_date.isoformat() if payload.end_date else doc.get("end_date")
    if effective_start and effective_end and str(effective_end) < str(effective_start):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="End date must be on or after the prescription start date.",
        )

    update_fields: Dict[str, Any] = {"updated_at": datetime.utcnow()}
    if payload.exercise_id is not None:
        new_exercise_doc = await _resolve_exercise_doc(payload.exercise_id)
        update_fields["exercise_id"] = new_exercise_doc["_id"]
        update_fields["exercise_name"] = new_exercise_doc.get("name")
        update_fields["exercise_slug"] = new_exercise_doc.get("slug")
        update_fields["target_joint"] = new_exercise_doc.get("target_joint")
    if payload.affected_side is not None:
        update_fields["affected_side"] = payload.affected_side.value
    if payload.prescribed_sets is not None:
        update_fields["prescribed_sets"] = payload.prescribed_sets
    if payload.prescribed_reps is not None:
        update_fields["prescribed_reps"] = payload.prescribed_reps
    if payload.frequency_per_week is not None:
        update_fields["frequency_per_week"] = payload.frequency_per_week
    if payload.target_rom_degrees is not None:
        update_fields["target_rom_degrees"] = payload.target_rom_degrees
    if payload.custom_instructions is not None:
        update_fields["custom_instructions"] = payload.custom_instructions
    if payload.start_date is not None:
        update_fields["start_date"] = payload.start_date.isoformat()
    if payload.end_date is not None:
        update_fields["end_date"] = payload.end_date.isoformat()
    if payload.status is not None:
        if payload.status == AssignmentStatus.ACTIVE and payload.exercise_id is None:
            ex_col = _get_col(Collections.EXERCISES)
            existing_ex = (
                await ex_col.find_one({"_id": doc["exercise_id"]})
                if ObjectId.is_valid(str(doc.get("exercise_id")))
                else None
            )
            if not is_exercise_active(existing_ex, doc.get("exercise_slug")):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot activate a prescription for a temporarily inactive exercise. Select an active shoulder exercise instead.",
                )
        update_fields["status"] = payload.status.value

    await col.update_one({"_id": ObjectId(assignment_id)}, {"$set": update_fields})
    updated_doc = await col.find_one({"_id": ObjectId(assignment_id)})

    ex_col = _get_col(Collections.EXERCISES)
    ex_doc = await ex_col.find_one({"_id": updated_doc["exercise_id"]}) if ObjectId.is_valid(str(updated_doc.get("exercise_id"))) else None

    try:
        if db_manager.get_collection(Collections.NOTIFICATIONS) is not None:
            raw_pid = updated_doc.get("patient_id")
            patient_uid = str(raw_pid) if raw_pid is not None else ""
            patients_col = db_manager.get_collection(Collections.PATIENTS)
            if patients_col is not None and raw_pid is not None:
                p_doc = await patients_col.find_one({"$or": [{"_id": raw_pid}, {"user_id": raw_pid}]})
                if p_doc and p_doc.get("user_id"):
                    patient_uid = str(p_doc["user_id"])
            if patient_uid:
                ex_name = (ex_doc.get("name") if ex_doc else None) or updated_doc.get("exercise_name") or "Exercise Routine"
                status_val = str(updated_doc.get("status", "active"))
                stamp = update_fields["updated_at"].isoformat()
                await notification_service.create_notification(
                    recipient_user_id=patient_uid,
                    notification_type=NotificationType.PRESCRIPTION_UPDATED,
                    title=f"Prescription Updated — {ex_name}",
                    message=(
                        f"Your {ex_name} routine was updated "
                        f"({updated_doc.get('prescribed_sets')} sets × {updated_doc.get('prescribed_reps')} reps, status: {status_val})."
                    ),
                    action_url="#exercises",
                    event_key=f"rx:{assignment_id}:updated:{stamp}",
                )
    except Exception:
        pass

    return _assignment_doc_to_response(updated_doc, ex_doc)


async def deactivate_prescription(therapist_user_id: str, assignment_id: str) -> AssignmentResponse:
    """Deactivate (pause or mark completed) an existing exercise prescription."""
    return await update_prescription(
        therapist_user_id=therapist_user_id,
        assignment_id=assignment_id,
        payload=AssignmentUpdateRequest(status=AssignmentStatus.COMPLETED),
    )


# ---------------------------------------------------------------------------
# Phase 17 — Patient Self-Service Routine Retrieval
# ---------------------------------------------------------------------------

async def get_my_active_routine(patient_user_id: str) -> List[AssignmentResponse]:
    """Return all active exercise prescriptions for the authenticated patient.

    This function is patient-only and is scoped exclusively to the JWT-authenticated
    user's ID. No client-supplied patient_id is accepted — data isolation is enforced
    at the service layer.

    Args:
        patient_user_id: The authenticated patient's user ID, extracted from the JWT.

    Returns:
        List of AssignmentResponse objects for each active prescription.
    """
    col = _get_col(Collections.EXERCISE_ASSIGNMENTS)
    ex_col = _get_col(Collections.EXERCISES)
    patients_col = _get_col(Collections.PATIENTS)

    # Build a broad query to match patient_id stored as ObjectId or string
    # Supports both authenticated users._id and patient profile patients._id
    id_variants: list = [patient_user_id]
    if ObjectId.is_valid(patient_user_id):
        id_variants.append(ObjectId(patient_user_id))

    # Resolve patient profile from patients collection using authenticated user_id
    p_filter = [{"user_id": patient_user_id}]
    if ObjectId.is_valid(patient_user_id):
        p_filter.append({"user_id": ObjectId(patient_user_id)})
    patient_doc = await patients_col.find_one({"$or": p_filter})
    if patient_doc and "_id" in patient_doc:
        p_doc_id = patient_doc["_id"]
        if p_doc_id not in id_variants:
            id_variants.append(p_doc_id)
        p_doc_id_str = str(p_doc_id)
        if p_doc_id_str not in id_variants:
            id_variants.append(p_doc_id_str)

    query = {
        "patient_id": {"$in": id_variants},
        "status": AssignmentStatus.ACTIVE.value,
    }

    cursor = col.find(query).sort("created_at", -1)
    docs = await cursor.to_list(length=100)

    ex_cache: Dict[str, Any] = {}
    responses: List[AssignmentResponse] = []

    for doc in docs:
        ex_id = str(doc.get("exercise_id", ""))
        if ex_id not in ex_cache and ObjectId.is_valid(ex_id):
            ex_cache[ex_id] = await ex_col.find_one({"_id": ObjectId(ex_id)})
        responses.append(_assignment_doc_to_response(doc, ex_cache.get(ex_id)))

    return responses

