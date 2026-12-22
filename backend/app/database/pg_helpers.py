"""Shared SQLAlchemy 2.x async helpers for UUID normalization, safe queries, and session lifecycle."""

from contextlib import asynccontextmanager
from datetime import datetime, timezone
import re
from typing import Any, AsyncGenerator, Dict, Optional, Type, TypeVar
import uuid

from fastapi import HTTPException, status
from sqlalchemy import or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database.pg_connection import pg_manager
from backend.app.models.sql_models import UserORM

T = TypeVar("T")

_LEGACY_HEX_ID_RE = re.compile(r"^[0-9a-fA-F]{24}$")


def parse_uuid(value: Any) -> Optional[uuid.UUID]:
    """Parse a canonical UUID string or UUID instance, returning None if invalid."""
    if value is None:
        return None
    if isinstance(value, uuid.UUID):
        return value
    raw = str(value).strip()
    if not raw:
        return None
    try:
        return uuid.UUID(raw)
    except (ValueError, AttributeError, TypeError):
        return None


def is_legacy_mongo_id(value: Any) -> bool:
    """Return True if *value* matches a 24-character hex MongoDB ObjectId string."""
    if value is None:
        return False
    return bool(_LEGACY_HEX_ID_RE.match(str(value).strip()))


def is_valid_entity_id(value: Any) -> bool:
    """Return True if *value* is a valid UUID or legacy 24-char hex identifier."""
    return parse_uuid(value) is not None or is_legacy_mongo_id(value)


def utc_now() -> datetime:
    """Return current timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def ensure_aware_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """Normalize naive datetimes (e.g. from SQLite) to UTC-aware datetimes."""
    if dt is None:
        return None
    if getattr(dt, "tzinfo", None) is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def escape_like(value: str) -> str:
    """Escape SQL LIKE/ILIKE wildcards (%, _, backslash)."""
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
    )


@asynccontextmanager
async def open_pg_session(
    existing_session: Optional[AsyncSession] = None,
) -> AsyncGenerator[AsyncSession, None]:
    """Yield an active AsyncSession or raise HTTP 503 if PostgreSQL is unavailable.

    When *existing_session* is provided (nested service call), it yields that session
    without committing early so the outer transaction manages commit/rollback.
    """
    if existing_session is not None:
        yield existing_session
        return

    if pg_manager.session_factory is None:
        pg_manager.init_engine()
    if pg_manager.session_factory is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is currently unavailable. Please try again later.",
        )

    async with pg_manager.session() as db:
        yield db


async def resolve_orm_by_id(
    db: AsyncSession,
    model: Type[T],
    identifier: Any,
) -> Optional[T]:
    """Resolve an ORM row by UUID primary key or optional ``legacy_mongo_id`` column."""
    if identifier is None:
        return None
    raw = str(identifier).strip()
    if not raw:
        return None

    uid = parse_uuid(raw)
    if uid is not None:
        res = await db.execute(select(model).where(model.id == uid))
        row = res.scalar_one_or_none()
        if row is not None:
            return row

    if hasattr(model, "legacy_mongo_id") and is_legacy_mongo_id(raw):
        res = await db.execute(select(model).where(model.legacy_mongo_id == raw.lower()))
        row = res.scalar_one_or_none()
        if row is not None:
            return row

    return None


async def resolve_user_orm(db: AsyncSession, identifier: Any) -> Optional[UserORM]:
    """Resolve a ``UserORM`` by UUID primary key or ``legacy_mongo_id``."""
    return await resolve_orm_by_id(db, UserORM, identifier)


async def resolve_user_by_email(db: AsyncSession, email: str) -> Optional[UserORM]:
    """Case-tolerant email lookup for UserORM."""
    normalized = str(email or "").strip().lower()
    if not normalized:
        return None
    res = await db.execute(
        select(UserORM).where(or_(UserORM.email == normalized, UserORM.email == str(email).strip()))
    )
    return res.scalar_one_or_none()


def user_orm_to_dict(user: UserORM) -> Dict[str, Any]:
    """Convert ``UserORM`` to the legacy route/dependency dict representation.

    Includes both ``_id`` and ``id`` as string UUIDs so existing routes remain compatible.
    Never includes ``hashed_password`` unless explicitly requested separately.
    """
    uid = str(user.id)
    full_name = user.full_name or user.name or ""
    return {
        "_id": uid,
        "id": uid,
        "email": user.email,
        "full_name": full_name,
        "name": user.name or full_name,
        "role": user.role,
        "status": user.status,
        "is_active": bool(user.is_active),
        "avatar_url": user.avatar_url,
        "password_changed_at": ensure_aware_utc(user.password_changed_at),
        "created_at": ensure_aware_utc(user.created_at),
        "updated_at": ensure_aware_utc(user.updated_at),
    }


async def has_pg_private_function(db: AsyncSession, func_name: str) -> bool:
    """Return True only when running on PostgreSQL with ``app_private.<func_name>`` installed."""
    bind = db.get_bind()
    if getattr(getattr(bind, "dialect", None), "name", None) != "postgresql":
        return False
    exists_val = await db.scalar(
        text(
            "SELECT EXISTS ("
            "  SELECT 1 FROM pg_proc p "
            "  JOIN pg_namespace n ON n.oid = p.pronamespace "
            "  WHERE n.nspname = 'app_private' AND p.proname = :fname"
            ")"
        ),
        {"fname": func_name},
    )
    return bool(exists_val)


async def resolve_jwt_user_dict(db: AsyncSession, identifier: str) -> Optional[Dict[str, Any]]:
    """Resolve authenticated user's safe profile dict (never selecting ``hashed_password``).

    On PostgreSQL with ``app_private.get_jwt_user_profile`` installed (Alembic 0003+),
    resolves via narrow SECURITY DEFINER lookup so legacy-ID JWTs and RLS both work safely.
    """
    clean = str(identifier or "").strip()
    if not clean:
        return None

    if await has_pg_private_function(db, "get_jwt_user_profile"):
        uid = parse_uuid(clean)
        legacy = clean.lower() if (uid is None and is_legacy_mongo_id(clean)) else None
        has_approval_schema = await has_pg_private_function(db, "register_patient_for_approval")
        cols = (
            "id, email, full_name, name, role, status, is_active, "
            "avatar_url, password_changed_at, approval_rejection_reason, created_at, updated_at"
            if has_approval_schema
            else "id, email, full_name, name, role, status, is_active, "
            "avatar_url, password_changed_at, created_at, updated_at"
        )
        row = (
            await db.execute(
                text(f"SELECT {cols} FROM app_private.get_jwt_user_profile(:p_id, :p_legacy)"),
                {"p_id": uid, "p_legacy": legacy},
            )
        ).mappings().first()
        if row is None:
            return None
        uid_str = str(row["id"])
        full_name = row["full_name"] or row["name"] or ""
        return {
            "_id": uid_str,
            "id": uid_str,
            "email": row["email"],
            "full_name": full_name,
            "name": row["name"] or full_name,
            "role": row["role"],
            "status": row["status"],
            "is_active": bool(row["is_active"]),
            "avatar_url": row["avatar_url"],
            "password_changed_at": ensure_aware_utc(row["password_changed_at"]),
            "approval_rejection_reason": row.get("approval_rejection_reason"),
            "created_at": ensure_aware_utc(row["created_at"]),
            "updated_at": ensure_aware_utc(row["updated_at"]),
        }

    user = await resolve_user_orm(db, clean)
    if user is None:
        return None
    return user_orm_to_dict(user)
