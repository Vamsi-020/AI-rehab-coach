"""Authentication service layer (SQLAlchemy 2.x Async PostgreSQL).

Encapsulates all business logic for registration, login, and user lookup.
Routes call these functions rather than touching the database directly.
"""

from datetime import datetime, timezone
from typing import Optional, Union
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.logging import logger
from backend.app.core.security import create_access_token, hash_password, verify_password
from backend.app.database.pg_helpers import (
    ensure_aware_utc,
    has_pg_private_function,
    open_pg_session,
    resolve_user_by_email,
    resolve_user_orm,
    user_orm_to_dict,
)
from backend.app.models.sql_models import UserORM
from backend.app.models.user import UserRole, UserStatus
from backend.app.schemas.auth import (
    AdminUserCreateRequest,
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)


def _user_doc_to_response(user: Union[UserORM, dict]) -> UserResponse:
    """Convert a UserORM instance or safe user dict to :class:`UserResponse`.

    The ``hashed_password`` field is intentionally excluded.
    """
    if isinstance(user, UserORM):
        full_name = user.full_name or user.name or ""
        return UserResponse(
            id=str(user.id),
            full_name=full_name,
            name=full_name,
            email=user.email,
            role=user.role,
            is_active=bool(user.is_active),
            status=user.status or "active",
            created_at=ensure_aware_utc(user.created_at) or datetime.now(timezone.utc),
            updated_at=ensure_aware_utc(user.updated_at),
        )

    full_name = user.get("full_name") or user.get("name") or ""
    return UserResponse(
        id=str(user.get("id") or user.get("_id")),
        full_name=full_name,
        name=full_name,
        email=user["email"],
        role=user["role"],
        is_active=user.get("is_active", True),
        status=user.get("status", "active"),
        created_at=ensure_aware_utc(user.get("created_at")) or datetime.now(timezone.utc),
        updated_at=ensure_aware_utc(user.get("updated_at")),
    )


async def _create_user_account(
    *,
    email: str,
    full_name: str,
    password: str,
    role: UserRole,
    session: Optional[AsyncSession] = None,
) -> UserORM:
    """Persist a new UserORM row with bcrypt hashing and duplicate-email protection."""
    normalized_email = str(email).strip().lower()
    clean_name = str(full_name).strip()

    async with open_pg_session(session) as db:
        existing_res = await db.execute(
            select(UserORM).where(
                or_(
                    func.lower(UserORM.email) == normalized_email,
                    UserORM.email == str(email).strip(),
                )
            )
        )
        if existing_res.scalar_one_or_none() is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with that email address already exists.",
            )

        now = datetime.now(timezone.utc)
        user = UserORM(
            id=uuid.uuid4(),
            email=normalized_email,
            full_name=clean_name,
            name=clean_name,
            hashed_password=hash_password(password),
            role=role.value,
            status=UserStatus.ACTIVE.value,
            is_active=True,
            avatar_url=None,
            created_at=now,
            updated_at=now,
        )
        db.add(user)
        try:
            await db.flush()
            await db.refresh(user)
        except IntegrityError:
            await db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with that email address already exists.",
            )
        return user


async def register_user(payload: RegisterRequest) -> UserResponse:
    """Register a new patient user via public self-registration.

    Public registration strictly enforces the 'patient' role and rejects
    attempts to self-register as admin, therapist, or physiotherapist.
    """
    if payload.role is not None and payload.role != UserRole.PATIENT:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Public registration is restricted to patient accounts. "
                "Clinician and administrator accounts must be provisioned by an administrator."
            ),
        )

    normalized_email = str(payload.email).strip().lower()
    clean_name = str(payload.full_name).strip()
    async with open_pg_session() as db:
        if await has_pg_private_function(db, "register_patient_account"):
            new_uid = uuid.uuid4()
            try:
                row = (
                    await db.execute(
                        text(
                            "SELECT id, email, full_name, name, role, status, is_active, created_at, updated_at "
                            "FROM app_private.register_patient_account(:p_id, :p_email, :p_full_name, :p_hashed_pw)"
                        ),
                        {
                            "p_id": new_uid,
                            "p_email": normalized_email,
                            "p_full_name": clean_name,
                            "p_hashed_pw": hash_password(payload.password),
                        },
                    )
                ).mappings().first()
            except Exception as exc:
                await db.rollback()
                msg = str(exc).lower()
                if "unique" in msg or "duplicate" in msg or "already exists" in msg:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="An account with that email address already exists.",
                    ) from exc
                raise
            if row is None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="An account with that email address already exists.",
                )
            logger.info(f"New patient user registered: id={row['id']}, role={row['role']}")
            return _user_doc_to_response(dict(row))

        user = await _create_user_account(
            email=payload.email,
            full_name=payload.full_name,
            password=payload.password,
            role=UserRole.PATIENT,
            session=db,
        )
        logger.info(f"New patient user registered: id={user.id}, role={user.role}")
        return _user_doc_to_response(user)


async def create_privileged_user(
    payload: AdminUserCreateRequest,
    created_by_admin_id: str,
) -> UserResponse:
    """Create a user account (including privileged clinician/admin roles) by an admin."""
    user = await _create_user_account(
        email=payload.email,
        full_name=payload.full_name,
        password=payload.password,
        role=payload.role,
    )
    logger.info(
        f"Privileged user provisioned by admin={created_by_admin_id}: "
        f"id={user.id}, role={user.role}"
    )
    return _user_doc_to_response(user)


async def login_user(payload: LoginRequest) -> TokenResponse:
    """Authenticate a user and return a JWT access token."""
    invalid_credentials = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Incorrect email or password.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    normalized_email = str(payload.email).strip().lower()
    async with open_pg_session() as db:
        if await has_pg_private_function(db, "get_login_challenge"):
            challenge = (
                await db.execute(
                    text(
                        "SELECT id, email, full_name, name, role, status, is_active, "
                        "hashed_password, created_at, updated_at "
                        "FROM app_private.get_login_challenge(:p_email)"
                    ),
                    {"p_email": str(payload.email).strip()},
                )
            ).mappings().first()
            if challenge is None:
                raise invalid_credentials
            if not verify_password(payload.password, challenge["hashed_password"]):
                raise invalid_credentials
            user_status = str(challenge["status"] or "active").strip().lower()
            if not challenge["is_active"] or user_status in {"inactive", "disabled", "suspended"}:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="This account has been deactivated.",
                )
            user_id = str(challenge["id"])
            role_value = str(challenge["role"] or UserRole.PATIENT.value).strip().lower()
            safe_user_dict = {
                "id": user_id,
                "email": challenge["email"],
                "full_name": challenge["full_name"],
                "name": challenge["name"],
                "role": role_value,
                "status": challenge["status"],
                "is_active": bool(challenge["is_active"]),
                "created_at": challenge["created_at"],
                "updated_at": challenge["updated_at"],
            }
            token = create_access_token(
                subject=user_id,
                extra_claims={"role": role_value, "email": challenge["email"]},
            )
            logger.info(f"User logged in: id={user_id}, role={role_value}")
            return TokenResponse(
                access_token=token,
                token_type="bearer",
                user=_user_doc_to_response(safe_user_dict),
            )

        res = await db.execute(
            select(UserORM).where(
                or_(
                    func.lower(UserORM.email) == normalized_email,
                    UserORM.email == str(payload.email).strip(),
                )
            )
        )
        user = res.scalar_one_or_none()
        if user is None:
            raise invalid_credentials

        if not verify_password(payload.password, user.hashed_password):
            raise invalid_credentials

        user_status = str(user.status or "active").strip().lower()
        if not user.is_active or user_status in {"inactive", "disabled", "suspended"}:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This account has been deactivated.",
            )

        user_id = str(user.id)
        role_value = str(user.role or UserRole.PATIENT.value).strip().lower()
        token = create_access_token(
            subject=user_id,
            extra_claims={"role": role_value, "email": user.email},
        )
        logger.info(f"User logged in: id={user_id}, role={role_value}")

        return TokenResponse(
            access_token=token,
            token_type="bearer",
            user=_user_doc_to_response(user),
        )


async def get_user_by_id(user_id: str) -> Optional[dict]:
    """Return a safe user dict for *user_id*, or None if not found."""
    async with open_pg_session() as db:
        user = await resolve_user_orm(db, user_id)
        if user is None:
            return None
        return user_orm_to_dict(user)
