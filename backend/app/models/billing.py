"""Clinic billing, invoice, and payment domain models (Phase 21)."""

from datetime import datetime
from enum import Enum
from typing import List, Optional
from pydantic import BaseModel, Field
from backend.app.models.base import MongoBaseModel, PyObjectId


class InvoiceStatus(str, Enum):
    """Invoice payment lifecycle status."""

    UNPAID = "unpaid"
    PARTIAL = "partial"
    PAID = "paid"
    VOID = "void"


class PaymentMethod(str, Enum):
    """Supported manual clinic payment methods (no raw card/bank secrets stored)."""

    CASH = "cash"
    UPI = "upi"
    BANK_TRANSFER = "bank_transfer"
    CARD = "card"


class PaymentStatus(str, Enum):
    """Recorded payment status."""

    COMPLETED = "completed"


class InvoiceLineItemModel(BaseModel):
    """Single billed line item on a clinic invoice."""

    description: str = Field(..., min_length=2, max_length=300)
    quantity: int = Field(..., ge=1, le=500)
    unit_price: float = Field(..., ge=0)
    line_total: float = Field(..., ge=0)


class InvoiceModel(MongoBaseModel):
    """MongoDB schema for the 'invoices' collection."""

    invoice_number: str = Field(..., description="Unique clinic invoice identifier e.g. INV-202612-0001")
    patient_id: PyObjectId = Field(..., description="Canonical patient User ID")
    patient_user_id: PyObjectId = Field(..., description="Patient User ID (users._id)")
    patient_profile_id: Optional[PyObjectId] = Field(default=None)
    patient_name: str = Field(..., description="Patient display name at billing time")
    patient_email: Optional[str] = Field(default=None)

    invoice_date: str = Field(..., description="YYYY-MM-DD")
    due_date: str = Field(..., description="YYYY-MM-DD")
    currency: str = Field(default="USD", max_length=8)

    items: List[InvoiceLineItemModel] = Field(default_factory=list)
    description: str = Field(..., min_length=2, max_length=300)
    quantity: int = Field(..., ge=1)
    unit_price: float = Field(..., ge=0)

    subtotal: float = Field(..., ge=0)
    discount_amount: float = Field(default=0.0, ge=0)
    tax_rate_pct: float = Field(default=0.0, ge=0, le=100)
    tax_amount: float = Field(default=0.0, ge=0)
    total_amount: float = Field(..., ge=0)
    amount_paid: float = Field(default=0.0, ge=0)
    balance_due: float = Field(..., ge=0)

    # Integer cents for exact arithmetic and atomic DB balance checks
    subtotal_cents: int = Field(..., ge=0)
    discount_cents: int = Field(default=0, ge=0)
    tax_cents: int = Field(default=0, ge=0)
    total_cents: int = Field(..., ge=0)
    amount_paid_cents: int = Field(default=0, ge=0)
    balance_due_cents: int = Field(..., ge=0)

    status: InvoiceStatus = Field(default=InvoiceStatus.UNPAID)
    notes: Optional[str] = Field(default=None, max_length=500, description="Non-clinical billing note")
    void_reason: Optional[str] = Field(default=None, max_length=400)
    voided_at: Optional[datetime] = Field(default=None)
    voided_by_user_id: Optional[PyObjectId] = Field(default=None)

    created_by_user_id: PyObjectId = Field(...)
    created_by_role: str = Field(...)
    updated_by_user_id: Optional[PyObjectId] = Field(default=None)


class PaymentModel(MongoBaseModel):
    """MongoDB schema for the 'payments' collection."""

    payment_number: str = Field(..., description="Unique payment receipt identifier e.g. PAY-202612-0001")
    invoice_id: PyObjectId = Field(..., description="Referenced Invoice _id")
    invoice_number: str = Field(..., description="Referenced Invoice number")
    patient_id: PyObjectId = Field(..., description="Patient User ID")
    patient_user_id: PyObjectId = Field(..., description="Patient User ID")
    patient_name: str = Field(...)

    amount: float = Field(..., gt=0)
    amount_cents: int = Field(..., gt=0)
    currency: str = Field(default="USD", max_length=8)
    payment_method: PaymentMethod = Field(...)
    transaction_reference: Optional[str] = Field(default=None, max_length=120)
    idempotency_key: Optional[str] = Field(default=None, max_length=120)
    payment_date: str = Field(..., description="YYYY-MM-DD")
    notes: Optional[str] = Field(default=None, max_length=400)

    status: PaymentStatus = Field(default=PaymentStatus.COMPLETED)
    recorded_by_user_id: PyObjectId = Field(...)
    recorded_by_name: str = Field(...)
