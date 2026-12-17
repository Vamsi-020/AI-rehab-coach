"""Appointment scheduling & calendar management API routes (Phase 20)."""

from typing import Optional
from fastapi import APIRouter, Depends, Query, status

from backend.app.core.dependencies import (
    get_current_active_user,
    require_clinician_user,
    require_patient_user,
)
from backend.app.schemas.appointment import (
    AppointmentCancelRequest,
    AppointmentCreateRequest,
    AppointmentListResponse,
    AppointmentRescheduleRequest,
    AppointmentResponse,
    AppointmentStatsResponse,
    AppointmentStatusUpdateRequest,
    AppointmentUpdateRequest,
    PatientAppointmentListResponse,
    PatientAppointmentResponse,
)
from backend.app.services import appointment_service

router = APIRouter(prefix="/appointments", tags=["Appointments"])


@router.get(
    "/my",
    response_model=PatientAppointmentListResponse,
    status_code=status.HTTP_200_OK,
    summary="Get My Appointments (Patient Read-Only)",
    description="Retrieve upcoming and historical appointments strictly scoped to the authenticated patient.",
)
async def get_my_appointments_endpoint(
    current_user: dict = Depends(require_patient_user),
) -> PatientAppointmentListResponse:
    """Return read-only appointment schedule for the authenticated user."""
    return await appointment_service.get_my_appointments(current_user)


@router.get(
    "/stats",
    response_model=AppointmentStatsResponse,
    status_code=status.HTTP_200_OK,
    summary="Get Appointment Statistics",
    description="Retrieve appointment KPIs (clinic-wide for Admin; assigned schedule for Physiotherapist).",
)
async def get_appointment_stats_endpoint(
    current_user: dict = Depends(require_clinician_user),
) -> AppointmentStatsResponse:
    """Return aggregate appointment statistics scoped to caller role."""
    return await appointment_service.get_appointment_stats(current_user)


@router.get(
    "",
    response_model=AppointmentListResponse,
    status_code=status.HTTP_200_OK,
    summary="List Appointments",
    description="List appointments with optional search, date, status, patient, and therapist filters.",
)
async def list_appointments_endpoint(
    search: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None),
    date_filter: Optional[str] = Query(default=None),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    patient_id: Optional[str] = Query(default=None),
    therapist_user_id: Optional[str] = Query(default=None),
    current_user: dict = Depends(require_clinician_user),
) -> AppointmentListResponse:
    """Return clinic (Admin) or clinician-scoped (Physiotherapist) appointments."""
    return await appointment_service.list_appointments(
        actor_user=current_user,
        search=search,
        status_filter=status_filter,
        date_filter=date_filter,
        date_from=date_from,
        date_to=date_to,
        patient_id=patient_id,
        therapist_user_id=therapist_user_id,
    )


@router.post(
    "",
    response_model=AppointmentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create Appointment",
    description="Schedule a new appointment for an active patient with overlap conflict validation.",
)
async def create_appointment_endpoint(
    payload: AppointmentCreateRequest,
    current_user: dict = Depends(require_clinician_user),
) -> AppointmentResponse:
    """Create a new appointment (Admin or owning Physiotherapist)."""
    return await appointment_service.create_appointment(current_user, payload)


@router.get(
    "/{appointment_id}",
    response_model=AppointmentResponse | PatientAppointmentResponse,
    status_code=status.HTTP_200_OK,
    summary="Get Appointment Details",
    description="Retrieve a single appointment if authorized as Admin, owning Physiotherapist, or owning Patient.",
)
async def get_appointment_detail_endpoint(
    appointment_id: str,
    current_user: dict = Depends(get_current_active_user),
) -> AppointmentResponse | PatientAppointmentResponse:
    """Return single appointment details scoped by caller authorization."""
    return await appointment_service.get_appointment_by_id(current_user, appointment_id)


@router.patch(
    "/{appointment_id}",
    response_model=AppointmentResponse,
    status_code=status.HTTP_200_OK,
    summary="Update Appointment Details",
    description="Modify permitted appointment fields with conflict and ownership verification.",
)
async def update_appointment_endpoint(
    appointment_id: str,
    payload: AppointmentUpdateRequest,
    current_user: dict = Depends(require_clinician_user),
) -> AppointmentResponse:
    """Update appointment details."""
    return await appointment_service.update_appointment(current_user, appointment_id, payload)


@router.patch(
    "/{appointment_id}/reschedule",
    response_model=AppointmentResponse,
    status_code=status.HTTP_200_OK,
    summary="Reschedule Appointment",
    description="Move an appointment to a new date/time window with atomic overlap validation.",
)
async def reschedule_appointment_endpoint(
    appointment_id: str,
    payload: AppointmentRescheduleRequest,
    current_user: dict = Depends(require_clinician_user),
) -> AppointmentResponse:
    """Reschedule an existing appointment."""
    return await appointment_service.reschedule_appointment(current_user, appointment_id, payload)


@router.patch(
    "/{appointment_id}/cancel",
    response_model=AppointmentResponse,
    status_code=status.HTTP_200_OK,
    summary="Cancel Appointment",
    description="Cancel an appointment and free the slot for new bookings.",
)
async def cancel_appointment_endpoint(
    appointment_id: str,
    payload: Optional[AppointmentCancelRequest] = None,
    current_user: dict = Depends(require_clinician_user),
) -> AppointmentResponse:
    """Cancel an authorized appointment."""
    return await appointment_service.cancel_appointment(current_user, appointment_id, payload)


@router.patch(
    "/{appointment_id}/status",
    response_model=AppointmentResponse,
    status_code=status.HTTP_200_OK,
    summary="Update Appointment Status",
    description="Update appointment status (Confirmed, Completed, No-show, Cancelled, Scheduled).",
)
async def update_appointment_status_endpoint(
    appointment_id: str,
    payload: AppointmentStatusUpdateRequest,
    current_user: dict = Depends(require_clinician_user),
) -> AppointmentResponse:
    """Transition appointment status."""
    return await appointment_service.update_appointment_status(current_user, appointment_id, payload)
