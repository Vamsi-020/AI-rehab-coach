"""Exercise assignment and clinician management service layer (SQLAlchemy 2.x Async PostgreSQL).

Handles:
- Clinician dashboard metrics aggregation
- Assigned patient roster retrieval with kinematic telemetry
- Exercise prescription CRUD operations and clinical verification
- Clinician-patient data isolation and RBAC checks
- Patient self-service routine retrieval — scoped to authenticated user
"""

from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database.pg_helpers import (
    ensure_aware_utc,
    is_legacy_mongo_id,
    is_valid_entity_id,
    open_pg_session,
    parse_uuid,
    resolve_orm_by_id,
    resolve_user_orm,
)
from backend.app.models.exercise_assignment import AssignmentStatus
from backend.app.models.notification import NotificationType
from backend.app.models.sql_models import (
    ExerciseAssignmentORM,
    ExerciseORM,
    NotificationORM,
    PatientORM,
    RehabilitationSessionORM,
    TherapistORM,
    UserORM,
)
from backend.app.schemas.assignment import (
    AssignmentCreateRequest,
    AssignmentResponse,
    AssignmentUpdateRequest,
)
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
    PatientSessionDetailItem,
)
from backend.app.services import notification_service
from backend.app.services.analytics_service import (
    _filter_sessions_by_cutoff,
    _is_active_assignment_for_schedule,
    _performance_label,
    assignment_orm_to_dict,
    build_exercise_breakdown,
    evaluate_patient_review_status,
    load_exercise_catalog_map,
    resolve_period_window,
    session_orm_to_dict,
    summarize_sessions_analytics,
)
from backend.app.services.exercise_service import (
    INACTIVE_EXERCISE_SLUGS,
    find_exercise_orm,
    is_exercise_active,
)
from backend.app.utils.pdf_report import build_patient_progress_pdf


async def _resolve_exercise_orm(db: AsyncSession, exercise_id_or_slug: str) -> ExerciseORM:
    """Find an active exercise in catalog by UUID, legacy ID, or slug."""
    row = await find_exercise_orm(db, exercise_id_or_slug)
    if row is None:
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
    if not is_exercise_active(row, exercise_id_or_slug):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Exercise '{row.name or exercise_id_or_slug}' is currently inactive and cannot be prescribed.",
        )
    return row


def _assignment_orm_to_response(
    asgn: ExerciseAssignmentORM,
    exercise_row: Optional[ExerciseORM] = None,
) -> AssignmentResponse:
    """Format ExerciseAssignmentORM into AssignmentResponse."""
    ex_name = exercise_row.name if exercise_row is not None else asgn.exercise_name
    ex_slug = exercise_row.slug if exercise_row is not None else asgn.exercise_slug
    target_joint = exercise_row.target_joint if exercise_row is not None else asgn.target_joint
    exercise_is_active = is_exercise_active(exercise_row, ex_slug)

    start_date_str = asgn.start_date.isoformat() if isinstance(asgn.start_date, (date, datetime)) else (str(asgn.start_date) if asgn.start_date else None)
    end_date_str = asgn.end_date.isoformat() if isinstance(asgn.end_date, (date, datetime)) else (str(asgn.end_date) if asgn.end_date else None)

    return AssignmentResponse(
        id=str(asgn.id),
        patient_id=str(asgn.patient_user_id),
        therapist_id=str(asgn.therapist_user_id),
        exercise_id=str(asgn.exercise_id),
        exercise_name=ex_name,
        exercise_slug=ex_slug,
        exercise_is_active=exercise_is_active,
        target_joint=target_joint,
        affected_side=str(asgn.affected_side) if asgn.affected_side else None,
        prescribed_sets=int(asgn.prescribed_sets or 3),
        prescribed_reps=int(asgn.prescribed_reps or 10),
        frequency_per_week=int(asgn.frequency_per_week or 5),
        target_rom_degrees=asgn.target_rom_degrees,
        custom_instructions=asgn.custom_instructions,
        start_date=start_date_str,
        end_date=end_date_str,
        status=str(asgn.status or "active"),
        created_at=ensure_aware_utc(asgn.created_at),
        updated_at=ensure_aware_utc(asgn.updated_at),
    )


def _iso_or_none(val: Any) -> Optional[str]:
    if isinstance(val, datetime):
        return ensure_aware_utc(val).isoformat()
    if isinstance(val, date):
        return val.isoformat()
    return str(val) if val else None


def _session_peak_angle(doc: Dict[str, Any]) -> Optional[float]:
    val = doc.get("peak_angle_degrees")
    if val is None:
        fallback = doc.get("max_angle_achieved")
        if fallback is not None and float(fallback) > 0:
            val = fallback
    return round(float(val), 1) if val is not None else None


def _build_patient_roster_item(
    p_row: PatientORM,
    user_row: Optional[UserORM],
    sessions: List[Dict[str, Any]],
    active_asgn_count: int,
) -> PatientRosterItem:
    """Build PatientRosterItem from PostgreSQL patient, user, session, and assignment rows."""
    name = (user_row.full_name or user_row.name or "Patient") if user_row else "Patient"
    email = user_row.email if user_row else None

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

    stage = p_row.protocol_stage or "Phase 1 Recovery"
    if avg_acc > 0 and avg_acc < 75.0:
        status_text = "Needs Form Review"
        status_type = "warning"
    elif comp_rate >= 80.0 and avg_acc >= 85.0:
        if "discharge" in stage.lower() or "week 6" in stage.lower():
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
        id=str(p_row.id),
        patient_id=str(p_row.id),
        user_id=str(p_row.user_id),
        name=name,
        email=email,
        condition=p_row.injury_condition or "Rehabilitation Protocol",
        stage=stage,
        affected_side=str(p_row.affected_side or "right"),
        assignment_status="Assigned" if p_row.assigned_therapist_user_id else "Unassigned",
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
        baseline_rom_degrees=p_row.baseline_rom_degrees,
        target_rom_degrees=p_row.target_rom_degrees,
        medical_notes=p_row.medical_notes,
    )


async def _resolve_therapist_user_uuid(db: AsyncSession, therapist_id_str: str) -> Optional[uuid.UUID]:
    user = await resolve_user_orm(db, therapist_id_str)
    if user is not None:
        return user.id
    t_row = await resolve_orm_by_id(db, TherapistORM, therapist_id_str)
    if t_row is not None:
        return t_row.user_id
    return None


async def _verify_patient_belongs_to_therapist(
    db: AsyncSession,
    therapist_user_id: str,
    patient_id_str: str,
) -> Tuple[PatientORM, uuid.UUID]:
    """Verify patient profile exists and is strictly assigned to the authenticated clinician."""
    if not patient_id_str or not str(patient_id_str).strip() or not is_valid_entity_id(patient_id_str):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid patient identifier.",
        )
    clean_pid = str(patient_id_str).strip()

    patient_row = await resolve_orm_by_id(db, PatientORM, clean_pid)
    if patient_row is None:
        uid = parse_uuid(clean_pid)
        if uid is not None:
            patient_row = (
                await db.execute(select(PatientORM).where(PatientORM.user_id == uid))
            ).scalar_one_or_none()
        elif is_legacy_mongo_id(clean_pid):
            u_row = await resolve_user_orm(db, clean_pid)
            if u_row is not None:
                patient_row = (
                    await db.execute(select(PatientORM).where(PatientORM.user_id == u_row.id))
                ).scalar_one_or_none()

    if patient_row is None:
        u_row = await resolve_user_orm(db, clean_pid)
        if u_row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Patient record '{clean_pid}' not found.",
            )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: Patient profile or clinician assignment is missing.",
        )

    if patient_row.assigned_therapist_user_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: This patient is not assigned to any clinician.",
        )

    therapist_uuid = await _resolve_therapist_user_uuid(db, therapist_user_id)
    if therapist_uuid is None or patient_row.assigned_therapist_user_id != therapist_uuid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: This patient is not assigned to your clinical roster.",
        )

    return patient_row, therapist_uuid


async def _verify_clinician_assignment_access(
    db: AsyncSession,
    therapist_user_id: str,
    asgn: ExerciseAssignmentORM,
    forbidden_detail: str,
) -> Tuple[PatientORM, uuid.UUID]:
    """Verify clinician owns the prescription AND the patient is currently assigned to them."""
    therapist_uuid = await _resolve_therapist_user_uuid(db, therapist_user_id)
    if therapist_uuid is None or asgn.therapist_user_id != therapist_uuid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=forbidden_detail,
        )

    return await _verify_patient_belongs_to_therapist(
        db,
        therapist_user_id,
        str(asgn.patient_user_id),
    )


async def _load_roster_and_recent_sessions(
    db: AsyncSession,
    therapist_user_id: str,
) -> Tuple[List[PatientRosterItem], List[ClinicianRecentSessionItem]]:
    therapist_uuid = await _resolve_therapist_user_uuid(db, therapist_user_id)
    if therapist_uuid is None:
        return [], []

    patient_rows = (
        await db.execute(
            select(PatientORM)
            .where(PatientORM.assigned_therapist_user_id == therapist_uuid)
            .limit(200)
        )
    ).scalars().all()

    roster_items: List[PatientRosterItem] = []
    combined_sessions: List[Tuple[datetime, ClinicianRecentSessionItem]] = []
    ex_catalog = await load_exercise_catalog_map(db)

    for p_row in patient_rows:
        user_row = (
            await db.execute(select(UserORM).where(UserORM.id == p_row.user_id))
        ).scalar_one_or_none()
        if user_row is not None and str(user_row.status or "active").strip().lower() in {"pending", "rejected"}:
            continue

        session_rows = (
            await db.execute(
                select(RehabilitationSessionORM)
                .where(RehabilitationSessionORM.patient_user_id == p_row.user_id)
                .order_by(RehabilitationSessionORM.created_at.desc())
                .limit(100)
            )
        ).scalars().all()
        sessions = [session_orm_to_dict(s) for s in session_rows]

        active_asgn_rows = (
            await db.execute(
                select(ExerciseAssignmentORM).where(
                    ExerciseAssignmentORM.patient_user_id == p_row.user_id,
                    ExerciseAssignmentORM.status == AssignmentStatus.ACTIVE.value,
                )
            )
        ).scalars().all()
        active_asgn_count = sum(
            1
            for a in active_asgn_rows
            if _is_active_assignment_for_schedule(assignment_orm_to_dict(a), exercise_catalog=ex_catalog)
        )

        item = _build_patient_roster_item(p_row, user_row, sessions, active_asgn_count)
        roster_items.append(item)

        for sess in sessions[:10]:
            created_raw = sess.get("created_at") or sess.get("started_at")
            sort_dt = ensure_aware_utc(created_raw) or datetime.min.replace(tzinfo=timezone.utc)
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
    async with open_pg_session() as db:
        roster, _ = await _load_roster_and_recent_sessions(db, therapist_user_id)
        return roster


async def get_clinician_dashboard(therapist_user_id: str) -> ClinicianDashboardResponse:
    """Compute aggregate high-level metrics and return assigned patient roster + recent sessions."""
    async with open_pg_session() as db:
        roster, recent_sessions = await _load_roster_and_recent_sessions(db, therapist_user_id)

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
    async with open_pg_session() as db:
        patient_row, _ = await _verify_patient_belongs_to_therapist(db, therapist_user_id, patient_id)
        user_row = (
            await db.execute(select(UserORM).where(UserORM.id == patient_row.user_id))
        ).scalar_one_or_none()

        session_rows = (
            await db.execute(
                select(RehabilitationSessionORM)
                .where(RehabilitationSessionORM.patient_user_id == patient_row.user_id)
                .order_by(RehabilitationSessionORM.created_at.desc())
                .limit(500)
            )
        ).scalars().all()
        all_sessions = [session_orm_to_dict(s) for s in session_rows]

        assignment_rows = (
            await db.execute(
                select(ExerciseAssignmentORM)
                .where(ExerciseAssignmentORM.patient_user_id == patient_row.user_id)
                .order_by(ExerciseAssignmentORM.created_at.desc())
                .limit(100)
            )
        ).scalars().all()
        all_assignments = [assignment_orm_to_dict(a) for a in assignment_rows]

        ex_ids = {a.exercise_id for a in assignment_rows if a.exercise_id is not None}
        ex_map: Dict[uuid.UUID, ExerciseORM] = {}
        if ex_ids:
            ex_rows = (
                await db.execute(select(ExerciseORM).where(ExerciseORM.id.in_(list(ex_ids))))
            ).scalars().all()
            ex_map = {e.id: e for e in ex_rows}

        prescriptions = [
            _assignment_orm_to_response(a, ex_map.get(a.exercise_id))
            for a in assignment_rows
        ]
        active_asgn_count = sum(
            1 for a in prescriptions
            if a.status == AssignmentStatus.ACTIVE.value and a.exercise_is_active
        )
        roster_item = _build_patient_roster_item(patient_row, user_row, all_sessions, active_asgn_count)

        period_key, date_range_label, cutoff, window_days = resolve_period_window(period)
        period_sessions = (
            _filter_sessions_by_cutoff(all_sessions, cutoff)
            if period_key != "all"
            else all_sessions
        )

        ex_catalog = await load_exercise_catalog_map(db)
        analytics = summarize_sessions_analytics(
            str(patient_row.id),
            all_sessions,
            period=period_key,
            assignments=all_assignments,
            exercise_catalog=ex_catalog,
        )
        review_info = evaluate_patient_review_status(
            period_sessions,
            all_assignments,
            period_key=period_key if period_key != "all" else "weekly",
            window_days=window_days,
            exercise_catalog=ex_catalog,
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
        medical_notes = (patient_row.medical_notes or "").strip()
        if medical_notes:
            feedback_notes.append(
                ClinicianFeedbackNoteItem(
                    id=f"profile-{patient_row.id}",
                    source="profile_note",
                    title="Patient Profile Clinical Note",
                    note=medical_notes,
                    created_at=_iso_or_none(patient_row.updated_at or patient_row.created_at),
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

        notif_rows = (
            await db.execute(
                select(NotificationORM)
                .where(
                    NotificationORM.recipient_user_id == patient_row.user_id,
                    NotificationORM.type == NotificationType.CLINICAL_FEEDBACK.value,
                )
                .order_by(NotificationORM.created_at.desc())
                .limit(20)
            )
        ).scalars().all()
        for n_row in notif_rows:
            feedback_notes.append(
                ClinicianFeedbackNoteItem(
                    id=f"notif-{n_row.id}",
                    source="clinical_feedback",
                    title=n_row.title or "Clinical Feedback",
                    note=n_row.message or "",
                    created_at=_iso_or_none(n_row.created_at),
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

    async with open_pg_session() as db:
        therapist_uuid = await _resolve_therapist_user_uuid(db, therapist_user_id)
        if therapist_uuid is None:
            assigned_patients: List[PatientORM] = []
        else:
            assigned_patients = (
                await db.execute(
                    select(PatientORM)
                    .where(PatientORM.assigned_therapist_user_id == therapist_uuid)
                    .limit(200)
                )
            ).scalars().all()

        ex_catalog = await load_exercise_catalog_map(db)
        all_period_sessions: List[dict] = []
        all_assignments: List[dict] = []
        patient_alerts: List[PatientReviewAlertItem] = []
        active_patients_in_period = 0

        for p_row in assigned_patients:
            u_row = (
                await db.execute(select(UserORM).where(UserORM.id == p_row.user_id))
            ).scalar_one_or_none()
            p_name = (u_row.full_name or u_row.name or "Patient") if u_row else "Patient"

            s_rows = (
                await db.execute(
                    select(RehabilitationSessionORM)
                    .where(RehabilitationSessionORM.patient_user_id == p_row.user_id)
                    .order_by(RehabilitationSessionORM.created_at.desc())
                    .limit(300)
                )
            ).scalars().all()
            p_sessions_raw = [session_orm_to_dict(s) for s in s_rows]

            a_rows = (
                await db.execute(
                    select(ExerciseAssignmentORM)
                    .where(ExerciseAssignmentORM.patient_user_id == p_row.user_id)
                    .order_by(ExerciseAssignmentORM.created_at.desc())
                    .limit(100)
                )
            ).scalars().all()
            p_assignments = [assignment_orm_to_dict(a) for a in a_rows]

            p_period_sessions = _filter_sessions_by_cutoff(p_sessions_raw, cutoff)
            if p_period_sessions:
                active_patients_in_period += 1

            all_period_sessions.extend(p_period_sessions)
            all_assignments.extend(p_assignments)

            analytics = summarize_sessions_analytics(
                str(p_row.id),
                p_sessions_raw,
                period=period_key,
                assignments=p_assignments,
                exercise_catalog=ex_catalog,
            )
            review = evaluate_patient_review_status(
                p_period_sessions,
                p_assignments,
                period_key=period_key,
                window_days=window_days,
                exercise_catalog=ex_catalog,
            )
            last_dt = ensure_aware_utc(p_sessions_raw[0].get("created_at")) if p_sessions_raw else None
            patient_alerts.append(
                PatientReviewAlertItem(
                    patient_id=str(p_row.id),
                    patient_name=p_name,
                    condition=p_row.injury_condition or "Rehabilitation Protocol",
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
                exercise_catalog=ex_catalog,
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
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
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
    clean_note = payload.note.strip()
    if len(clean_note) < 2:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Clinical note must contain at least 2 characters.",
        )

    async with open_pg_session() as db:
        patient_row, _ = await _verify_patient_belongs_to_therapist(db, therapist_user_id, patient_id)
        now = datetime.now(timezone.utc)
        patient_row.medical_notes = clean_note
        patient_row.updated_at = now
        await db.flush()

        notification_sent = False
        if payload.send_notification:
            try:
                created = await notification_service.create_notification(
                    recipient_user_id=str(patient_row.user_id),
                    notification_type=NotificationType.CLINICAL_FEEDBACK,
                    title=f"Clinical Feedback from {therapist_name}",
                    message=clean_note,
                    action_url="#patient-dashboard",
                    event_key=f"note:{patient_row.id}:{now.isoformat()}",
                    session=db,
                )
                notification_sent = created is not None
            except Exception:
                notification_sent = False

        return PatientClinicalNoteResponse(
            patient_id=str(patient_row.id),
            medical_notes=clean_note,
            notification_sent=notification_sent,
            updated_at=now.isoformat(),
        )


async def create_prescription(therapist_user_id: str, payload: AssignmentCreateRequest) -> AssignmentResponse:
    """Prescribe a new exercise routine to an assigned patient."""
    if payload.start_date and payload.end_date and payload.end_date < payload.start_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="End date must be on or after the prescription start date.",
        )

    async with open_pg_session() as db:
        patient_row, therapist_uuid = await _verify_patient_belongs_to_therapist(
            db, therapist_user_id, payload.patient_id
        )
        exercise_row = await _resolve_exercise_orm(db, payload.exercise_id)

        now = datetime.now(timezone.utc)
        affected_side_val = (
            payload.affected_side.value
            if payload.affected_side is not None
            else (str(patient_row.affected_side) if patient_row.affected_side else None)
        )

        asgn = ExerciseAssignmentORM(
            id=uuid.uuid4(),
            patient_user_id=patient_row.user_id,
            therapist_user_id=therapist_uuid,
            exercise_id=exercise_row.id,
            exercise_name=exercise_row.name,
            exercise_slug=exercise_row.slug,
            target_joint=exercise_row.target_joint,
            affected_side=affected_side_val,
            prescribed_sets=payload.prescribed_sets,
            prescribed_reps=payload.prescribed_reps,
            frequency_per_week=payload.frequency_per_week,
            target_rom_degrees=payload.target_rom_degrees,
            custom_instructions=payload.custom_instructions,
            start_date=payload.start_date or date.today(),
            end_date=payload.end_date,
            status=AssignmentStatus.ACTIVE.value,
            created_at=now,
            updated_at=now,
        )
        db.add(asgn)
        await db.flush()
        await db.refresh(asgn)

        try:
            ex_name = exercise_row.name or "Exercise Routine"
            await notification_service.create_notification(
                recipient_user_id=str(patient_row.user_id),
                notification_type=NotificationType.PRESCRIPTION_ASSIGNED,
                title=f"New Exercise Prescribed — {ex_name}",
                message=(
                    f"Your physiotherapist prescribed {ex_name}: "
                    f"{payload.prescribed_sets} sets × {payload.prescribed_reps} reps "
                    f"({payload.frequency_per_week}x/week)."
                ),
                action_url="#exercises",
                event_key=f"rx:{asgn.id}:created",
                session=db,
            )
        except Exception:
            pass

        return _assignment_orm_to_response(asgn, exercise_row)


async def get_prescriptions_for_patient(therapist_user_id: str, patient_id: str) -> List[AssignmentResponse]:
    """Retrieve all exercise prescriptions for a specific assigned patient."""
    async with open_pg_session() as db:
        patient_row, _ = await _verify_patient_belongs_to_therapist(db, therapist_user_id, patient_id)
        rows = (
            await db.execute(
                select(ExerciseAssignmentORM)
                .where(ExerciseAssignmentORM.patient_user_id == patient_row.user_id)
                .order_by(ExerciseAssignmentORM.created_at.desc())
                .limit(100)
            )
        ).scalars().all()

        ex_ids = {r.exercise_id for r in rows if r.exercise_id is not None}
        ex_map: Dict[uuid.UUID, ExerciseORM] = {}
        if ex_ids:
            ex_rows = (
                await db.execute(select(ExerciseORM).where(ExerciseORM.id.in_(list(ex_ids))))
            ).scalars().all()
            ex_map = {e.id: e for e in ex_rows}

        return [_assignment_orm_to_response(r, ex_map.get(r.exercise_id)) for r in rows]


async def get_prescription_by_id(therapist_user_id: str, assignment_id: str) -> AssignmentResponse:
    """Retrieve a single assignment ensuring clinician and patient ownership."""
    if not is_valid_entity_id(assignment_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid assignment ID format.",
        )

    async with open_pg_session() as db:
        asgn = await resolve_orm_by_id(db, ExerciseAssignmentORM, assignment_id)
        if asgn is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Exercise assignment not found.",
            )

        await _verify_clinician_assignment_access(
            db,
            therapist_user_id=therapist_user_id,
            asgn=asgn,
            forbidden_detail="Access forbidden: You are not authorized to view this prescription.",
        )

        ex_row = (
            await db.execute(select(ExerciseORM).where(ExerciseORM.id == asgn.exercise_id))
        ).scalar_one_or_none()
        return _assignment_orm_to_response(asgn, ex_row)


async def update_prescription(
    therapist_user_id: str,
    assignment_id: str,
    payload: AssignmentUpdateRequest,
) -> AssignmentResponse:
    """Update fields of an existing prescription."""
    if not is_valid_entity_id(assignment_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid assignment ID format.",
        )

    async with open_pg_session() as db:
        asgn = await resolve_orm_by_id(db, ExerciseAssignmentORM, assignment_id)
        if asgn is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Exercise assignment not found.",
            )

        await _verify_clinician_assignment_access(
            db,
            therapist_user_id=therapist_user_id,
            asgn=asgn,
            forbidden_detail="Access forbidden: You cannot modify another clinician's prescription.",
        )

        effective_start = payload.start_date if payload.start_date else asgn.start_date
        effective_end = payload.end_date if payload.end_date else asgn.end_date
        if effective_start and effective_end and effective_end < effective_start:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="End date must be on or after the prescription start date.",
            )

        if payload.exercise_id is not None:
            new_ex = await _resolve_exercise_orm(db, payload.exercise_id)
            asgn.exercise_id = new_ex.id
            asgn.exercise_name = new_ex.name
            asgn.exercise_slug = new_ex.slug
            asgn.target_joint = new_ex.target_joint
        if payload.affected_side is not None:
            asgn.affected_side = payload.affected_side.value
        if payload.prescribed_sets is not None:
            asgn.prescribed_sets = payload.prescribed_sets
        if payload.prescribed_reps is not None:
            asgn.prescribed_reps = payload.prescribed_reps
        if payload.frequency_per_week is not None:
            asgn.frequency_per_week = payload.frequency_per_week
        if payload.target_rom_degrees is not None:
            asgn.target_rom_degrees = payload.target_rom_degrees
        if payload.custom_instructions is not None:
            asgn.custom_instructions = payload.custom_instructions
        if payload.start_date is not None:
            asgn.start_date = payload.start_date
        if payload.end_date is not None:
            asgn.end_date = payload.end_date
        if payload.status is not None:
            if payload.status == AssignmentStatus.ACTIVE and payload.exercise_id is None:
                existing_ex = (
                    await db.execute(select(ExerciseORM).where(ExerciseORM.id == asgn.exercise_id))
                ).scalar_one_or_none()
                if not is_exercise_active(existing_ex, asgn.exercise_slug):
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Cannot activate a prescription for a temporarily inactive exercise. Select an active shoulder exercise instead.",
                    )
            asgn.status = payload.status.value

        now = datetime.now(timezone.utc)
        asgn.updated_at = now
        await db.flush()
        await db.refresh(asgn)

        ex_row = (
            await db.execute(select(ExerciseORM).where(ExerciseORM.id == asgn.exercise_id))
        ).scalar_one_or_none()

        try:
            ex_name = (ex_row.name if ex_row else None) or asgn.exercise_name or "Exercise Routine"
            await notification_service.create_notification(
                recipient_user_id=str(asgn.patient_user_id),
                notification_type=NotificationType.PRESCRIPTION_UPDATED,
                title=f"Prescription Updated — {ex_name}",
                message=(
                    f"Your {ex_name} routine was updated "
                    f"({asgn.prescribed_sets} sets × {asgn.prescribed_reps} reps, status: {asgn.status})."
                ),
                action_url="#exercises",
                event_key=f"rx:{asgn.id}:updated:{now.isoformat()}",
                session=db,
            )
        except Exception:
            pass

        return _assignment_orm_to_response(asgn, ex_row)


async def deactivate_prescription(therapist_user_id: str, assignment_id: str) -> AssignmentResponse:
    """Deactivate (pause or mark completed) an existing exercise prescription."""
    return await update_prescription(
        therapist_user_id=therapist_user_id,
        assignment_id=assignment_id,
        payload=AssignmentUpdateRequest(status=AssignmentStatus.COMPLETED),
    )


async def get_my_active_routine(patient_user_id: str) -> List[AssignmentResponse]:
    """Return all active exercise prescriptions for the authenticated patient."""
    async with open_pg_session() as db:
        patient_user = await resolve_user_orm(db, patient_user_id)
        if patient_user is None:
            return []

        rows = (
            await db.execute(
                select(ExerciseAssignmentORM)
                .where(
                    ExerciseAssignmentORM.patient_user_id == patient_user.id,
                    ExerciseAssignmentORM.status == AssignmentStatus.ACTIVE.value,
                )
                .order_by(ExerciseAssignmentORM.created_at.desc())
                .limit(100)
            )
        ).scalars().all()

        ex_ids = {r.exercise_id for r in rows if r.exercise_id is not None}
        ex_map: Dict[uuid.UUID, ExerciseORM] = {}
        if ex_ids:
            ex_rows = (
                await db.execute(select(ExerciseORM).where(ExerciseORM.id.in_(list(ex_ids))))
            ).scalars().all()
            ex_map = {e.id: e for e in ex_rows}

        return [_assignment_orm_to_response(r, ex_map.get(r.exercise_id)) for r in rows]
