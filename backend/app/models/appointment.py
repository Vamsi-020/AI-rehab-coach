"""Appointment scheduling domain models (Phase 20)."""

from datetime import datetime
from enum import Enum
from typing import Optional
from pydantic import Field
from backend.app.models.base import MongoBaseModel, PyObjectId


class AppointmentStatus(str, Enum):
    """Supported clinic appointment lifecycle statuses."""

    SCHEDULED = "scheduled"
    CONFIRMED = "confirmed"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    NO_SHOW = "no_show"
    RESCHEDULED = "rescheduled"


# Statuses that actively reserve time slots on therapist and patient calendars.
BLOCKING_APPOINTMENT_STATUSES = {
    AppointmentStatus.SCHEDULED.value,
    AppointmentStatus.CONFIRMED.value,
    AppointmentStatus.RESCHEDULED.value,
}


class AppointmentType(str, Enum):
    """Clinical rehabilitation appointment categories."""

    INITIAL_ASSESSMENT = "initial_assessment"
    FOLLOW_UP = "follow_up"
    REHAB_SESSION = "rehab_session"
    PROGRESS_REVIEW = "progress_review"
    CONSULTATION = "consultation"
    DISCHARGE_REVIEW = "discharge_review"


class AppointmentModel(MongoBaseModel):
    """MongoDB schema for the 'appointments' collection."""

    patient_id: PyObjectId = Field(..., description="Canonical patient User ID (or profile reference)")
    patient_user_id: PyObjectId = Field(..., description="Patient User ID (users._id)")
    patient_profile_id: Optional[PyObjectId] = Field(
        default=None, description="Patient profile document ID (patients._id)"
    )
    therapist_user_id: PyObjectId = Field(..., description="Assigned physiotherapist User ID (users._id)")
    therapist_profile_id: Optional[PyObjectId] = Field(
        default=None, description="Physiotherapist profile document ID (therapists._id)"
    )

    appointment_date: str = Field(..., description="Local calendar date in YYYY-MM-DD")
    start_time: str = Field(..., description="Local start time in 24h HH:MM")
    end_time: str = Field(..., description="Local end time in 24h HH:MM")
    duration_minutes: int = Field(..., ge=10, le=240, description="Duration in minutes")
    timezone: str = Field(default="UTC", description="IANA timezone or UTC offset label")
    timezone_offset_minutes: int = Field(
        default=0,
        ge=-720,
        le=840,
        description="Minutes ahead of UTC used when resolving local appointment time",
    )

    start_at_utc: datetime = Field(..., description="Canonical UTC start timestamp")
    end_at_utc: datetime = Field(..., description="Canonical UTC end timestamp")

    appointment_type: AppointmentType = Field(
        default=AppointmentType.REHAB_SESSION,
        description="Clinical category of the appointment",
    )
    reason: str = Field(..., min_length=2, max_length=300, description="Reason for appointment")
    clinical_notes: Optional[str] = Field(
        default=None, max_length=2000, description="Optional internal clinician/admin notes"
    )
    status: AppointmentStatus = Field(
        default=AppointmentStatus.SCHEDULED,
        description="Appointment status",
    )
    cancellation_reason: Optional[str] = Field(
        default=None, max_length=500, description="Reason recorded when cancelled"
    )

    created_by_user_id: PyObjectId = Field(..., description="Creator User ID")
    created_by_role: str = Field(..., description="Creator role at time of booking")
    updated_by_user_id: Optional[PyObjectId] = Field(default=None, description="Last editor User ID")
    rescheduled_from_start_at_utc: Optional[datetime] = Field(
        default=None, description="Previous UTC start time when rescheduled"
    )
