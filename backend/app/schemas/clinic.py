"""Pydantic schemas and strict validation for Clinic Profile & Settings (Phase 22)."""

from datetime import datetime
import re
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from backend.app.models.clinic import DEFAULT_WORKING_DAYS
from backend.app.schemas.appointment import resolve_timezone

VALID_DAYS_SET = {
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
}
_ORDERED_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_TIME_HM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_PREFIX_RE = re.compile(r"^[A-Z0-9][A-Z0-9-]{1,11}$")
_CURRENCY_SET = {"USD", "INR", "EUR", "GBP", "CAD", "AUD"}


def _validate_safe_url(raw: Optional[str], field_name: str, allow_data_image: bool = False) -> Optional[str]:
    if raw is None:
        return None
    clean = str(raw).strip()
    if not clean:
        return None
    lower = clean.lower()
    if lower.startswith("javascript:") or lower.startswith("vbscript:"):
        raise ValueError(f"{field_name} contains an unsafe URL scheme.")
    if allow_data_image and lower.startswith("data:image/"):
        if len(clean) > 250000:
            raise ValueError(f"{field_name} embedded image exceeds maximum size.")
        return clean
    if lower.startswith("http://") or lower.startswith("https://") or lower.startswith("/"):
        return clean
    raise ValueError(f"{field_name} must start with https://, http://, or /.")


class ClinicSettingsResponse(BaseModel):
    """Full Clinic Profile & Settings returned to Admin users."""

    clinic_name: str = "AI Rehabilitation Coach Clinic"
    logo_url: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    website: Optional[str] = None

    working_days: List[str] = Field(default_factory=lambda: list(DEFAULT_WORKING_DAYS))
    opening_time: str = "09:00"
    closing_time: str = "18:00"
    timezone: str = "UTC"

    default_appointment_duration_minutes: int = 30
    appointment_slot_interval_minutes: int = 15
    booking_buffer_minutes: int = 0
    allow_weekend_appointments: bool = False

    invoice_prefix: str = "INV"
    currency: str = "USD"
    default_tax_rate_pct: float = 0.0
    default_payment_due_days: int = 14
    payment_instructions: Optional[str] = None

    notify_patient_on_appointment: bool = True
    notify_therapist_on_appointment: bool = True
    notify_patient_on_invoice: bool = True
    notify_patient_on_payment: bool = True
    notify_patient_on_clinical_note: bool = True

    updated_by_name: Optional[str] = None
    updated_at: Optional[datetime] = None


class PublicClinicProfileResponse(BaseModel):
    """Read-only clinic details exposed to Physiotherapists and Patients (excludes admin internals)."""

    clinic_name: str = "AI Rehabilitation Coach Clinic"
    logo_url: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    website: Optional[str] = None

    working_days: List[str] = Field(default_factory=lambda: list(DEFAULT_WORKING_DAYS))
    opening_time: str = "09:00"
    closing_time: str = "18:00"
    timezone: str = "UTC"

    default_appointment_duration_minutes: int = 30
    appointment_slot_interval_minutes: int = 15
    allow_weekend_appointments: bool = False

    currency: str = "USD"
    payment_instructions: Optional[str] = None


class ClinicSettingsUpdateRequest(BaseModel):
    """Admin-only payload to update Clinic Profile & Settings."""

    model_config = ConfigDict(extra="forbid")

    clinic_name: Optional[str] = Field(default=None, min_length=2, max_length=150)
    logo_url: Optional[str] = Field(default=None, max_length=260000)
    address: Optional[str] = Field(default=None, max_length=400)
    phone: Optional[str] = Field(default=None, max_length=40)
    email: Optional[EmailStr | str] = Field(default=None, max_length=120)
    website: Optional[str] = Field(default=None, max_length=200)

    working_days: Optional[List[str]] = Field(default=None)
    opening_time: Optional[str] = Field(default=None)
    closing_time: Optional[str] = Field(default=None)
    timezone: Optional[str] = Field(default=None, max_length=64)

    default_appointment_duration_minutes: Optional[int] = Field(default=None, ge=10, le=240)
    appointment_slot_interval_minutes: Optional[int] = Field(default=None, ge=5, le=120)
    booking_buffer_minutes: Optional[int] = Field(default=None, ge=0, le=60)
    allow_weekend_appointments: Optional[bool] = Field(default=None)

    invoice_prefix: Optional[str] = Field(default=None, min_length=2, max_length=12)
    currency: Optional[str] = Field(default=None, min_length=3, max_length=8)
    default_tax_rate_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    default_payment_due_days: Optional[int] = Field(default=None, ge=0, le=180)
    payment_instructions: Optional[str] = Field(default=None, max_length=600)

    notify_patient_on_appointment: Optional[bool] = Field(default=None)
    notify_therapist_on_appointment: Optional[bool] = Field(default=None)
    notify_patient_on_invoice: Optional[bool] = Field(default=None)
    notify_patient_on_payment: Optional[bool] = Field(default=None)
    notify_patient_on_clinical_note: Optional[bool] = Field(default=None)

    @field_validator("logo_url")
    @classmethod
    def _v_logo(cls, v):
        return _validate_safe_url(v, "logo_url", allow_data_image=True)

    @field_validator("website")
    @classmethod
    def _v_web(cls, v):
        return _validate_safe_url(v, "website", allow_data_image=False)

    @field_validator("email")
    @classmethod
    def _v_email(cls, v):
        if v is None:
            return None
        clean = str(v).strip()
        if not clean:
            return None
        if "@" not in clean or "." not in clean.split("@")[-1]:
            raise ValueError("Please provide a valid clinic email address.")
        return clean

    @field_validator("working_days")
    @classmethod
    def _v_days(cls, v):
        if v is None:
            return None
        normalized = [str(d).strip().lower() for d in v if str(d).strip()]
        invalid = [d for d in normalized if d not in VALID_DAYS_SET]
        if invalid:
            raise ValueError(f"Invalid working day(s): {', '.join(invalid)}.")
        deduped = [d for d in _ORDERED_DAYS if d in set(normalized)]
        if not deduped:
            raise ValueError("At least one working day must be selected.")
        return deduped

    @field_validator("opening_time", "closing_time")
    @classmethod
    def _v_hm(cls, v):
        if v is None:
            return None
        clean = str(v).strip()
        if not _TIME_HM_RE.match(clean):
            raise ValueError("Time must be in 24-hour HH:MM format.")
        return clean

    @field_validator("timezone")
    @classmethod
    def _v_tz(cls, v):
        if v is None:
            return None
        tz_label, _, _ = resolve_timezone(v)
        return tz_label

    @field_validator("invoice_prefix")
    @classmethod
    def _v_prefix(cls, v):
        if v is None:
            return None
        clean = str(v).strip().upper()
        if not _PREFIX_RE.match(clean):
            raise ValueError("invoice_prefix must be 2–12 uppercase letters, digits, or hyphens.")
        return clean

    @field_validator("currency")
    @classmethod
    def _v_currency(cls, v):
        if v is None:
            return None
        clean = str(v).strip().upper()
        if clean not in _CURRENCY_SET:
            raise ValueError(f"Unsupported currency '{clean}'. Allowed: {', '.join(sorted(_CURRENCY_SET))}.")
        return clean

    @model_validator(mode="after")
    def _v_hours(self):
        if self.opening_time and self.closing_time and self.closing_time <= self.opening_time:
            raise ValueError("closing_time must be strictly after opening_time.")
        return self
