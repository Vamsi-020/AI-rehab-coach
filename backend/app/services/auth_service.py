"""Authentication service layer.

Encapsulates all business logic for registration, login, and user lookup.
Routes should call these functions rather than touching the database directly.
"""

from datetime import datetime
from typing import Optional

from bson import ObjectId
from fastapi import HTTPException, status
from pymongo.errors import DuplicateKeyError

from backend.app.core.logging import logger
from backend.app.core.security import create_access_token, hash_password, verify_password
from backend.app.database.collections import Collections
from backend.app.database.connection import db_manager
from backend.app.models.user import UserRole, UserStatus
from backend.app.schemas.auth import (
    AdminUserCreateRequest,
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _user_doc_to_response(doc: dict) -> UserResponse:
    """Convert a raw MongoDB user document to a safe :class:`UserResponse`.

    The ``hashed_password`` field is intentionally excluded.
    """
    full_name = doc.get("full_name") or doc.get("name") or ""
    return UserResponse(
        id=str(doc["_id"]),
        full_name=full_name,
        name=full_name,
        email=doc["email"],
        role=doc["role"],
        is_active=doc.get("is_active", True),
        status=doc.get("status", "active"),
        created_at=doc.get("created_at", datetime.utcnow()),
        updated_at=doc.get("updated_at"),
    )


def _require_collection():
    """Return the users collection or raise HTTP 503."""
    collection = db_manager.get_collection(Collections.USERS)
    if collection is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is currently unavailable. Please try again later.",
        )
    return collection


# ---------------------------------------------------------------------------
# Service functions
# ---------------------------------------------------------------------------

async def _create_user_account(
    *,
    email: str,
    full_name: str,
    password: str,
    role: UserRole,
) -> dict:
    """Persist a new user document with bcrypt hashing and duplicate-email protection."""
    collection = _require_collection()

    existing = await collection.find_one({"email": email})
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with that email address already exists.",
        )

    password_hash = hash_password(password)
    now = datetime.utcnow()
    user_doc = {
        "_id": ObjectId(),
        "email": email,
        "full_name": full_name,
        "name": full_name,
        "hashed_password": password_hash,
        "role": role.value,
        "status": UserStatus.ACTIVE.value,
        "is_active": True,
        "avatar_url": None,
        "created_at": now,
        "updated_at": now,
    }

    try:
        await collection.insert_one(user_doc)
    except DuplicateKeyError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with that email address already exists.",
        )

    return user_doc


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

    user_doc = await _create_user_account(
        email=payload.email,
        full_name=payload.full_name,
        password=payload.password,
        role=UserRole.PATIENT,
    )
    logger.info(f"New patient user registered: id={user_doc['_id']}, role={user_doc['role']}")
    return _user_doc_to_response(user_doc)


async def create_privileged_user(
    payload: AdminUserCreateRequest,
    created_by_admin_id: str,
) -> UserResponse:
    """Create a user account (including privileged clinician/admin roles) by an admin."""
    user_doc = await _create_user_account(
        email=payload.email,
        full_name=payload.full_name,
        password=payload.password,
        role=payload.role,
    )
    logger.info(
        f"Privileged user provisioned by admin={created_by_admin_id}: "
        f"id={user_doc['_id']}, role={user_doc['role']}"
    )
    return _user_doc_to_response(user_doc)


async def login_user(payload: LoginRequest) -> TokenResponse:
    """Authenticate a user and return a JWT access token.

    Steps:
    1. Fetch the user document by email.
    2. Verify the password with bcrypt (constant-time comparison).
    3. Check the account is active.
    4. Issue a signed JWT carrying the user ID and role.
    5. Return :class:`TokenResponse` — password hash is never included.

    Raises:
        HTTP 401  — invalid credentials (deliberately vague).
        HTTP 403  — account is disabled.
        HTTP 503  — database unavailable.
    """
    collection = _require_collection()

    # Generic error to avoid leaking account existence
    invalid_credentials = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Incorrect email or password.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    # 1. Look up user
    user_doc = await collection.find_one({"email": payload.email})
    if user_doc is None:
        raise invalid_credentials

    # 2. Verify password — bcrypt constant-time check
    if not verify_password(payload.password, user_doc["hashed_password"]):
        raise invalid_credentials

    # 3. Account status check
    user_status = str(user_doc.get("status", "active")).strip().lower()
    if not user_doc.get("is_active", True) or user_status in {"inactive", "disabled", "suspended"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account has been deactivated.",
        )

    # 4. Issue JWT
    user_id = str(user_doc["_id"])
    role_value = str(user_doc.get("role", UserRole.PATIENT.value)).strip().lower()
    token = create_access_token(
        subject=user_id,
        extra_claims={"role": role_value, "email": user_doc["email"]},
    )

    logger.info(f"User logged in: id={user_id}, role={role_value}")

    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=_user_doc_to_response(user_doc),
    )


async def get_user_by_id(user_id: str) -> Optional[dict]:
    """Return the raw MongoDB document for *user_id*, or None if not found."""
    collection = _require_collection()
    if not ObjectId.is_valid(user_id):
        return None
    return await collection.find_one({"_id": ObjectId(user_id)})
