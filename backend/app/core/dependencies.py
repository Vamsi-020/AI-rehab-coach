"""FastAPI dependency for authenticating requests via Bearer JWT tokens.

Import ``get_current_active_user`` and use it as a FastAPI dependency on any
protected route.
"""

from datetime import timezone
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError

from backend.app.core.security import decode_access_token
from backend.app.database.connection import db_manager
from backend.app.database.collections import Collections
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

    # Fetch user from database
    collection = db_manager.get_collection(Collections.USERS)
    if collection is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is currently unavailable",
        )

    from bson import ObjectId

    if not ObjectId.is_valid(user_id):
        raise credentials_exception

    user_doc = await collection.find_one({"_id": ObjectId(user_id)})
    if user_doc is None:
        raise credentials_exception

    # Reject tokens issued prior to an explicit password change timestamp
    pwd_changed_at = user_doc.get("password_changed_at")
    token_iat = payload.get("iat")
    if pwd_changed_at is not None and token_iat is not None:
        try:
            aware_changed = (
                pwd_changed_at.replace(tzinfo=timezone.utc)
                if getattr(pwd_changed_at, "tzinfo", None) is None
                else pwd_changed_at
            )
            changed_ts = int(aware_changed.timestamp())
            if int(token_iat) < changed_ts:
                raise credentials_exception
        except HTTPException:
            raise
        except (TypeError, ValueError, AttributeError):
            pass

    return user_doc


async def get_current_active_user(
    current_user: dict = Depends(get_current_user),
) -> dict:
    """Extend ``get_current_user`` by also asserting the account is active.

    Raises HTTP 403 if the account has been deactivated.
    """
    user_status = str(current_user.get("status", "active")).strip().lower()
    if not current_user.get("is_active", True) or user_status in {"inactive", "disabled", "suspended"}:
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

