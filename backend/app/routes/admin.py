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
from fastapi import APIRouter, Body, Depends, Query, status

from backend.app.core.dependencies import require_admin_user
from backend.app.models.user import UserRole
from backend.app.schemas.admin import (
    AdminActivityResponse,
    AdminAnalyticsResponse,
    AdminAssignPatientRequest,
    AdminOverviewResponse,
    AdminPatientItem,
    AdminPatientListResponse,
    AdminPatientUpdateRequest,
    AdminSessionListResponse,
    AdminTherapistItem,
    AdminTherapistListResponse,
    AdminTherapistUpdateRequest,
    AdminUserListResponse,
    AdminUserUpdateRequest,
)
from backend.app.schemas.auth import UserResponse
from backend.app.schemas.exercise import (
    AdminExerciseCreateRequest,
    AdminExerciseListResponse,
    AdminExerciseStatusRequest,
    AdminExerciseUpdateRequest,
    ExerciseResponse,
)
from backend.app.schemas.patient_approval import (
    PatientApprovalDecisionResponse,
    PatientApproveRequest,
    PatientRegistrationListResponse,
    PatientRejectRequest,
)
from backend.app.schemas.progress import AnalyticsPeriod
from backend.app.services import admin_service, exercise_service, patient_approval_service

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
    "/analytics",
    response_model=AdminAnalyticsResponse,
    status_code=status.HTTP_200_OK,
    summary="Clinic-Wide Rehabilitation Analytics",
)
async def get_admin_analytics(
    period: AnalyticsPeriod = Query(
        default=AnalyticsPeriod.WEEKLY,
        description="Reporting period: daily | weekly | monthly",
    ),
    current_admin: dict = Depends(require_admin_user),
) -> AdminAnalyticsResponse:
    """Return clinic-level completed/incomplete sessions, therapist activity, and exercise usage (admin only)."""
    return await admin_service.get_clinic_analytics(period=period.value)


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


@router.patch(
    "/patients/{patient_id}",
    response_model=AdminPatientItem,
    status_code=status.HTTP_200_OK,
    summary="Update Patient Account & Clinical Profile",
)
async def patch_admin_patient(
    patient_id: str,
    payload: AdminPatientUpdateRequest,
    current_admin: dict = Depends(require_admin_user),
) -> AdminPatientItem:
    """Update permitted patient details and clinical profile fields (admin only)."""
    return await admin_service.update_patient_account(patient_id=patient_id, payload=payload)


@router.patch(
    "/therapists/{therapist_id}",
    response_model=AdminTherapistItem,
    status_code=status.HTTP_200_OK,
    summary="Update Physiotherapist Account & Clinical Profile",
)
async def patch_admin_therapist(
    therapist_id: str,
    payload: AdminTherapistUpdateRequest,
    current_admin: dict = Depends(require_admin_user),
) -> AdminTherapistItem:
    """Update permitted clinician details and availability (admin only)."""
    return await admin_service.update_therapist_account(
        therapist_id=therapist_id,
        payload=payload,
        acting_admin_id=str(current_admin["_id"]),
    )


@router.get(
    "/sessions",
    response_model=AdminSessionListResponse,
    status_code=status.HTTP_200_OK,
    summary="Monitor Clinic Rehabilitation Sessions",
)
async def get_admin_sessions(
    patient_id: Optional[str] = Query(default=None, description="Optional patient ID filter"),
    exercise_slug: Optional[str] = Query(default=None, description="Optional exercise slug filter"),
    status_filter: Optional[str] = Query(default=None, description="Filter by completed | incomplete"),
    limit: int = Query(default=50, ge=1, le=200, description="Maximum sessions returned"),
    current_admin: dict = Depends(require_admin_user),
) -> AdminSessionListResponse:
    """Return clinic-wide stored rehabilitation sessions for administrative oversight."""
    return await admin_service.list_clinic_sessions(
        patient_id=patient_id,
        exercise_slug=exercise_slug,
        status_filter=status_filter,
        limit=limit,
    )


@router.get(
    "/exercises",
    response_model=AdminExerciseListResponse,
    status_code=status.HTTP_200_OK,
    summary="List All Catalog Exercises (Active & Inactive)",
)
async def get_admin_exercises(
    current_admin: dict = Depends(require_admin_user),
) -> AdminExerciseListResponse:
    """Return every catalogued exercise including inactive items for Admin management."""
    return await exercise_service.list_all_exercises_admin()


@router.post(
    "/exercises",
    response_model=ExerciseResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add New Exercise to Catalog",
)
async def create_admin_exercise(
    payload: AdminExerciseCreateRequest,
    current_admin: dict = Depends(require_admin_user),
) -> ExerciseResponse:
    """Create a new exercise with unique slug validation and honest AI readiness status."""
    return await exercise_service.create_exercise_admin(payload)


@router.patch(
    "/exercises/{exercise_id}",
    response_model=ExerciseResponse,
    status_code=status.HTTP_200_OK,
    summary="Edit Exercise Catalog Details",
)
async def patch_admin_exercise(
    exercise_id: str,
    payload: AdminExerciseUpdateRequest,
    current_admin: dict = Depends(require_admin_user),
) -> ExerciseResponse:
    """Update permitted catalog metadata without modifying slugs or historical clinical records."""
    return await exercise_service.update_exercise_admin(exercise_id=exercise_id, payload=payload)


@router.patch(
    "/exercises/{exercise_id}/status",
    response_model=ExerciseResponse,
    status_code=status.HTTP_200_OK,
    summary="Activate or Deactivate Catalog Exercise",
)
async def patch_admin_exercise_status(
    exercise_id: str,
    payload: AdminExerciseStatusRequest,
    current_admin: dict = Depends(require_admin_user),
) -> ExerciseResponse:
    """Explicitly activate or deactivate an exercise while preserving historical prescriptions & sessions."""
    return await exercise_service.update_exercise_status_admin(exercise_id=exercise_id, payload=payload)


@router.get(
    "/registrations",
    response_model=PatientRegistrationListResponse,
    status_code=status.HTTP_200_OK,
    summary="List Pending Patient Registrations",
)
async def list_admin_patient_registrations(
    status_filter: str = Query(
        default="pending",
        description="Filter registrations by status: pending | active | inactive | rejected | all",
    ),
    unassigned_only: bool = Query(
        default=False,
        description="When true, return only registrations without an assigned physiotherapist",
    ),
    search: Optional[str] = Query(default=None, description="Search by patient name or email"),
    current_admin: dict = Depends(require_admin_user),
) -> PatientRegistrationListResponse:
    """Return minimal patient registration details clinic-wide for Admin triage."""
    return await patient_approval_service.list_admin_registrations(
        status_filter=status_filter,
        search=search,
        unassigned_only=unassigned_only,
    )


@router.post(
    "/registrations/{patient_id}/approve",
    response_model=PatientApprovalDecisionResponse,
    status_code=status.HTTP_200_OK,
    summary="Approve Pending Patient Registration (Admin)",
)
async def approve_patient_registration_admin(
    patient_id: str,
    payload: Optional[PatientApproveRequest] = Body(default=None),
    current_admin: dict = Depends(require_admin_user),
) -> PatientApprovalDecisionResponse:
    """Approve a pending patient registration and optionally assign a physiotherapist."""
    return await patient_approval_service.review_patient_registration(
        patient_id=patient_id,
        decision="approve",
        actor_user=current_admin,
        assign_therapist_id=payload.therapist_user_id if payload else None,
    )


@router.post(
    "/registrations/{patient_id}/reject",
    response_model=PatientApprovalDecisionResponse,
    status_code=status.HTTP_200_OK,
    summary="Reject Pending Patient Registration (Admin)",
)
async def reject_patient_registration_admin(
    patient_id: str,
    payload: Optional[PatientRejectRequest] = Body(default=None),
    current_admin: dict = Depends(require_admin_user),
) -> PatientApprovalDecisionResponse:
    """Reject a pending patient registration and record reviewer audit details."""
    return await patient_approval_service.review_patient_registration(
        patient_id=patient_id,
        decision="reject",
        actor_user=current_admin,
        reason=payload.reason if payload else None,
    )
