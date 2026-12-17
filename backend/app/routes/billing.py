"""Clinic Billing, Invoice & Payment Management API routes (Phase 21)."""

from typing import Optional
from fastapi import APIRouter, Depends, Query, Response, status

from backend.app.core.dependencies import (
    get_current_active_user,
    require_admin_user,
    require_clinician_user,
    require_patient_user,
)
from backend.app.schemas.billing import (
    AdminBillingDashboardResponse,
    InvoiceCreateRequest,
    InvoiceListResponse,
    InvoiceResponse,
    InvoiceUpdateRequest,
    InvoiceVoidRequest,
    PatientBillingSummaryResponse,
    PaymentCreateRequest,
    PaymentListResponse,
    PaymentResponse,
)
from backend.app.services import billing_service
from pydantic import BaseModel

router = APIRouter(prefix="/billing", tags=["Clinic Billing & Payments"])


class PaymentRecordResult(BaseModel):
    """Response pairing newly created payment receipt with refreshed invoice totals."""

    payment: PaymentResponse
    invoice: InvoiceResponse


# ---------------------------------------------------------------------------
# Patient Self-Service Read-Only Endpoints
# ---------------------------------------------------------------------------


@router.get(
    "/my",
    response_model=PatientBillingSummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="Get My Billing & Payment History (Patient)",
    description="Return own invoices, paid amounts, outstanding balances, and payment receipts for the authenticated patient.",
)
async def get_my_billing_endpoint(
    current_user: dict = Depends(require_patient_user),
) -> PatientBillingSummaryResponse:
    """Return strictly scoped billing data for the authenticated patient."""
    return await billing_service.get_my_billing(current_user)


# ---------------------------------------------------------------------------
# Admin Billing Dashboard, Invoice & Payment Endpoints
# ---------------------------------------------------------------------------


@router.get(
    "/dashboard",
    response_model=AdminBillingDashboardResponse,
    status_code=status.HTTP_200_OK,
    summary="Admin Billing Dashboard & Revenue Analytics",
    description="Clinic-wide revenue, paid total, outstanding balances, monthly revenue, and patient ledger directory.",
)
async def get_billing_dashboard_endpoint(
    current_user: dict = Depends(require_admin_user),
) -> AdminBillingDashboardResponse:
    """Return clinic billing dashboard KPIs (Admin only)."""
    return await billing_service.get_admin_billing_dashboard()


@router.get(
    "/invoices",
    response_model=InvoiceListResponse,
    status_code=status.HTTP_200_OK,
    summary="List Clinic Invoices (Admin)",
    description="Search and filter clinic invoices by patient, date range, and payment status.",
)
async def list_invoices_endpoint(
    search: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None),
    patient_id: Optional[str] = Query(default=None),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    current_user: dict = Depends(require_admin_user),
) -> InvoiceListResponse:
    """List clinic invoices (Admin only)."""
    return await billing_service.list_invoices_admin(
        search=search,
        status_filter=status_filter,
        patient_id=patient_id,
        date_from=date_from,
        date_to=date_to,
    )


@router.post(
    "/invoices",
    response_model=InvoiceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create Clinic Invoice (Admin)",
    description="Create an invoice using decimal-safe server-computed subtotal, discount, tax, and final balance.",
)
async def create_invoice_endpoint(
    payload: InvoiceCreateRequest,
    current_user: dict = Depends(require_admin_user),
) -> InvoiceResponse:
    """Create a new invoice (Admin only)."""
    return await billing_service.create_invoice(current_user, payload)


@router.patch(
    "/invoices/{invoice_id}",
    response_model=InvoiceResponse,
    status_code=status.HTTP_200_OK,
    summary="Edit Unpaid Invoice (Admin)",
    description="Modify an eligible unpaid invoice with zero recorded payments.",
)
async def update_invoice_endpoint(
    invoice_id: str,
    payload: InvoiceUpdateRequest,
    current_user: dict = Depends(require_admin_user),
) -> InvoiceResponse:
    """Update an unpaid invoice (Admin only)."""
    return await billing_service.update_invoice(current_user, invoice_id, payload)


@router.post(
    "/invoices/{invoice_id}/void",
    response_model=InvoiceResponse,
    status_code=status.HTTP_200_OK,
    summary="Void Unpaid Invoice (Admin)",
    description="Void an unpaid invoice without deleting audit history.",
)
async def void_invoice_endpoint(
    invoice_id: str,
    payload: Optional[InvoiceVoidRequest] = None,
    current_user: dict = Depends(require_admin_user),
) -> InvoiceResponse:
    """Void an unpaid invoice (Admin only)."""
    return await billing_service.void_invoice(current_user, invoice_id, payload)


@router.post(
    "/invoices/{invoice_id}/payments",
    response_model=PaymentRecordResult,
    status_code=status.HTTP_201_CREATED,
    summary="Record Manual Payment (Admin)",
    description="Record cash, UPI, bank transfer, or card payment with duplicate & overpayment protection.",
)
async def record_payment_endpoint(
    invoice_id: str,
    payload: PaymentCreateRequest,
    current_user: dict = Depends(require_admin_user),
) -> PaymentRecordResult:
    """Record a manual partial or full payment against an invoice (Admin only)."""
    payment, invoice = await billing_service.record_payment(current_user, invoice_id, payload)
    return PaymentRecordResult(payment=payment, invoice=invoice)


@router.get(
    "/payments",
    response_model=PaymentListResponse,
    status_code=status.HTTP_200_OK,
    summary="List Clinic Payments (Admin)",
    description="Retrieve payment history filtered optionally by patient, invoice, or payment method.",
)
async def list_payments_endpoint(
    patient_id: Optional[str] = Query(default=None),
    invoice_id: Optional[str] = Query(default=None),
    payment_method: Optional[str] = Query(default=None),
    current_user: dict = Depends(require_admin_user),
) -> PaymentListResponse:
    """List clinic payment history (Admin only)."""
    return await billing_service.list_payments_admin(
        patient_id=patient_id,
        invoice_id=invoice_id,
        payment_method=payment_method,
    )


# ---------------------------------------------------------------------------
# Clinician Read-Only Patient Summary & Shared Scoped Detail / PDF
# ---------------------------------------------------------------------------


@router.get(
    "/patients/{patient_id}/summary",
    response_model=PatientBillingSummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="Get Patient Billing Summary (Read-Only Clinician / Admin)",
    description="Assigned physiotherapists receive a read-only billing summary for assigned patients only; Admins can view any patient.",
)
async def get_patient_billing_summary_endpoint(
    patient_id: str,
    current_user: dict = Depends(require_clinician_user),
) -> PatientBillingSummaryResponse:
    """Return read-only billing summary for an assigned patient."""
    return await billing_service.get_patient_billing_summary_for_clinician(current_user, patient_id)


@router.get(
    "/invoices/{invoice_id}",
    response_model=InvoiceResponse,
    status_code=status.HTTP_200_OK,
    summary="Get Invoice Detail",
    description="Retrieve invoice and payment history if Admin, owning Patient, or assigned Physiotherapist.",
)
async def get_invoice_detail_endpoint(
    invoice_id: str,
    current_user: dict = Depends(get_current_active_user),
) -> InvoiceResponse:
    """Retrieve single invoice with role/ownership enforcement."""
    return await billing_service.get_invoice_detail(current_user, invoice_id)


@router.get(
    "/invoices/{invoice_id}/pdf",
    summary="Download PDF Invoice",
    responses={
        200: {"content": {"application/pdf": {}}},
        403: {"description": "Forbidden"},
    },
)
async def download_invoice_pdf_endpoint(
    invoice_id: str,
    current_user: dict = Depends(get_current_active_user),
) -> Response:
    """Download formatted PDF invoice (Admin or billed Patient only)."""
    pdf_bytes, filename = await billing_service.generate_invoice_pdf_bytes(current_user, invoice_id)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
