"""Clinic Profile & Settings API routes (Phase 22)."""

from fastapi import APIRouter, Depends, status

from backend.app.core.dependencies import get_current_active_user, require_admin_user
from backend.app.schemas.clinic import (
    ClinicSettingsResponse,
    ClinicSettingsUpdateRequest,
    PublicClinicProfileResponse,
)
from backend.app.services import clinic_service

router = APIRouter(prefix="/clinic", tags=["Clinic Profile & Settings"])


@router.get(
    "/profile",
    response_model=PublicClinicProfileResponse,
    status_code=status.HTTP_200_OK,
    summary="Get Read-Only Clinic Profile",
    description="Return clinic identity, hours, default appointment duration, currency, and payment instructions for authenticated users.",
)
async def get_public_clinic_profile_endpoint(
    current_user: dict = Depends(get_current_active_user),
) -> PublicClinicProfileResponse:
    """Read-only clinic details for Patient, Physiotherapist, and Admin portals."""
    return await clinic_service.get_public_clinic_profile()


@router.get(
    "/settings",
    response_model=ClinicSettingsResponse,
    status_code=status.HTTP_200_OK,
    summary="Get Full Clinic Settings (Admin Only)",
    description="Retrieve complete clinic profile, schedule defaults, billing defaults, and notification preferences.",
)
async def get_clinic_settings_endpoint(
    current_user: dict = Depends(require_admin_user),
) -> ClinicSettingsResponse:
    """Admin-only clinic configuration view."""
    return await clinic_service.get_clinic_settings_admin()


@router.patch(
    "/settings",
    response_model=ClinicSettingsResponse,
    status_code=status.HTTP_200_OK,
    summary="Update Clinic Profile & Settings (Admin Only)",
    description="Update clinic profile, working days/hours, appointment preferences, invoice defaults, and notification rules.",
)
async def update_clinic_settings_endpoint(
    payload: ClinicSettingsUpdateRequest,
    current_user: dict = Depends(require_admin_user),
) -> ClinicSettingsResponse:
    """Admin-only persistence of clinic configuration."""
    return await clinic_service.update_clinic_settings(current_user, payload)
