"""Advanced Reports & Exports API routes (Phase 23)."""

from typing import Optional
from fastapi import APIRouter, Depends, Query, Response, status

from backend.app.core.dependencies import (
    require_admin_user,
    require_patient_user,
    require_physiotherapist_user,
)
from backend.app.schemas.progress import AnalyticsPeriod
from backend.app.schemas.reports import (
    AdminComprehensiveReportResponse,
    AdminExportSection,
    PatientPersonalReportResponse,
    PhysioCaseloadReportResponse,
    ReportGranularity,
)
from backend.app.services import assignment_service, reports_service

router = APIRouter(prefix="/reports", tags=["Advanced Reports & Exports"])


# ---------------------------------------------------------------------------
# Admin Clinic Reports & CSV/XLSX/PDF Exports
# ---------------------------------------------------------------------------


@router.get(
    "/admin",
    response_model=AdminComprehensiveReportResponse,
    status_code=status.HTTP_200_OK,
    summary="Admin Comprehensive Clinic Reports",
)
async def get_admin_reports_endpoint(
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    granularity: ReportGranularity = Query(default=ReportGranularity.MONTHLY),
    current_user: dict = Depends(require_admin_user),
) -> AdminComprehensiveReportResponse:
    """Return clinic KPIs, patient activity, physio workload, appointments, billing, exercise usage, and comparisons."""
    return await reports_service.build_admin_report(
        date_from=date_from,
        date_to=date_to,
        granularity=granularity,
    )


@router.get(
    "/admin/export/csv",
    summary="Export Admin Report to CSV",
    responses={200: {"content": {"text/csv": {}}}},
)
async def export_admin_csv_endpoint(
    section: AdminExportSection = Query(default=AdminExportSection.SUMMARY),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    granularity: ReportGranularity = Query(default=ReportGranularity.MONTHLY),
    current_user: dict = Depends(require_admin_user),
) -> Response:
    """Download UTF-8 CSV report for Admin."""
    csv_bytes, filename = await reports_service.export_admin_report_csv(
        section=section,
        date_from=date_from,
        date_to=date_to,
        granularity=granularity,
    )
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get(
    "/admin/export/xlsx",
    summary="Export Admin Report to Excel XLSX",
    responses={
        200: {
            "content": {
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {}
            }
        }
    },
)
async def export_admin_xlsx_endpoint(
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    granularity: ReportGranularity = Query(default=ReportGranularity.MONTHLY),
    current_user: dict = Depends(require_admin_user),
) -> Response:
    """Download multi-sheet Excel XLSX workbook for Admin."""
    xlsx_bytes, filename = await reports_service.export_admin_report_xlsx(
        date_from=date_from,
        date_to=date_to,
        granularity=granularity,
    )
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get(
    "/admin/export/pdf",
    summary="Export Admin Clinic Report to PDF",
    responses={200: {"content": {"application/pdf": {}}}},
)
async def export_admin_pdf_endpoint(
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    granularity: ReportGranularity = Query(default=ReportGranularity.MONTHLY),
    current_user: dict = Depends(require_admin_user),
) -> Response:
    """Download formatted Clinic Operations & Analytics PDF for Admin."""
    pdf_bytes, filename = await reports_service.export_admin_report_pdf(
        date_from=date_from,
        date_to=date_to,
        granularity=granularity,
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------------------
# Physiotherapist Caseload Reports & Authorized Patient PDF Export
# ---------------------------------------------------------------------------


@router.get(
    "/therapist",
    response_model=PhysioCaseloadReportResponse,
    status_code=status.HTTP_200_OK,
    summary="Physiotherapist Caseload & Adherence Reports",
)
async def get_therapist_reports_endpoint(
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    granularity: ReportGranularity = Query(default=ReportGranularity.MONTHLY),
    current_user: dict = Depends(require_physiotherapist_user),
) -> PhysioCaseloadReportResponse:
    """Return assigned-patient progress, adherence, ROM, and appointment reports for authenticated clinician."""
    return await reports_service.build_therapist_report(
        therapist_user=current_user,
        date_from=date_from,
        date_to=date_to,
        granularity=granularity,
    )


@router.get(
    "/therapist/patients/{patient_id}/export/pdf",
    summary="Export Assigned Patient Report to PDF",
    responses={200: {"content": {"application/pdf": {}}}},
)
async def export_therapist_patient_pdf_endpoint(
    patient_id: str,
    period: AnalyticsPeriod = Query(default=AnalyticsPeriod.WEEKLY),
    current_user: dict = Depends(require_physiotherapist_user),
) -> Response:
    """Export authorized assigned patient progress report as PDF (403 if unassigned)."""
    therapist_user_id = str(current_user["_id"])
    pdf_bytes = await assignment_service.generate_patient_pdf_report_for_clinician(
        therapist_user_id=therapist_user_id,
        patient_id=patient_id,
        period=period.value,
    )
    filename = f"patient-{patient_id}-report-{period.value}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------------------
# Patient Personal Progress, Appointment History & PDF Export
# ---------------------------------------------------------------------------


@router.get(
    "/patient",
    response_model=PatientPersonalReportResponse,
    status_code=status.HTTP_200_OK,
    summary="Patient Personal Progress & Appointment Report",
)
async def get_patient_reports_endpoint(
    period: AnalyticsPeriod = Query(default=AnalyticsPeriod.ALL),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    current_user: dict = Depends(require_patient_user),
) -> PatientPersonalReportResponse:
    """Return strictly scoped personal rehabilitation progress and appointment history."""
    return await reports_service.build_patient_personal_report(
        patient_user=current_user,
        period=period.value,
        date_from=date_from,
        date_to=date_to,
    )


@router.get(
    "/patient/export/pdf",
    summary="Export Personal Patient Progress Report to PDF",
    responses={200: {"content": {"application/pdf": {}}}},
)
async def export_patient_personal_pdf_endpoint(
    period: AnalyticsPeriod = Query(default=AnalyticsPeriod.WEEKLY),
    current_user: dict = Depends(require_patient_user),
) -> Response:
    """Download personal PDF progress report for authenticated patient only."""
    pdf_bytes, filename = await reports_service.export_patient_personal_pdf(
        patient_user=current_user,
        period=period.value,
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
