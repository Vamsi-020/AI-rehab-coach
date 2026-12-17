"""Rehabilitation session API endpoints.

Routes:
    POST /sessions      — Log a new session (authenticated patients only).
    GET  /sessions/me   — List the current patient's sessions.
"""

from typing import List

from fastapi import APIRouter, Depends, status

from backend.app.core.dependencies import require_patient_user
from backend.app.schemas.session import SessionCreateRequest, SessionResponse
from backend.app.services.session_service import create_session, list_sessions

router = APIRouter(prefix="/sessions", tags=["Sessions"])


@router.post(
    "",
    response_model=SessionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Log a completed rehabilitation session",
)
async def log_session(
    payload: SessionCreateRequest,
    current_user: dict = Depends(require_patient_user),
) -> SessionResponse:
    """Record a completed exercise session for the authenticated patient."""
    return await create_session(current_user=current_user, payload=payload)


@router.get(
    "/me",
    response_model=List[SessionResponse],
    summary="List the current patient's recent sessions",
)
async def get_my_sessions(
    current_user: dict = Depends(require_patient_user),
) -> List[SessionResponse]:
    """Return the authenticated patient's session history (most recent first).

    - Requires a valid Bearer token.
    - Returns up to 20 sessions by default.
    """
    patient_id = str(current_user["_id"])
    return await list_sessions(patient_id=patient_id)
