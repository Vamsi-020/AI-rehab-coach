"""System and clinical notification domain model."""

from enum import Enum
from typing import Dict, List, Optional
from pydantic import Field
from backend.app.models.base import MongoBaseModel, PyObjectId


class NotificationCategory(str, Enum):
    """High-level user-facing notification category for filtering and preferences."""

    APPOINTMENTS = "appointments"
    BILLING = "billing"
    REHABILITATION = "rehabilitation"
    PROGRESS = "progress"
    SYSTEM = "system"


class NotificationType(str, Enum):
    """Notification classification type."""

    ROUTINE_REMINDER = "routine_reminder"
    PRESCRIPTION_ASSIGNED = "prescription_assigned"
    PRESCRIPTION_UPDATED = "prescription_updated"
    PATIENT_ASSIGNED = "patient_assigned"
    CLINICAL_FEEDBACK = "clinical_feedback"
    MILESTONE_UNLOCKED = "milestone_unlocked"
    KINEMATIC_ALERT = "kinematic_alert"
    SESSION_COMPLETED = "session_completed"
    APPOINTMENT_CREATED = "appointment_created"
    APPOINTMENT_CONFIRMED = "appointment_confirmed"
    APPOINTMENT_RESCHEDULED = "appointment_rescheduled"
    APPOINTMENT_CANCELLED = "appointment_cancelled"
    APPOINTMENT_UPDATED = "appointment_updated"
    BILLING_INVOICE = "billing_invoice"
    BILLING_PAYMENT = "billing_payment"
    SYSTEM = "system"


_TYPE_TO_CATEGORY: Dict[str, NotificationCategory] = {
    NotificationType.APPOINTMENT_CREATED.value: NotificationCategory.APPOINTMENTS,
    NotificationType.APPOINTMENT_CONFIRMED.value: NotificationCategory.APPOINTMENTS,
    NotificationType.APPOINTMENT_RESCHEDULED.value: NotificationCategory.APPOINTMENTS,
    NotificationType.APPOINTMENT_CANCELLED.value: NotificationCategory.APPOINTMENTS,
    NotificationType.APPOINTMENT_UPDATED.value: NotificationCategory.APPOINTMENTS,
    NotificationType.BILLING_INVOICE.value: NotificationCategory.BILLING,
    NotificationType.BILLING_PAYMENT.value: NotificationCategory.BILLING,
    NotificationType.ROUTINE_REMINDER.value: NotificationCategory.REHABILITATION,
    NotificationType.PRESCRIPTION_ASSIGNED.value: NotificationCategory.REHABILITATION,
    NotificationType.PRESCRIPTION_UPDATED.value: NotificationCategory.REHABILITATION,
    NotificationType.PATIENT_ASSIGNED.value: NotificationCategory.REHABILITATION,
    NotificationType.CLINICAL_FEEDBACK.value: NotificationCategory.PROGRESS,
    NotificationType.MILESTONE_UNLOCKED.value: NotificationCategory.PROGRESS,
    NotificationType.KINEMATIC_ALERT.value: NotificationCategory.PROGRESS,
    NotificationType.SESSION_COMPLETED.value: NotificationCategory.PROGRESS,
    NotificationType.SYSTEM.value: NotificationCategory.SYSTEM,
}


def get_notification_category(notif_type: str | NotificationType) -> str:
    """Resolve canonical category string from a NotificationType enum or raw type value."""
    raw = notif_type.value if isinstance(notif_type, NotificationType) else str(notif_type or "").strip().lower()
    return _TYPE_TO_CATEGORY.get(raw, NotificationCategory.SYSTEM).value


def get_types_for_category(category: str | NotificationCategory) -> List[str]:
    """Return all NotificationType string values belonging to a canonical category."""
    cat_val = category.value if isinstance(category, NotificationCategory) else str(category or "").strip().lower()
    return [t for t, c in _TYPE_TO_CATEGORY.items() if c.value == cat_val]


class NotificationModel(MongoBaseModel):
    """Notifications collection model for patient, physiotherapist, and admin alerts."""

    recipient_user_id: PyObjectId = Field(..., description="Target recipient User ID")
    type: NotificationType = Field(
        default=NotificationType.ROUTINE_REMINDER, description="Category type of notification"
    )
    category: Optional[str] = Field(
        default=None, description="Resolved category (appointments, billing, rehabilitation, progress, system)"
    )
    title: str = Field(..., description="Notification headline")
    message: str = Field(..., description="Notification body content")
    action_url: Optional[str] = Field(
        default=None, description="Optional deep link or page route for action"
    )
    is_read: bool = Field(default=False, description="Read status flag")
    read_at: Optional[str] = Field(default=None, description="ISO timestamp when marked as read")
    event_key: Optional[str] = Field(
        default=None, description="Optional idempotency key to prevent duplicate notifications"
    )
