"""Pydantic schemas for clinician portal, patient roster, and dashboard endpoints (Phase 16 & Step 3)."""

from typing import List, Optional
from pydantic import BaseModel, Field

from backend.app.schemas.assignment import AssignmentResponse
from backend.app.schemas.progress import AnalyticsTrendPoint, ExerciseAnalyticsSummary


class PatientRosterItem(BaseModel):
    """Structured representation of an assigned patient in clinician's roster."""

    id: str = Field(..., description="Unique identifier (patient record or user ID)")
    patient_id: str
    user_id: str
    name: str
    email: Optional[str] = None
    condition: str
    stage: str
    affected_side: str
    assignment_status: str = Field(default="Assigned", description="Clinician assignment status")
    compliance: str = Field(default="0%", description="Formatted compliance string e.g. '88%'")
    compliance_rate: float = Field(default=0.0, description="Numerical compliance percentage")
    accuracy: str = Field(default="--", description="Formatted AI form score e.g. '91%'")
    accuracy_score: float = Field(default=0.0, description="Numerical average form score")
    status: str = Field(default="On Track", description="Clinical summary status")
    statusType: str = Field(default="success", description="Status badge styling ('success', 'warning', 'info')")
    recent_sessions_count: int = Field(default=0, description="Number of sessions recorded in last 30 days")
    active_assignments_count: int = Field(default=0, description="Count of active exercise prescriptions")
    total_sessions_count: int = Field(default=0, description="Total stored rehabilitation sessions")
    total_reps_completed: int = Field(default=0, description="Total repetitions completed across stored sessions")
    last_session_at: Optional[str] = Field(default=None, description="ISO timestamp of most recent session")
    baseline_rom_degrees: Optional[float] = Field(default=None, description="Initial range of motion target")
    target_rom_degrees: Optional[float] = Field(default=None, description="Goal range of motion degrees")
    medical_notes: Optional[str] = Field(default=None, description="Latest stored clinician medical note")


class ClinicianRecentSessionItem(BaseModel):
    """Actual stored rehabilitation session item surfaced on the clinician dashboard."""

    id: str
    patient_id: str
    patient_name: str
    exercise_name: str
    sets_completed: int = 0
    reps_completed: int = 0
    average_form_accuracy_pct: Optional[float] = None
    peak_angle_degrees: Optional[float] = None
    notes: Optional[str] = None
    created_at: str


class ClinicianDashboardMetrics(BaseModel):
    """Aggregate high-level indicators displayed on Clinician Dashboard."""

    active_patients_count: int = Field(default=0, description="Total active assigned patients")
    average_compliance_rate: float = Field(default=0.0, description="Overall compliance average across roster")
    kinematic_form_alerts_count: int = Field(default=0, description="Number of patients with recent kinematic form alerts")
    weekly_review_hours: float = Field(default=0.0, description="Estimated weekly review & tracking hours saved")
    total_sessions_count: int = Field(default=0, description="Total rehabilitation sessions across assigned patients")
    active_prescriptions_count: int = Field(default=0, description="Total active exercise prescriptions across assigned patients")


class ClinicianDashboardResponse(BaseModel):
    """Complete response payload for Clinician Dashboard."""

    metrics: ClinicianDashboardMetrics
    patients: List[PatientRosterItem]
    total_patients: int
    recent_sessions: List[ClinicianRecentSessionItem] = Field(default_factory=list)


class PatientRosterResponse(BaseModel):
    """Response containing clinician's assigned patient roster."""

    patients: List[PatientRosterItem]
    total: int


class PatientProgressSummaryMetrics(BaseModel):
    """Real session-derived performance metrics for a specific assigned patient."""

    session_count: int = 0
    completed_sessions_count: int = 0
    incomplete_sessions_count: int = 0
    missed_routines_count: int = 0
    total_reps_completed: int = 0
    prescribed_reps_total: int = 0
    total_sets_completed: int = 0
    total_duration_seconds: int = 0
    avg_form_accuracy_pct: float = 0.0
    measured_form_accuracy_pct: Optional[float] = None
    peak_angle_degrees: Optional[float] = None
    weekly_adherence_pct: float = 0.0
    consistency_pct: Optional[float] = None
    active_streak_days: int = 0
    overall_score: float = 0.0


class PatientSessionDetailItem(BaseModel):
    """Full stored session entry shown in physiotherapist patient review."""

    id: str
    exercise_name: str
    sets_completed: int = 0
    reps_completed: int = 0
    average_form_accuracy_pct: Optional[float] = None
    peak_angle_degrees: Optional[float] = None
    duration_seconds: int = 0
    compensation_flags: List[str] = Field(default_factory=list)
    notes: Optional[str] = None
    created_at: str
    performance_label: str = "Fair"


class ClinicianFeedbackNoteItem(BaseModel):
    """Stored physiotherapist note or clinical feedback record."""

    id: str
    source: str = Field(..., description="Origin of note: 'profile_note', 'prescription', or 'clinical_feedback'")
    title: str
    note: str
    created_at: Optional[str] = None


class PatientClinicalNoteRequest(BaseModel):
    """Payload for saving a physiotherapist clinical note on an assigned patient."""

    note: str = Field(..., min_length=2, max_length=2000, description="Physiotherapist note / clinical feedback")
    send_notification: bool = Field(default=True, description="Also deliver note as a clinical_feedback notification to the patient")


class PatientClinicalNoteResponse(BaseModel):
    """Response after saving a physiotherapist clinical note."""

    patient_id: str
    medical_notes: str
    notification_sent: bool = False
    updated_at: str


class PatientDetailProgressResponse(BaseModel):
    """Comprehensive assigned-patient profile, progress charts, session history, prescriptions, and notes."""

    period: str = "all"
    date_range_label: str = "All Time"
    patient: PatientRosterItem
    summary: PatientProgressSummaryMetrics
    needs_review: bool = False
    review_reasons: List[str] = Field(default_factory=list)
    unavailable_notices: List[str] = Field(default_factory=list)
    quality_trend: List[AnalyticsTrendPoint] = Field(default_factory=list)
    reps_trend: List[AnalyticsTrendPoint] = Field(default_factory=list)
    exercise_breakdown: List[ExerciseAnalyticsSummary] = Field(default_factory=list)
    sessions: List[PatientSessionDetailItem] = Field(default_factory=list)
    prescriptions: List[AssignmentResponse] = Field(default_factory=list)
    feedback_notes: List[ClinicianFeedbackNoteItem] = Field(default_factory=list)


class PatientReviewAlertItem(BaseModel):
    """Assigned patient flagged for potential clinician progress review."""

    patient_id: str
    patient_name: str
    condition: str
    needs_review: bool = False
    review_reasons: List[str] = Field(default_factory=list)
    completed_sessions_count: int = 0
    incomplete_sessions_count: int = 0
    missed_routines_count: int = 0
    prescribed_reps_total: int = 0
    completed_reps_total: int = 0
    consistency_pct: Optional[float] = None
    measured_form_accuracy_pct: Optional[float] = None
    last_session_at: Optional[str] = None


class ClinicianPeriodAnalyticsResponse(BaseModel):
    """Aggregated analytics across a physiotherapist's assigned patients for a reporting period."""

    period: str = "weekly"
    date_range_label: str = "Last 7 Days"
    assigned_patients_count: int = 0
    active_patients_in_period: int = 0
    patients_needing_review_count: int = 0
    completed_sessions_count: int = 0
    incomplete_sessions_count: int = 0
    total_reps_completed: int = 0
    total_duration_seconds: int = 0
    exercise_breakdown: List[ExerciseAnalyticsSummary] = Field(default_factory=list)
    patients_attention: List[PatientReviewAlertItem] = Field(default_factory=list)
    disclaimer: str = (
        "Application-defined metrics reflecting logged sessions and assigned schedules. "
        "Not a medical diagnosis or clinical recovery assessment."
    )
