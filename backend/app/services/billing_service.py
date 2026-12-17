"""Clinic Billing, Invoice & Payment Management service layer (Phase 21).

Enforces:
- Admin-only creation, editing of unpaid invoices, voiding (without deletion), and manual payment recording
- Read-only Patient access strictly to own invoices, balances, payment history, and PDF downloads
- Read-only Physiotherapist access strictly to billing summaries for assigned patients only
- Decimal-safe server-side financial calculations + exact integer-cent arithmetic
- Duplicate payment protection (idempotency_key + transaction_reference) and atomic overpayment prevention
- Deduplicated billing notifications routed via notification_service
"""

import asyncio
from datetime import date, datetime, timedelta
import re
import secrets
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set, Tuple, TypeVar

from bson import ObjectId
from fastapi import HTTPException, status

from backend.app.database.collections import Collections
from backend.app.database.connection import db_manager
from backend.app.models.billing import InvoiceStatus, PaymentMethod, PaymentStatus
from backend.app.models.notification import NotificationType
from backend.app.models.user import UserRole, UserStatus
from backend.app.schemas.billing import (
    AdminBillingDashboardResponse,
    InvoiceCreateRequest,
    InvoiceListResponse,
    InvoiceResponse,
    InvoiceUpdateRequest,
    InvoiceVoidRequest,
    MonthlyRevenuePoint,
    PatientBillingDirectoryItem,
    PatientBillingSummaryResponse,
    PaymentCreateRequest,
    PaymentListResponse,
    PaymentResponse,
    cents_to_float,
    compute_invoice_totals,
    normalize_invoice_status,
    to_cents,
    to_decimal_money,
    validate_ymd_date,
)
from backend.app.services import clinic_service, notification_service
from backend.app.utils.pdf_report import build_invoice_pdf

T = TypeVar("T")

_PHYSIO_ROLES = {UserRole.THERAPIST.value, UserRole.PHYSIOTHERAPIST.value}
_PAYMENT_LOCK = asyncio.Lock()


def _get_col(name: str):
    """Retrieve MongoDB collection or raise HTTP 503 if unavailable."""
    col = db_manager.get_collection(name)
    if col is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Database collection '{name}' is currently unavailable.",
        )
    return col


def _id_variants(id_str: str) -> List[Any]:
    clean = str(id_str or "").strip()
    if not clean:
        return []
    variants: List[Any] = [clean]
    if ObjectId.is_valid(clean):
        variants.append(ObjectId(clean))
    return variants


async def _run_atomic_write(fn: Callable[[Optional[Any]], Awaitable[T]]) -> T:
    """Serialize billing payment mutations under an async lock and MongoDB transaction when supported."""
    async with _PAYMENT_LOCK:
        client = getattr(db_manager, "client", None)
        if client is not None and callable(getattr(client, "start_session", None)):
            try:
                session_cm = await client.start_session()
                if hasattr(session_cm, "__aenter__"):
                    async with session_cm as mongo_session:
                        if hasattr(mongo_session, "start_transaction"):
                            async with mongo_session.start_transaction():
                                return await fn(mongo_session)
            except HTTPException:
                raise
            except Exception:
                # Standalone MongoDB or mocked test client without transactions:
                # fall back while preserving _PAYMENT_LOCK serialization.
                pass
        return await fn(None)


async def _resolve_patient(
    patient_id_str: str,
    require_active: bool = False,
) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    """Resolve patient user + patient profile from either users._id or patients._id."""
    clean_id = str(patient_id_str or "").strip()
    if not clean_id or not ObjectId.is_valid(clean_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid patient identifier.",
        )

    users_col = _get_col(Collections.USERS)
    patients_col = _get_col(Collections.PATIENTS)
    oid = ObjectId(clean_id)

    profile_doc = await patients_col.find_one(
        {"$or": [{"_id": oid}, {"user_id": oid}, {"user_id": clean_id}]}
    )

    user_doc = None
    if profile_doc and profile_doc.get("user_id"):
        p_uid = profile_doc["user_id"]
        if ObjectId.is_valid(str(p_uid)):
            user_doc = await users_col.find_one({"_id": ObjectId(str(p_uid))}, {"hashed_password": 0})
    if not user_doc:
        user_doc = await users_col.find_one({"_id": oid}, {"hashed_password": 0})

    if not user_doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Patient '{clean_id}' not found.",
        )
    if str(user_doc.get("role", "")).strip().lower() != UserRole.PATIENT.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Target account does not have the patient role.",
        )

    if require_active:
        u_status = str(user_doc.get("status", UserStatus.ACTIVE.value)).strip().lower()
        if not user_doc.get("is_active", True) or u_status in {"inactive", "disabled", "suspended"}:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot create invoices for an inactive patient account.",
            )

    if profile_doc is None:
        uid_str = str(user_doc["_id"])
        profile_doc = await patients_col.find_one(
            {"$or": [{"user_id": ObjectId(uid_str)}, {"user_id": uid_str}]}
        )

    return user_doc, profile_doc


async def _verify_patient_assigned_to_therapist(
    therapist_user_id: str,
    patient_profile: Optional[Dict[str, Any]],
) -> None:
    """Verify live clinician-patient ownership strictly for physiotherapist billing access."""
    if not patient_profile or not patient_profile.get("assigned_therapist_id"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: Patient is not assigned to your clinical roster.",
        )

    allowed: Set[str] = {therapist_user_id}
    therapists_col = _get_col(Collections.THERAPISTS)
    t_doc = await therapists_col.find_one({"user_id": {"$in": _id_variants(therapist_user_id)}})
    if t_doc and t_doc.get("_id"):
        allowed.add(str(t_doc["_id"]))

    if str(patient_profile.get("assigned_therapist_id")) not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: You may only view billing summaries for assigned patients.",
        )


def _generate_code(prefix: str) -> str:
    stamp = datetime.utcnow().strftime("%Y%m%d")
    token = secrets.token_hex(3).upper()
    return f"{prefix}-{stamp}-{token}"


def _payment_doc_to_response(doc: Dict[str, Any]) -> PaymentResponse:
    amount_val = (
        cents_to_float(doc["amount_cents"])
        if doc.get("amount_cents") is not None
        else float(doc.get("amount", 0))
    )
    return PaymentResponse(
        id=str(doc["_id"]),
        payment_number=str(doc.get("payment_number", "")),
        invoice_id=str(doc.get("invoice_id", "")),
        invoice_number=str(doc.get("invoice_number", "")),
        patient_id=str(doc.get("patient_user_id") or doc.get("patient_id") or ""),
        patient_name=str(doc.get("patient_name", "Patient")),
        amount=amount_val,
        currency=str(doc.get("currency", "USD")),
        payment_method=PaymentMethod(str(doc.get("payment_method", PaymentMethod.CASH.value))),
        transaction_reference=doc.get("transaction_reference"),
        payment_date=str(doc.get("payment_date", "")),
        notes=doc.get("notes"),
        recorded_by_user_id=str(doc.get("recorded_by_user_id", "")),
        recorded_by_name=str(doc.get("recorded_by_name", "Clinic Staff")),
        status=PaymentStatus(str(doc.get("status", PaymentStatus.COMPLETED.value))),
        created_at=doc.get("created_at"),
    )


def _invoice_doc_to_response(
    doc: Dict[str, Any],
    payments: Optional[List[PaymentResponse]] = None,
) -> InvoiceResponse:
    today_iso = date.today().isoformat()
    st = InvoiceStatus(str(doc.get("status", InvoiceStatus.UNPAID.value)).lower())
    bal_cents = (
        int(doc["balance_due_cents"])
        if doc.get("balance_due_cents") is not None
        else to_cents(to_decimal_money(doc.get("balance_due", 0)))
    )
    due_date = str(doc.get("due_date", ""))
    is_overdue = Boolean = (
        st in {InvoiceStatus.UNPAID, InvoiceStatus.PARTIAL}
        and bal_cents > 0
        and bool(due_date)
        and due_date < today_iso
    )

    return InvoiceResponse(
        id=str(doc["_id"]),
        invoice_number=str(doc.get("invoice_number", "")),
        patient_id=str(doc.get("patient_id") or doc.get("patient_user_id") or ""),
        patient_user_id=str(doc.get("patient_user_id") or doc.get("patient_id") or ""),
        patient_name=str(doc.get("patient_name", "Patient")),
        patient_email=doc.get("patient_email"),
        invoice_date=str(doc.get("invoice_date", "")),
        due_date=due_date,
        currency=str(doc.get("currency", "USD")),
        description=str(doc.get("description", "")),
        quantity=int(doc.get("quantity", 1)),
        unit_price=float(doc.get("unit_price", 0)),
        subtotal=cents_to_float(doc["subtotal_cents"]) if doc.get("subtotal_cents") is not None else float(doc.get("subtotal", 0)),
        discount_amount=cents_to_float(doc["discount_cents"]) if doc.get("discount_cents") is not None else float(doc.get("discount_amount", 0)),
        tax_rate_pct=float(doc.get("tax_rate_pct", 0)),
        tax_amount=cents_to_float(doc["tax_cents"]) if doc.get("tax_cents") is not None else float(doc.get("tax_amount", 0)),
        total_amount=cents_to_float(doc["total_cents"]) if doc.get("total_cents") is not None else float(doc.get("total_amount", 0)),
        amount_paid=cents_to_float(doc["amount_paid_cents"]) if doc.get("amount_paid_cents") is not None else float(doc.get("amount_paid", 0)),
        balance_due=cents_to_float(bal_cents),
        status=st,
        is_overdue=bool(is_overdue),
        notes=doc.get("notes"),
        void_reason=doc.get("void_reason"),
        created_by_user_id=str(doc.get("created_by_user_id", "")) if doc.get("created_by_user_id") else None,
        created_at=doc.get("created_at"),
        updated_at=doc.get("updated_at"),
        payments=payments or [],
    )


async def _load_payments_by_invoice(invoice_ids: List[ObjectId]) -> Dict[str, List[PaymentResponse]]:
    if not invoice_ids:
        return {}
    payments_col = _get_col(Collections.PAYMENTS)
    id_vars: List[Any] = []
    for oid in invoice_ids:
        id_vars.append(oid)
        id_vars.append(str(oid))
    docs = (
        await payments_col.find({"invoice_id": {"$in": id_vars}})
        .sort("created_at", -1)
        .to_list(length=500)
    )
    grouped: Dict[str, List[PaymentResponse]] = {}
    for p in docs:
        key = str(p.get("invoice_id", ""))
        grouped.setdefault(key, []).append(_payment_doc_to_response(p))
    return grouped


async def _emit_billing_notification(
    patient_user_id: str,
    notification_type: NotificationType,
    event_key: str,
    title: str,
    message: str,
) -> None:
    try:
        await notification_service.create_notification(
            recipient_user_id=patient_user_id,
            notification_type=notification_type,
            title=title,
            message=message,
            action_url="#patient-billing",
            event_key=event_key,
        )
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Admin Operations
# ---------------------------------------------------------------------------


async def create_invoice(
    admin_user: Dict[str, Any],
    payload: InvoiceCreateRequest,
) -> InvoiceResponse:
    """Create a clinic invoice for an active patient using clinic billing defaults when omitted."""
    patient_user, patient_profile = await _resolve_patient(payload.patient_id, require_active=True)
    patient_uid = str(patient_user["_id"])

    clinic_cfg = await clinic_service.get_effective_clinic_settings_safe()
    effective_tax_rate = (
        payload.tax_rate_pct
        if payload.tax_rate_pct is not None
        else float(clinic_cfg.default_tax_rate_pct or 0.0)
    )
    effective_currency = (
        payload.currency.upper()
        if payload.currency
        else str(clinic_cfg.currency or "USD").upper()
    )
    if payload.due_date:
        effective_due_date = payload.due_date
    else:
        inv_d_obj = date.fromisoformat(payload.invoice_date)
        due_days = int(clinic_cfg.default_payment_due_days or 0)
        effective_due_date = (inv_d_obj + timedelta(days=due_days)).isoformat()

    sub_cents, disc_cents, tax_rate, tax_cents, total_cents = compute_invoice_totals(
        quantity=payload.quantity,
        unit_price=payload.unit_price,
        discount_amount=payload.discount_amount,
        tax_rate_pct=effective_tax_rate,
        tax_amount_override=payload.tax_amount,
    )

    initial_status = InvoiceStatus.PAID if total_cents == 0 else InvoiceStatus.UNPAID
    now = datetime.utcnow()
    invoice_num = _generate_code(clinic_cfg.invoice_prefix or "INV")
    inv_oid = ObjectId()

    effective_notes = payload.notes.strip() if payload.notes else clinic_cfg.payment_instructions

    patient_name = patient_user.get("full_name") or patient_user.get("name") or "Patient"
    doc: Dict[str, Any] = {
        "_id": inv_oid,
        "invoice_number": invoice_num,
        "patient_id": patient_user["_id"],
        "patient_user_id": patient_user["_id"],
        "patient_profile_id": patient_profile["_id"] if patient_profile and patient_profile.get("_id") else None,
        "patient_name": patient_name,
        "patient_email": patient_user.get("email"),
        "invoice_date": payload.invoice_date,
        "due_date": effective_due_date,
        "currency": effective_currency,
        "description": payload.description.strip(),
        "quantity": int(payload.quantity),
        "unit_price": float(to_decimal_money(payload.unit_price)),
        "subtotal": cents_to_float(sub_cents),
        "discount_amount": cents_to_float(disc_cents),
        "tax_rate_pct": tax_rate,
        "tax_amount": cents_to_float(tax_cents),
        "total_amount": cents_to_float(total_cents),
        "amount_paid": 0.0,
        "balance_due": cents_to_float(total_cents),
        "subtotal_cents": sub_cents,
        "discount_cents": disc_cents,
        "tax_cents": tax_cents,
        "total_cents": total_cents,
        "amount_paid_cents": 0,
        "balance_due_cents": total_cents,
        "status": initial_status.value,
        "notes": effective_notes,
        "void_reason": None,
        "voided_at": None,
        "voided_by_user_id": None,
        "created_by_user_id": admin_user["_id"],
        "created_by_role": str(admin_user.get("role", UserRole.ADMIN.value)).lower(),
        "updated_by_user_id": admin_user["_id"],
        "created_at": now,
        "updated_at": now,
    }

    invoices_col = _get_col(Collections.INVOICES)
    await invoices_col.insert_one(doc)

    if clinic_cfg.notify_patient_on_invoice:
        await _emit_billing_notification(
            patient_user_id=patient_uid,
            notification_type=NotificationType.BILLING_INVOICE,
            event_key=f"inv:{inv_oid}:created",
            title=f"New Invoice Issued ({invoice_num})",
            message=(
                f"An invoice ({invoice_num}) for {doc['currency']} {doc['total_amount']:.2f} "
                f"has been issued ({doc['description']}). Due date: {doc['due_date']}."
            ),
        )

    return _invoice_doc_to_response(doc, [])


async def update_invoice(
    admin_user: Dict[str, Any],
    invoice_id: str,
    payload: InvoiceUpdateRequest,
) -> InvoiceResponse:
    """Edit an eligible unpaid invoice (rejected if paid, partially paid, or voided)."""
    if not ObjectId.is_valid(invoice_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid invoice ID.")

    invoices_col = _get_col(Collections.INVOICES)
    doc = await invoices_col.find_one({"_id": ObjectId(invoice_id)})
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found.")

    current_status = str(doc.get("status", "")).lower()
    paid_cents = int(doc.get("amount_paid_cents") or 0)
    if current_status != InvoiceStatus.UNPAID.value or paid_cents > 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only unpaid invoices with zero recorded payments can be edited.",
        )

    inv_date = (
        validate_ymd_date(payload.invoice_date, "invoice_date")
        if payload.invoice_date is not None
        else str(doc.get("invoice_date"))
    )
    due_date = (
        validate_ymd_date(payload.due_date, "due_date")
        if payload.due_date is not None
        else str(doc.get("due_date"))
    )
    if due_date < inv_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="due_date cannot be earlier than invoice_date.",
        )

    qty = payload.quantity if payload.quantity is not None else int(doc.get("quantity", 1))
    unit_price = payload.unit_price if payload.unit_price is not None else float(doc.get("unit_price", 0))
    discount_amount = (
        payload.discount_amount
        if payload.discount_amount is not None
        else float(doc.get("discount_amount", 0))
    )
    tax_rate = payload.tax_rate_pct if payload.tax_rate_pct is not None else float(doc.get("tax_rate_pct", 0))

    try:
        sub_cents, disc_cents, next_rate, tax_cents, total_cents = compute_invoice_totals(
            quantity=qty,
            unit_price=unit_price,
            discount_amount=discount_amount,
            tax_rate_pct=tax_rate,
            tax_amount_override=payload.tax_amount,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    now = datetime.utcnow()
    next_status = InvoiceStatus.PAID.value if total_cents == 0 else InvoiceStatus.UNPAID.value
    updates: Dict[str, Any] = {
        "invoice_date": inv_date,
        "due_date": due_date,
        "description": payload.description.strip() if payload.description is not None else doc.get("description"),
        "quantity": int(qty),
        "unit_price": float(to_decimal_money(unit_price)),
        "subtotal": cents_to_float(sub_cents),
        "discount_amount": cents_to_float(disc_cents),
        "tax_rate_pct": next_rate,
        "tax_amount": cents_to_float(tax_cents),
        "total_amount": cents_to_float(total_cents),
        "balance_due": cents_to_float(total_cents),
        "subtotal_cents": sub_cents,
        "discount_cents": disc_cents,
        "tax_cents": tax_cents,
        "total_cents": total_cents,
        "balance_due_cents": total_cents,
        "status": next_status,
        "notes": payload.notes.strip() if payload.notes is not None else doc.get("notes"),
        "updated_by_user_id": admin_user["_id"],
        "updated_at": now,
    }

    await invoices_col.update_one({"_id": doc["_id"]}, {"$set": updates})
    updated = await invoices_col.find_one({"_id": doc["_id"]}) or {**doc, **updates}

    clinic_cfg = await clinic_service.get_effective_clinic_settings_safe()
    if clinic_cfg.notify_patient_on_invoice:
        patient_uid = str(updated.get("patient_user_id") or updated.get("patient_id") or "")
        if patient_uid:
            inv_num = str(updated.get("invoice_number") or invoice_id)
            await _emit_billing_notification(
                patient_user_id=patient_uid,
                notification_type=NotificationType.BILLING_INVOICE,
                event_key=f"inv:{doc['_id']}:updated:{now.isoformat()}",
                title=f"Invoice Updated ({inv_num})",
                message=(
                    f"Invoice {inv_num} has been updated. Current total: "
                    f"{updated.get('currency', 'USD')} {float(updated.get('total_amount') or 0):.2f} "
                    f"(Due: {updated.get('due_date')})."
                ),
            )

    return _invoice_doc_to_response(updated, [])


async def void_invoice(
    admin_user: Dict[str, Any],
    invoice_id: str,
    payload: Optional[InvoiceVoidRequest] = None,
) -> InvoiceResponse:
    """Void an unpaid invoice without deleting financial records."""
    if not ObjectId.is_valid(invoice_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid invoice ID.")

    invoices_col = _get_col(Collections.INVOICES)
    doc = await invoices_col.find_one({"_id": ObjectId(invoice_id)})
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found.")

    if str(doc.get("status", "")).lower() == InvoiceStatus.VOID.value:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invoice is already voided.")
    if int(doc.get("amount_paid_cents") or 0) > 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invoices with recorded payments cannot be voided to preserve accounting audit history.",
        )

    now = datetime.utcnow()
    reason = payload.void_reason.strip() if payload and payload.void_reason else "Voided by clinic administrator."
    updates = {
        "status": InvoiceStatus.VOID.value,
        "balance_due": 0.0,
        "balance_due_cents": 0,
        "void_reason": reason,
        "voided_at": now,
        "voided_by_user_id": admin_user["_id"],
        "updated_by_user_id": admin_user["_id"],
        "updated_at": now,
    }
    await invoices_col.update_one({"_id": doc["_id"]}, {"$set": updates})
    updated = await invoices_col.find_one({"_id": doc["_id"]}) or {**doc, **updates}

    clinic_cfg = await clinic_service.get_effective_clinic_settings_safe()
    if clinic_cfg.notify_patient_on_invoice:
        patient_uid = str(updated.get("patient_user_id") or updated.get("patient_id") or "")
        if patient_uid:
            inv_num = str(updated.get("invoice_number") or invoice_id)
            await _emit_billing_notification(
                patient_user_id=patient_uid,
                notification_type=NotificationType.BILLING_INVOICE,
                event_key=f"inv:{doc['_id']}:voided:{now.isoformat()}",
                title=f"Invoice Voided ({inv_num})",
                message=f"Invoice {inv_num} has been voided ({reason}). No payment is required for this invoice.",
            )

    return _invoice_doc_to_response(updated, [])


async def record_payment(
    admin_user: Dict[str, Any],
    invoice_id: str,
    payload: PaymentCreateRequest,
) -> Tuple[PaymentResponse, InvoiceResponse]:
    """Record a manual payment with duplicate detection and atomic overpayment prevention."""
    if not ObjectId.is_valid(invoice_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid invoice ID.")

    invoices_col = _get_col(Collections.INVOICES)
    payments_col = _get_col(Collections.PAYMENTS)

    pay_dec = to_decimal_money(payload.amount)
    pay_cents = to_cents(pay_dec)
    if pay_cents <= 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Payment amount must be greater than zero.",
        )

    inv_oid = ObjectId(invoice_id)
    now = datetime.utcnow()
    pay_oid = ObjectId()
    pay_num = _generate_code("PAY")
    admin_name = admin_user.get("full_name") or admin_user.get("name") or "Administrator"

    async def _op(mongo_session):
        find_kw = {"session": mongo_session} if mongo_session is not None else {}
        inv_doc = await invoices_col.find_one({"_id": inv_oid}, **find_kw)
        if not inv_doc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found.")

        inv_status = str(inv_doc.get("status", "")).lower()
        if inv_status == InvoiceStatus.VOID.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot record payment against a voided invoice.",
            )

        # Duplicate payment protection via idempotency_key or matching transaction_reference
        if payload.idempotency_key and payload.idempotency_key.strip():
            dup_idem = await payments_col.find_one(
                {
                    "invoice_id": {"$in": _id_variants(invoice_id)},
                    "idempotency_key": payload.idempotency_key.strip(),
                },
                **find_kw,
            )
            if dup_idem:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Duplicate payment request rejected (matching idempotency key already recorded).",
                )

        if payload.transaction_reference:
            dup_ref = await payments_col.find_one(
                {
                    "invoice_id": {"$in": _id_variants(invoice_id)},
                    "transaction_reference": payload.transaction_reference,
                },
                **find_kw,
            )
            if dup_ref:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        f"Duplicate payment rejected: transaction reference "
                        f"'{payload.transaction_reference}' is already recorded on this invoice."
                    ),
                )

        total_cents = int(
            inv_doc.get("total_cents")
            if inv_doc.get("total_cents") is not None
            else to_cents(to_decimal_money(inv_doc.get("total_amount", 0)))
        )
        paid_so_far_cents = int(
            inv_doc.get("amount_paid_cents")
            if inv_doc.get("amount_paid_cents") is not None
            else to_cents(to_decimal_money(inv_doc.get("amount_paid", 0)))
        )
        balance_cents = max(0, total_cents - paid_so_far_cents)

        if balance_cents <= 0 or inv_status == InvoiceStatus.PAID.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invoice is already paid in full.",
            )

        if pay_cents > balance_cents:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Payment exceeds remaining balance ({inv_doc.get('currency', 'USD')} "
                    f"{cents_to_float(balance_cents):.2f}). Overpayment is not allowed."
                ),
            )

        new_paid_cents = paid_so_far_cents + pay_cents
        new_balance_cents = total_cents - new_paid_cents
        new_status = InvoiceStatus.PAID.value if new_balance_cents == 0 else InvoiceStatus.PARTIAL.value

        # Conditional balance guard prevents concurrent race overpayment at DB level
        update_filter = {
            "_id": inv_oid,
            "balance_due_cents": {"$gte": pay_cents},
            "status": {"$ne": InvoiceStatus.VOID.value},
        }
        update_set = {
            "amount_paid_cents": new_paid_cents,
            "balance_due_cents": new_balance_cents,
            "amount_paid": cents_to_float(new_paid_cents),
            "balance_due": cents_to_float(new_balance_cents),
            "status": new_status,
            "updated_by_user_id": admin_user["_id"],
            "updated_at": now,
        }
        upd_res = await invoices_col.update_one(update_filter, {"$set": update_set}, **find_kw)
        if getattr(upd_res, "modified_count", 1) == 0 and getattr(upd_res, "matched_count", 1) == 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Concurrent payment modified this invoice balance. Please refresh and retry.",
            )

        payment_doc: Dict[str, Any] = {
            "_id": pay_oid,
            "payment_number": pay_num,
            "invoice_id": inv_oid,
            "invoice_number": str(inv_doc.get("invoice_number", "")),
            "patient_id": inv_doc.get("patient_user_id") or inv_doc.get("patient_id"),
            "patient_user_id": inv_doc.get("patient_user_id") or inv_doc.get("patient_id"),
            "patient_name": inv_doc.get("patient_name", "Patient"),
            "amount": cents_to_float(pay_cents),
            "amount_cents": pay_cents,
            "currency": str(inv_doc.get("currency", "USD")),
            "payment_method": payload.payment_method.value,
            "transaction_reference": payload.transaction_reference,
            "idempotency_key": payload.idempotency_key.strip() if payload.idempotency_key else None,
            "payment_date": payload.payment_date,
            "notes": payload.notes.strip() if payload.notes else None,
            "status": PaymentStatus.COMPLETED.value,
            "recorded_by_user_id": admin_user["_id"],
            "recorded_by_name": admin_name,
            "created_at": now,
        }
        await payments_col.insert_one(payment_doc, **find_kw)

        refreshed_inv = await invoices_col.find_one({"_id": inv_oid}, **find_kw) or {**inv_doc, **update_set}
        return payment_doc, refreshed_inv

    saved_payment, updated_invoice = await _run_atomic_write(_op)

    payments_map = await _load_payments_by_invoice([inv_oid])
    inv_payments = payments_map.get(str(inv_oid), [_payment_doc_to_response(saved_payment)])

    clinic_cfg = await clinic_service.get_effective_clinic_settings_safe()
    if clinic_cfg.notify_patient_on_payment:
        patient_uid = str(updated_invoice.get("patient_user_id") or updated_invoice.get("patient_id") or "")
        await _emit_billing_notification(
            patient_user_id=patient_uid,
            notification_type=NotificationType.BILLING_PAYMENT,
            event_key=f"pay:{pay_oid}:recorded",
            title=f"Payment Recorded ({updated_invoice.get('invoice_number')})",
            message=(
                f"Recorded payment of {saved_payment['currency']} {saved_payment['amount']:.2f} "
                f"via {saved_payment['payment_method'].replace('_', ' ').upper()}. "
                f"Remaining balance: {saved_payment['currency']} {cents_to_float(updated_invoice['balance_due_cents']):.2f}."
            ),
        )

    return _payment_doc_to_response(saved_payment), _invoice_doc_to_response(updated_invoice, inv_payments)


async def get_admin_billing_dashboard() -> AdminBillingDashboardResponse:
    """Compute clinic-wide revenue, balances, monthly analytics, and patient directory from real DB records."""
    invoices_col = _get_col(Collections.INVOICES)
    payments_col = _get_col(Collections.PAYMENTS)

    invoices = await invoices_col.find({}).sort("invoice_date", -1).to_list(length=1000)
    payments = await payments_col.find({}).sort("created_at", -1).to_list(length=1000)

    today_iso = date.today().isoformat()
    rev_cents = 0
    paid_cents = 0
    out_cents = 0
    paid_cnt = 0
    partial_cnt = 0
    unpaid_cnt = 0
    overdue_cnt = 0

    monthly_buckets: Dict[str, Dict[str, Any]] = {}
    patient_buckets: Dict[str, Dict[str, Any]] = {}

    for inv in invoices:
        st = str(inv.get("status", InvoiceStatus.UNPAID.value)).lower()
        t_cents = int(inv.get("total_cents") if inv.get("total_cents") is not None else to_cents(to_decimal_money(inv.get("total_amount", 0))))
        p_cents = int(inv.get("amount_paid_cents") if inv.get("amount_paid_cents") is not None else to_cents(to_decimal_money(inv.get("amount_paid", 0))))
        b_cents = int(inv.get("balance_due_cents") if inv.get("balance_due_cents") is not None else max(0, t_cents - p_cents))
        inv_date = str(inv.get("invoice_date", ""))
        due_date = str(inv.get("due_date", ""))

        if st == InvoiceStatus.VOID.value:
            continue

        rev_cents += t_cents
        paid_cents += p_cents
        out_cents += b_cents

        if st == InvoiceStatus.PAID.value:
            paid_cnt += 1
        elif st == InvoiceStatus.PARTIAL.value:
            partial_cnt += 1
        else:
            unpaid_cnt += 1

        if b_cents > 0 and due_date and due_date < today_iso:
            overdue_cnt += 1

        month_key = inv_date[:7] if len(inv_date) >= 7 else "Unknown"
        m_bucket = monthly_buckets.setdefault(
            month_key,
            {"billed_cents": 0, "collected_cents": 0, "invoice_count": 0},
        )
        m_bucket["billed_cents"] += t_cents
        m_bucket["invoice_count"] += 1

        p_uid = str(inv.get("patient_user_id") or inv.get("patient_id") or "")
        if p_uid:
            pb = patient_buckets.setdefault(
                p_uid,
                {
                    "patient_id": p_uid,
                    "patient_user_id": p_uid,
                    "patient_name": inv.get("patient_name") or "Patient",
                    "patient_email": inv.get("patient_email"),
                    "invoice_count": 0,
                    "billed_cents": 0,
                    "paid_cents": 0,
                    "out_cents": 0,
                    "pending_invoices_count": 0,
                    "last_invoice_date": None,
                },
            )
            pb["invoice_count"] += 1
            pb["billed_cents"] += t_cents
            pb["paid_cents"] += p_cents
            pb["out_cents"] += b_cents
            if b_cents > 0:
                pb["pending_invoices_count"] += 1
            if inv_date and (not pb["last_invoice_date"] or inv_date > pb["last_invoice_date"]):
                pb["last_invoice_date"] = inv_date

    # Attribute collected revenue accurately to actual payment months
    for pay in payments:
        pay_date = str(pay.get("payment_date", ""))
        m_key = pay_date[:7] if len(pay_date) >= 7 else "Unknown"
        amt_c = int(pay.get("amount_cents") if pay.get("amount_cents") is not None else to_cents(to_decimal_money(pay.get("amount", 0))))
        m_bucket = monthly_buckets.setdefault(
            m_key,
            {"billed_cents": 0, "collected_cents": 0, "invoice_count": 0},
        )
        m_bucket["collected_cents"] += amt_c

    monthly_points = [
        MonthlyRevenuePoint(
            month=k,
            billed_amount=cents_to_float(v["billed_cents"]),
            collected_amount=cents_to_float(v["collected_cents"]),
            invoice_count=v["invoice_count"],
        )
        for k, v in sorted(monthly_buckets.items(), reverse=True)
    ]

    directory = [
        PatientBillingDirectoryItem(
            patient_id=pb["patient_id"],
            patient_user_id=pb["patient_user_id"],
            patient_name=pb["patient_name"],
            patient_email=pb["patient_email"],
            invoice_count=pb["invoice_count"],
            total_billed=cents_to_float(pb["billed_cents"]),
            total_paid=cents_to_float(pb["paid_cents"]),
            outstanding_balance=cents_to_float(pb["out_cents"]),
            pending_invoices_count=pb["pending_invoices_count"],
            last_invoice_date=pb["last_invoice_date"],
        )
        for pb in sorted(patient_buckets.values(), key=lambda item: (-item["out_cents"], item["patient_name"]))
    ]

    return AdminBillingDashboardResponse(
        total_revenue=cents_to_float(rev_cents),
        total_paid=cents_to_float(paid_cents),
        pending_payments_count=unpaid_cnt + partial_cnt,
        outstanding_balance=cents_to_float(out_cents),
        total_invoices=paid_cnt + partial_cnt + unpaid_cnt,
        paid_invoices_count=paid_cnt,
        partial_invoices_count=partial_cnt,
        unpaid_invoices_count=unpaid_cnt,
        overdue_invoices_count=overdue_cnt,
        monthly_revenue=monthly_points,
        patient_directory=directory,
    )


async def list_invoices_admin(
    search: Optional[str] = None,
    status_filter: Optional[str] = None,
    patient_id: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
) -> InvoiceListResponse:
    """List clinic invoices with search, patient, date range, and payment status filters."""
    invoices_col = _get_col(Collections.INVOICES)
    query: Dict[str, Any] = {}

    if patient_id and patient_id.strip():
        target_user, _ = await _resolve_patient(patient_id.strip(), require_active=False)
        query["patient_user_id"] = {"$in": _id_variants(str(target_user["_id"]))}

    docs = await invoices_col.find(query).sort("created_at", -1).to_list(length=500)
    inv_oids = [d["_id"] for d in docs if d.get("_id")]
    payments_map = await _load_payments_by_invoice(inv_oids)

    norm_status = None
    overdue_only = False
    if status_filter and status_filter.strip() and status_filter.strip().lower() != "all":
        raw_sf = status_filter.strip().lower()
        if raw_sf == "overdue":
            overdue_only = True
        else:
            norm_status = normalize_invoice_status(raw_sf).value

    term = search.strip().lower() if search and search.strip() else ""
    results: List[InvoiceResponse] = []

    for d in docs:
        resp = _invoice_doc_to_response(d, payments_map.get(str(d["_id"]), []))
        if overdue_only and not resp.is_overdue:
            continue
        if norm_status and resp.status.value != norm_status:
            continue
        if date_from and date_from.strip() and resp.invoice_date < date_from.strip():
            continue
        if date_to and date_to.strip() and resp.invoice_date > date_to.strip():
            continue
        if term:
            hay = " ".join(
                [
                    resp.invoice_number.lower(),
                    resp.patient_name.lower(),
                    (resp.patient_email or "").lower(),
                    resp.description.lower(),
                ]
            )
            if term not in hay:
                continue
        results.append(resp)

    return InvoiceListResponse(invoices=results, total=len(results))


async def list_payments_admin(
    patient_id: Optional[str] = None,
    invoice_id: Optional[str] = None,
    payment_method: Optional[str] = None,
) -> PaymentListResponse:
    """List clinic payment transactions (Admin only)."""
    payments_col = _get_col(Collections.PAYMENTS)
    query: Dict[str, Any] = {}
    if patient_id and patient_id.strip():
        target_user, _ = await _resolve_patient(patient_id.strip(), require_active=False)
        query["patient_user_id"] = {"$in": _id_variants(str(target_user["_id"]))}
    if invoice_id and invoice_id.strip():
        query["invoice_id"] = {"$in": _id_variants(invoice_id.strip())}

    docs = await payments_col.find(query).sort("created_at", -1).to_list(length=500)
    items = [_payment_doc_to_response(d) for d in docs]
    if payment_method and payment_method.strip() and payment_method.strip().lower() != "all":
        clean_m = payment_method.strip().lower()
        items = [p for p in items if p.payment_method.value == clean_m]
    return PaymentListResponse(payments=items, total=len(items))


# ---------------------------------------------------------------------------
# Scoped Read Operations (Patient & Authorized Physiotherapist)
# ---------------------------------------------------------------------------


async def get_my_billing(patient_user: Dict[str, Any]) -> PatientBillingSummaryResponse:
    """Return read-only invoices, balances, and payment history strictly for authenticated patient."""
    actor_uid = str(patient_user["_id"])
    invoices_col = _get_col(Collections.INVOICES)
    payments_col = _get_col(Collections.PAYMENTS)

    docs = (
        await invoices_col.find(
            {"$or": [{"patient_user_id": {"$in": _id_variants(actor_uid)}}, {"patient_id": {"$in": _id_variants(actor_uid)}}]}
        )
        .sort("created_at", -1)
        .to_list(length=300)
    )
    pay_docs = (
        await payments_col.find(
            {"$or": [{"patient_user_id": {"$in": _id_variants(actor_uid)}}, {"patient_id": {"$in": _id_variants(actor_uid)}}]}
        )
        .sort("created_at", -1)
        .to_list(length=300)
    )

    pay_responses = [_payment_doc_to_response(p) for p in pay_docs]
    pay_by_inv: Dict[str, List[PaymentResponse]] = {}
    for p in pay_responses:
        pay_by_inv.setdefault(p.invoice_id, []).append(p)

    inv_responses: List[InvoiceResponse] = []
    billed_c = 0
    paid_c = 0
    out_c = 0
    pending_cnt = 0

    for d in docs:
        resp = _invoice_doc_to_response(d, pay_by_inv.get(str(d["_id"]), []))
        inv_responses.append(resp)
        if resp.status != InvoiceStatus.VOID:
            t_c = int(d.get("total_cents") if d.get("total_cents") is not None else to_cents(to_decimal_money(resp.total_amount)))
            p_c = int(d.get("amount_paid_cents") if d.get("amount_paid_cents") is not None else to_cents(to_decimal_money(resp.amount_paid)))
            b_c = int(d.get("balance_due_cents") if d.get("balance_due_cents") is not None else max(0, t_c - p_c))
            billed_c += t_c
            paid_c += p_c
            out_c += b_c
            if b_c > 0:
                pending_cnt += 1

    return PatientBillingSummaryResponse(
        patient_id=actor_uid,
        patient_name=patient_user.get("full_name") or patient_user.get("name") or "Patient",
        total_billed=cents_to_float(billed_c),
        total_paid=cents_to_float(paid_c),
        outstanding_balance=cents_to_float(out_c),
        invoice_count=len(inv_responses),
        pending_invoices_count=pending_cnt,
        invoices=inv_responses,
        payments=pay_responses,
    )


async def get_patient_billing_summary_for_clinician(
    clinician_user: Dict[str, Any],
    patient_id: str,
) -> PatientBillingSummaryResponse:
    """Return read-only billing summary for an assigned patient (Physiotherapist) or any patient (Admin)."""
    actor_role = str(clinician_user.get("role", "")).strip().lower()
    actor_uid = str(clinician_user["_id"])

    patient_user, patient_profile = await _resolve_patient(patient_id, require_active=False)
    if actor_role in _PHYSIO_ROLES:
        await _verify_patient_assigned_to_therapist(actor_uid, patient_profile)
    elif actor_role != UserRole.ADMIN.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: Administrator or assigned physiotherapist role required.",
        )

    p_uid = str(patient_user["_id"])
    summary = await get_my_billing(patient_user)
    summary.patient_id = str(patient_profile["_id"]) if patient_profile and patient_profile.get("_id") else p_uid
    return summary


async def get_invoice_detail(
    actor_user: Dict[str, Any],
    invoice_id: str,
) -> InvoiceResponse:
    """Retrieve single invoice detail if Admin or owning Patient (or assigned Physiotherapist read-only)."""
    if not ObjectId.is_valid(invoice_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid invoice ID.")

    invoices_col = _get_col(Collections.INVOICES)
    doc = await invoices_col.find_one({"_id": ObjectId(invoice_id)})
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found.")

    actor_role = str(actor_user.get("role", "")).strip().lower()
    actor_uid = str(actor_user["_id"])
    inv_patient_uid = str(doc.get("patient_user_id") or doc.get("patient_id") or "")

    if actor_role == UserRole.ADMIN.value:
        pass
    elif actor_role == UserRole.PATIENT.value:
        if inv_patient_uid != actor_uid:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access forbidden: You cannot view another patient's invoice.",
            )
    elif actor_role in _PHYSIO_ROLES:
        _, p_profile = await _resolve_patient(inv_patient_uid, require_active=False)
        await _verify_patient_assigned_to_therapist(actor_uid, p_profile)
    else:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access forbidden.")

    payments_map = await _load_payments_by_invoice([doc["_id"]])
    return _invoice_doc_to_response(doc, payments_map.get(str(doc["_id"]), []))


async def generate_invoice_pdf_bytes(
    actor_user: Dict[str, Any],
    invoice_id: str,
) -> Tuple[bytes, str]:
    """Generate downloadable PDF invoice for Admin or owning Patient."""
    actor_role = str(actor_user.get("role", "")).strip().lower()
    if actor_role not in {UserRole.ADMIN.value, UserRole.PATIENT.value}:
        # Physiotherapists only have read-only billing summaries unless explicitly granted Admin permission
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only administrators or the billed patient can download full invoice PDFs.",
        )

    invoice = await get_invoice_detail(actor_user, invoice_id)
    clinic_cfg = await clinic_service.get_effective_clinic_settings_safe()
    invoice_payload = invoice.model_dump()
    invoice_payload["clinic_info"] = clinic_cfg.model_dump()
    pdf_bytes = build_invoice_pdf(invoice_payload)
    safe_num = re.sub(r"[^A-Za-z0-9_-]", "-", invoice.invoice_number or invoice.id)
    return pdf_bytes, f"{safe_num}.pdf"
