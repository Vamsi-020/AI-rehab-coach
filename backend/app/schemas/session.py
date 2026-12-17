"""Pydantic request/response schemas for rehabilitation session endpoints."""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class SessionCreateRequest(BaseModel):
    """Body schema for POST /api/v1/sessions."""

    exercise_id: str = Field(..., min_length=1, description="Exercise ObjectId or canonical slug")
    exercise_slug: Optional[str] = Field(default=None, description="Exercise URL slug")
    exercise_name: str = Field(..., min_length=1, description="Human-readable exercise name")
    assignment_id: Optional[str] = Field(default=None, description="Linked exercise assignment ID")
    sets_completed: int = Field(..., ge=0, le=100, description="Number of sets completed")
    reps_completed: int = Field(..., ge=0, le=5000, description="Total repetitions completed")
    duration_seconds: int = Field(default=0, ge=0, le=86400, description="Active exercise duration in seconds")
    average_form_accuracy_pct: Optional[float] = Field(
        default=None, ge=0.0, le=100.0, description="AI-computed form accuracy percentage, or None if unavailable"
    )
    peak_angle_degrees: Optional[float] = Field(
        default=None, ge=0.0, le=360.0, description="Peak joint angle reached during the session (degrees)"
    )
    compensation_flags: List[str] = Field(
        default_factory=list, max_length=25, description="Posture/compensation warnings recorded"
    )
    client_session_id: Optional[str] = Field(
        default=None, max_length=128, description="Client-generated idempotency key to prevent duplicate submissions"
    )
    notes: Optional[str] = Field(
        default=None, max_length=500, description="Optional patient or therapist notes"
    )


class SessionResponse(BaseModel):
    """Full session record returned to the client."""

    id: str
    patient_id: str
    exercise_id: str
    exercise_slug: Optional[str] = None
    exercise_name: str
    assignment_id: Optional[str] = None
    sets_completed: int
    reps_completed: int
    duration_seconds: int = 0
    average_form_accuracy_pct: Optional[float] = None
    peak_angle_degrees: Optional[float] = None
    compensation_flags: List[str] = Field(default_factory=list)
    client_session_id: Optional[str] = None
    notes: Optional[str] = None
    created_at: datetime

    model_config = {"from_attributes": True}
