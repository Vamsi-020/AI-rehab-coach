"""Unified notification & preference routes for Admin, Physiotherapist, and Patient (Phase 17 & Phase 24).

Provides:
- GET   /api/v1/notifications                 — List notifications for the authenticated user
- GET   /api/v1/notifications/unread-count    — Lightweight unread badge count for polling
- PATCH /api/v1/notifications/read-all        — Mark all (or category) notifications as read
- GET   /api/v1/notifications/preferences     — Retrieve user category notification preferences
- PUT   /api/v1/notifications/preferences     — Update user category notification preferences
- PATCH /api/v1/notifications/preferences     — Partial update user category notification preferences
- PATCH /api/v1/notifications/{id}/read       — Mark a single notification as read (ownership enforced)
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query, status

from backend.app.core.dependencies import get_current_active_user
from backend.app.schemas.notification import (
    NotificationListResponse,
    NotificationMarkAllReadResponse,
    NotificationMarkReadResponse,
    NotificationPreferencesResponse,
    NotificationPreferencesUpdateRequest,
    NotificationUnreadCountResponse,
)
from backend.app.services import notification_service

router = APIRouter(prefix="/notifications", tags=["Notifications"])


@router.get(
    "",
    response_model=NotificationListResponse,
    status_code=status.HTTP_200_OK,
    summary="Get My Notifications",
    description=(
        "Retrieve notifications for the authenticated user (Admin, Physiotherapist, or Patient), "
        "ordered newest first, with optional category and unread-only filters."
    ),
)
async def get_my_notifications_endpoint(
    category: Optional[str] = Query(
        default=None,
        description="Optional category filter: appointments, billing, rehabilitation, progress, system, or all",
    ),
    unread_only: bool = Query(default=False, description="When true, return only unread notifications"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: dict = Depends(get_current_active_user),
) -> NotificationListResponse:
    """Return notifications scoped strictly to the authenticated user's account."""
    user_id = str(current_user["_id"])
    return await notification_service.get_user_notifications(
        user_id,
        limit=limit,
        offset=offset,
        category=category,
        unread_only=unread_only,
    )


@router.get(
    "/unread-count",
    response_model=NotificationUnreadCountResponse,
    status_code=status.HTTP_200_OK,
    summary="Get Unread Notification Count",
)
async def get_unread_notification_count_endpoint(
    current_user: dict = Depends(get_current_active_user),
) -> NotificationUnreadCountResponse:
    """Return the authenticated user's current unread notification count."""
    user_id = str(current_user["_id"])
    return await notification_service.get_unread_count(user_id)


@router.patch(
    "/read-all",
    response_model=NotificationMarkAllReadResponse,
    status_code=status.HTTP_200_OK,
    summary="Mark All Notifications As Read",
)
async def mark_all_notifications_read_endpoint(
    category: Optional[str] = Query(
        default=None,
        description="Optional category filter to mark only a single category as read",
    ),
    current_user: dict = Depends(get_current_active_user),
) -> NotificationMarkAllReadResponse:
    """Mark all unread notifications owned by the authenticated user as read."""
    user_id = str(current_user["_id"])
    return await notification_service.mark_all_notifications_as_read(user_id, category=category)


@router.get(
    "/preferences",
    response_model=NotificationPreferencesResponse,
    status_code=status.HTTP_200_OK,
    summary="Get Notification Preferences",
)
async def get_notification_preferences_endpoint(
    current_user: dict = Depends(get_current_active_user),
) -> NotificationPreferencesResponse:
    """Retrieve category notification preferences for the authenticated user."""
    user_id = str(current_user["_id"])
    return await notification_service.get_user_preferences(user_id)


@router.put(
    "/preferences",
    response_model=NotificationPreferencesResponse,
    status_code=status.HTTP_200_OK,
    summary="Update Notification Preferences",
)
@router.patch(
    "/preferences",
    response_model=NotificationPreferencesResponse,
    status_code=status.HTTP_200_OK,
    summary="Update Notification Preferences (Partial)",
)
async def update_notification_preferences_endpoint(
    payload: NotificationPreferencesUpdateRequest,
    current_user: dict = Depends(get_current_active_user),
) -> NotificationPreferencesResponse:
    """Persist user-controlled category notification toggles."""
    user_id = str(current_user["_id"])
    return await notification_service.update_user_preferences(user_id, payload)


@router.patch(
    "/{notification_id}/read",
    response_model=NotificationMarkReadResponse,
    status_code=status.HTTP_200_OK,
    summary="Mark Notification As Read",
    description=(
        "Mark a specific notification as read. "
        "Only the notification's recipient may perform this action; "
        "returns HTTP 403 if the notification belongs to another user."
    ),
)
async def mark_notification_read_endpoint(
    notification_id: str,
    current_user: dict = Depends(get_current_active_user),
) -> NotificationMarkReadResponse:
    """Mark the specified notification as read, enforcing recipient ownership."""
    user_id = str(current_user["_id"])
    return await notification_service.mark_notification_as_read(user_id, notification_id)
