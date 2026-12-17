"""Pydantic schemas and decimal-safe financial validation for Billing & Payments (Phase 21)."""

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import List, Optional, Tuple
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.app.models.billing import InvoiceStatus, PaymentMethod, PaymentStatus

_DATE_YMD_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CARD_PAN_RE = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
_TWO_PLACES = Decimal("0.01")

_INVOICE_STATUS_ALIASES = {
    "unpaid": InvoiceStatus.UNPAID,
    "pending": InvoiceStatus.UNPAID,
    "partial": InvoiceStatus.PARTIAL,
    "partially_paid": InvoiceStatus.PARTIAL,
    "partially paid": InvoiceStatus.PARTIAL,
    "paid": InvoiceStatus.PAID,
    "void": InvoiceStatus.VOID,
    "cancelled": InvoiceStatus.VOID,
    "canceled": InvoiceStatus.VOID,
}

_METHOD_ALIASES = {
    "cash": PaymentMethod.CASH,
    "upi": PaymentMethod.UPI,
    "bank_transfer": PaymentMethod.BANK_TRANSFER,
    "bank transfer": PaymentMethod.BANK_TRANSFER,
    "bank": PaymentMethod.BANK_TRANSFER,
    "card": PaymentMethod.CARD,
}


AnyNumberOrStr = int | float | str | Decimal


def to_decimal_money(value: AnyNumberOrStr) -> Decimal:
    """Parse any int/float/str into a quantized 2-decimal Decimal without float drift."""
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"Invalid monetary amount: '{value}'.") from exc
    if not dec.is_finite():
        raise ValueError("Monetary amount must be finite.")
    return dec.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def to_cents(dec: Decimal) -> int:
    """Convert quantized 2-dp Decimal into exact integer cents."""
    return int((dec.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP) * 100).to_integral_value(rounding=ROUND_HALF_UP))


def cents_to_float(cents: int) -> float:
    """Convert exact integer cents back to 2-decimal float for API responses."""
    return float((Decimal(int(cents)) / Decimal(100)).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP))


def validate_ymd_date(raw: str, field_name: str = "date") -> str:
    clean = str(raw or "").strip()
    if not _DATE_YMD_RE.match(clean):
        raise ValueError(f"{field_name} must be in YYYY-MM-DD format.")
    try:
        date.fromisoformat(clean)
    except ValueError as exc:
        raise ValueError(f"Invalid calendar {field_name}: '{clean}'.") from exc
    return clean


def normalize_invoice_status(value: str | InvoiceStatus) -> InvoiceStatus:
    if isinstance(value, InvoiceStatus):
        return value
    key = str(value or "").strip().lower()
    if key in _INVOICE_STATUS_ALIASES:
        return _INVOICE_STATUS_ALIASES[key]
    raise ValueError("Invalid invoice status. Allowed: unpaid, partial, paid, void.")


def normalize_payment_method(value: str | PaymentMethod) -> PaymentMethod:
    if isinstance(value, PaymentMethod):
        return value
    key = str(value or "").strip().lower()
    if key in _METHOD_ALIASES:
        return _METHOD_ALIASES[key]
    raise ValueError("Invalid payment method. Allowed: cash, upi, bank_transfer, card.")


def sanitize_transaction_reference(raw: Optional[str]) -> Optional[str]:
    """Ensure transaction references never store sensitive 13-19 digit card numbers/PANs."""
    if raw is None:
        return None
    clean = str(raw).strip()
    if not clean:
        return None
    if _CARD_PAN_RE.search(clean):
        raise ValueError(
            "Do not enter full card numbers or banking credentials in transaction reference. "
            "Use an authorization/UTR/receipt code only."
        )
    return clean


def compute_invoice_totals(
    quantity: int,
    unit_price: AnyNumberOrStr,
    discount_amount: AnyNumberOrStr = 0,
    tax_rate_pct: AnyNumberOrStr = 0,
    tax_amount_override: Optional[AnyNumberOrStr] = None,
) -> Tuple[int, int, float, int, int]:
    """Authoritatively compute (subtotal_cents, discount_cents, tax_rate_pct, tax_cents, total_cents)."""
    qty = int(quantity)
    if qty < 1 or qty > 500:
        raise ValueError("Quantity must be between 1 and 500.")

    unit_dec = to_decimal_money(unit_price)
    if unit_dec < Decimal("0.00"):
        raise ValueError("Unit price cannot be negative.")

    subtotal_dec = (unit_dec * Decimal(qty)).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
    discount_dec = to_decimal_money(discount_amount or 0)
    if discount_dec < Decimal("0.00"):
        raise ValueError("Discount amount cannot be negative.")
    if discount_dec > subtotal_dec:
        raise ValueError("Discount amount cannot exceed subtotal.")

    taxable_dec = (subtotal_dec - discount_dec).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
    rate_dec = to_decimal_money(tax_rate_pct or 0)
    if rate_dec < Decimal("0.00") or rate_dec > Decimal("100.00"):
        raise ValueError("Tax rate percentage must be between 0 and 100.")

    if tax_amount_override is not None:
        tax_dec = to_decimal_money(tax_amount_override)
        if tax_dec < Decimal("0.00"):
            raise ValueError("Tax amount cannot be negative.")
        if taxable_dec > Decimal("0.00"):
            rate_dec = ((tax_dec / taxable_dec) * Decimal("100.00")).quantize(
                _TWO_PLACES, rounding=ROUND_HALF_UP
            )
    else:
        tax_dec = ((taxable_dec * rate_dec) / Decimal("100.00")).quantize(
            _TWO_PLACES, rounding=ROUND_HALF_UP
        )

    total_dec = (taxable_dec + tax_dec).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
    if total_dec < Decimal("0.00"):
        raise ValueError("Final invoice total cannot be negative.")

    return (
        to_cents(subtotal_dec),
        to_cents(discount_dec),
        float(rate_dec),
        to_cents(tax_dec),
        to_cents(total_dec),
    )


class InvoiceCreateRequest(BaseModel):
    """Admin-only payload to create an invoice (frontend totals are strictly rejected)."""

    model_config = ConfigDict(extra="forbid")

    patient_id: str = Field(..., min_length=1)
    invoice_date: Optional[str] = Field(default=None)
    due_date: Optional[str] = Field(default=None)
    description: str = Field(..., min_length=2, max_length=300)
    quantity: int = Field(default=1, ge=1, le=500)
    unit_price: float = Field(..., ge=0)
    discount_amount: float = Field(default=0.0, ge=0)
    tax_rate_pct: Optional[float] = Field(default=None, ge=0, le=100)
    tax_amount: Optional[float] = Field(default=None, ge=0)
    currency: Optional[str] = Field(default=None, min_length=3, max_length=8)
    notes: Optional[str] = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _validate_fields(self):
        inv_d = self.invoice_date or date.today().isoformat()
        self.invoice_date = validate_ymd_date(inv_d, "invoice_date")
        if self.due_date is not None and str(self.due_date).strip():
            self.due_date = validate_ymd_date(self.due_date, "due_date")
            if self.due_date < self.invoice_date:
                raise ValueError("due_date cannot be earlier than invoice_date.")
        else:
            self.due_date = None
        compute_invoice_totals(
            quantity=self.quantity,
            unit_price=self.unit_price,
            discount_amount=self.discount_amount,
            tax_rate_pct=self.tax_rate_pct if self.tax_rate_pct is not None else 0.0,
            tax_amount_override=self.tax_amount,
        )
        return self


class InvoiceUpdateRequest(BaseModel):
    """Admin-only payload to edit an eligible unpaid invoice."""

    model_config = ConfigDict(extra="forbid")

    invoice_date: Optional[str] = Field(default=None)
    due_date: Optional[str] = Field(default=None)
    description: Optional[str] = Field(default=None, min_length=2, max_length=300)
    quantity: Optional[int] = Field(default=None, ge=1, le=500)
    unit_price: Optional[float] = Field(default=None, ge=0)
    discount_amount: Optional[float] = Field(default=None, ge=0)
    tax_rate_pct: Optional[float] = Field(default=None, ge=0, le=100)
    tax_amount: Optional[float] = Field(default=None, ge=0)
    notes: Optional[str] = Field(default=None, max_length=500)


class InvoiceVoidRequest(BaseModel):
    """Admin-only payload to void an unpaid invoice cleanly while preserving history."""

    model_config = ConfigDict(extra="forbid")

    void_reason: Optional[str] = Field(default=None, max_length=400)


class PaymentCreateRequest(BaseModel):
    """Admin-only payload to record a manual payment against an invoice."""

    model_config = ConfigDict(extra="forbid")

    amount: float = Field(..., gt=0)
    payment_method: PaymentMethod = Field(...)
    transaction_reference: Optional[str] = Field(default=None, max_length=120)
    idempotency_key: Optional[str] = Field(default=None, max_length=120)
    payment_date: Optional[str] = Field(default=None)
    notes: Optional[str] = Field(default=None, max_length=400)

    @field_validator("payment_method", mode="before")
    @classmethod
    def _v_method(cls, v):
        return normalize_payment_method(v)

    @field_validator("transaction_reference")
    @classmethod
    def _v_ref(cls, v):
        return sanitize_transaction_reference(v)

    @model_validator(mode="after")
    def _v_amount_and_date(self):
        dec = to_decimal_money(self.amount)
        if dec <= Decimal("0.00"):
            raise ValueError("Payment amount must be greater than zero.")
        self.amount = float(dec)
        self.payment_date = validate_ymd_date(
            self.payment_date or date.today().isoformat(), "payment_date"
        )
        return self


class PaymentResponse(BaseModel):
    """Recorded payment transaction representation."""

    id: str
    payment_number: str
    invoice_id: str
    invoice_number: str
    patient_id: str
    patient_name: str
    amount: float
    currency: str = "USD"
    payment_method: PaymentMethod
    transaction_reference: Optional[str] = None
    payment_date: str
    notes: Optional[str] = None
    recorded_by_user_id: str
    recorded_by_name: str
    status: PaymentStatus = PaymentStatus.COMPLETED
    created_at: Optional[datetime] = None


class InvoiceResponse(BaseModel):
    """Full invoice details with payment summary."""

    id: str
    invoice_number: str
    patient_id: str
    patient_user_id: str
    patient_name: str
    patient_email: Optional[str] = None
    invoice_date: str
    due_date: str
    currency: str = "USD"
    description: str
    quantity: int
    unit_price: float
    subtotal: float
    discount_amount: float
    tax_rate_pct: float
    tax_amount: float
    total_amount: float
    amount_paid: float
    balance_due: float
    status: InvoiceStatus
    is_overdue: bool = False
    notes: Optional[str] = None
    void_reason: Optional[str] = None
    created_by_user_id: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    payments: List[PaymentResponse] = Field(default_factory=list)


class MonthlyRevenuePoint(BaseModel):
    """Monthly billed vs collected clinic revenue derived from real invoices/payments."""

    month: str
    billed_amount: float
    collected_amount: float
    invoice_count: int


class PatientBillingDirectoryItem(BaseModel):
    """Per-patient clinic billing ledger summary."""

    patient_id: str
    patient_user_id: str
    patient_name: str
    patient_email: Optional[str] = None
    invoice_count: int = 0
    total_billed: float = 0.0
    total_paid: float = 0.0
    outstanding_balance: float = 0.0
    pending_invoices_count: int = 0
    last_invoice_date: Optional[str] = None


class AdminBillingDashboardResponse(BaseModel):
    """Admin clinic billing dashboard KPIs, monthly analytics, and directory."""

    total_revenue: float = 0.0
    total_paid: float = 0.0
    pending_payments_count: int = 0
    outstanding_balance: float = 0.0
    total_invoices: int = 0
    paid_invoices_count: int = 0
    partial_invoices_count: int = 0
    unpaid_invoices_count: int = 0
    overdue_invoices_count: int = 0
    monthly_revenue: List[MonthlyRevenuePoint] = Field(default_factory=list)
    patient_directory: List[PatientBillingDirectoryItem] = Field(default_factory=list)


class InvoiceListResponse(BaseModel):
    """Filtered list of clinic invoices."""

    invoices: List[InvoiceResponse]
    total: int


class PaymentListResponse(BaseModel):
    """List of clinic payments."""

    payments: List[PaymentResponse]
    total: int


class PatientBillingSummaryResponse(BaseModel):
    """Read-only billing view for authenticated Patient or authorized Physiotherapist."""

    patient_id: str
    patient_name: str
    total_billed: float = 0.0
    total_paid: float = 0.0
    outstanding_balance: float = 0.0
    invoice_count: int = 0
    pending_invoices_count: int = 0
    invoices: List[InvoiceResponse] = Field(default_factory=list)
    payments: List[PaymentResponse] = Field(default_factory=list)
