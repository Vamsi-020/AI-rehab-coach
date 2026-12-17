"""Pydantic schemas for notification endpoints (Phase 17 & Phase 24)."""

from datetime import datetime
from typing import Dict, List, Optional
from pydantic import BaseModel, Field


class NotificationResponse(BaseModel):
    """Public representation of a single notification."""

    id: str = Field(..., description="Notification document ID")
    recipient_user_id: str = Field(..., description="Recipient user ID")
    type: str = Field(..., description="Notification type identifier")
    category: str = Field(
        default="system",
        description="Canonical category: appointments, billing, rehabilitation, progress, or system",
    )
    title: str = Field(..., description="Notification headline")
    message: str = Field(..., description="Notification body content")
    action_url: Optional[str] = Field(default=None, description="Optional deep-link route")
    is_read: bool = Field(default=False, description="Whether notification has been read")
    read_at: Optional[datetime] = Field(default=None, description="Timestamp when marked as read")
    created_at: Optional[datetime] = Field(default=None, description="Creation timestamp")

    model_config = {"from_attributes": True}


class NotificationListResponse(BaseModel):
    """Response containing a list of notifications with unread counts and category totals."""

    notifications: List[NotificationResponse]
    unread_count: int = Field(..., description="Number of unread notifications for this user")
    total: int = Field(..., description="Number of notifications returned in this response")
    total_all: Optional[int] = Field(default=None, description="Total notifications matching query filters")
    category_unread_counts: Optional[Dict[str, int]] = Field(
        default=None, description="Unread counts grouped by notification category"
    )


class NotificationMarkReadResponse(BaseModel):
    """Confirmation response after marking a notification as read."""

    id: str = Field(..., description="Notification document ID")
    is_read: bool = Field(..., description="Updated read status (always True)")
    message: str = Field(..., description="Confirmation message")


class NotificationMarkAllReadResponse(BaseModel):
    """Confirmation response after marking all matching notifications as read."""

    updated_count: int = Field(..., description="Number of unread notifications marked as read")
    unread_count: int = Field(default=0, description="Remaining total unread count for the user")
    message: str = Field(..., description="Confirmation message")


class NotificationUnreadCountResponse(BaseModel):
    """Lightweight response for polling unread badge counts."""

    unread_count: int = Field(..., description="Total unread notifications for the authenticated user")


class NotificationPreferencesResponse(BaseModel):
    """User-controlled notification category preferences."""

    appointments: bool = Field(default=True, description="Receive appointment notifications")
    billing: bool = Field(default=True, description="Receive billing and payment notifications")
    rehabilitation: bool = Field(
        default=True, description="Receive exercise assignment and prescription notifications"
    )
    progress: bool = Field(
        default=True, description="Receive session completion, milestone, and clinical feedback notifications"
    )
    updated_at: Optional[datetime] = Field(default=None, description="Last preference update timestamp")


class NotificationPreferencesUpdateRequest(BaseModel):
    """Request payload for updating user notification category toggles."""

    appointments: Optional[bool] = Field(default=None, description="Enable or disable appointment alerts")
    billing: Optional[bool] = Field(default=None, description="Enable or disable billing alerts")
    rehabilitation: Optional[bool] = Field(default=None, description="Enable or disable rehabilitation alerts")
    progress: Optional[bool] = Field(default=None, description="Enable or disable progress and feedback alerts")
