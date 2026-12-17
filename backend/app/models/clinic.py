"""Clinic Profile & Settings domain model (Phase 22)."""

from typing import List, Optional
from pydantic import Field
from backend.app.models.base import MongoBaseModel, PyObjectId


DEFAULT_WORKING_DAYS = [
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
]


class ClinicSettingsModel(MongoBaseModel):
    """MongoDB singleton configuration model stored in 'clinic_settings'."""

    settings_key: str = Field(default="primary")

    # Clinic Identity & Contact
    clinic_name: str = Field(default="AI Rehabilitation Coach Clinic", min_length=2, max_length=150)
    logo_url: Optional[str] = Field(default=None, max_length=500)
    address: Optional[str] = Field(default=None, max_length=400)
    phone: Optional[str] = Field(default=None, max_length=40)
    email: Optional[str] = Field(default=None, max_length=120)
    website: Optional[str] = Field(default=None, max_length=200)

    # Operating Hours
    working_days: List[str] = Field(default_factory=lambda: list(DEFAULT_WORKING_DAYS))
    opening_time: str = Field(default="09:00")
    closing_time: str = Field(default="18:00")
    timezone: str = Field(default="UTC", max_length=64)

    # Appointment Preferences
    default_appointment_duration_minutes: int = Field(default=30, ge=10, le=240)
    appointment_slot_interval_minutes: int = Field(default=15, ge=5, le=120)
    booking_buffer_minutes: int = Field(default=0, ge=0, le=60)
    allow_weekend_appointments: bool = Field(default=False)

    # Invoice Defaults
    invoice_prefix: str = Field(default="INV", min_length=2, max_length=12)
    currency: str = Field(default="USD", min_length=3, max_length=8)
    default_tax_rate_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    default_payment_due_days: int = Field(default=14, ge=0, le=180)
    payment_instructions: Optional[str] = Field(default=None, max_length=600)

    # Notification Preferences
    notify_patient_on_appointment: bool = Field(default=True)
    notify_therapist_on_appointment: bool = Field(default=True)
    notify_patient_on_invoice: bool = Field(default=True)
    notify_patient_on_payment: bool = Field(default=True)
    notify_patient_on_clinical_note: bool = Field(default=True)

    updated_by_user_id: Optional[PyObjectId] = Field(default=None)
    updated_by_name: Optional[str] = Field(default=None)
