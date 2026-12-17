"""Unified notification service layer (Phase 17 & Phase 24).

Responsibilities:
- Create deduplicated notifications across appointments, billing, rehabilitation, and progress
- Enforce per-user notification category preferences without altering stored history
- Retrieve notifications scoped strictly to the authenticated recipient (Admin, Physio, Patient)
- Support mark-as-read, mark-all-as-read, unread-count polling, and preference management
- Evaluate recovery milestones based on stored session data with idempotency checks

IMPORTANT: This service never trusts a recipient user ID supplied by client inputs.
All reads, updates, and preference checks are scoped to the JWT-authenticated user ID.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional

from bson import ObjectId
from fastapi import HTTPException, status

from backend.app.database.collections import Collections
from backend.app.database.connection import db_manager
from backend.app.models.notification import (
    NotificationCategory,
    NotificationType,
    get_notification_category,
    get_types_for_category,
)
from backend.app.schemas.notification import (
    NotificationListResponse,
    NotificationMarkAllReadResponse,
    NotificationMarkReadResponse,
    NotificationPreferencesResponse,
    NotificationPreferencesUpdateRequest,
    NotificationResponse,
    NotificationUnreadCountResponse,
)

PREFERENCE_CATEGORIES = (
    NotificationCategory.APPOINTMENTS.value,
    NotificationCategory.BILLING.value,
    NotificationCategory.REHABILITATION.value,
    NotificationCategory.PROGRESS.value,
)
VALID_FILTER_CATEGORIES = set(PREFERENCE_CATEGORIES) | {NotificationCategory.SYSTEM.value}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _get_col(name: str):
    """Retrieve MongoDB collection or raise HTTP 503 if unavailable."""
    col = db_manager.get_collection(name)
    if col is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is currently unavailable. Please try again later.",
        )
    return col


def _id_variants(user_id: str) -> List[Any]:
    """Return a list of ObjectId and string variants for a user ID, for flexible DB queries."""
    variants: List[Any] = [user_id]
    if ObjectId.is_valid(user_id):
        variants.append(ObjectId(user_id))
    return variants


def _notification_doc_to_response(doc: Dict[str, Any]) -> NotificationResponse:
    """Convert a raw MongoDB notification document to NotificationResponse."""
    notif_type = str(doc.get("type", "system"))
    category = str(doc.get("category") or get_notification_category(notif_type))
    read_at_raw = doc.get("read_at")
    return NotificationResponse(
        id=str(doc["_id"]),
        recipient_user_id=str(doc.get("recipient_user_id", "")),
        type=notif_type,
        category=category,
        title=str(doc.get("title", "")),
        message=str(doc.get("message", "")),
        action_url=doc.get("action_url"),
        is_read=bool(doc.get("is_read", False)),
        read_at=read_at_raw,
        created_at=doc.get("created_at"),
    )


def _category_query_filter(category: Optional[str]) -> Optional[Dict[str, Any]]:
    """Build Mongo filter matching a canonical notification category (handles legacy docs without category field)."""
    if not category:
        return None
    normalized = category.strip().lower()
    if normalized in ("", "all"):
        return None
    if normalized not in VALID_FILTER_CATEGORIES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid notification category '{category}'. Expected one of: {', '.join(sorted(VALID_FILTER_CATEGORIES))}.",
        )
    matching_types = get_types_for_category(normalized)
    branches: List[Dict[str, Any]] = [{"category": normalized}]
    if matching_types:
        branches.append({"type": {"$in": matching_types}})
    return {"$or": branches}


async def _is_category_enabled_for_user(recipient_user_id: str, category: str) -> bool:
    """Return True unless the recipient has explicitly disabled this preference category."""
    if category not in PREFERENCE_CATEGORIES:
        return True
    try:
        prefs_col = db_manager.get_collection(Collections.NOTIFICATION_PREFERENCES)
        if prefs_col is None:
            return True
        pref_doc = await prefs_col.find_one({"user_id": {"$in": _id_variants(recipient_user_id)}})
        if not isinstance(pref_doc, dict):
            return True
        if pref_doc.get(category) is False:
            return False
        return True
    except Exception:
        return True


def _prefs_doc_to_response(doc: Optional[Dict[str, Any]]) -> NotificationPreferencesResponse:
    if not isinstance(doc, dict):
        return NotificationPreferencesResponse(
            appointments=True,
            billing=True,
            rehabilitation=True,
            progress=True,
            updated_at=None,
        )
    return NotificationPreferencesResponse(
        appointments=doc.get("appointments", True) is not False,
        billing=doc.get("billing", True) is not False,
        rehabilitation=doc.get("rehabilitation", True) is not False,
        progress=doc.get("progress", True) is not False,
        updated_at=doc.get("updated_at"),
    )


# ---------------------------------------------------------------------------
# Core Notification Operations
# ---------------------------------------------------------------------------

async def create_notification(
    recipient_user_id: str,
    notification_type: NotificationType,
    title: str,
    message: str,
    action_url: Optional[str] = None,
    event_key: Optional[str] = None,
    respect_preferences: bool = True,
) -> Optional[NotificationResponse]:
    """Insert a new notification document for the given recipient with idempotency & preference enforcement.

    Args:
        recipient_user_id: The recipient user's ID (never from client).
        notification_type: One of the NotificationType enum values.
        title: Short notification headline.
        message: Full notification body content.
        action_url: Optional deep-link route for the notification action.
        event_key: Optional idempotency key to prevent duplicate notifications.
        respect_preferences: Whether to honor user-level category opt-outs.

    Returns:
        NotificationResponse, or None if suppressed by recipient's category preferences.
    """
    col = _get_col(Collections.NOTIFICATIONS)
    now = datetime.utcnow()
    category = get_notification_category(notification_type)

    if respect_preferences:
        enabled = await _is_category_enabled_for_user(recipient_user_id, category)
        if not enabled:
            return None

    recipient_obj = ObjectId(recipient_user_id) if ObjectId.is_valid(recipient_user_id) else recipient_user_id

    if event_key:
        existing = await col.find_one(
            {
                "recipient_user_id": {"$in": _id_variants(recipient_user_id)},
                "event_key": event_key,
            }
        )
        if existing:
            return _notification_doc_to_response(existing)

    doc: Dict[str, Any] = {
        "_id": ObjectId(),
        "recipient_user_id": recipient_obj,
        "type": notification_type.value,
        "category": category,
        "title": title,
        "message": message,
        "action_url": action_url,
        "is_read": False,
        "read_at": None,
        "created_at": now,
        "updated_at": now,
    }
    if event_key:
        doc["event_key"] = event_key

    await col.insert_one(doc)
    return _notification_doc_to_response(doc)


async def get_patient_notifications(
    recipient_user_id: str,
    limit: int = 50,
    offset: int = 0,
    category: Optional[str] = None,
    unread_only: bool = False,
) -> NotificationListResponse:
    """Retrieve notifications strictly scoped to the authenticated recipient (any role).

    Supports optional category filtering, unread-only filtering, and offset/limit pagination.
    """
    col = _get_col(Collections.NOTIFICATIONS)
    base_query: Dict[str, Any] = {"recipient_user_id": {"$in": _id_variants(recipient_user_id)}}

    query_parts: List[Dict[str, Any]] = [base_query]
    cat_filter = _category_query_filter(category)
    if cat_filter:
        query_parts.append(cat_filter)
    if unread_only:
        query_parts.append({"is_read": False})

    query: Dict[str, Any] = base_query if len(query_parts) == 1 else {"$and": query_parts}

    cursor = col.find(query).sort("created_at", -1)
    if offset > 0 and hasattr(cursor, "skip"):
        cursor = cursor.skip(offset)
    cursor = cursor.limit(limit)
    docs = await cursor.to_list(length=limit)

    notifications = [_notification_doc_to_response(doc) for doc in docs]

    is_unfiltered_first_page = offset == 0 and cat_filter is None and not unread_only and len(docs) < limit
    if is_unfiltered_first_page:
        unread_count = sum(1 for n in notifications if not n.is_read)
        total_all = len(notifications)
        cat_counts: Dict[str, int] = {cat: 0 for cat in VALID_FILTER_CATEGORIES}
        for n in notifications:
            if not n.is_read:
                cat_counts[n.category] = cat_counts.get(n.category, 0) + 1
    else:
        unread_count = await col.count_documents({**base_query, "is_read": False})
        total_all = await col.count_documents(query)
        unread_docs = await col.find({**base_query, "is_read": False}).sort("created_at", -1).limit(500).to_list(length=500)
        cat_counts = {cat: 0 for cat in VALID_FILTER_CATEGORIES}
        for udoc in unread_docs:
            c = str(udoc.get("category") or get_notification_category(str(udoc.get("type", "system"))))
            cat_counts[c] = cat_counts.get(c, 0) + 1

    return NotificationListResponse(
        notifications=notifications,
        unread_count=unread_count,
        total=len(notifications),
        total_all=total_all,
        category_unread_counts=cat_counts,
    )


# Canonical alias for multi-role callers
get_user_notifications = get_patient_notifications


async def get_unread_count(recipient_user_id: str) -> NotificationUnreadCountResponse:
    """Return lightweight unread notification count for polling."""
    col = _get_col(Collections.NOTIFICATIONS)
    count = await col.count_documents(
        {
            "recipient_user_id": {"$in": _id_variants(recipient_user_id)},
            "is_read": False,
        }
    )
    return NotificationUnreadCountResponse(unread_count=int(count))


async def mark_notification_as_read(
    recipient_user_id: str,
    notification_id: str,
) -> NotificationMarkReadResponse:
    """Mark a specific notification as read, enforcing recipient ownership."""
    if not ObjectId.is_valid(notification_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid notification ID format.",
        )

    col = _get_col(Collections.NOTIFICATIONS)

    doc = await col.find_one({"_id": ObjectId(notification_id)})
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notification not found.",
        )

    doc_recipient = str(doc.get("recipient_user_id", ""))
    expected_obj_str = str(ObjectId(recipient_user_id) if ObjectId.is_valid(recipient_user_id) else recipient_user_id)
    if doc_recipient != recipient_user_id and doc_recipient != expected_obj_str:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: This notification does not belong to your account.",
        )

    now = datetime.utcnow()
    await col.update_one(
        {"_id": ObjectId(notification_id)},
        {"$set": {"is_read": True, "read_at": doc.get("read_at") or now, "updated_at": now}},
    )

    return NotificationMarkReadResponse(
        id=notification_id,
        is_read=True,
        message="Notification marked as read.",
    )


async def mark_all_notifications_as_read(
    recipient_user_id: str,
    category: Optional[str] = None,
) -> NotificationMarkAllReadResponse:
    """Mark all unread notifications (optionally filtered by category) as read for the recipient."""
    col = _get_col(Collections.NOTIFICATIONS)
    base_query: Dict[str, Any] = {
        "recipient_user_id": {"$in": _id_variants(recipient_user_id)},
        "is_read": False,
    }
    cat_filter = _category_query_filter(category)
    query: Dict[str, Any] = base_query if cat_filter is None else {"$and": [base_query, cat_filter]}

    now = datetime.utcnow()
    if hasattr(col, "update_many"):
        result = await col.update_many(
            query,
            {"$set": {"is_read": True, "read_at": now, "updated_at": now}},
        )
        updated_count = int(getattr(result, "modified_count", 0) or 0)
    else:
        docs = await col.find(query).to_list(length=500)
        updated_count = 0
        for d in docs:
            await col.update_one(
                {"_id": d["_id"]},
                {"$set": {"is_read": True, "read_at": now, "updated_at": now}},
            )
            updated_count += 1

    remaining_unread = await col.count_documents(
        {"recipient_user_id": {"$in": _id_variants(recipient_user_id)}, "is_read": False}
    )

    return NotificationMarkAllReadResponse(
        updated_count=updated_count,
        unread_count=int(remaining_unread),
        message=(
            f"Marked {updated_count} notification(s) as read."
            if updated_count > 0
            else "All matching notifications are already read."
        ),
    )


async def get_user_preferences(user_id: str) -> NotificationPreferencesResponse:
    """Retrieve notification category preferences for the authenticated user."""
    prefs_col = _get_col(Collections.NOTIFICATION_PREFERENCES)
    doc = await prefs_col.find_one({"user_id": {"$in": _id_variants(user_id)}})
    return _prefs_doc_to_response(doc)


async def update_user_preferences(
    user_id: str,
    payload: NotificationPreferencesUpdateRequest,
) -> NotificationPreferencesResponse:
    """Persist notification category toggles for the authenticated user."""
    prefs_col = _get_col(Collections.NOTIFICATION_PREFERENCES)
    existing = await prefs_col.find_one({"user_id": {"$in": _id_variants(user_id)}})
    current = _prefs_doc_to_response(existing)

    now = datetime.utcnow()
    user_obj = ObjectId(user_id) if ObjectId.is_valid(user_id) else user_id
    next_values = {
        "appointments": payload.appointments if payload.appointments is not None else current.appointments,
        "billing": payload.billing if payload.billing is not None else current.billing,
        "rehabilitation": payload.rehabilitation if payload.rehabilitation is not None else current.rehabilitation,
        "progress": payload.progress if payload.progress is not None else current.progress,
        "updated_at": now,
    }

    if existing:
        await prefs_col.update_one(
            {"_id": existing["_id"]},
            {"$set": next_values},
        )
    else:
        await prefs_col.insert_one(
            {
                "_id": ObjectId(),
                "user_id": user_obj,
                "created_at": now,
                **next_values,
            }
        )

    return NotificationPreferencesResponse(**next_values)


# ---------------------------------------------------------------------------
# Recovery Milestone Engine
# ---------------------------------------------------------------------------

_MILESTONE_DEFINITIONS = [
    {
        "title": "Activity Streak — First 3 Sessions",
        "type": NotificationType.MILESTONE_UNLOCKED,
        "message": (
            "Consistency milestone: You have logged 3 rehabilitation sessions. "
            "Keep up the steady activity to build long-term progress."
        ),
        "action_url": "#progress",
        "condition": "sessions_gte_3",
    },
    {
        "title": "Activity Streak — 5 Sessions Logged",
        "type": NotificationType.MILESTONE_UNLOCKED,
        "message": (
            "Consistency milestone: You have now logged 5 rehabilitation sessions. "
            "Your regular activity has been recorded."
        ),
        "action_url": "#progress",
        "condition": "sessions_gte_5",
    },
    {
        "title": "Form Milestone — High Accuracy Session",
        "type": NotificationType.MILESTONE_UNLOCKED,
        "message": (
            "Form milestone: A session with 90% or greater form accuracy score has been recorded. "
            "This reflects precise movement execution during your exercise."
        ),
        "action_url": "#progress",
        "condition": "form_gte_90",
    },
    {
        "title": "ROM Target Recorded — 120° Peak Angle",
        "type": NotificationType.MILESTONE_UNLOCKED,
        "message": (
            "ROM target recorded: A peak joint angle of 120° or greater has been logged in your session. "
            "This data has been saved to your progress record."
        ),
        "action_url": "#progress",
        "condition": "rom_gte_120",
    },
]


async def _milestone_already_exists(
    col,
    recipient_user_id: str,
    title: str,
) -> bool:
    """Check if a milestone notification with this title already exists for this user."""
    query = {
        "recipient_user_id": {"$in": _id_variants(recipient_user_id)},
        "title": title,
        "type": NotificationType.MILESTONE_UNLOCKED.value,
    }
    existing = await col.find_one(query)
    return existing is not None


async def evaluate_recovery_milestones(
    patient_user_id: str,
    latest_session_doc: Dict[str, Any],
) -> List[NotificationResponse]:
    """Evaluate recovery milestones and create notifications for newly unlocked ones."""
    sessions_col = _get_col(Collections.REHABILITATION_SESSIONS)
    notif_col = _get_col(Collections.NOTIFICATIONS)

    sessions_query = {"patient_id": {"$in": _id_variants(patient_user_id)}}
    try:
        total_sessions = await sessions_col.count_documents(sessions_query)
    except Exception:
        total_sessions = 0

    form_accuracy = float(latest_session_doc.get("average_form_accuracy_pct", 0) or 0)
    peak_angle = float(latest_session_doc.get("peak_angle_degrees", 0) or 0)

    condition_results = {
        "sessions_gte_3": total_sessions >= 3,
        "sessions_gte_5": total_sessions >= 5,
        "form_gte_90": form_accuracy >= 90.0,
        "rom_gte_120": peak_angle >= 120.0,
    }

    created_notifications: List[NotificationResponse] = []

    for milestone in _MILESTONE_DEFINITIONS:
        condition_key = milestone["condition"]
        if not condition_results.get(condition_key, False):
            continue

        already_sent = await _milestone_already_exists(
            notif_col, patient_user_id, milestone["title"]
        )
        if already_sent:
            continue

        notif = await create_notification(
            recipient_user_id=patient_user_id,
            notification_type=milestone["type"],
            title=milestone["title"],
            message=milestone["message"],
            action_url=milestone.get("action_url"),
            event_key=f"milestone:{condition_key}",
        )
        if notif is not None:
            created_notifications.append(notif)

    return created_notifications
