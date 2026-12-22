"""Unified notification service layer (SQLAlchemy 2.x Async PostgreSQL).

Responsibilities:
- Create deduplicated notifications across appointments, billing, rehabilitation, and progress
- Enforce per-user notification category preferences without altering stored history
- Retrieve notifications scoped strictly to the authenticated recipient (Admin, Physio, Patient)
- Support mark-as-read, mark-all-as-read, unread-count polling, and preference management
- Evaluate recovery milestones based on stored session data with idempotency checks
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Union
import uuid

from fastapi import HTTPException, status
from sqlalchemy import and_, func, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database.pg_helpers import (
    ensure_aware_utc,
    has_pg_private_function,
    is_valid_entity_id,
    open_pg_session,
    resolve_orm_by_id,
    resolve_user_orm,
)
from backend.app.models.notification import (
    NotificationCategory,
    NotificationType,
    get_notification_category,
    get_types_for_category,
)
from backend.app.models.sql_models import (
    NotificationORM,
    NotificationPreferenceORM,
    RehabilitationSessionORM,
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


def _notification_orm_to_response(row: NotificationORM) -> NotificationResponse:
    notif_type = str(row.type or "system")
    category = str(row.category or get_notification_category(notif_type))
    return NotificationResponse(
        id=str(row.id),
        recipient_user_id=str(row.recipient_user_id),
        type=notif_type,
        category=category,
        title=str(row.title or ""),
        message=str(row.message or ""),
        action_url=row.action_url,
        is_read=bool(row.is_read),
        read_at=ensure_aware_utc(row.read_at),
        created_at=ensure_aware_utc(row.created_at),
    )


def _category_sql_filter(category: Optional[str]):
    """Build SQLAlchemy WHERE clause for a canonical notification category."""
    if not category:
        return None
    normalized = category.strip().lower()
    if normalized in ("", "all"):
        return None
    if normalized not in VALID_FILTER_CATEGORIES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Invalid notification category '{category}'. Expected one of: {', '.join(sorted(VALID_FILTER_CATEGORIES))}.",
        )
    matching_types = get_types_for_category(normalized)
    if matching_types:
        return or_(
            NotificationORM.category == normalized,
            NotificationORM.type.in_(matching_types),
        )
    return NotificationORM.category == normalized


def _prefs_orm_to_response(pref: Optional[NotificationPreferenceORM]) -> NotificationPreferencesResponse:
    if pref is None:
        return NotificationPreferencesResponse(
            appointments=True,
            billing=True,
            rehabilitation=True,
            progress=True,
            updated_at=None,
        )
    return NotificationPreferencesResponse(
        appointments=bool(pref.appointments),
        billing=bool(pref.billing),
        rehabilitation=bool(pref.rehabilitation),
        progress=bool(pref.progress),
        updated_at=ensure_aware_utc(pref.updated_at),
    )


async def _resolve_recipient_uuid(db: AsyncSession, recipient_user_id: str) -> Optional[uuid.UUID]:
    user = await resolve_user_orm(db, recipient_user_id)
    if user is not None:
        return user.id
    return None


async def _is_category_enabled_for_user(
    db: AsyncSession,
    recipient_uuid: uuid.UUID,
    category: str,
) -> bool:
    if category not in PREFERENCE_CATEGORIES:
        return True
    try:
        async with db.begin_nested():
            res = await db.execute(
                select(NotificationPreferenceORM).where(
                    NotificationPreferenceORM.user_id == recipient_uuid
                )
            )
            pref = res.scalar_one_or_none()
        if pref is None:
            return True
        return getattr(pref, category, True) is not False
    except Exception:
        return True


async def create_notification(
    recipient_user_id: str,
    notification_type: NotificationType,
    title: str,
    message: str,
    action_url: Optional[str] = None,
    event_key: Optional[str] = None,
    respect_preferences: bool = True,
    session: Optional[AsyncSession] = None,
) -> Optional[NotificationResponse]:
    """Insert a new notification row with idempotency & preference enforcement."""
    category = get_notification_category(notification_type)
    now = datetime.now(timezone.utc)

    async with open_pg_session(session) as db:
        recipient_uuid = await _resolve_recipient_uuid(db, recipient_user_id)
        if recipient_uuid is None:
            return None

        if await has_pg_private_function(db, "create_notification_scoped"):
            async with db.begin_nested():
                row = (
                    await db.execute(
                        text(
                            "SELECT id, recipient_user_id, type, category, title, message, "
                            "action_url, is_read, read_at, event_key, created_at, updated_at "
                            "FROM app_private.create_notification_scoped("
                            ":p_id, :p_recipient_user_id, :p_type, :p_category, :p_title, "
                            ":p_message, :p_action_url, :p_event_key, :p_respect_preferences)"
                        ),
                        {
                            "p_id": uuid.uuid4(),
                            "p_recipient_user_id": recipient_uuid,
                            "p_type": notification_type.value,
                            "p_category": category,
                            "p_title": title,
                            "p_message": message,
                            "p_action_url": action_url,
                            "p_event_key": event_key,
                            "p_respect_preferences": bool(respect_preferences),
                        },
                    )
                ).mappings().first()
            if row is None:
                return None
            return NotificationResponse(
                id=str(row["id"]),
                recipient_user_id=str(row["recipient_user_id"]),
                type=row["type"],
                category=row["category"] or get_notification_category(row["type"]),
                title=row["title"],
                message=row["message"],
                action_url=row["action_url"],
                is_read=bool(row["is_read"]),
                read_at=ensure_aware_utc(row["read_at"]),
                created_at=ensure_aware_utc(row["created_at"]) or now,
                updated_at=ensure_aware_utc(row["updated_at"]),
            )

        if respect_preferences:
            enabled = await _is_category_enabled_for_user(db, recipient_uuid, category)
            if not enabled:
                return None

        if event_key:
            existing_res = await db.execute(
                select(NotificationORM).where(
                    NotificationORM.recipient_user_id == recipient_uuid,
                    NotificationORM.event_key == event_key,
                )
            )
            existing = existing_res.scalar_one_or_none()
            if existing is not None:
                return _notification_orm_to_response(existing)

        notif = NotificationORM(
            id=uuid.uuid4(),
            recipient_user_id=recipient_uuid,
            type=notification_type.value,
            category=category,
            title=title,
            message=message,
            action_url=action_url,
            is_read=False,
            read_at=None,
            event_key=event_key,
            created_at=now,
            updated_at=now,
        )
        try:
            async with db.begin_nested():
                db.add(notif)
                await db.flush()
            await db.refresh(notif)
        except IntegrityError:
            if event_key:
                existing_res = await db.execute(
                    select(NotificationORM).where(
                        NotificationORM.recipient_user_id == recipient_uuid,
                        NotificationORM.event_key == event_key,
                    )
                )
                existing = existing_res.scalar_one_or_none()
                if existing is not None:
                    return _notification_orm_to_response(existing)
            raise

        return _notification_orm_to_response(notif)


async def get_patient_notifications(
    recipient_user_id: str,
    limit: int = 50,
    offset: int = 0,
    category: Optional[str] = None,
    unread_only: bool = False,
) -> NotificationListResponse:
    """Retrieve notifications strictly scoped to the authenticated recipient (any role)."""
    cat_filter = _category_sql_filter(category)
    async with open_pg_session() as db:
        recipient_uuid = await _resolve_recipient_uuid(db, recipient_user_id)
        if recipient_uuid is None:
            return NotificationListResponse(
                notifications=[],
                unread_count=0,
                total=0,
                total_all=0,
                category_unread_counts={cat: 0 for cat in VALID_FILTER_CATEGORIES},
            )

        conditions = [NotificationORM.recipient_user_id == recipient_uuid]
        if cat_filter is not None:
            conditions.append(cat_filter)
        if unread_only:
            conditions.append(NotificationORM.is_read.is_(False))

        stmt = (
            select(NotificationORM)
            .where(*conditions)
            .order_by(NotificationORM.created_at.desc())
            .offset(max(0, offset))
            .limit(limit)
        )
        rows = (await db.execute(stmt)).scalars().all()
        notifications = [_notification_orm_to_response(row) for row in rows]

        is_unfiltered_first_page = (
            offset == 0 and cat_filter is None and not unread_only and len(rows) < limit
        )
        if is_unfiltered_first_page:
            unread_count = sum(1 for n in notifications if not n.is_read)
            total_all = len(notifications)
            cat_counts: Dict[str, int] = {cat: 0 for cat in VALID_FILTER_CATEGORIES}
            for n in notifications:
                if not n.is_read:
                    cat_counts[n.category] = cat_counts.get(n.category, 0) + 1
        else:
            unread_count = int(
                (
                    await db.execute(
                        select(func.count(NotificationORM.id)).where(
                            NotificationORM.recipient_user_id == recipient_uuid,
                            NotificationORM.is_read.is_(False),
                        )
                    )
                ).scalar_one()
                or 0
            )
            total_all = int(
                (
                    await db.execute(
                        select(func.count(NotificationORM.id)).where(*conditions)
                    )
                ).scalar_one()
                or 0
            )
            unread_rows = (
                await db.execute(
                    select(NotificationORM)
                    .where(
                        NotificationORM.recipient_user_id == recipient_uuid,
                        NotificationORM.is_read.is_(False),
                    )
                    .order_by(NotificationORM.created_at.desc())
                    .limit(500)
                )
            ).scalars().all()
            cat_counts = {cat: 0 for cat in VALID_FILTER_CATEGORIES}
            for urow in unread_rows:
                c = str(urow.category or get_notification_category(str(urow.type or "system")))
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
    async with open_pg_session() as db:
        recipient_uuid = await _resolve_recipient_uuid(db, recipient_user_id)
        if recipient_uuid is None:
            return NotificationUnreadCountResponse(unread_count=0)
        count = (
            await db.execute(
                select(func.count(NotificationORM.id)).where(
                    NotificationORM.recipient_user_id == recipient_uuid,
                    NotificationORM.is_read.is_(False),
                )
            )
        ).scalar_one()
        return NotificationUnreadCountResponse(unread_count=int(count or 0))


async def mark_notification_as_read(
    recipient_user_id: str,
    notification_id: str,
) -> NotificationMarkReadResponse:
    """Mark a specific notification as read, enforcing recipient ownership."""
    if not is_valid_entity_id(notification_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid notification ID format.",
        )

    async with open_pg_session() as db:
        notif = await resolve_orm_by_id(db, NotificationORM, notification_id)
        if notif is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Notification not found.",
            )

        recipient_uuid = await _resolve_recipient_uuid(db, recipient_user_id)
        if recipient_uuid is None or notif.recipient_user_id != recipient_uuid:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access forbidden: This notification does not belong to your account.",
            )

        now = datetime.now(timezone.utc)
        notif.is_read = True
        if notif.read_at is None:
            notif.read_at = now
        notif.updated_at = now
        await db.flush()

        return NotificationMarkReadResponse(
            id=str(notif.id),
            is_read=True,
            message="Notification marked as read.",
        )


async def mark_all_notifications_as_read(
    recipient_user_id: str,
    category: Optional[str] = None,
) -> NotificationMarkAllReadResponse:
    """Mark all unread notifications (optionally filtered by category) as read for the recipient."""
    cat_filter = _category_sql_filter(category)
    async with open_pg_session() as db:
        recipient_uuid = await _resolve_recipient_uuid(db, recipient_user_id)
        if recipient_uuid is None:
            return NotificationMarkAllReadResponse(
                updated_count=0,
                unread_count=0,
                message="All matching notifications are already read.",
            )

        conditions = [
            NotificationORM.recipient_user_id == recipient_uuid,
            NotificationORM.is_read.is_(False),
        ]
        if cat_filter is not None:
            conditions.append(cat_filter)

        now = datetime.now(timezone.utc)
        res = await db.execute(
            update(NotificationORM)
            .where(*conditions)
            .values(is_read=True, read_at=now, updated_at=now)
        )
        updated_count = int(res.rowcount or 0)

        remaining_unread = int(
            (
                await db.execute(
                    select(func.count(NotificationORM.id)).where(
                        NotificationORM.recipient_user_id == recipient_uuid,
                        NotificationORM.is_read.is_(False),
                    )
                )
            ).scalar_one()
            or 0
        )

        return NotificationMarkAllReadResponse(
            updated_count=updated_count,
            unread_count=remaining_unread,
            message=(
                f"Marked {updated_count} notification(s) as read."
                if updated_count > 0
                else "All matching notifications are already read."
            ),
        )


async def get_user_preferences(user_id: str) -> NotificationPreferencesResponse:
    """Retrieve notification category preferences for the authenticated user."""
    async with open_pg_session() as db:
        recipient_uuid = await _resolve_recipient_uuid(db, user_id)
        if recipient_uuid is None:
            return _prefs_orm_to_response(None)
        res = await db.execute(
            select(NotificationPreferenceORM).where(
                NotificationPreferenceORM.user_id == recipient_uuid
            )
        )
        pref = res.scalar_one_or_none()
        return _prefs_orm_to_response(pref)


async def update_user_preferences(
    user_id: str,
    payload: NotificationPreferencesUpdateRequest,
) -> NotificationPreferencesResponse:
    """Persist notification category toggles for the authenticated user."""
    async with open_pg_session() as db:
        recipient_uuid = await _resolve_recipient_uuid(db, user_id)
        if recipient_uuid is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

        res = await db.execute(
            select(NotificationPreferenceORM).where(
                NotificationPreferenceORM.user_id == recipient_uuid
            )
        )
        pref = res.scalar_one_or_none()
        current = _prefs_orm_to_response(pref)
        now = datetime.now(timezone.utc)

        next_appointments = payload.appointments if payload.appointments is not None else current.appointments
        next_billing = payload.billing if payload.billing is not None else current.billing
        next_rehab = payload.rehabilitation if payload.rehabilitation is not None else current.rehabilitation
        next_progress = payload.progress if payload.progress is not None else current.progress

        if pref is not None:
            pref.appointments = next_appointments
            pref.billing = next_billing
            pref.rehabilitation = next_rehab
            pref.progress = next_progress
            pref.updated_at = now
        else:
            pref = NotificationPreferenceORM(
                id=uuid.uuid4(),
                user_id=recipient_uuid,
                appointments=next_appointments,
                billing=next_billing,
                rehabilitation=next_rehab,
                progress=next_progress,
                created_at=now,
                updated_at=now,
            )
            db.add(pref)

        await db.flush()
        await db.refresh(pref)
        return _prefs_orm_to_response(pref)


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


async def evaluate_recovery_milestones(
    patient_user_id: str,
    latest_session_doc: Union[Dict[str, Any], RehabilitationSessionORM],
    session: Optional[AsyncSession] = None,
) -> List[NotificationResponse]:
    """Evaluate recovery milestones and create notifications for newly unlocked ones."""
    async with open_pg_session(session) as db:
        recipient_uuid = await _resolve_recipient_uuid(db, patient_user_id)
        if recipient_uuid is None:
            return []

        total_sessions = int(
            (
                await db.execute(
                    select(func.count(RehabilitationSessionORM.id)).where(
                        RehabilitationSessionORM.patient_user_id == recipient_uuid
                    )
                )
            ).scalar_one()
            or 0
        )

        if isinstance(latest_session_doc, RehabilitationSessionORM):
            form_accuracy = float(latest_session_doc.average_form_accuracy_pct or 0)
            peak_angle = float(latest_session_doc.peak_angle_degrees or 0)
        else:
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

            existing = (
                await db.execute(
                    select(NotificationORM).where(
                        NotificationORM.recipient_user_id == recipient_uuid,
                        NotificationORM.title == milestone["title"],
                        NotificationORM.type == NotificationType.MILESTONE_UNLOCKED.value,
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                continue

            notif = await create_notification(
                recipient_user_id=str(recipient_uuid),
                notification_type=milestone["type"],
                title=milestone["title"],
                message=milestone["message"],
                action_url=milestone.get("action_url"),
                event_key=f"milestone:{condition_key}",
                session=db,
            )
            if notif is not None:
                created_notifications.append(notif)

        return created_notifications
