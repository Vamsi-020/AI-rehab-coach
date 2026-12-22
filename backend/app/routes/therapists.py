"""Physiotherapist / Clinician portal routes (Phase 16 & Step 3).

Provides:
- GET /api/v1/therapist/dashboard (high-level clinical indicators, roster & recent sessions)
- GET /api/v1/therapist/patients (assigned patient roster)
- GET /api/v1/therapist/patients/{patient_id}/progress (assigned patient profile, charts, history & notes)
- POST /api/v1/therapist/patients/{patient_id}/notes (save clinical feedback note for assigned patient)
"""

from typing import List, Optional
from fastapi import APIRouter, Body, Depends, Query, Response, status

from backend.app.core.dependencies import require_clinician_user, require_physiotherapist_user
from backend.app.schemas.patient_approval import (
    PatientApprovalDecisionResponse,
    PatientRejectRequest,
    TherapistRegistrationListResponse,
)
from backend.app.schemas.progress import AnalyticsPeriod
from backend.app.schemas.therapist import (
    ClinicianDashboardResponse,
    ClinicianPeriodAnalyticsResponse,
    PatientClinicalNoteRequest,
    PatientClinicalNoteResponse,
    PatientDetailProgressResponse,
    PatientRosterItem,
    PatientRosterResponse,
)
from backend.app.services import assignment_service, patient_approval_service

router = APIRouter(prefix="/therapist", tags=["Therapist Clinician Portal"])


@router.get(
    "/dashboard",
    response_model=ClinicianDashboardResponse,
    status_code=status.HTTP_200_OK,
    summary="Clinician Dashboard Summary",
    description="Retrieve aggregate clinical KPIs, assigned patient roster, and recent sessions. Requires clinician role.",
)
async def get_dashboard(
    current_user: dict = Depends(require_clinician_user),
) -> ClinicianDashboardResponse:
    """Return dashboard summary metrics and roster for authenticated clinician."""
    therapist_user_id = str(current_user["_id"])
    return await assignment_service.get_clinician_dashboard(therapist_user_id)


@router.get(
    "/patients",
    response_model=PatientRosterResponse,
    status_code=status.HTTP_200_OK,
    summary="Assigned Patient Roster",
    description="Retrieve list of all active patients assigned to the authenticated clinician.",
)
async def get_patients(
    current_user: dict = Depends(require_clinician_user),
) -> PatientRosterResponse:
    """Return assigned patient roster for authenticated clinician."""
    therapist_user_id = str(current_user["_id"])
    roster: List[PatientRosterItem] = await assignment_service.get_clinician_patient_roster(therapist_user_id)
    return PatientRosterResponse(patients=roster, total=len(roster))


@router.get(
    "/analytics",
    response_model=ClinicianPeriodAnalyticsResponse,
    status_code=status.HTTP_200_OK,
    summary="Clinician Assigned-Patient Analytics",
    description="Retrieve period analytics and review highlights across assigned patients only. Physiotherapist role required.",
)
async def get_therapist_analytics(
    period: AnalyticsPeriod = Query(
        default=AnalyticsPeriod.WEEKLY,
        description="Reporting period: daily | weekly | monthly",
    ),
    current_user: dict = Depends(require_physiotherapist_user),
) -> ClinicianPeriodAnalyticsResponse:
    """Return period analytics across assigned patients for the authenticated physiotherapist."""
    therapist_user_id = str(current_user["_id"])
    return await assignment_service.get_clinician_analytics(therapist_user_id, period=period.value)


@router.get(
    "/patients/{patient_id}/progress",
    response_model=PatientDetailProgressResponse,
    status_code=status.HTTP_200_OK,
    summary="Assigned Patient Profile & Progress Review",
    description="Retrieve assigned patient profile, session history, chart trends, prescriptions, and clinician notes.",
)
async def get_assigned_patient_progress(
    patient_id: str,
    period: AnalyticsPeriod = Query(
        default=AnalyticsPeriod.ALL,
        description="Reporting period filter: daily | weekly | monthly | all",
    ),
    current_user: dict = Depends(require_physiotherapist_user),
) -> PatientDetailProgressResponse:
    """Return full progress review data for an assigned patient (physiotherapist only)."""
    therapist_user_id = str(current_user["_id"])
    return await assignment_service.get_patient_progress_review(
        therapist_user_id,
        patient_id,
        period=period.value,
    )


@router.get(
    "/patients/{patient_id}/report/pdf",
    summary="Download Assigned Patient PDF Progress Report",
    responses={
        200: {"content": {"application/pdf": {}}},
        403: {"description": "Patient is not assigned to the authenticated physiotherapist"},
    },
)
async def download_assigned_patient_pdf_report(
    patient_id: str,
    period: AnalyticsPeriod = Query(
        default=AnalyticsPeriod.WEEKLY,
        description="Reporting period: daily | weekly | monthly",
    ),
    current_user: dict = Depends(require_physiotherapist_user),
) -> Response:
    """Generate downloadable single-patient PDF report for an assigned patient only."""
    therapist_user_id = str(current_user["_id"])
    pdf_bytes = await assignment_service.generate_patient_pdf_report_for_clinician(
        therapist_user_id=therapist_user_id,
        patient_id=patient_id,
        period=period.value,
    )
    filename = f"patient-{patient_id}-progress-{period.value}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post(
    "/patients/{patient_id}/notes",
    response_model=PatientClinicalNoteResponse,
    status_code=status.HTTP_200_OK,
    summary="Save Clinical Feedback Note",
    description="Update physiotherapist clinical notes on an assigned patient profile and notify the patient.",
)
async def save_patient_clinical_note(
    patient_id: str,
    payload: PatientClinicalNoteRequest,
    current_user: dict = Depends(require_physiotherapist_user),
) -> PatientClinicalNoteResponse:
    """Persist clinical feedback note for an assigned patient (physiotherapist only)."""
    therapist_user_id = str(current_user["_id"])
    therapist_name = current_user.get("full_name") or current_user.get("name") or "Your Physiotherapist"
    return await assignment_service.add_patient_clinical_note(
        therapist_user_id=therapist_user_id,
        therapist_name=therapist_name,
        patient_id=patient_id,
        payload=payload,
    )


@router.get(
    "/registrations",
    response_model=TherapistRegistrationListResponse,
    status_code=status.HTTP_200_OK,
    summary="List Scoped Patient Registrations for Review",
)
async def list_therapist_patient_registrations(
    status_filter: str = Query(
        default="pending",
        description="Filter scoped registrations: pending | active | rejected | inactive | all",
    ),
    search: Optional[str] = Query(default=None, description="Search by patient name or email"),
    current_user: dict = Depends(require_physiotherapist_user),
) -> TherapistRegistrationListResponse:
    """List minimal patient registrations assigned to this clinician or matched by referral code."""
    return await patient_approval_service.list_therapist_registrations(
        therapist_user_id=str(current_user["_id"]),
        status_filter=status_filter,
        search=search,
    )


@router.post(
    "/registrations/{patient_id}/approve",
    response_model=PatientApprovalDecisionResponse,
    status_code=status.HTTP_200_OK,
    summary="Approve Authorized Patient Registration (Physiotherapist)",
)
async def approve_patient_registration_therapist(
    patient_id: str,
    current_user: dict = Depends(require_physiotherapist_user),
) -> PatientApprovalDecisionResponse:
    """Approve a pending patient registration within this physiotherapist's authorized scope."""
    return await patient_approval_service.review_patient_registration(
        patient_id=patient_id,
        decision="approve",
        actor_user=current_user,
    )


@router.post(
    "/registrations/{patient_id}/reject",
    response_model=PatientApprovalDecisionResponse,
    status_code=status.HTTP_200_OK,
    summary="Reject Authorized Patient Registration (Physiotherapist)",
)
async def reject_patient_registration_therapist(
    patient_id: str,
    payload: Optional[PatientRejectRequest] = Body(default=None),
    current_user: dict = Depends(require_physiotherapist_user),
) -> PatientApprovalDecisionResponse:
    """Reject a pending patient registration within this physiotherapist's authorized scope."""
    return await patient_approval_service.review_patient_registration(
        patient_id=patient_id,
        decision="reject",
        actor_user=current_user,
        reason=payload.reason if payload else None,
    )
