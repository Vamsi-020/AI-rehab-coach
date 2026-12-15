"""Administrator Portal API routes (Step 2).

All endpoints require an authenticated active administrator (require_admin_user).

Provides:
- GET   /api/v1/admin/overview
- GET   /api/v1/admin/activity
- GET   /api/v1/admin/users
- PATCH /api/v1/admin/users/{user_id}
- GET   /api/v1/admin/patients
- GET   /api/v1/admin/therapists
- PATCH /api/v1/admin/patients/{patient_id}/assign
"""

from typing import Optional
from fastapi import APIRouter, Depends, Query, status

from backend.app.core.dependencies import require_admin_user
from backend.app.models.user import UserRole
from backend.app.schemas.admin import (
    AdminActivityResponse,
    AdminAssignPatientRequest,
    AdminOverviewResponse,
    AdminPatientItem,
    AdminPatientListResponse,
    AdminTherapistListResponse,
    AdminUserListResponse,
    AdminUserUpdateRequest,
)
from backend.app.schemas.auth import UserResponse
from backend.app.services import admin_service

router = APIRouter(prefix="/admin", tags=["Administrator Portal"])


@router.get(
    "/overview",
    response_model=AdminOverviewResponse,
    status_code=status.HTTP_200_OK,
    summary="Clinic Overview Metrics",
)
async def get_admin_overview(
    current_admin: dict = Depends(require_admin_user),
) -> AdminOverviewResponse:
    """Return clinic-wide user, patient, physiotherapist, session counts, and recent activity."""
    return await admin_service.get_clinic_overview()


@router.get(
    "/activity",
    response_model=AdminActivityResponse,
    status_code=status.HTTP_200_OK,
    summary="Recent Clinic & User Activity",
)
async def get_admin_activity(
    limit: int = Query(default=20, ge=1, le=100, description="Maximum number of recent events"),
    current_admin: dict = Depends(require_admin_user),
) -> AdminActivityResponse:
    """Return recent user and clinical activity derived from stored database records."""
    return await admin_service.get_clinic_activity(limit=limit)


@router.get(
    "/users",
    response_model=AdminUserListResponse,
    status_code=status.HTTP_200_OK,
    summary="List Users (Paginated)",
)
async def get_admin_users(
    page: int = Query(default=1, ge=1, description="Page number (1-indexed)"),
    page_size: int = Query(default=20, ge=1, le=100, description="Items per page"),
    role: Optional[UserRole] = Query(default=None, description="Filter by user role"),
    is_active: Optional[bool] = Query(default=None, description="Filter by active status"),
    search: Optional[str] = Query(default=None, description="Search by name or email"),
    current_admin: dict = Depends(require_admin_user),
) -> AdminUserListResponse:
    """List user accounts with pagination and filtering."""
    return await admin_service.list_users(
        page=page,
        page_size=page_size,
        role=role,
        is_active=is_active,
        search=search,
    )


@router.patch(
    "/users/{user_id}",
    response_model=UserResponse,
    status_code=status.HTTP_200_OK,
    summary="Update User Details or Account Status",
)
async def patch_admin_user(
    user_id: str,
    payload: AdminUserUpdateRequest,
    current_admin: dict = Depends(require_admin_user),
) -> UserResponse:
    """Safely update permitted user details (full_name) and account status without privilege escalation."""
    return await admin_service.update_user_account(
        user_id=user_id,
        payload=payload,
        acting_admin_id=str(current_admin["_id"]),
    )


@router.get(
    "/patients",
    response_model=AdminPatientListResponse,
    status_code=status.HTTP_200_OK,
    summary="List Patient Profiles",
)
async def get_admin_patients(
    search: Optional[str] = Query(default=None, description="Search patients by name or email"),
    current_admin: dict = Depends(require_admin_user),
) -> AdminPatientListResponse:
    """List patient accounts joined with their rehabilitation profile and assigned physiotherapist."""
    return await admin_service.list_patients(search=search)


@router.get(
    "/therapists",
    response_model=AdminTherapistListResponse,
    status_code=status.HTTP_200_OK,
    summary="List Physiotherapists",
)
async def get_admin_therapists(
    search: Optional[str] = Query(default=None, description="Search physiotherapists by name or email"),
    current_admin: dict = Depends(require_admin_user),
) -> AdminTherapistListResponse:
    """List physiotherapist and therapist accounts with clinical profile and caseload counts."""
    return await admin_service.list_therapists(search=search)


@router.patch(
    "/patients/{patient_id}/assign",
    response_model=AdminPatientItem,
    status_code=status.HTTP_200_OK,
    summary="Assign Patient to Physiotherapist",
)
async def assign_patient(
    patient_id: str,
    payload: AdminAssignPatientRequest,
    current_admin: dict = Depends(require_admin_user),
) -> AdminPatientItem:
    """Assign a patient to a valid active physiotherapist or therapist."""
    return await admin_service.assign_patient_to_therapist(
        patient_id=patient_id,
        payload=payload,
    )
