"""Pydantic schemas for Administrator Portal API endpoints (Step 2)."""

from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.app.models.patient import AffectedSide
from backend.app.models.user import UserRole, UserStatus
from backend.app.schemas.auth import UserResponse


class AdminActivityItem(BaseModel):
    """Single real clinic or user activity event derived from stored DB records."""

    id: str
    event_type: str = Field(..., description="user_registered | session_logged | prescription_created")
    title: str
    description: str
    actor_name: Optional[str] = None
    role: Optional[str] = None
    timestamp: Optional[datetime] = None


class AdminActivityResponse(BaseModel):
    """Recent clinic activity list."""

    activities: List[AdminActivityItem]
    total: int


class AdminOverviewResponse(BaseModel):
    """Clinic-wide overview counts and recent activity from MongoDB."""

    total_users: int = 0
    active_users: int = 0
    total_patients: int = 0
    unassigned_patients: int = 0
    total_physiotherapists: int = 0
    total_sessions: int = 0
    active_prescriptions: int = 0
    recent_activity: List[AdminActivityItem] = Field(default_factory=list)


class AdminUserListResponse(BaseModel):
    """Paginated user accounts list (never includes password hashes)."""

    users: List[UserResponse]
    total: int
    page: int
    page_size: int


class AdminUserUpdateRequest(BaseModel):
    """Permitted fields for updating a user account safely (no privilege escalation)."""

    model_config = ConfigDict(extra="forbid")

    full_name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    is_active: Optional[bool] = None
    status: Optional[UserStatus] = None

    @field_validator("full_name", mode="before")
    @classmethod
    def strip_full_name(cls, v: Optional[str]) -> Optional[str]:
        if isinstance(v, str):
            stripped = v.strip()
            return stripped
        return v


class AdminPatientItem(BaseModel):
    """Combined patient user account and clinical profile summary."""

    id: str = Field(..., description="Patient profile ID if present, else user ID")
    user_id: str
    patient_profile_id: Optional[str] = None
    full_name: str
    email: str
    is_active: bool = True
    status: str = "active"
    injury_condition: Optional[str] = None
    affected_side: Optional[str] = None
    protocol_stage: Optional[str] = None
    assigned_therapist_id: Optional[str] = None
    assigned_therapist_name: Optional[str] = None
    sessions_count: int = 0
    active_assignments_count: int = 0
    created_at: Optional[datetime] = None


class AdminPatientListResponse(BaseModel):
    """List of patient accounts and profiles."""

    patients: List[AdminPatientItem]
    total: int


class AdminTherapistItem(BaseModel):
    """Combined physiotherapist/therapist account and clinical profile summary."""

    id: str = Field(..., description="User ID of the clinician")
    user_id: str
    therapist_profile_id: Optional[str] = None
    full_name: str
    email: str
    role: UserRole
    is_active: bool = True
    status: str = "active"
    license_number: Optional[str] = None
    specialty: Optional[str] = None
    clinic_organization: Optional[str] = None
    referral_code: Optional[str] = None
    is_accepting_patients: bool = True
    assigned_patients_count: int = 0
    created_at: Optional[datetime] = None


class AdminTherapistListResponse(BaseModel):
    """List of physiotherapists and therapists."""

    therapists: List[AdminTherapistItem]
    total: int


class AdminAssignPatientRequest(BaseModel):
    """Request payload to assign a patient to a physiotherapist/therapist."""

    model_config = ConfigDict(extra="forbid")

    therapist_user_id: str = Field(..., min_length=1, description="Clinician user ID or therapist profile ID")
    injury_condition: Optional[str] = Field(default=None, max_length=200)
    protocol_stage: Optional[str] = Field(default=None, max_length=120)


class AdminPatientUpdateRequest(BaseModel):
    """Permitted fields for updating a patient account and clinical profile."""

    model_config = ConfigDict(extra="forbid")

    full_name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    is_active: Optional[bool] = None
    status: Optional[UserStatus] = None
    injury_condition: Optional[str] = Field(default=None, max_length=200)
    affected_side: Optional[AffectedSide] = None
    protocol_stage: Optional[str] = Field(default=None, max_length=120)

    @field_validator("full_name", "injury_condition", "protocol_stage", mode="before")
    @classmethod
    def strip_text_fields(cls, v: Optional[str]) -> Optional[str]:
        if isinstance(v, str):
            return v.strip()
        return v


class AdminTherapistUpdateRequest(BaseModel):
    """Permitted fields for updating a clinician account and profile."""

    model_config = ConfigDict(extra="forbid")

    full_name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    is_active: Optional[bool] = None
    status: Optional[UserStatus] = None
    license_number: Optional[str] = Field(default=None, max_length=80)
    specialty: Optional[str] = Field(default=None, max_length=160)
    clinic_organization: Optional[str] = Field(default=None, max_length=160)
    referral_code: Optional[str] = Field(default=None, max_length=32)
    is_accepting_patients: Optional[bool] = None

    @field_validator("full_name", "license_number", "specialty", "clinic_organization", mode="before")
    @classmethod
    def strip_clinician_fields(cls, v: Optional[str]) -> Optional[str]:
        if isinstance(v, str):
            return v.strip()
        return v

    @field_validator("referral_code", mode="before")
    @classmethod
    def normalize_referral_code(cls, v: Optional[str]) -> Optional[str]:
        if isinstance(v, str):
            cleaned = v.strip().upper()
            return cleaned or None
        return v


class AdminSessionItem(BaseModel):
    """Read-only clinic rehabilitation session monitor record."""

    id: str
    patient_id: str
    patient_name: str = "Patient"
    therapist_name: Optional[str] = None
    exercise_name: str
    exercise_slug: Optional[str] = None
    reps_completed: int = 0
    sets_completed: int = 0
    duration_seconds: int = 0
    is_incomplete: bool = False
    average_form_accuracy_pct: Optional[float] = None
    peak_angle_degrees: Optional[float] = None
    created_at: Optional[datetime] = None


class AdminSessionListResponse(BaseModel):
    """Clinic-wide rehabilitation sessions list."""

    sessions: List[AdminSessionItem] = Field(default_factory=list)
    total: int = 0


class AdminExerciseUsageItem(BaseModel):
    """Clinic-wide utilization & performance summary for one exercise."""

    exercise_name: str
    exercise_slug: Optional[str] = None
    is_active: bool = True
    completed_sessions: int = 0
    incomplete_sessions: int = 0
    total_reps: int = 0
    total_sets: int = 0
    total_duration_seconds: int = 0
    measured_form_accuracy_pct: Optional[float] = None
    peak_angle_degrees: Optional[float] = None
    active_prescriptions_count: int = 0


class AdminTherapistActivityItem(BaseModel):
    """Clinician caseload and clinic activity summary for a reporting period."""

    therapist_user_id: str
    full_name: str
    email: str
    role: UserRole
    is_active: bool = True
    assigned_patients_count: int = 0
    active_prescriptions_count: int = 0
    sessions_in_period: int = 0


class AdminAnalyticsResponse(BaseModel):
    """Clinic-level rehabilitation analytics across a reporting window."""

    period: str = "weekly"
    date_range_label: str = "Last 7 Days"
    total_users: int = 0
    active_users: int = 0
    total_patients: int = 0
    active_patients_in_period: int = 0
    unassigned_patients: int = 0
    total_physiotherapists: int = 0
    active_physiotherapists_in_period: int = 0
    completed_sessions_count: int = 0
    incomplete_sessions_count: int = 0
    total_reps_completed: int = 0
    total_sets_completed: int = 0
    total_duration_seconds: int = 0
    active_prescriptions_count: int = 0
    measured_form_accuracy_pct: Optional[float] = None
    peak_angle_degrees: Optional[float] = None
    exercise_usage: List[AdminExerciseUsageItem] = Field(default_factory=list)
    therapist_activity: List[AdminTherapistActivityItem] = Field(default_factory=list)
    unavailable_notices: List[str] = Field(default_factory=list)
    disclaimer: str = (
        "Clinic operational analytics derived from stored MongoDB records. "
        "Not a clinical efficacy or medical recovery measure."
    )
