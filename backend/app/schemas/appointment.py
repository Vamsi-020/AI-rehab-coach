"""Pydantic schemas and timezone/date-time validation for Appointment Management (Phase 20)."""

import re
from datetime import date, datetime, time, timedelta, timezone as dt_timezone
from typing import List, Optional, Tuple
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.app.models.appointment import AppointmentStatus, AppointmentType

# Curated fallback UTC offset map (minutes ahead of UTC) for Windows environments
# where optional Python tzdata may not be installed. ZoneInfo is checked first.
_FALLBACK_TIMEZONE_OFFSETS_MIN = {
    "utc": 0,
    "z": 0,
    "gmt": 0,
    "etc/utc": 0,
    "etc/gmt": 0,
    "asia/kolkata": 330,
    "asia/calcutta": 330,
    "ist": 330,
    "america/new_york": -300,
    "america/chicago": -360,
    "america/denver": -420,
    "america/los_angeles": -480,
    "europe/london": 0,
    "europe/paris": 60,
    "europe/berlin": 60,
    "asia/dubai": 240,
    "asia/singapore": 480,
    "asia/tokyo": 540,
    "australia/sydney": 600,
}

_UTC_OFFSET_RE = re.compile(r"^(?:UTC|GMT)?([+-])(\d{1,2}):?(\d{2})$", re.IGNORECASE)
_TIME_HM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_DATE_YMD_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_STATUS_ALIASES = {
    "scheduled": AppointmentStatus.SCHEDULED,
    "confirmed": AppointmentStatus.CONFIRMED,
    "completed": AppointmentStatus.COMPLETED,
    "cancelled": AppointmentStatus.CANCELLED,
    "canceled": AppointmentStatus.CANCELLED,
    "no_show": AppointmentStatus.NO_SHOW,
    "no-show": AppointmentStatus.NO_SHOW,
    "noshow": AppointmentStatus.NO_SHOW,
    "rescheduled": AppointmentStatus.RESCHEDULED,
}

_TYPE_ALIASES = {
    "initial_assessment": AppointmentType.INITIAL_ASSESSMENT,
    "initial-assessment": AppointmentType.INITIAL_ASSESSMENT,
    "initial assessment": AppointmentType.INITIAL_ASSESSMENT,
    "follow_up": AppointmentType.FOLLOW_UP,
    "follow-up": AppointmentType.FOLLOW_UP,
    "follow up": AppointmentType.FOLLOW_UP,
    "rehab_session": AppointmentType.REHAB_SESSION,
    "rehab-session": AppointmentType.REHAB_SESSION,
    "rehab session": AppointmentType.REHAB_SESSION,
    "progress_review": AppointmentType.PROGRESS_REVIEW,
    "progress-review": AppointmentType.PROGRESS_REVIEW,
    "progress review": AppointmentType.PROGRESS_REVIEW,
    "consultation": AppointmentType.CONSULTATION,
    "discharge_review": AppointmentType.DISCHARGE_REVIEW,
    "discharge-review": AppointmentType.DISCHARGE_REVIEW,
    "discharge review": AppointmentType.DISCHARGE_REVIEW,
}


def normalize_appointment_status(value: str | AppointmentStatus) -> AppointmentStatus:
    """Normalize display or canonical status labels (e.g. 'No-show' -> AppointmentStatus.NO_SHOW)."""
    if isinstance(value, AppointmentStatus):
        return value
    key = str(value or "").strip().lower()
    if key in _STATUS_ALIASES:
        return _STATUS_ALIASES[key]
    raise ValueError(
        "Invalid appointment status. Allowed: Scheduled, Confirmed, Completed, Cancelled, No-show, Rescheduled."
    )


def normalize_appointment_type(value: str | AppointmentType) -> AppointmentType:
    """Normalize display or canonical appointment type strings."""
    if isinstance(value, AppointmentType):
        return value
    key = str(value or "").strip().lower()
    if key in _TYPE_ALIASES:
        return _TYPE_ALIASES[key]
    raise ValueError(
        "Invalid appointment type. Allowed: initial_assessment, follow_up, rehab_session, "
        "progress_review, consultation, discharge_review."
    )


def resolve_timezone(
    tz_name: Optional[str],
    tz_offset_minutes: Optional[int] = None,
) -> Tuple[str, dt_timezone, int]:
    """Validate and resolve a timezone string + offset into a Python tzinfo cleanly."""
    clean_name = str(tz_name or "UTC").strip()
    if not clean_name:
        clean_name = "UTC"

    # Explicit UTC/offset notation e.g. '+05:30', 'UTC+05:30', 'UTC'
    upper_key = clean_name.lower()
    offset_match = _UTC_OFFSET_RE.match(clean_name)
    if offset_match:
        sign = 1 if offset_match.group(1) == "+" else -1
        hours = int(offset_match.group(2))
        mins = int(offset_match.group(3))
        if hours > 14 or mins >= 60:
            raise ValueError(f"Invalid UTC offset timezone: '{clean_name}'.")
        total_min = sign * (hours * 60 + mins)
        if not -720 <= total_min <= 840:
            raise ValueError(f"Timezone offset out of range: '{clean_name}'.")
        return clean_name, dt_timezone(timedelta(minutes=total_min)), total_min

    # Try stdlib ZoneInfo when tzdata is available (Linux / macOS / production containers)
    try:
        from zoneinfo import ZoneInfo

        zi = ZoneInfo(clean_name)
        ref_dt = datetime(2026, 6, 1, 12, 0, tzinfo=zi)
        if tz_offset_minutes is not None:
            return clean_name, dt_timezone(timedelta(minutes=int(tz_offset_minutes))), int(tz_offset_minutes)
        computed_min = int((ref_dt.utcoffset() or timedelta(0)).total_seconds() // 60)
        return clean_name, dt_timezone(timedelta(minutes=computed_min)), computed_min
    except Exception:
        pass

    # Fallback: explicit browser offset with plausible IANA Zone/Area format, or known table
    if tz_offset_minutes is not None:
        if "/" in clean_name or upper_key in _FALLBACK_TIMEZONE_OFFSETS_MIN:
            off = int(tz_offset_minutes)
            if not -720 <= off <= 840:
                raise ValueError("Timezone offset must be between -720 and +840 minutes.")
            return clean_name, dt_timezone(timedelta(minutes=off)), off

    if upper_key in _FALLBACK_TIMEZONE_OFFSETS_MIN:
        off = _FALLBACK_TIMEZONE_OFFSETS_MIN[upper_key]
        return clean_name, dt_timezone(timedelta(minutes=off)), off

    raise ValueError(f"Unsupported or invalid timezone identifier: '{clean_name}'.")


def parse_appointment_window(
    appointment_date_str: str,
    start_time_str: str,
    end_time_str: Optional[str] = None,
    duration_minutes: Optional[int] = None,
    timezone_name: str = "UTC",
    timezone_offset_minutes: Optional[int] = None,
) -> Tuple[str, str, str, int, str, int, datetime, datetime]:
    """Validate calendar date, start/end/duration, and compute UTC boundaries.

    Returns:
        (appointment_date, start_time, end_time, duration_minutes,
         canonical_tz_name, tz_offset_min, start_at_utc, end_at_utc)
    """
    date_clean = str(appointment_date_str or "").strip()
    if not _DATE_YMD_RE.match(date_clean):
        raise ValueError("appointment_date must be in YYYY-MM-DD format.")
    try:
        parsed_date = date.fromisoformat(date_clean)
    except ValueError as exc:
        raise ValueError(f"Invalid calendar date: '{date_clean}'.") from exc

    start_clean = str(start_time_str or "").strip()
    start_match = _TIME_HM_RE.match(start_clean)
    if not start_match:
        raise ValueError("start_time must be in 24-hour HH:MM format (e.g. '09:30').")
    start_t = time(hour=int(start_match.group(1)), minute=int(start_match.group(2)))

    tz_label, tz_info, resolved_offset_min = resolve_timezone(timezone_name, timezone_offset_minutes)
    local_start = datetime.combine(parsed_date, start_t, tzinfo=tz_info)

    if end_time_str is not None and str(end_time_str).strip():
        end_clean = str(end_time_str).strip()
        end_match = _TIME_HM_RE.match(end_clean)
        if not end_match:
            raise ValueError("end_time must be in 24-hour HH:MM format (e.g. '10:15').")
        end_t = time(hour=int(end_match.group(1)), minute=int(end_match.group(2)))
        local_end = datetime.combine(parsed_date, end_t, tzinfo=tz_info)
        if local_end <= local_start:
            raise ValueError("end_time must be strictly after start_time on the appointment date.")
        computed_duration = int((local_end - local_start).total_seconds() // 60)
        if computed_duration < 10 or computed_duration > 240:
            raise ValueError("Appointment duration must be between 10 and 240 minutes.")
        if duration_minutes is not None and int(duration_minutes) != computed_duration:
            raise ValueError(
                f"duration_minutes ({duration_minutes}) does not match start_time/end_time span ({computed_duration} min)."
            )
        final_duration = computed_duration
        final_end_str = end_clean
    elif duration_minutes is not None:
        final_duration = int(duration_minutes)
        if final_duration < 10 or final_duration > 240:
            raise ValueError("duration_minutes must be between 10 and 240 minutes.")
        local_end = local_start + timedelta(minutes=final_duration)
        if local_end.date() != local_start.date():
            raise ValueError("Appointment must start and end on the same local calendar date.")
        final_end_str = local_end.strftime("%H:%M")
    else:
        raise ValueError("Either end_time or duration_minutes must be provided.")

    start_at_utc = local_start.astimezone(dt_timezone.utc).replace(tzinfo=None)
    end_at_utc = local_end.astimezone(dt_timezone.utc).replace(tzinfo=None)

    return (
        date_clean,
        start_clean,
        final_end_str,
        final_duration,
        tz_label,
        resolved_offset_min,
        start_at_utc,
        end_at_utc,
    )


class AppointmentCreateRequest(BaseModel):
    """Payload to schedule a new clinic or physiotherapy appointment."""

    model_config = ConfigDict(extra="forbid")

    patient_id: str = Field(..., min_length=1, description="Target patient user ID or profile ID")
    therapist_user_id: Optional[str] = Field(
        default=None,
        description="Assigned physiotherapist user ID (required for Admin if patient has no default, or validated)",
    )
    appointment_date: str = Field(..., description="Calendar date YYYY-MM-DD")
    start_time: str = Field(..., description="24-hour HH:MM")
    end_time: Optional[str] = Field(default=None, description="24-hour HH:MM")
    duration_minutes: Optional[int] = Field(default=None, ge=10, le=240)
    timezone: str = Field(default="UTC", max_length=64)
    timezone_offset_minutes: Optional[int] = Field(default=None, ge=-720, le=840)

    appointment_type: AppointmentType = Field(default=AppointmentType.REHAB_SESSION)
    reason: str = Field(..., min_length=2, max_length=300)
    clinical_notes: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("appointment_type", mode="before")
    @classmethod
    def _v_type(cls, v):
        return normalize_appointment_type(v)

    @model_validator(mode="after")
    def _validate_window(self):
        # Default 30 minutes when neither end_time nor duration_minutes is supplied
        dur = self.duration_minutes if self.end_time or self.duration_minutes else 30
        parse_appointment_window(
            self.appointment_date,
            self.start_time,
            end_time_str=self.end_time,
            duration_minutes=dur,
            timezone_name=self.timezone,
            timezone_offset_minutes=self.timezone_offset_minutes,
        )
        self.duration_minutes = dur if self.end_time is None else self.duration_minutes
        return self


class AppointmentUpdateRequest(BaseModel):
    """Payload to update appointment details (with full conflict re-validation if time/participants change)."""

    model_config = ConfigDict(extra="forbid")

    therapist_user_id: Optional[str] = Field(default=None)
    appointment_date: Optional[str] = Field(default=None)
    start_time: Optional[str] = Field(default=None)
    end_time: Optional[str] = Field(default=None)
    duration_minutes: Optional[int] = Field(default=None, ge=10, le=240)
    timezone: Optional[str] = Field(default=None, max_length=64)
    timezone_offset_minutes: Optional[int] = Field(default=None, ge=-720, le=840)
    appointment_type: Optional[AppointmentType] = Field(default=None)
    reason: Optional[str] = Field(default=None, min_length=2, max_length=300)
    clinical_notes: Optional[str] = Field(default=None, max_length=2000)
    status: Optional[AppointmentStatus] = Field(default=None)

    @field_validator("appointment_type", mode="before")
    @classmethod
    def _v_type(cls, v):
        if v is None:
            return None
        return normalize_appointment_type(v)

    @field_validator("status", mode="before")
    @classmethod
    def _v_status(cls, v):
        if v is None:
            return None
        return normalize_appointment_status(v)


class AppointmentRescheduleRequest(BaseModel):
    """Payload to reschedule an existing appointment to a new date/time window."""

    model_config = ConfigDict(extra="forbid")

    appointment_date: str = Field(..., description="New date YYYY-MM-DD")
    start_time: str = Field(..., description="New start time HH:MM")
    end_time: Optional[str] = Field(default=None)
    duration_minutes: Optional[int] = Field(default=None, ge=10, le=240)
    timezone: Optional[str] = Field(default=None, max_length=64)
    timezone_offset_minutes: Optional[int] = Field(default=None, ge=-720, le=840)
    reason: Optional[str] = Field(default=None, min_length=2, max_length=300)
    clinical_notes: Optional[str] = Field(default=None, max_length=2000)


class AppointmentCancelRequest(BaseModel):
    """Payload to cancel an appointment."""

    model_config = ConfigDict(extra="forbid")

    cancellation_reason: Optional[str] = Field(default=None, max_length=500)


class AppointmentStatusUpdateRequest(BaseModel):
    """Payload to transition an appointment's status."""

    model_config = ConfigDict(extra="forbid")

    status: AppointmentStatus = Field(...)
    clinical_notes: Optional[str] = Field(default=None, max_length=2000)
    cancellation_reason: Optional[str] = Field(default=None, max_length=500)

    @field_validator("status", mode="before")
    @classmethod
    def _v_status(cls, v):
        return normalize_appointment_status(v)


class AppointmentResponse(BaseModel):
    """Full appointment response returned to authorized Admins and Physiotherapists."""

    id: str
    patient_id: str
    patient_user_id: str
    patient_name: str
    patient_email: Optional[str] = None
    therapist_user_id: str
    therapist_name: str
    appointment_date: str
    start_time: str
    end_time: str
    duration_minutes: int
    timezone: str
    timezone_offset_minutes: int = 0
    start_at_utc: datetime
    end_at_utc: datetime
    appointment_type: AppointmentType
    reason: str
    clinical_notes: Optional[str] = None
    status: AppointmentStatus
    cancellation_reason: Optional[str] = None
    created_by_user_id: str
    created_by_role: str
    rescheduled_from_start_at_utc: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class PatientAppointmentResponse(BaseModel):
    """Read-only appointment response scoped for the authenticated Patient (omits internal clinical notes)."""

    id: str
    patient_id: str
    therapist_user_id: str
    therapist_name: str
    appointment_date: str
    start_time: str
    end_time: str
    duration_minutes: int
    timezone: str
    timezone_offset_minutes: int = 0
    start_at_utc: datetime
    end_at_utc: datetime
    appointment_type: AppointmentType
    reason: str
    status: AppointmentStatus
    cancellation_reason: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class AppointmentStatsResponse(BaseModel):
    """Aggregate clinic or physiotherapist appointment counts."""

    total: int = 0
    today_count: int = 0
    upcoming_count: int = 0
    scheduled_count: int = 0
    confirmed_count: int = 0
    rescheduled_count: int = 0
    completed_count: int = 0
    cancelled_count: int = 0
    no_show_count: int = 0


class AppointmentListResponse(BaseModel):
    """Paginated/filtered list of clinic or physiotherapist appointments plus stats."""

    appointments: List[AppointmentResponse]
    stats: AppointmentStatsResponse
    total: int


class PatientAppointmentListResponse(BaseModel):
    """Patient read-only appointment list plus summary counts."""

    appointments: List[PatientAppointmentResponse]
    upcoming: List[PatientAppointmentResponse]
    past: List[PatientAppointmentResponse]
    total: int
