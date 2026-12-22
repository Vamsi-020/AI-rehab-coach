"""Authentication API endpoints.

Routes:
    POST /auth/register  — Create a new user account.
    POST /auth/login     — Exchange credentials for a JWT.
    GET  /auth/me        — Return the authenticated user's profile.
"""

from fastapi import APIRouter, Depends, status

from backend.app.core.dependencies import get_current_active_user, require_admin_user
from backend.app.schemas.auth import (
    AdminUserCreateRequest,
    LoginRequest,
    RegisterRequest,
    RegisterResponse,
    TokenResponse,
    UserResponse,
)
from backend.app.services.auth_service import (
    _user_doc_to_response,
    create_privileged_user,
    login_user,
    register_user,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post(
    "/register",
    response_model=RegisterResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new patient account",
)
async def register(payload: RegisterRequest) -> RegisterResponse:
    """Register a new patient account via public self-registration.

    - Validates email format and password length.
    - Rejects privileged roles (admin, therapist, physiotherapist) with HTTP 403.
    - Rejects duplicate email addresses.
    - Stores only the bcrypt hash of the password.
    - Returns a safe user representation (no password fields).
    """
    user = await register_user(payload)
    return RegisterResponse(
        message="Registration submitted and pending clinical approval.",
        requires_approval=True,
        user=user,
    )


@router.post(
    "/admin/users",
    response_model=RegisterResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Provision a user account (Admin only)",
)
async def admin_create_user(
    payload: AdminUserCreateRequest,
    current_admin: dict = Depends(require_admin_user),
) -> RegisterResponse:
    """Provision a privileged or standard user account.

    - Requires an authenticated active administrator account.
    - Allows creating physiotherapist, therapist, admin, or patient accounts.
    - Returns a safe user representation without password fields.
    """
    user = await create_privileged_user(
        payload=payload,
        created_by_admin_id=str(current_admin["_id"]),
    )
    return RegisterResponse(
        message="Account provisioned successfully",
        requires_approval=False,
        user=user,
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Login and receive a JWT access token",
)
async def login(payload: LoginRequest) -> TokenResponse:
    """Authenticate with email and password.

    - Verifies credentials using bcrypt constant-time comparison.
    - Returns a signed JWT access token and basic user information.
    - Never returns the password or its hash.
    """
    return await login_user(payload)


@router.get(
    "/me",
    response_model=UserResponse,
    status_code=status.HTTP_200_OK,
    summary="Get the currently authenticated user's profile",
)
async def me(current_user: dict = Depends(get_current_active_user)) -> UserResponse:
    """Protected endpoint — requires a valid Bearer token.

    - Returns the authenticated user's public profile.
    - Rejects requests with missing, invalid, or expired tokens (HTTP 401).
    - Rejects deactivated accounts (HTTP 403).
    - Never exposes the password hash.
    """
    return _user_doc_to_response(current_user)
