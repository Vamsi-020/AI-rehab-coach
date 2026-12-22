"""FastAPI dependency for authenticating requests via Bearer JWT tokens.

Import ``get_current_active_user`` and use it as a FastAPI dependency on any
protected route.
"""

from datetime import timezone
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError

from backend.app.core.security import decode_access_token
from backend.app.database.pg_connection import db_request_context, set_db_request_context
from backend.app.database.pg_helpers import (
    ensure_aware_utc,
    is_valid_entity_id,
    open_pg_session,
    resolve_jwt_user_dict,
)
from backend.app.models.user import UserRole

# Tells FastAPI where clients obtain tokens (used by OpenAPI docs).
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")

PHYSIO_ROLES = {
    UserRole.THERAPIST.value,
    UserRole.PHYSIOTHERAPIST.value,
}

CLINICIAN_ROLES = {
    UserRole.THERAPIST.value,
    UserRole.PHYSIOTHERAPIST.value,
    UserRole.ADMIN.value,
}


async def get_current_user(token: str = Depends(oauth2_scheme)) -> dict:
    """Extract and verify the Bearer token; return the raw user document.

    Raises HTTP 401 for missing, invalid, or expired tokens.
    Raises HTTP 503 if the database is unavailable.
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    try:
        payload = decode_access_token(token)
        user_id: str = payload.get("sub")
        token_type: str = payload.get("type")
        if not user_id or token_type != "access":
            raise credentials_exception
    except JWTError:
        raise credentials_exception

    if not is_valid_entity_id(user_id):
        raise credentials_exception

    # Fetch user from PostgreSQL database under verified-JWT identity context
    token_role = str(payload.get("role") or "").strip().lower() or None
    with db_request_context(user_id=str(user_id), user_role=token_role, auth_stage="jwt_verify"):
        async with open_pg_session() as db:
            user_doc = await resolve_jwt_user_dict(db, user_id)

    if user_doc is None:
        raise credentials_exception

    # Reject tokens issued prior to an explicit password change timestamp
    pwd_changed_at = ensure_aware_utc(user_doc.get("password_changed_at"))
    token_iat = payload.get("iat")
    if pwd_changed_at is not None and token_iat is not None:
        try:
            changed_ts = int(pwd_changed_at.timestamp())
            if int(token_iat) < changed_ts:
                raise credentials_exception
        except HTTPException:
            raise
        except (TypeError, ValueError, AttributeError):
            pass

    # Bind request-scoped RLS identity strictly from DB-verified user ID & role
    # (never from unverified client headers; reset at request end by factory middleware).
    set_db_request_context(
        user_id=str(user_doc["id"]),
        user_role=str(user_doc.get("role") or "").strip().lower(),
        auth_stage=None,
    )

    return user_doc


async def get_current_active_user(
    current_user: dict = Depends(get_current_user),
) -> dict:
    """Extend ``get_current_user`` by requiring status='active' and is_active=True.

    Raises HTTP 403 for pending, rejected, inactive, or disabled accounts.
    """
    user_status = str(current_user.get("status", "")).strip().lower()
    is_active = bool(current_user.get("is_active", False))
    if user_status == "pending":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is pending clinical approval",
        )
    if user_status == "rejected":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account registration was rejected",
        )
    if not is_active or user_status != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is disabled",
        )
    return current_user


async def require_clinician_user(
    current_user: dict = Depends(get_current_active_user),
) -> dict:
    """Ensure the authenticated user has a clinician role (physiotherapist, therapist, or admin).

    Raises HTTP 403 if the user is a patient or other unauthorized role.
    """
    role = str(current_user.get("role", "")).strip().lower()
    if role not in CLINICIAN_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: Clinician role required",
        )
    return current_user


async def require_physiotherapist_user(
    current_user: dict = Depends(get_current_active_user),
) -> dict:
    """Ensure the authenticated user is strictly a physiotherapist or therapist.

    Raises HTTP 403 for patients, admins, or other non-physiotherapist roles.
    """
    role = str(current_user.get("role", "")).strip().lower()
    if role not in PHYSIO_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: Physiotherapist role required",
        )
    return current_user


async def require_admin_user(
    current_user: dict = Depends(get_current_active_user),
) -> dict:
    """Ensure the authenticated user has the administrator role.

    Raises HTTP 403 if the user is not an active administrator.
    """
    role = str(current_user.get("role", "")).strip().lower()
    if role != UserRole.ADMIN.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: Administrator role required",
        )
    return current_user


async def require_patient_user(
    current_user: dict = Depends(get_current_active_user),
) -> dict:
    """Ensure the authenticated user has the patient role.

    Raises HTTP 403 if an admin, physiotherapist, or other non-patient role accesses a patient-only route.
    """
    role = str(current_user.get("role", "")).strip().lower()
    if role != UserRole.PATIENT.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: Patient account required",
        )
    return current_user

