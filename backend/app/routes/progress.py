"""Progress and analytics API endpoints.

Phase 14 (existing):
    GET /progress/me — Aggregated recovery summary (backwards-compatible).

Phase 15 (new):
    GET /progress/analytics      — Detailed analytics with trend data & exercise breakdown.
    GET /progress/history        — Paginated session history with optional exercise filter.
    GET /progress/exercises      — Per-exercise performance breakdown.

All endpoints require a valid Bearer JWT token.
Patient identity is derived from the token — frontend cannot request another patient's data.
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from backend.app.core.dependencies import get_current_active_user
from backend.app.models.user import UserRole
from backend.app.schemas.progress import (
    AnalyticsPeriod,
    DetailedProgressResponse,
    ExerciseAnalyticsSummary,
    ProgressSummaryResponse,
    SessionHistoryResponse,
)
from backend.app.services.analytics_service import (
    build_patient_report_payload,
    get_detailed_analytics,
    get_exercise_progress,
    get_session_history,
)
from backend.app.services.progress_service import get_progress_summary
from backend.app.utils.pdf_report import build_patient_progress_pdf

router = APIRouter(prefix="/progress", tags=["Progress"])


# ---------------------------------------------------------------------------
# Phase 14 (preserved, backwards-compatible)
# ---------------------------------------------------------------------------

@router.get(
    "/me",
    response_model=ProgressSummaryResponse,
    summary="Get the current patient's recovery progress summary",
)
async def get_my_progress(
    current_user: dict = Depends(get_current_active_user),
) -> ProgressSummaryResponse:
    """Return aggregated recovery metrics for the authenticated patient."""
    patient_id = str(current_user["_id"])
    return await get_progress_summary(patient_id=patient_id)


# ---------------------------------------------------------------------------
# Phase 15 & Phase 11 — Extended Analytics & PDF Report Endpoints
# ---------------------------------------------------------------------------

@router.get(
    "/analytics",
    response_model=DetailedProgressResponse,
    summary="Get detailed analytics with period views, trend data, and exercise breakdown",
    description=(
        "Returns comprehensive performance analytics across daily, weekly, monthly, or all-time views "
        "including measured quality trends, prescribed vs. completed repetitions, and per-exercise breakdowns. "
        "All metrics are application-defined. Not a medical or clinical score."
    ),
)
async def get_my_analytics(
    period: AnalyticsPeriod = Query(
        default=AnalyticsPeriod.ALL,
        description="Reporting period: daily | weekly | monthly | all",
    ),
    current_user: dict = Depends(get_current_active_user),
) -> DetailedProgressResponse:
    """Return full analytics summary scoped strictly to the authenticated user's JWT."""
    patient_id = str(current_user["_id"])
    return await get_detailed_analytics(patient_id=patient_id, period=period.value)


@router.get(
    "/history",
    response_model=SessionHistoryResponse,
    summary="Paginated session history with optional exercise filter",
)
async def get_my_history(
    current_user: dict = Depends(get_current_active_user),
    page: int = Query(default=1, ge=1, description="Page number (1-indexed)"),
    page_size: int = Query(default=20, ge=1, le=50, description="Items per page (max 50)"),
    exercise: Optional[str] = Query(
        default=None,
        description="Optional exercise name filter (case-insensitive substring match)",
    ),
) -> SessionHistoryResponse:
    """Return paginated session history for the authenticated patient."""
    patient_id = str(current_user["_id"])
    return await get_session_history(
        patient_id=patient_id,
        page=page,
        page_size=page_size,
        exercise_filter=exercise,
    )


@router.get(
    "/exercises",
    response_model=List[ExerciseAnalyticsSummary],
    summary="Per-exercise performance breakdown",
)
async def get_my_exercise_progress(
    current_user: dict = Depends(get_current_active_user),
    exercise: Optional[str] = Query(
        default=None,
        description="Optional exercise name filter (case-insensitive substring match)",
    ),
    period: AnalyticsPeriod = Query(
        default=AnalyticsPeriod.ALL,
        description="Reporting period: daily | weekly | monthly | all",
    ),
) -> List[ExerciseAnalyticsSummary]:
    """Return per-exercise analytics for the authenticated patient."""
    patient_id = str(current_user["_id"])
    return await get_exercise_progress(
        patient_id=patient_id,
        exercise_name=exercise,
        period=period.value,
    )


@router.get(
    "/report/pdf",
    summary="Download personal PDF rehabilitation progress report",
    responses={
        200: {"content": {"application/pdf": {}}},
        403: {"description": "Patient role required"},
    },
)
async def download_my_progress_pdf(
    period: AnalyticsPeriod = Query(
        default=AnalyticsPeriod.WEEKLY,
        description="Reporting period: daily | weekly | monthly",
    ),
    current_user: dict = Depends(get_current_active_user),
) -> Response:
    """Generate and stream a downloadable PDF progress report for the authenticated patient only."""
    role = str(current_user.get("role", "")).strip().lower()
    if role != UserRole.PATIENT.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: Patient role required to download personal patient report.",
        )

    patient_id = str(current_user["_id"])
    patient_name = current_user.get("full_name") or current_user.get("name") or "Patient"
    report_payload = await build_patient_report_payload(
        patient_id=patient_id,
        period=period.value,
        patient_name=patient_name,
    )
    pdf_bytes = build_patient_progress_pdf(report_payload)
    filename = f"rehab-progress-report-{period.value}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
