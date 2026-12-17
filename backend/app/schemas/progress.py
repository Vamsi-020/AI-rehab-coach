"""Pydantic response schemas for progress/analytics endpoints."""

from datetime import datetime
from enum import Enum
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from backend.app.schemas.session import SessionResponse


class AnalyticsPeriod(str, Enum):
    """Supported reporting periods for rehabilitation progress analytics."""

    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    ALL = "all"


class ProgressSummaryResponse(BaseModel):
    """Aggregated recovery metrics for a patient."""

    patient_id: str
    session_count: int = Field(..., description="Total sessions logged")
    avg_form_accuracy_pct: float = Field(..., description="Mean form accuracy across all sessions")
    peak_angle_degrees: Optional[float] = Field(
        default=None, description="All-time best joint angle recorded"
    )
    total_reps_completed: int = Field(..., description="Cumulative reps across all sessions")
    weekly_adherence_pct: float = Field(
        ..., description="Sessions this week vs target (7 sessions/week = 100%)"
    )
    active_streak_days: int = Field(..., description="Current consecutive-day activity streak")
    overall_recovery_score: float = Field(
        ..., description="Composite 0-100 recovery score derived from accuracy and adherence"
    )
    recent_sessions: List[SessionResponse] = Field(
        default_factory=list, description="Last 5 sessions for the history table"
    )


# ---------------------------------------------------------------------------
# Phase 15 — Extended Analytics Schemas
# ---------------------------------------------------------------------------


class AnalyticsTrendPoint(BaseModel):
    """A single data point on a time-series chart."""

    date: str = Field(..., description="ISO date string YYYY-MM-DD")
    value: float = Field(..., description="Metric value for this date")
    label: Optional[str] = Field(default=None, description="Human-readable label")


class ExerciseAnalyticsSummary(BaseModel):
    """Aggregated performance metrics for one exercise type."""

    exercise_name: str
    exercise_slug: Optional[str] = None
    is_active: bool = True
    session_count: int = Field(..., description="Sessions performed for this exercise")
    completed_sessions_count: int = Field(default=0, description="Completed sessions count")
    incomplete_sessions_count: int = Field(default=0, description="Incomplete or partial sessions count")
    missed_routines_count: int = Field(default=0, description="Missed scheduled routine days in reporting window")
    total_sets: int = Field(default=0, description="Total sets completed for this exercise")
    total_reps: int = Field(..., description="Total repetitions for this exercise")
    prescribed_reps_total: Optional[int] = Field(default=None, description="Target prescribed repetitions across period")
    prescribed_sets_total: Optional[int] = Field(default=None, description="Target prescribed sets across period")
    completion_rate_pct: Optional[float] = Field(default=None, description="Completed vs prescribed repetition ratio")
    total_duration_seconds: int = Field(default=0, description="Total recorded active duration in seconds")
    avg_duration_seconds: int = Field(default=0, description="Average session duration in seconds")
    avg_form_accuracy_pct: float = Field(..., description="Average form accuracy across scored sessions")
    measured_form_accuracy_pct: Optional[float] = Field(
        default=None, description="Measured accuracy mean (None when no scored sessions exist)"
    )
    best_form_accuracy_pct: float = Field(..., description="Best single-session form accuracy")
    peak_angle_degrees: Optional[float] = Field(
        default=None, description="Best peak angle achieved"
    )
    measured_quality_count: int = Field(default=0, description="Sessions with measured movement-quality score")
    measured_angle_count: int = Field(default=0, description="Sessions with measured peak joint angle")
    last_performed: Optional[str] = Field(
        default=None, description="ISO datetime of most recent session"
    )


class SessionHistoryItem(BaseModel):
    """One row in the full session history list."""

    id: str
    exercise_name: str
    exercise_slug: Optional[str] = None
    sets_completed: int
    reps_completed: int
    duration_seconds: int = 0
    average_form_accuracy_pct: float
    measured_accuracy_pct: Optional[float] = None
    peak_angle_degrees: Optional[float] = None
    is_incomplete: bool = False
    notes: Optional[str] = None
    created_at: str = Field(..., description="ISO datetime string")
    performance_label: str = Field(
        ..., description="Descriptive label derived from form accuracy"
    )


class SessionHistoryResponse(BaseModel):
    """Paginated session history for the authenticated patient."""

    sessions: List[SessionHistoryItem]
    total: int = Field(..., description="Total sessions in history")
    page: int = Field(..., description="Current page number (1-indexed)")
    page_size: int = Field(..., description="Items per page")
    exercise_filter: Optional[str] = Field(
        default=None, description="Applied exercise name filter"
    )


class DetailedProgressResponse(BaseModel):
    """Full analytics summary used by the Progress Page across reporting periods."""

    patient_id: str
    period: str = Field(default="all", description="Reporting period: daily | weekly | monthly | all")
    date_range_label: str = Field(default="All Time", description="Human-readable reporting window")
    # Core counts
    session_count: int
    completed_sessions_count: int = 0
    incomplete_sessions_count: int = 0
    missed_routines_count: int = 0
    total_sets_completed: int = 0
    total_reps_completed: int
    prescribed_reps_total: int = 0
    prescribed_sets_total: int = 0
    reps_completion_pct: Optional[float] = None
    consistency_pct: Optional[float] = None
    total_duration_seconds: int = 0
    avg_duration_seconds: int = 0
    # Accuracy metrics
    avg_form_accuracy_pct: float
    measured_form_accuracy_pct: Optional[float] = None
    measured_quality_sessions_count: int = 0
    measured_angle_sessions_count: int = 0
    peak_angle_degrees: Optional[float] = None
    # Adherence and streak
    weekly_adherence_pct: float
    active_streak_days: int
    # Composite score — application-defined, not a clinical score
    overall_score: float = Field(
        ...,
        description="Application-defined composite score (0-100). Not a medical or clinical score.",
    )
    # Trend data for charts (last 30 sessions max)
    quality_trend: List[AnalyticsTrendPoint] = Field(
        default_factory=list,
        description="Measured form accuracy over time for chart rendering",
    )
    reps_trend: List[AnalyticsTrendPoint] = Field(
        default_factory=list,
        description="Reps per session over time for chart rendering",
    )
    # Per-exercise breakdown
    exercise_breakdown: List[ExerciseAnalyticsSummary] = Field(
        default_factory=list,
        description="Performance summary grouped by exercise",
    )
    # Recent sessions
    recent_sessions: List[SessionHistoryItem] = Field(
        default_factory=list,
        description="Recent sessions in the reporting period",
    )
    unavailable_notices: List[str] = Field(
        default_factory=list,
        description="Explicit notices describing missing/unavailable metrics or incomplete sessions",
    )
    metrics_availability: Dict[str, str] = Field(
        default_factory=dict,
        description="Availability status ('measured' | 'unavailable') per metric category",
    )
    disclaimer: str = Field(
        default=(
            "Application-defined performance metrics. "
            "Not a medical diagnosis or clinical recovery score."
        ),
    )
