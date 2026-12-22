"""Authentication service layer (SQLAlchemy 2.x Async PostgreSQL).

Encapsulates all business logic for registration, login, and user lookup.
Routes call these functions rather than touching the database directly.
"""

from datetime import datetime, timezone
from typing import Any, Optional, Union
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
from backend.app.models.sql_models import PatientORM, TherapistORM, UserORM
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


def _assert_account_login_allowed(
    user_status: Optional[str],
    is_active: Any,
    rejection_reason: Optional[str] = None,
) -> None:
    """Permit login strictly when status='active' and is_active=True."""
    normalized_status = str(user_status or "").strip().lower()
    active_flag = bool(is_active)

    if normalized_status == UserStatus.PENDING.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account is pending clinical approval. You will be able to sign in once approved.",
        )
    if normalized_status == UserStatus.REJECTED.value:
        clean_reason = str(rejection_reason or "").strip()
        detail = (
            f"Your patient registration was rejected: {clean_reason}"
            if clean_reason
            else "Your patient registration was rejected. Please contact the clinic for assistance."
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=detail,
        )
    if not active_flag or normalized_status != UserStatus.ACTIVE.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account has been deactivated.",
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
    clean_condition = (
        str(payload.injury_condition).strip()[:255]
        if payload.injury_condition and str(payload.injury_condition).strip()
        else None
    )
    clean_ref_code = (
        str(payload.referral_code).strip().upper()[:32]
        if payload.referral_code and str(payload.referral_code).strip()
        else None
    )

    async with open_pg_session() as db:
        if await has_pg_private_function(db, "register_patient_for_approval"):
            new_uid = uuid.uuid4()
            try:
                row = (
                    await db.execute(
                        text(
                            "SELECT id, email, full_name, name, role, status, is_active, "
                            "requested_therapist_user_id, clinic_organization, created_at, updated_at "
                            "FROM app_private.register_patient_for_approval("
                            ":p_id, :p_email, :p_full_name, :p_hashed_pw, :p_injury_condition, :p_referral_code)"
                        ),
                        {
                            "p_id": new_uid,
                            "p_email": normalized_email,
                            "p_full_name": clean_name,
                            "p_hashed_pw": hash_password(payload.password),
                            "p_injury_condition": clean_condition,
                            "p_referral_code": clean_ref_code,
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
                if "invalid registration or referral" in msg or "referral" in msg or "22023" in msg:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Invalid registration or referral details.",
                    ) from exc
                raise
            if row is None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="An account with that email address already exists.",
                )
            logger.info(f"New patient registration submitted for approval: id={row['id']}, status={row['status']}")
            return _user_doc_to_response(dict(row))

        existing_res = await db.execute(
            select(UserORM).where(
                or_(
                    func.lower(UserORM.email) == normalized_email,
                    UserORM.email == str(payload.email).strip(),
                )
            )
        )
        if existing_res.scalar_one_or_none() is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with that email address already exists.",
            )

        req_therapist_uid: Optional[uuid.UUID] = None
        clinic_org: Optional[str] = None
        if clean_ref_code:
            match_row = (
                await db.execute(
                    select(TherapistORM.user_id, TherapistORM.clinic_organization)
                    .join(UserORM, UserORM.id == TherapistORM.user_id)
                    .where(
                        func.upper(func.trim(TherapistORM.referral_code)) == clean_ref_code,
                        UserORM.is_active.is_(True),
                        UserORM.status == UserStatus.ACTIVE.value,
                        UserORM.role.in_([UserRole.PHYSIOTHERAPIST.value, UserRole.THERAPIST.value]),
                        TherapistORM.is_accepting_patients.is_(True),
                    )
                    .limit(1)
                )
            ).first()
            if match_row is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Invalid registration or referral details.",
                )
            req_therapist_uid, clinic_org = match_row

        now = datetime.now(timezone.utc)
        user = UserORM(
            id=uuid.uuid4(),
            email=normalized_email,
            full_name=clean_name,
            name=clean_name,
            hashed_password=hash_password(payload.password),
            role=UserRole.PATIENT.value,
            status=UserStatus.PENDING.value,
            is_active=False,
            avatar_url=None,
            created_at=now,
            updated_at=now,
        )
        db.add(user)
        try:
            await db.flush()
            patient_profile = PatientORM(
                id=uuid.uuid4(),
                user_id=user.id,
                assigned_therapist_user_id=None,
                requested_therapist_user_id=req_therapist_uid,
                clinic_organization=clinic_org,
                injury_condition=clean_condition or "General Physical Rehabilitation",
                affected_side="right",
                protocol_stage="Pending Review",
                baseline_rom_degrees=90.0,
                target_rom_degrees=135.0,
                medical_notes=None,
                created_at=now,
                updated_at=now,
            )
            db.add(patient_profile)
            await db.flush()
            await db.refresh(user)
        except IntegrityError:
            await db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with that email address already exists.",
            )
        logger.info(f"New patient registration submitted for approval: id={user.id}, status={user.status}")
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
            has_approval_schema = await has_pg_private_function(db, "register_patient_for_approval")
            challenge_cols = (
                "id, email, full_name, name, role, status, is_active, "
                "hashed_password, approval_rejection_reason, created_at, updated_at"
                if has_approval_schema
                else "id, email, full_name, name, role, status, is_active, "
                "hashed_password, created_at, updated_at"
            )
            challenge = (
                await db.execute(
                    text(f"SELECT {challenge_cols} FROM app_private.get_login_challenge(:p_email)"),
                    {"p_email": str(payload.email).strip()},
                )
            ).mappings().first()
            if challenge is None:
                raise invalid_credentials
            if not verify_password(payload.password, challenge["hashed_password"]):
                raise invalid_credentials
            _assert_account_login_allowed(
                challenge["status"],
                challenge["is_active"],
                challenge.get("approval_rejection_reason"),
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

        _assert_account_login_allowed(
            user.status,
            user.is_active,
            getattr(user, "approval_rejection_reason", None),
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
