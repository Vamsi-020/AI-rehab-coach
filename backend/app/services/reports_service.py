"""Advanced Reports & Exports service layer (SQLAlchemy 2.x Async PostgreSQL).

Computes strictly real PostgreSQL reports across Admin, Physiotherapist, and Patient roles,
enforces server-side RBAC and patient ownership, and builds CSV, XLSX, and PDF exports.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select

from backend.app.database.pg_helpers import (
    ensure_aware_utc,
    open_pg_session,
    parse_uuid,
    resolve_user_orm,
)
from backend.app.models.appointment import AppointmentStatus, BLOCKING_APPOINTMENT_STATUSES
from backend.app.models.billing import InvoiceStatus
from backend.app.models.exercise_assignment import AssignmentStatus
from backend.app.models.sql_models import (
    AppointmentORM,
    ExerciseAssignmentORM,
    ExerciseORM,
    InvoiceORM,
    PatientORM,
    PaymentORM,
    RehabilitationSessionORM,
    TherapistORM,
    UserORM,
)
from backend.app.models.user import UserRole
from backend.app.schemas.appointment import AppointmentStatsResponse, PatientAppointmentResponse
from backend.app.schemas.billing import cents_to_float
from backend.app.schemas.reports import (
    AdminComprehensiveReportResponse,
    AdminExportSection,
    BillingReportSummary,
    ClinicOverviewKpis,
    ExerciseUsageReportItem,
    PatientActivityReportItem,
    PatientAppointmentReportSummary,
    PatientPersonalReportResponse,
    PeriodComparisonPoint,
    PhysioCaseloadReportResponse,
    PhysioPatientReportRow,
    PhysioPeriodTrendPoint,
    PhysioWorkloadReportItem,
    ReportGranularity,
    validate_report_date_range,
)
from backend.app.services import analytics_service, assignment_service, clinic_service, exercise_service
from backend.app.services.analytics_service import session_orm_to_dict
from backend.app.services.appointment_service import _orm_to_patient_response
from backend.app.utils.exporters import build_csv_bytes, build_xlsx_bytes
from backend.app.utils.pdf_report import build_admin_clinic_report_pdf, build_patient_progress_pdf

_CLINICIAN_ROLES = [UserRole.THERAPIST.value, UserRole.PHYSIOTHERAPIST.value]


def _date_ymd_from_dt(dt_val: Any) -> Optional[str]:
    if dt_val is None:
        return None
    if isinstance(dt_val, datetime):
        return dt_val.strftime("%Y-%m-%d")
    raw = str(dt_val).strip()
    if len(raw) >= 10 and raw[4:5] == "-" and raw[7:8] == "-":
        return raw[:10]
    return None


def _in_date_range(ymd: Optional[str], date_from: Optional[str], date_to: Optional[str]) -> bool:
    if not date_from and not date_to:
        return True
    if not ymd:
        return False
    if date_from and ymd < date_from:
        return False
    if date_to and ymd > date_to:
        return False
    return True


def _bucket_key(ymd: Optional[str], granularity: ReportGranularity) -> Optional[str]:
    if not ymd or len(ymd) < 4:
        return None
    if granularity == ReportGranularity.YEARLY:
        return ymd[:4]
    return ymd[:7] if len(ymd) >= 7 else ymd[:4]


def _parse_dates_or_422(date_from: Optional[str], date_to: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    try:
        return validate_report_date_range(date_from, date_to)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc


def _compute_appt_stats(rows: List[AppointmentORM]) -> AppointmentStatsResponse:
    now = datetime.utcnow()
    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    stats = AppointmentStatsResponse(total=len(rows))
    for row in rows:
        st = str(row.status or "").strip().lower()
        appt_date = str(row.appointment_date or "")
        end_utc = row.end_at_utc
        if end_utc is not None and end_utc.tzinfo is not None:
            end_utc = end_utc.astimezone(timezone.utc).replace(tzinfo=None)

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


async def build_admin_report(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    granularity: ReportGranularity = ReportGranularity.MONTHLY,
) -> AdminComprehensiveReportResponse:
    """Aggregate real clinic-wide KPIs, workload, appointments, billing, exercise usage, and comparisons."""
    d_from, d_to = _parse_dates_or_422(date_from, date_to)

    async with open_pg_session() as db:
        clinic_cfg = await clinic_service.get_effective_clinic_settings_safe(session=db)

        users = (await db.execute(select(UserORM).limit(2000))).scalars().all()
        patients_profiles = (await db.execute(select(PatientORM).limit(2000))).scalars().all()
        therapists_profiles = (await db.execute(select(TherapistORM).limit(2000))).scalars().all()
        assignments = (await db.execute(select(ExerciseAssignmentORM).limit(2000))).scalars().all()
        sessions_all_orm = (await db.execute(select(RehabilitationSessionORM).limit(2000))).scalars().all()
        appointments_all = (await db.execute(select(AppointmentORM).limit(2000))).scalars().all()
        invoices_all = (await db.execute(select(InvoiceORM).limit(2000))).scalars().all()
        payments_all = (await db.execute(select(PaymentORM).limit(2000))).scalars().all()
        exercises_all = (await db.execute(select(ExerciseORM).limit(200))).scalars().all()

        patient_users = [u for u in users if str(u.role or "").lower() == UserRole.PATIENT.value]
        therapist_users = [u for u in users if str(u.role or "").lower() in _CLINICIAN_ROLES]
        user_by_id: Dict[uuid.UUID, UserORM] = {u.id: u for u in users}
        profile_by_user: Dict[uuid.UUID, PatientORM] = {p.user_id: p for p in patients_profiles}
        therapist_profile_by_user: Dict[uuid.UUID, TherapistORM] = {t.user_id: t for t in therapists_profiles}

        sessions_all = [session_orm_to_dict(s) for s in sessions_all_orm]
        filtered_sessions = [
            s
            for s in sessions_all
            if _in_date_range(_date_ymd_from_dt(s.get("created_at") or s.get("started_at")), d_from, d_to)
        ]
        filtered_appts = [
            a
            for a in appointments_all
            if _in_date_range(str(a.appointment_date or "")[:10] or _date_ymd_from_dt(a.created_at), d_from, d_to)
        ]
        filtered_invoices = [
            inv
            for inv in invoices_all
            if _in_date_range(str(inv.invoice_date or "")[:10] or _date_ymd_from_dt(inv.created_at), d_from, d_to)
        ]
        filtered_payments = [
            pay
            for pay in payments_all
            if _in_date_range(str(pay.payment_date or "")[:10] or _date_ymd_from_dt(pay.created_at), d_from, d_to)
        ]

        new_patients_in_period = sum(
            1 for u in patient_users if _in_date_range(_date_ymd_from_dt(u.created_at), d_from, d_to)
        )
        active_patients = sum(
            1
            for u in patient_users
            if u.is_active and str(u.status or "active").lower() not in {"inactive", "disabled", "suspended"}
        )
        active_therapists = sum(
            1
            for u in therapist_users
            if u.is_active and str(u.status or "active").lower() not in {"inactive", "disabled", "suspended"}
        )
        active_rx_count = sum(
            1 for a in assignments if str(a.status or "").lower() == AssignmentStatus.ACTIVE.value
        )
        completed_sessions_count = sum(
            1 for s in filtered_sessions if not analytics_service.is_session_incomplete(s)
        )

        overview = ClinicOverviewKpis(
            total_users=len(users),
            total_patients=len(patient_users),
            active_patients=active_patients,
            new_patients_in_period=new_patients_in_period,
            total_physiotherapists=len(therapist_users),
            active_physiotherapists=active_therapists,
            active_prescriptions=active_rx_count,
            total_sessions=len(filtered_sessions),
            completed_sessions=completed_sessions_count,
        )

        sess_by_patient_uid: Dict[str, List[Dict[str, Any]]] = {}
        for s in filtered_sessions:
            pid = str(s.get("patient_id") or "")
            if pid:
                sess_by_patient_uid.setdefault(pid, []).append(s)

        patient_rows: List[PatientActivityReportItem] = []
        for pu in patient_users:
            uid_str = str(pu.id)
            p_prof = profile_by_user.get(pu.id)
            t_user = user_by_id.get(p_prof.assigned_therapist_user_id) if p_prof and p_prof.assigned_therapist_user_id else None
            p_sess = sess_by_patient_uid.get(uid_str, [])
            is_act = bool(pu.is_active and str(pu.status or "active").lower() != "inactive")
            patient_rows.append(
                PatientActivityReportItem(
                    patient_id=uid_str,
                    patient_name=pu.full_name or pu.name or "Patient",
                    patient_email=pu.email,
                    registered_at=_date_ymd_from_dt(pu.created_at),
                    assigned_therapist_name=(t_user.full_name or t_user.name) if t_user else None,
                    is_active=is_act,
                    sessions_in_period=len(p_sess),
                    completed_sessions=sum(1 for s in p_sess if not analytics_service.is_session_incomplete(s)),
                    total_reps=sum(int(s.get("reps_completed", 0) or 0) for s in p_sess),
                )
            )

        patients_by_therapist: Dict[str, Set[str]] = {}
        for p in patients_profiles:
            if p.assigned_therapist_user_id:
                patients_by_therapist.setdefault(str(p.assigned_therapist_user_id), set()).add(str(p.user_id))

        rx_by_therapist: Dict[str, int] = {}
        for a in assignments:
            if str(a.status or "").lower() == AssignmentStatus.ACTIVE.value:
                t_str = str(a.therapist_user_id)
                rx_by_therapist[t_str] = rx_by_therapist.get(t_str, 0) + 1

        appts_by_therapist: Dict[str, List[AppointmentORM]] = {}
        for ap in filtered_appts:
            appts_by_therapist.setdefault(str(ap.therapist_user_id), []).append(ap)

        physio_rows: List[PhysioWorkloadReportItem] = []
        for tu in therapist_users:
            t_uid_str = str(tu.id)
            tp = therapist_profile_by_user.get(tu.id)
            assigned_uids = patients_by_therapist.get(t_uid_str, set())
            t_sessions: List[Dict[str, Any]] = []
            for p_uid_str in assigned_uids:
                t_sessions.extend(sess_by_patient_uid.get(p_uid_str, []))
            measured_accs = [
                float(s["average_form_accuracy_pct"])
                for s in t_sessions
                if analytics_service._has_valid_measured_accuracy(s)
            ]
            avg_acc = round(sum(measured_accs) / len(measured_accs), 1) if measured_accs else None
            t_appts = appts_by_therapist.get(t_uid_str, [])
            is_act = bool(tu.is_active and str(tu.status or "active").lower() != "inactive")
            physio_rows.append(
                PhysioWorkloadReportItem(
                    therapist_id=t_uid_str,
                    therapist_name=tu.full_name or tu.name or "Physiotherapist",
                    specialty=tp.specialty if tp else None,
                    is_active=is_act,
                    assigned_patients_count=len(assigned_uids),
                    active_prescriptions_count=rx_by_therapist.get(t_uid_str, 0),
                    appointments_count=len(t_appts),
                    completed_appointments=sum(
                        1 for ap in t_appts if str(ap.status or "").lower() == AppointmentStatus.COMPLETED.value
                    ),
                    sessions_supervised=len(t_sessions),
                    avg_patient_accuracy_pct=avg_acc,
                )
            )

        appt_stats = _compute_appt_stats(filtered_appts)

        rev_c = 0
        paid_c = 0
        out_c = 0
        inv_cnt = 0
        paid_cnt = 0
        pending_cnt = 0
        void_cnt = 0
        for inv in filtered_invoices:
            st = str(inv.status or InvoiceStatus.UNPAID.value).lower()
            if st == InvoiceStatus.VOID.value:
                void_cnt += 1
                continue
            inv_cnt += 1
            rev_c += int(inv.total_cents)
            paid_c += int(inv.amount_paid_cents)
            out_c += int(inv.balance_due_cents)
            if st == InvoiceStatus.PAID.value:
                paid_cnt += 1
            else:
                pending_cnt += 1

        billing_summary = BillingReportSummary(
            currency=clinic_cfg.currency or "USD",
            total_revenue=cents_to_float(rev_c),
            total_paid=cents_to_float(paid_c),
            pending_payments_count=pending_cnt,
            outstanding_balance=cents_to_float(out_c),
            invoices_count=inv_cnt,
            paid_invoices_count=paid_cnt,
            void_invoices_count=void_cnt,
        )

        ex_catalog_map: Dict[str, ExerciseORM] = {
            str(ex.slug).lower(): ex for ex in exercises_all if ex.slug
        }

        ex_buckets: Dict[str, Dict[str, Any]] = {}
        for s in filtered_sessions:
            slug = str(s.get("exercise_slug") or s.get("exercise_id") or "unknown").lower()
            ex_orm = ex_catalog_map.get(slug)
            name = s.get("exercise_name") or (ex_orm.name if ex_orm else None) or slug
            is_act = (
                exercise_service.is_exercise_active(ex_orm, slug)
                if ex_orm is not None
                else (slug not in exercise_service.INACTIVE_EXERCISE_SLUGS)
            )
            b = ex_buckets.setdefault(
                slug,
                {
                    "slug": slug,
                    "name": name,
                    "is_active": is_act,
                    "total": 0,
                    "completed": 0,
                    "incomplete": 0,
                    "reps": 0,
                    "accs": [],
                },
            )
            b["total"] += 1
            if analytics_service.is_session_incomplete(s):
                b["incomplete"] += 1
            else:
                b["completed"] += 1
            b["reps"] += int(s.get("reps_completed", 0) or 0)
            if analytics_service._has_valid_measured_accuracy(s):
                b["accs"].append(float(s["average_form_accuracy_pct"]))

        exercise_rows = [
            ExerciseUsageReportItem(
                exercise_slug=b["slug"],
                exercise_name=b["name"],
                is_active=b["is_active"],
                total_sessions=b["total"],
                completed_sessions=b["completed"],
                incomplete_sessions=b["incomplete"],
                total_reps=b["reps"],
                avg_form_accuracy_pct=round(sum(b["accs"]) / len(b["accs"]), 1) if b["accs"] else None,
            )
            for b in sorted(ex_buckets.values(), key=lambda x: (-x["total"], x["name"]))
        ]

        buckets: Dict[str, Dict[str, Any]] = {}

        def _ensure_bucket(label: Optional[str]):
            if not label:
                return None
            return buckets.setdefault(
                label,
                {"new_patients": 0, "sessions": 0, "appts": 0, "billed_c": 0, "collected_c": 0},
            )

        for u in patient_users:
            ymd = _date_ymd_from_dt(u.created_at)
            if _in_date_range(ymd, d_from, d_to):
                bk = _ensure_bucket(_bucket_key(ymd, granularity))
                if bk:
                    bk["new_patients"] += 1

        for s in filtered_sessions:
            bk = _ensure_bucket(_bucket_key(_date_ymd_from_dt(s.get("created_at") or s.get("started_at")), granularity))
            if bk:
                bk["sessions"] += 1

        for a in filtered_appts:
            ymd = str(a.appointment_date or "")[:10] or _date_ymd_from_dt(a.created_at)
            bk = _ensure_bucket(_bucket_key(ymd, granularity))
            if bk:
                bk["appts"] += 1

        for inv in filtered_invoices:
            if str(inv.status or "").lower() == InvoiceStatus.VOID.value:
                continue
            ymd = str(inv.invoice_date or "")[:10] or _date_ymd_from_dt(inv.created_at)
            bk = _ensure_bucket(_bucket_key(ymd, granularity))
            if bk:
                bk["billed_c"] += int(inv.total_cents)

        for pay in filtered_payments:
            ymd = str(pay.payment_date or "")[:10] or _date_ymd_from_dt(pay.created_at)
            bk = _ensure_bucket(_bucket_key(ymd, granularity))
            if bk:
                bk["collected_c"] += int(pay.amount_cents)

        comparisons = [
            PeriodComparisonPoint(
                period_label=label,
                new_patients=v["new_patients"],
                sessions_count=v["sessions"],
                appointments_count=v["appts"],
                billed_revenue=cents_to_float(v["billed_c"]),
                collected_revenue=cents_to_float(v["collected_c"]),
            )
            for label, v in sorted(buckets.items())
        ]

        return AdminComprehensiveReportResponse(
            clinic_name=clinic_cfg.clinic_name or "AI Rehabilitation Coach Clinic",
            date_from=d_from,
            date_to=d_to,
            granularity=granularity,
            generated_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            clinic_overview=overview,
            appointment_stats=appt_stats,
            billing_summary=billing_summary,
            patient_activity=patient_rows,
            physio_workload=physio_rows,
            exercise_usage=exercise_rows,
            period_comparisons=comparisons,
        )


async def export_admin_report_csv(
    section: AdminExportSection = AdminExportSection.SUMMARY,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    granularity: ReportGranularity = ReportGranularity.MONTHLY,
) -> Tuple[bytes, str]:
    """Export authorized Admin report data as CSV."""
    report = await build_admin_report(date_from=date_from, date_to=date_to, granularity=granularity)
    cur = report.billing_summary.currency

    if section == AdminExportSection.PATIENTS:
        headers = ["Patient Name", "Email", "Registered Date", "Assigned Physiotherapist", "Status", "Sessions", "Completed Sessions", "Total Reps"]
        rows = [
            [
                p.patient_name,
                p.patient_email or "",
                p.registered_at or "",
                p.assigned_therapist_name or "Unassigned",
                "Active" if p.is_active else "Inactive",
                p.sessions_in_period,
                p.completed_sessions,
                p.total_reps,
            ]
            for p in report.patient_activity
        ]
    elif section == AdminExportSection.PHYSIOTHERAPISTS:
        headers = ["Physiotherapist", "Specialty", "Status", "Assigned Patients", "Active Prescriptions", "Appointments", "Completed Appointments", "Sessions Supervised", "Avg Form Accuracy (%)"]
        rows = [
            [
                pw.therapist_name,
                pw.specialty or "",
                "Active" if pw.is_active else "Inactive",
                pw.assigned_patients_count,
                pw.active_prescriptions_count,
                pw.appointments_count,
                pw.completed_appointments,
                pw.sessions_supervised,
                pw.avg_patient_accuracy_pct if pw.avg_patient_accuracy_pct is not None else "Unavailable",
            ]
            for pw in report.physio_workload
        ]
    elif section == AdminExportSection.EXERCISES:
        headers = ["Exercise", "Slug", "Catalog Status", "Total Sessions", "Completed", "Incomplete", "Total Reps", "Avg Form Accuracy (%)"]
        rows = [
            [
                ex.exercise_name,
                ex.exercise_slug,
                "Active" if ex.is_active else "Inactive",
                ex.total_sessions,
                ex.completed_sessions,
                ex.incomplete_sessions,
                ex.total_reps,
                ex.avg_form_accuracy_pct if ex.avg_form_accuracy_pct is not None else "Unavailable",
            ]
            for ex in report.exercise_usage
        ]
    elif section == AdminExportSection.BILLING:
        headers = ["Metric", f"Value ({cur})"]
        b = report.billing_summary
        rows = [
            ["Total Revenue", b.total_revenue],
            ["Total Collected", b.total_paid],
            ["Outstanding Balance", b.outstanding_balance],
            ["Invoices Issued", b.invoices_count],
            ["Paid Invoices", b.paid_invoices_count],
            ["Pending Invoices", b.pending_payments_count],
            ["Void Invoices", b.void_invoices_count],
        ]
    elif section == AdminExportSection.APPOINTMENTS:
        a = report.appointment_stats
        headers = ["Appointment Status", "Count"]
        rows = [
            ["Total", a.total],
            ["Scheduled", a.scheduled_count],
            ["Confirmed", a.confirmed_count],
            ["Rescheduled", a.rescheduled_count],
            ["Completed", a.completed_count],
            ["Cancelled", a.cancelled_count],
            ["No-show", a.no_show_count],
        ]
    else:
        headers = ["Period", "New Patients", "Rehab Sessions", "Appointments", f"Billed ({cur})", f"Collected ({cur})"]
        rows = [
            [cp.period_label, cp.new_patients, cp.sessions_count, cp.appointments_count, cp.billed_revenue, cp.collected_revenue]
            for cp in report.period_comparisons
        ]

    filename = f"clinic-report-{section.value}-{report.granularity.value}.csv"
    return build_csv_bytes(headers, rows), filename


async def export_admin_report_xlsx(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    granularity: ReportGranularity = ReportGranularity.MONTHLY,
) -> Tuple[bytes, str]:
    """Export multi-sheet Excel XLSX workbook for Admin reports."""
    report = await build_admin_report(date_from=date_from, date_to=date_to, granularity=granularity)
    cur = report.billing_summary.currency
    ov = report.clinic_overview
    ap = report.appointment_stats
    b = report.billing_summary

    sheets = [
        {
            "title": "Clinic Summary",
            "headers": ["Category", "Metric", "Value"],
            "rows": [
                ["Clinic", "Name", report.clinic_name],
                ["Range", "From / To", f"{report.date_from or 'Start'} to {report.date_to or 'Today'}"],
                ["Patients", "Total / Active", f"{ov.total_patients} / {ov.active_patients}"],
                ["Patients", "New in Period", ov.new_patients_in_period],
                ["Clinicians", "Total / Active", f"{ov.total_physiotherapists} / {ov.active_physiotherapists}"],
                ["Rehab", "Sessions / Completed", f"{ov.total_sessions} / {ov.completed_sessions}"],
                ["Appointments", "Total / Completed / Cancelled / No-show", f"{ap.total} / {ap.completed_count} / {ap.cancelled_count} / {ap.no_show_count}"],
                ["Billing", f"Total Revenue ({cur})", b.total_revenue],
                ["Billing", f"Total Collected ({cur})", b.total_paid],
                ["Billing", f"Outstanding Balance ({cur})", b.outstanding_balance],
            ],
        },
        {
            "title": "Period Comparisons",
            "headers": ["Period", "New Patients", "Rehab Sessions", "Appointments", f"Billed ({cur})", f"Collected ({cur})"],
            "rows": [
                [cp.period_label, cp.new_patients, cp.sessions_count, cp.appointments_count, cp.billed_revenue, cp.collected_revenue]
                for cp in report.period_comparisons
            ],
        },
        {
            "title": "Patient Activity",
            "headers": ["Patient Name", "Email", "Registered", "Assigned Physiotherapist", "Status", "Sessions", "Completed", "Reps"],
            "rows": [
                [p.patient_name, p.patient_email or "", p.registered_at or "", p.assigned_therapist_name or "Unassigned", "Active" if p.is_active else "Inactive", p.sessions_in_period, p.completed_sessions, p.total_reps]
                for p in report.patient_activity
            ],
        },
        {
            "title": "Physio Workload",
            "headers": ["Physiotherapist", "Specialty", "Assigned Patients", "Active Rx", "Appointments", "Completed Appts", "Sessions Supervised", "Avg Accuracy (%)"],
            "rows": [
                [pw.therapist_name, pw.specialty or "", pw.assigned_patients_count, pw.active_prescriptions_count, pw.appointments_count, pw.completed_appointments, pw.sessions_supervised, pw.avg_patient_accuracy_pct if pw.avg_patient_accuracy_pct is not None else "Unavailable"]
                for pw in report.physio_workload
            ],
        },
        {
            "title": "Exercise Analytics",
            "headers": ["Exercise", "Slug", "Active", "Total Sessions", "Completed", "Incomplete", "Total Reps", "Avg Accuracy (%)"],
            "rows": [
                [ex.exercise_name, ex.exercise_slug, "Active" if ex.is_active else "Inactive", ex.total_sessions, ex.completed_sessions, ex.incomplete_sessions, ex.total_reps, ex.avg_form_accuracy_pct if ex.avg_form_accuracy_pct is not None else "Unavailable"]
                for ex in report.exercise_usage
            ],
        },
    ]

    filename = f"clinic-analytics-{report.granularity.value}.xlsx"
    return build_xlsx_bytes(sheets), filename


async def export_admin_report_pdf(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    granularity: ReportGranularity = ReportGranularity.MONTHLY,
) -> Tuple[bytes, str]:
    """Export Admin Clinic Operations & Analytics Report as PDF."""
    report = await build_admin_report(date_from=date_from, date_to=date_to, granularity=granularity)
    pdf_bytes = build_admin_clinic_report_pdf(report.model_dump())
    return pdf_bytes, f"clinic-analytics-{report.granularity.value}.pdf"


async def build_therapist_report(
    therapist_user: Dict[str, Any],
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    granularity: ReportGranularity = ReportGranularity.MONTHLY,
) -> PhysioCaseloadReportResponse:
    """Build assigned-patient progress, adherence, ROM, and appointment report for a physiotherapist."""
    d_from, d_to = _parse_dates_or_422(date_from, date_to)
    t_uid_str = str(therapist_user.get("_id") or therapist_user.get("id"))
    t_name = therapist_user.get("full_name") or therapist_user.get("name") or "Physiotherapist"

    roster = await assignment_service.get_clinician_patient_roster(t_uid_str)

    async with open_pg_session() as db:
        t_orm = await resolve_user_orm(db, t_uid_str)
        if t_orm is None:
            own_appts: List[AppointmentORM] = []
        else:
            all_t_appts = (
                await db.execute(
                    select(AppointmentORM)
                    .where(AppointmentORM.therapist_user_id == t_orm.id)
                    .limit(1000)
                )
            ).scalars().all()
            own_appts = [
                ap
                for ap in all_t_appts
                if _in_date_range(str(ap.appointment_date or "")[:10] or _date_ymd_from_dt(ap.created_at), d_from, d_to)
            ]

        appt_stats = _compute_appt_stats(own_appts)

        patient_rows: List[PhysioPatientReportRow] = []
        trend_buckets: Dict[str, Dict[str, int]] = {}
        total_sessions = 0
        completed_sessions = 0
        total_active_rx = 0

        for item in roster:
            p_uuid = parse_uuid(item.user_id)
            if p_uuid is not None:
                raw_rows = (
                    await db.execute(
                        select(RehabilitationSessionORM)
                        .where(RehabilitationSessionORM.patient_user_id == p_uuid)
                        .limit(500)
                    )
                ).scalars().all()
            else:
                raw_rows = []

            raw_sessions = [session_orm_to_dict(r) for r in raw_rows]
            p_sessions = [
                s
                for s in raw_sessions
                if _in_date_range(_date_ymd_from_dt(s.get("created_at") or s.get("started_at")), d_from, d_to)
            ]

            p_comp = sum(1 for s in p_sessions if not analytics_service.is_session_incomplete(s))
            p_reps = sum(int(s.get("reps_completed", 0) or 0) for s in p_sessions)
            accs = [
                float(s["average_form_accuracy_pct"])
                for s in p_sessions
                if analytics_service._has_valid_measured_accuracy(s)
            ]
            angles = [
                float(s["peak_angle_degrees"])
                for s in p_sessions
                if isinstance(s.get("peak_angle_degrees"), (int, float))
            ]
            p_appts_count = sum(
                1 for ap in own_appts if str(ap.patient_user_id) in {item.user_id, item.patient_id}
            )

            total_sessions += len(p_sessions)
            completed_sessions += p_comp
            total_active_rx += int(item.active_assignments_count or 0)

            for s in p_sessions:
                lbl = _bucket_key(_date_ymd_from_dt(s.get("created_at") or s.get("started_at")), granularity)
                if lbl:
                    bk = trend_buckets.setdefault(lbl, {"sessions": 0, "reps": 0, "appts": 0})
                    bk["sessions"] += 1
                    bk["reps"] += int(s.get("reps_completed", 0) or 0)

            patient_rows.append(
                PhysioPatientReportRow(
                    patient_id=item.id,
                    patient_name=item.name,
                    condition=item.condition,
                    stage=item.stage,
                    sessions_count=len(p_sessions),
                    completed_sessions=p_comp,
                    total_reps=p_reps,
                    adherence_pct=float(item.compliance_rate or 0.0),
                    avg_accuracy_pct=round(sum(accs) / len(accs), 1) if accs else None,
                    peak_angle_degrees=round(max(angles), 1) if angles else None,
                    active_prescriptions=int(item.active_assignments_count or 0),
                    appointments_count=p_appts_count,
                )
            )

        for ap in own_appts:
            lbl = _bucket_key(str(ap.appointment_date or "")[:10] or _date_ymd_from_dt(ap.created_at), granularity)
            if lbl:
                bk = trend_buckets.setdefault(lbl, {"sessions": 0, "reps": 0, "appts": 0})
                bk["appts"] += 1

        trends = [
            PhysioPeriodTrendPoint(
                period_label=lbl,
                sessions_count=v["sessions"],
                completed_reps=v["reps"],
                appointments_count=v["appts"],
            )
            for lbl, v in sorted(trend_buckets.items())
        ]

        return PhysioCaseloadReportResponse(
            therapist_name=t_name,
            date_from=d_from,
            date_to=d_to,
            granularity=granularity,
            generated_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            assigned_patients_count=len(roster),
            active_prescriptions_count=total_active_rx,
            total_sessions_in_period=total_sessions,
            completed_sessions_in_period=completed_sessions,
            appointment_summary=appt_stats,
            patient_reports=patient_rows,
            period_trends=trends,
        )


async def build_patient_personal_report(
    patient_user: Dict[str, Any],
    period: str = "all",
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
) -> PatientPersonalReportResponse:
    """Build strictly scoped personal rehabilitation + appointment report for the authenticated patient."""
    d_from, d_to = _parse_dates_or_422(date_from, date_to)
    patient_uid = str(patient_user.get("_id") or patient_user.get("id"))
    patient_name = patient_user.get("full_name") or patient_user.get("name") or "Patient"

    progress_summary = await analytics_service.get_detailed_analytics(patient_id=patient_uid, period=period)

    async with open_pg_session() as db:
        p_orm = await resolve_user_orm(db, patient_uid)
        raw_appts: List[AppointmentORM] = []
        if p_orm is not None:
            raw_appts = (
                await db.execute(
                    select(AppointmentORM)
                    .where(AppointmentORM.patient_user_id == p_orm.id)
                    .order_by(AppointmentORM.start_at_utc.desc())
                    .limit(300)
                )
            ).scalars().all()

        filtered_appts = [
            a
            for a in raw_appts
            if _in_date_range(str(a.appointment_date or "")[:10] or _date_ymd_from_dt(a.created_at), d_from, d_to)
        ]

        t_uuids = list({a.therapist_user_id for a in filtered_appts if a.therapist_user_id})
        user_map: Dict[str, Dict[str, str]] = {}
        if t_uuids:
            t_rows = (
                await db.execute(
                    select(UserORM.id, UserORM.full_name, UserORM.name, UserORM.email).where(
                        UserORM.id.in_(t_uuids)
                    )
                )
            ).all()
            for tid, fn, nm, em in t_rows:
                user_map[str(tid)] = {"name": fn or nm or "Physiotherapist", "email": em or ""}

        appt_responses: List[PatientAppointmentResponse] = [
            _orm_to_patient_response(a, user_map) for a in filtered_appts
        ]

        now = datetime.now(timezone.utc)
        appt_summary = PatientAppointmentReportSummary(
            total=len(appt_responses),
            upcoming_count=sum(
                1
                for a in appt_responses
                if a.status.value in BLOCKING_APPOINTMENT_STATUSES
                and ensure_aware_utc(a.end_at_utc) >= now
            ),
            completed_count=sum(1 for a in appt_responses if a.status == AppointmentStatus.COMPLETED),
            cancelled_count=sum(1 for a in appt_responses if a.status == AppointmentStatus.CANCELLED),
            no_show_count=sum(1 for a in appt_responses if a.status == AppointmentStatus.NO_SHOW),
        )

        return PatientPersonalReportResponse(
            patient_name=patient_name,
            date_from=d_from,
            date_to=d_to,
            period=period,
            generated_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            progress_summary=progress_summary,
            appointment_summary=appt_summary,
            appointments=appt_responses,
        )


async def export_patient_personal_pdf(
    patient_user: Dict[str, Any],
    period: str = "weekly",
) -> Tuple[bytes, str]:
    """Generate personal rehabilitation progress PDF strictly for an authenticated patient."""
    role = str(patient_user.get("role", "")).strip().lower()
    if role != UserRole.PATIENT.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: Patient role required for personal progress PDF.",
        )
    patient_uid = str(patient_user.get("_id") or patient_user.get("id"))
    patient_name = patient_user.get("full_name") or patient_user.get("name") or "Patient"
    payload = await analytics_service.build_patient_report_payload(
        patient_id=patient_uid,
        period=period,
        patient_name=patient_name,
    )
    pdf_bytes = build_patient_progress_pdf(payload)
    return pdf_bytes, f"rehab-personal-report-{period}.pdf"
