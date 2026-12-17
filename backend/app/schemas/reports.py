"""Pydantic schemas for Clinic, Physiotherapist, and Patient Reports (Phase 23)."""

from enum import Enum
import re
from typing import List, Optional, Tuple
from pydantic import BaseModel, Field

from backend.app.schemas.appointment import AppointmentStatsResponse, PatientAppointmentResponse
from backend.app.schemas.progress import DetailedProgressResponse

_DATE_YMD_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ReportGranularity(str, Enum):
    MONTHLY = "monthly"
    YEARLY = "yearly"


class AdminExportSection(str, Enum):
    FULL = "full"
    SUMMARY = "summary"
    PATIENTS = "patients"
    PHYSIOTHERAPISTS = "physiotherapists"
    APPOINTMENTS = "appointments"
    BILLING = "billing"
    EXERCISES = "exercises"


def validate_report_date_range(
    date_from: Optional[str],
    date_to: Optional[str],
) -> Tuple[Optional[str], Optional[str]]:
    """Validate optional YYYY-MM-DD report filter boundaries."""
    from datetime import date

    clean_from = date_from.strip() if date_from and date_from.strip() else None
    clean_to = date_to.strip() if date_to and date_to.strip() else None

    for label, val in (("date_from", clean_from), ("date_to", clean_to)):
        if val is not None:
            if not _DATE_YMD_RE.match(val):
                raise ValueError(f"{label} must be in YYYY-MM-DD format.")
            try:
                date.fromisoformat(val)
            except ValueError as exc:
                raise ValueError(f"Invalid calendar {label}: '{val}'.") from exc

    if clean_from and clean_to and clean_from > clean_to:
        raise ValueError("date_from cannot be later than date_to.")

    return clean_from, clean_to


class ClinicOverviewKpis(BaseModel):
    total_users: int = 0
    total_patients: int = 0
    active_patients: int = 0
    new_patients_in_period: int = 0
    total_physiotherapists: int = 0
    active_physiotherapists: int = 0
    active_prescriptions: int = 0
    total_sessions: int = 0
    completed_sessions: int = 0


class PatientActivityReportItem(BaseModel):
    patient_id: str
    patient_name: str
    patient_email: Optional[str] = None
    registered_at: Optional[str] = None
    assigned_therapist_name: Optional[str] = None
    is_active: bool = True
    sessions_in_period: int = 0
    completed_sessions: int = 0
    total_reps: int = 0


class PhysioWorkloadReportItem(BaseModel):
    therapist_id: str
    therapist_name: str
    specialty: Optional[str] = None
    is_active: bool = True
    assigned_patients_count: int = 0
    active_prescriptions_count: int = 0
    appointments_count: int = 0
    completed_appointments: int = 0
    sessions_supervised: int = 0
    avg_patient_accuracy_pct: Optional[float] = None


class BillingReportSummary(BaseModel):
    currency: str = "USD"
    total_revenue: float = 0.0
    total_paid: float = 0.0
    pending_payments_count: int = 0
    outstanding_balance: float = 0.0
    invoices_count: int = 0
    paid_invoices_count: int = 0
    void_invoices_count: int = 0


class ExerciseUsageReportItem(BaseModel):
    exercise_slug: str
    exercise_name: str
    is_active: bool = True
    total_sessions: int = 0
    completed_sessions: int = 0
    incomplete_sessions: int = 0
    total_reps: int = 0
    avg_form_accuracy_pct: Optional[float] = None


class PeriodComparisonPoint(BaseModel):
    period_label: str
    new_patients: int = 0
    sessions_count: int = 0
    appointments_count: int = 0
    billed_revenue: float = 0.0
    collected_revenue: float = 0.0


class AdminComprehensiveReportResponse(BaseModel):
    clinic_name: str = "AI Rehabilitation Coach Clinic"
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    granularity: ReportGranularity = ReportGranularity.MONTHLY
    generated_at: str
    clinic_overview: ClinicOverviewKpis
    appointment_stats: AppointmentStatsResponse
    billing_summary: BillingReportSummary
    patient_activity: List[PatientActivityReportItem] = Field(default_factory=list)
    physio_workload: List[PhysioWorkloadReportItem] = Field(default_factory=list)
    exercise_usage: List[ExerciseUsageReportItem] = Field(default_factory=list)
    period_comparisons: List[PeriodComparisonPoint] = Field(default_factory=list)


class PhysioPatientReportRow(BaseModel):
    patient_id: str
    patient_name: str
    condition: str
    stage: str
    sessions_count: int = 0
    completed_sessions: int = 0
    total_reps: int = 0
    adherence_pct: float = 0.0
    avg_accuracy_pct: Optional[float] = None
    peak_angle_degrees: Optional[float] = None
    active_prescriptions: int = 0
    appointments_count: int = 0


class PhysioPeriodTrendPoint(BaseModel):
    period_label: str
    sessions_count: int = 0
    completed_reps: int = 0
    appointments_count: int = 0


class PhysioCaseloadReportResponse(BaseModel):
    therapist_name: str
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    granularity: ReportGranularity = ReportGranularity.MONTHLY
    generated_at: str
    assigned_patients_count: int = 0
    active_prescriptions_count: int = 0
    total_sessions_in_period: int = 0
    completed_sessions_in_period: int = 0
    appointment_summary: AppointmentStatsResponse
    patient_reports: List[PhysioPatientReportRow] = Field(default_factory=list)
    period_trends: List[PhysioPeriodTrendPoint] = Field(default_factory=list)


class PatientAppointmentReportSummary(BaseModel):
    total: int = 0
    upcoming_count: int = 0
    completed_count: int = 0
    cancelled_count: int = 0
    no_show_count: int = 0


class PatientPersonalReportResponse(BaseModel):
    patient_name: str
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    period: str = "all"
    generated_at: str
    progress_summary: DetailedProgressResponse
    appointment_summary: PatientAppointmentReportSummary
    appointments: List[PatientAppointmentResponse] = Field(default_factory=list)
