"""Clinic Billing, Invoice & Payment Management service layer (SQLAlchemy 2.x Async PostgreSQL).

Enforces:
- Admin-only creation, editing of unpaid invoices, voiding (without deletion), and manual payment recording
- Read-only Patient access strictly to own invoices, balances, payment history, and PDF downloads
- Read-only Physiotherapist access strictly to billing summaries for assigned patients only
- Decimal-safe server-side financial calculations + exact integer-cent arithmetic
- Duplicate payment protection (idempotency_key + transaction_reference) and atomic overpayment prevention
- Deduplicated billing notifications routed via notification_service
"""

import asyncio
from datetime import date, datetime, timedelta, timezone
import re
import secrets
from typing import Any, Dict, List, Optional, Tuple
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database.pg_helpers import (
    ensure_aware_utc,
    is_valid_entity_id,
    open_pg_session,
    parse_uuid,
    resolve_orm_by_id,
    resolve_user_orm,
)
from backend.app.models.billing import InvoiceStatus, PaymentMethod, PaymentStatus
from backend.app.models.notification import NotificationType
from backend.app.models.sql_models import (
    InvoiceLineItemORM,
    InvoiceORM,
    PatientORM,
    PaymentORM,
    UserORM,
)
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

_PHYSIO_ROLES = {UserRole.THERAPIST.value, UserRole.PHYSIOTHERAPIST.value}
_PAYMENT_LOCK = asyncio.Lock()


async def _resolve_patient(
    db: AsyncSession,
    patient_id_str: str,
    require_active: bool = False,
) -> Tuple[UserORM, Optional[PatientORM]]:
    clean_id = str(patient_id_str or "").strip()
    if not clean_id or not is_valid_entity_id(clean_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid patient identifier.",
        )

    profile = await resolve_orm_by_id(db, PatientORM, clean_id)
    if profile is not None:
        user = (
            await db.execute(select(UserORM).where(UserORM.id == profile.user_id))
        ).scalar_one_or_none()
    else:
        user = await resolve_user_orm(db, clean_id)
        if user is not None:
            profile = (
                await db.execute(select(PatientORM).where(PatientORM.user_id == user.id))
            ).scalar_one_or_none()

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Patient '{clean_id}' not found.",
        )
    if str(user.role or "").strip().lower() != UserRole.PATIENT.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Target account does not have the patient role.",
        )

    if require_active:
        u_status = str(user.status or UserStatus.ACTIVE.value).strip().lower()
        if not user.is_active or u_status in {"inactive", "disabled", "suspended"}:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot create invoices for an inactive patient account.",
            )

    return user, profile


async def _verify_patient_assigned_to_therapist(
    therapist_uuid: uuid.UUID,
    patient_profile: Optional[PatientORM],
) -> None:
    if patient_profile is None or patient_profile.assigned_therapist_user_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: Patient is not assigned to your clinical roster.",
        )
    if patient_profile.assigned_therapist_user_id != therapist_uuid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: You may only view billing summaries for assigned patients.",
        )


def _generate_code(prefix: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    token = secrets.token_hex(3).upper()
    return f"{prefix}-{stamp}-{token}"


def _payment_orm_to_response(row: PaymentORM) -> PaymentResponse:
    amount_val = cents_to_float(row.amount_cents) if row.amount_cents is not None else float(row.amount or 0)
    return PaymentResponse(
        id=str(row.id),
        payment_number=str(row.payment_number or ""),
        invoice_id=str(row.invoice_id),
        invoice_number=str(row.invoice_number or ""),
        patient_id=str(row.patient_user_id),
        patient_name=str(row.patient_name or "Patient"),
        amount=amount_val,
        currency=str(row.currency or "USD"),
        payment_method=PaymentMethod(str(row.payment_method or PaymentMethod.CASH.value)),
        transaction_reference=row.transaction_reference,
        payment_date=str(row.payment_date or ""),
        notes=row.notes,
        recorded_by_user_id=str(row.recorded_by_user_id),
        recorded_by_name=str(row.recorded_by_name or "Clinic Staff"),
        status=PaymentStatus(str(row.status or PaymentStatus.COMPLETED.value)),
        created_at=ensure_aware_utc(row.created_at),
    )


def _invoice_orm_to_response(
    row: InvoiceORM,
    payments: Optional[List[PaymentResponse]] = None,
) -> InvoiceResponse:
    today_iso = date.today().isoformat()
    st = InvoiceStatus(str(row.status or InvoiceStatus.UNPAID.value).lower())
    bal_cents = int(row.balance_due_cents)
    due_date = str(row.due_date or "")
    is_overdue = (
        st in {InvoiceStatus.UNPAID, InvoiceStatus.PARTIAL}
        and bal_cents > 0
        and bool(due_date)
        and due_date < today_iso
    )

    return InvoiceResponse(
        id=str(row.id),
        invoice_number=str(row.invoice_number or ""),
        patient_id=str(row.patient_user_id),
        patient_user_id=str(row.patient_user_id),
        patient_name=str(row.patient_name or "Patient"),
        patient_email=row.patient_email,
        invoice_date=str(row.invoice_date or ""),
        due_date=due_date,
        currency=str(row.currency or "USD"),
        description=str(row.description or ""),
        quantity=int(row.quantity or 1),
        unit_price=float(row.unit_price or 0),
        subtotal=cents_to_float(row.subtotal_cents),
        discount_amount=cents_to_float(row.discount_cents),
        tax_rate_pct=float(row.tax_rate_pct or 0),
        tax_amount=cents_to_float(row.tax_cents),
        total_amount=cents_to_float(row.total_cents),
        amount_paid=cents_to_float(row.amount_paid_cents),
        balance_due=cents_to_float(bal_cents),
        status=st,
        is_overdue=bool(is_overdue),
        notes=row.notes,
        void_reason=row.void_reason,
        created_by_user_id=str(row.created_by_user_id) if row.created_by_user_id else None,
        created_at=ensure_aware_utc(row.created_at),
        updated_at=ensure_aware_utc(row.updated_at),
        payments=payments or [],
    )


async def _load_payments_by_invoice(
    db: AsyncSession,
    invoice_ids: List[uuid.UUID],
) -> Dict[str, List[PaymentResponse]]:
    if not invoice_ids:
        return {}
    rows = (
        await db.execute(
            select(PaymentORM)
            .where(PaymentORM.invoice_id.in_(invoice_ids))
            .order_by(PaymentORM.created_at.desc())
            .limit(500)
        )
    ).scalars().all()
    grouped: Dict[str, List[PaymentResponse]] = {}
    for p in rows:
        grouped.setdefault(str(p.invoice_id), []).append(_payment_orm_to_response(p))
    return grouped


async def _emit_billing_notification(
    db: AsyncSession,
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
            session=db,
        )
    except Exception:
        pass


async def create_invoice(
    admin_user: Dict[str, Any],
    payload: InvoiceCreateRequest,
) -> InvoiceResponse:
    """Create a clinic invoice for an active patient using clinic billing defaults when omitted."""
    async with open_pg_session() as db:
        patient_user, patient_profile = await _resolve_patient(
            db, payload.patient_id, require_active=True
        )
        patient_uid = str(patient_user.id)

        admin_id_raw = str(admin_user.get("_id") or admin_user.get("id"))
        admin_orm = await resolve_user_orm(db, admin_id_raw)
        admin_uuid = admin_orm.id if admin_orm else parse_uuid(admin_id_raw)
        if admin_uuid is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid admin account.")

        clinic_cfg = await clinic_service.get_effective_clinic_settings_safe(session=db)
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
        now = datetime.now(timezone.utc)
        invoice_num = _generate_code(clinic_cfg.invoice_prefix or "INV")
        inv_uuid = uuid.uuid4()
        effective_notes = payload.notes.strip() if payload.notes else clinic_cfg.payment_instructions
        patient_name = patient_user.full_name or patient_user.name or "Patient"

        inv = InvoiceORM(
            id=inv_uuid,
            invoice_number=invoice_num,
            patient_user_id=patient_user.id,
            patient_profile_id=patient_profile.id if patient_profile else None,
            patient_name=patient_name,
            patient_email=patient_user.email,
            invoice_date=payload.invoice_date,
            due_date=effective_due_date,
            currency=effective_currency,
            description=payload.description.strip(),
            quantity=int(payload.quantity),
            unit_price=float(to_decimal_money(payload.unit_price)),
            subtotal=cents_to_float(sub_cents),
            discount_amount=cents_to_float(disc_cents),
            tax_rate_pct=tax_rate,
            tax_amount=cents_to_float(tax_cents),
            total_amount=cents_to_float(total_cents),
            amount_paid=0.0,
            balance_due=cents_to_float(total_cents),
            subtotal_cents=sub_cents,
            discount_cents=disc_cents,
            tax_cents=tax_cents,
            total_cents=total_cents,
            amount_paid_cents=0,
            balance_due_cents=total_cents,
            status=initial_status.value,
            notes=effective_notes,
            void_reason=None,
            voided_at=None,
            voided_by_user_id=None,
            created_by_user_id=admin_uuid,
            created_by_role=str(admin_user.get("role", UserRole.ADMIN.value)).lower(),
            updated_by_user_id=admin_uuid,
            created_at=now,
            updated_at=now,
        )
        db.add(inv)
        line_item = InvoiceLineItemORM(
            id=uuid.uuid4(),
            invoice_id=inv_uuid,
            description=inv.description,
            quantity=inv.quantity,
            unit_price=inv.unit_price,
            line_total=inv.subtotal,
        )
        db.add(line_item)
        await db.flush()
        await db.refresh(inv)

        if clinic_cfg.notify_patient_on_invoice:
            await _emit_billing_notification(
                db=db,
                patient_user_id=patient_uid,
                notification_type=NotificationType.BILLING_INVOICE,
                event_key=f"inv:{inv_uuid}:created",
                title=f"New Invoice Issued ({invoice_num})",
                message=(
                    f"An invoice ({invoice_num}) for {inv.currency} {inv.total_amount:.2f} "
                    f"has been issued ({inv.description}). Due date: {inv.due_date}."
                ),
            )

        return _invoice_orm_to_response(inv, [])


async def update_invoice(
    admin_user: Dict[str, Any],
    invoice_id: str,
    payload: InvoiceUpdateRequest,
) -> InvoiceResponse:
    """Edit an eligible unpaid invoice (rejected if paid, partially paid, or voided)."""
    if not is_valid_entity_id(invoice_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid invoice ID.")

    async with open_pg_session() as db:
        inv = await resolve_orm_by_id(db, InvoiceORM, invoice_id)
        if inv is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found.")

        current_status = str(inv.status or "").lower()
        if current_status != InvoiceStatus.UNPAID.value or int(inv.amount_paid_cents or 0) > 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Only unpaid invoices with zero recorded payments can be edited.",
            )

        inv_date = (
            validate_ymd_date(payload.invoice_date, "invoice_date")
            if payload.invoice_date is not None
            else str(inv.invoice_date)
        )
        due_date = (
            validate_ymd_date(payload.due_date, "due_date")
            if payload.due_date is not None
            else str(inv.due_date)
        )
        if due_date < inv_date:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="due_date cannot be earlier than invoice_date.",
            )

        qty = payload.quantity if payload.quantity is not None else int(inv.quantity)
        unit_price = payload.unit_price if payload.unit_price is not None else float(inv.unit_price)
        discount_amount = (
            payload.discount_amount
            if payload.discount_amount is not None
            else float(inv.discount_amount)
        )
        tax_rate = payload.tax_rate_pct if payload.tax_rate_pct is not None else float(inv.tax_rate_pct)

        try:
            sub_cents, disc_cents, next_rate, tax_cents, total_cents = compute_invoice_totals(
                quantity=qty,
                unit_price=unit_price,
                discount_amount=discount_amount,
                tax_rate_pct=tax_rate,
                tax_amount_override=payload.tax_amount,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

        admin_id_raw = str(admin_user.get("_id") or admin_user.get("id"))
        admin_orm = await resolve_user_orm(db, admin_id_raw)
        admin_uuid = admin_orm.id if admin_orm else parse_uuid(admin_id_raw)

        now = datetime.now(timezone.utc)
        inv.invoice_date = inv_date
        inv.due_date = due_date
        if payload.description is not None:
            inv.description = payload.description.strip()
        inv.quantity = int(qty)
        inv.unit_price = float(to_decimal_money(unit_price))
        inv.subtotal = cents_to_float(sub_cents)
        inv.discount_amount = cents_to_float(disc_cents)
        inv.tax_rate_pct = next_rate
        inv.tax_amount = cents_to_float(tax_cents)
        inv.total_amount = cents_to_float(total_cents)
        inv.balance_due = cents_to_float(total_cents)
        inv.subtotal_cents = sub_cents
        inv.discount_cents = disc_cents
        inv.tax_cents = tax_cents
        inv.total_cents = total_cents
        inv.balance_due_cents = total_cents
        inv.status = InvoiceStatus.PAID.value if total_cents == 0 else InvoiceStatus.UNPAID.value
        if payload.notes is not None:
            inv.notes = payload.notes.strip()
        inv.updated_by_user_id = admin_uuid
        inv.updated_at = now

        await db.flush()
        await db.refresh(inv)

        clinic_cfg = await clinic_service.get_effective_clinic_settings_safe(session=db)
        if clinic_cfg.notify_patient_on_invoice:
            await _emit_billing_notification(
                db=db,
                patient_user_id=str(inv.patient_user_id),
                notification_type=NotificationType.BILLING_INVOICE,
                event_key=f"inv:{inv.id}:updated:{now.isoformat()}",
                title=f"Invoice Updated ({inv.invoice_number})",
                message=(
                    f"Invoice {inv.invoice_number} has been updated. Current total: "
                    f"{inv.currency} {inv.total_amount:.2f} (Due: {inv.due_date})."
                ),
            )

        return _invoice_orm_to_response(inv, [])


async def void_invoice(
    admin_user: Dict[str, Any],
    invoice_id: str,
    payload: Optional[InvoiceVoidRequest] = None,
) -> InvoiceResponse:
    """Void an unpaid invoice without deleting financial records."""
    if not is_valid_entity_id(invoice_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid invoice ID.")

    async with open_pg_session() as db:
        inv = await resolve_orm_by_id(db, InvoiceORM, invoice_id)
        if inv is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found.")

        if str(inv.status or "").lower() == InvoiceStatus.VOID.value:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invoice is already voided.")
        if int(inv.amount_paid_cents or 0) > 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invoices with recorded payments cannot be voided to preserve accounting audit history.",
            )

        admin_id_raw = str(admin_user.get("_id") or admin_user.get("id"))
        admin_orm = await resolve_user_orm(db, admin_id_raw)
        admin_uuid = admin_orm.id if admin_orm else parse_uuid(admin_id_raw)

        now = datetime.now(timezone.utc)
        reason = payload.void_reason.strip() if payload and payload.void_reason else "Voided by clinic administrator."
        inv.status = InvoiceStatus.VOID.value
        inv.balance_due = 0.0
        inv.balance_due_cents = 0
        inv.void_reason = reason
        inv.voided_at = now
        inv.voided_by_user_id = admin_uuid
        inv.updated_by_user_id = admin_uuid
        inv.updated_at = now

        await db.flush()
        await db.refresh(inv)

        clinic_cfg = await clinic_service.get_effective_clinic_settings_safe(session=db)
        if clinic_cfg.notify_patient_on_invoice:
            await _emit_billing_notification(
                db=db,
                patient_user_id=str(inv.patient_user_id),
                notification_type=NotificationType.BILLING_INVOICE,
                event_key=f"inv:{inv.id}:voided:{now.isoformat()}",
                title=f"Invoice Voided ({inv.invoice_number})",
                message=f"Invoice {inv.invoice_number} has been voided ({reason}). No payment is required for this invoice.",
            )

        return _invoice_orm_to_response(inv, [])


async def record_payment(
    admin_user: Dict[str, Any],
    invoice_id: str,
    payload: PaymentCreateRequest,
) -> Tuple[PaymentResponse, InvoiceResponse]:
    """Record a manual payment with duplicate detection and atomic overpayment prevention."""
    if not is_valid_entity_id(invoice_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid invoice ID.")

    pay_dec = to_decimal_money(payload.amount)
    pay_cents = to_cents(pay_dec)
    if pay_cents <= 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Payment amount must be greater than zero.",
        )

    async with _PAYMENT_LOCK:
        async with open_pg_session() as db:
            inv = await resolve_orm_by_id(db, InvoiceORM, invoice_id)
            if inv is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found.")

            inv_status = str(inv.status or "").lower()
            if inv_status == InvoiceStatus.VOID.value:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot record payment against a voided invoice.",
                )

            if payload.idempotency_key and payload.idempotency_key.strip():
                dup_idem = (
                    await db.execute(
                        select(PaymentORM).where(
                            PaymentORM.invoice_id == inv.id,
                            PaymentORM.idempotency_key == payload.idempotency_key.strip(),
                        )
                    )
                ).scalar_one_or_none()
                if dup_idem is not None:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Duplicate payment request rejected (matching idempotency key already recorded).",
                    )

            if payload.transaction_reference:
                dup_ref = (
                    await db.execute(
                        select(PaymentORM).where(
                            PaymentORM.invoice_id == inv.id,
                            PaymentORM.transaction_reference == payload.transaction_reference,
                        )
                    )
                ).scalar_one_or_none()
                if dup_ref is not None:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=(
                            f"Duplicate payment rejected: transaction reference "
                            f"'{payload.transaction_reference}' is already recorded on this invoice."
                        ),
                    )

            total_cents = int(inv.total_cents)
            paid_so_far_cents = int(inv.amount_paid_cents)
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
                        f"Payment exceeds remaining balance ({inv.currency} "
                        f"{cents_to_float(balance_cents):.2f}). Overpayment is not allowed."
                    ),
                )

            admin_id_raw = str(admin_user.get("_id") or admin_user.get("id"))
            admin_orm = await resolve_user_orm(db, admin_id_raw)
            admin_uuid = admin_orm.id if admin_orm else parse_uuid(admin_id_raw)
            admin_name = admin_user.get("full_name") or admin_user.get("name") or "Administrator"

            now = datetime.now(timezone.utc)
            new_paid_cents = paid_so_far_cents + pay_cents
            new_balance_cents = total_cents - new_paid_cents
            new_status = InvoiceStatus.PAID.value if new_balance_cents == 0 else InvoiceStatus.PARTIAL.value

            upd_res = await db.execute(
                update(InvoiceORM)
                .where(
                    InvoiceORM.id == inv.id,
                    InvoiceORM.balance_due_cents >= pay_cents,
                    InvoiceORM.status != InvoiceStatus.VOID.value,
                )
                .values(
                    amount_paid_cents=new_paid_cents,
                    balance_due_cents=new_balance_cents,
                    amount_paid=cents_to_float(new_paid_cents),
                    balance_due=cents_to_float(new_balance_cents),
                    status=new_status,
                    updated_by_user_id=admin_uuid,
                    updated_at=now,
                )
            )
            if int(upd_res.rowcount or 0) == 0:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Concurrent payment modified this invoice balance. Please refresh and retry.",
                )

            pay_uuid = uuid.uuid4()
            pay_num = _generate_code("PAY")
            pay_row = PaymentORM(
                id=pay_uuid,
                payment_number=pay_num,
                invoice_id=inv.id,
                invoice_number=inv.invoice_number,
                patient_user_id=inv.patient_user_id,
                patient_name=inv.patient_name,
                amount=cents_to_float(pay_cents),
                amount_cents=pay_cents,
                currency=inv.currency,
                payment_method=payload.payment_method.value,
                transaction_reference=payload.transaction_reference,
                idempotency_key=payload.idempotency_key.strip() if payload.idempotency_key else None,
                payment_date=payload.payment_date,
                notes=payload.notes.strip() if payload.notes else None,
                status=PaymentStatus.COMPLETED.value,
                recorded_by_user_id=admin_uuid,
                recorded_by_name=admin_name,
                created_at=now,
                updated_at=now,
            )
            db.add(pay_row)
            try:
                await db.flush()
            except IntegrityError:
                await db.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Duplicate payment detected while saving transaction.",
                )

            await db.refresh(pay_row)
            await db.refresh(inv)

            payments_map = await _load_payments_by_invoice(db, [inv.id])
            inv_payments = payments_map.get(str(inv.id), [_payment_orm_to_response(pay_row)])

            clinic_cfg = await clinic_service.get_effective_clinic_settings_safe(session=db)
            if clinic_cfg.notify_patient_on_payment:
                await _emit_billing_notification(
                    db=db,
                    patient_user_id=str(inv.patient_user_id),
                    notification_type=NotificationType.BILLING_PAYMENT,
                    event_key=f"pay:{pay_uuid}:recorded",
                    title=f"Payment Recorded ({inv.invoice_number})",
                    message=(
                        f"Recorded payment of {pay_row.currency} {pay_row.amount:.2f} "
                        f"via {pay_row.payment_method.replace('_', ' ').upper()}. "
                        f"Remaining balance: {pay_row.currency} {cents_to_float(inv.balance_due_cents):.2f}."
                    ),
                )

            return _payment_orm_to_response(pay_row), _invoice_orm_to_response(inv, inv_payments)


async def get_admin_billing_dashboard() -> AdminBillingDashboardResponse:
    """Compute clinic-wide revenue, balances, monthly analytics, and patient directory."""
    async with open_pg_session() as db:
        invoices = (
            await db.execute(select(InvoiceORM).order_by(InvoiceORM.invoice_date.desc()).limit(1000))
        ).scalars().all()
        payments = (
            await db.execute(select(PaymentORM).order_by(PaymentORM.created_at.desc()).limit(1000))
        ).scalars().all()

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
            st = str(inv.status or InvoiceStatus.UNPAID.value).lower()
            t_cents = int(inv.total_cents)
            p_cents = int(inv.amount_paid_cents)
            b_cents = int(inv.balance_due_cents)
            inv_date = str(inv.invoice_date or "")
            due_date = str(inv.due_date or "")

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

            p_uid = str(inv.patient_user_id)
            pb = patient_buckets.setdefault(
                p_uid,
                {
                    "patient_id": p_uid,
                    "patient_user_id": p_uid,
                    "patient_name": inv.patient_name or "Patient",
                    "patient_email": inv.patient_email,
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

        for pay in payments:
            pay_date = str(pay.payment_date or "")
            m_key = pay_date[:7] if len(pay_date) >= 7 else "Unknown"
            m_bucket = monthly_buckets.setdefault(
                m_key,
                {"billed_cents": 0, "collected_cents": 0, "invoice_count": 0},
            )
            m_bucket["collected_cents"] += int(pay.amount_cents)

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
    async with open_pg_session() as db:
        conditions = []
        if patient_id and patient_id.strip():
            target_user, _ = await _resolve_patient(db, patient_id.strip(), require_active=False)
            conditions.append(InvoiceORM.patient_user_id == target_user.id)

        rows = (
            await db.execute(
                select(InvoiceORM)
                .where(*conditions)
                .order_by(InvoiceORM.created_at.desc())
                .limit(500)
            )
        ).scalars().all()
        payments_map = await _load_payments_by_invoice(db, [r.id for r in rows])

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

        for r in rows:
            resp = _invoice_orm_to_response(r, payments_map.get(str(r.id), []))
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
    async with open_pg_session() as db:
        conditions = []
        if patient_id and patient_id.strip():
            target_user, _ = await _resolve_patient(db, patient_id.strip(), require_active=False)
            conditions.append(PaymentORM.patient_user_id == target_user.id)
        if invoice_id and invoice_id.strip():
            inv = await resolve_orm_by_id(db, InvoiceORM, invoice_id.strip())
            if inv is None:
                return PaymentListResponse(payments=[], total=0)
            conditions.append(PaymentORM.invoice_id == inv.id)

        rows = (
            await db.execute(
                select(PaymentORM)
                .where(*conditions)
                .order_by(PaymentORM.created_at.desc())
                .limit(500)
            )
        ).scalars().all()

        items = [_payment_orm_to_response(r) for r in rows]
        if payment_method and payment_method.strip() and payment_method.strip().lower() != "all":
            clean_m = payment_method.strip().lower()
            items = [p for p in items if p.payment_method.value == clean_m]
        return PaymentListResponse(payments=items, total=len(items))


async def _build_billing_summary_for_user(
    db: AsyncSession,
    patient_user: UserORM,
) -> PatientBillingSummaryResponse:
    rows = (
        await db.execute(
            select(InvoiceORM)
            .where(InvoiceORM.patient_user_id == patient_user.id)
            .order_by(InvoiceORM.created_at.desc())
            .limit(300)
        )
    ).scalars().all()
    pay_rows = (
        await db.execute(
            select(PaymentORM)
            .where(PaymentORM.patient_user_id == patient_user.id)
            .order_by(PaymentORM.created_at.desc())
            .limit(300)
        )
    ).scalars().all()

    pay_responses = [_payment_orm_to_response(p) for p in pay_rows]
    pay_by_inv: Dict[str, List[PaymentResponse]] = {}
    for p in pay_responses:
        pay_by_inv.setdefault(p.invoice_id, []).append(p)

    inv_responses: List[InvoiceResponse] = []
    billed_c = 0
    paid_c = 0
    out_c = 0
    pending_cnt = 0

    for r in rows:
        resp = _invoice_orm_to_response(r, pay_by_inv.get(str(r.id), []))
        inv_responses.append(resp)
        if resp.status != InvoiceStatus.VOID:
            billed_c += int(r.total_cents)
            paid_c += int(r.amount_paid_cents)
            out_c += int(r.balance_due_cents)
            if int(r.balance_due_cents) > 0:
                pending_cnt += 1

    return PatientBillingSummaryResponse(
        patient_id=str(patient_user.id),
        patient_name=patient_user.full_name or patient_user.name or "Patient",
        total_billed=cents_to_float(billed_c),
        total_paid=cents_to_float(paid_c),
        outstanding_balance=cents_to_float(out_c),
        invoice_count=len(inv_responses),
        pending_invoices_count=pending_cnt,
        invoices=inv_responses,
        payments=pay_responses,
    )


async def get_my_billing(patient_user: Dict[str, Any]) -> PatientBillingSummaryResponse:
    """Return read-only invoices, balances, and payment history strictly for authenticated patient."""
    actor_uid = str(patient_user.get("_id") or patient_user.get("id"))
    async with open_pg_session() as db:
        user_row = await resolve_user_orm(db, actor_uid)
        if user_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patient account not found.")
        return await _build_billing_summary_for_user(db, user_row)


async def get_patient_billing_summary_for_clinician(
    clinician_user: Dict[str, Any],
    patient_id: str,
) -> PatientBillingSummaryResponse:
    """Return read-only billing summary for an assigned patient (Physiotherapist) or any patient (Admin)."""
    actor_role = str(clinician_user.get("role", "")).strip().lower()
    actor_uid = str(clinician_user.get("_id") or clinician_user.get("id"))

    async with open_pg_session() as db:
        patient_user, patient_profile = await _resolve_patient(db, patient_id, require_active=False)
        if actor_role in _PHYSIO_ROLES:
            actor_orm = await resolve_user_orm(db, actor_uid)
            if actor_orm is None:
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Clinician account not found.")
            await _verify_patient_assigned_to_therapist(actor_orm.id, patient_profile)
        elif actor_role != UserRole.ADMIN.value:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access forbidden: Administrator or assigned physiotherapist role required.",
            )

        summary = await _build_billing_summary_for_user(db, patient_user)
        summary.patient_id = str(patient_profile.id) if patient_profile else str(patient_user.id)
        return summary


async def _get_invoice_detail_in_db(
    db: AsyncSession,
    actor_user: Dict[str, Any],
    invoice_id: str,
) -> InvoiceResponse:
    if not is_valid_entity_id(invoice_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid invoice ID.")

    inv = await resolve_orm_by_id(db, InvoiceORM, invoice_id)
    if inv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found.")

    actor_role = str(actor_user.get("role", "")).strip().lower()
    actor_uid = str(actor_user.get("_id") or actor_user.get("id"))
    actor_orm = await resolve_user_orm(db, actor_uid)
    actor_uuid = actor_orm.id if actor_orm else parse_uuid(actor_uid)

    if actor_role == UserRole.ADMIN.value:
        pass
    elif actor_role == UserRole.PATIENT.value:
        if actor_uuid is None or inv.patient_user_id != actor_uuid:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access forbidden: You cannot view another patient's invoice.",
            )
    elif actor_role in _PHYSIO_ROLES:
        _, p_profile = await _resolve_patient(db, str(inv.patient_user_id), require_active=False)
        if actor_uuid is None:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access forbidden.")
        await _verify_patient_assigned_to_therapist(actor_uuid, p_profile)
    else:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access forbidden.")

    payments_map = await _load_payments_by_invoice(db, [inv.id])
    return _invoice_orm_to_response(inv, payments_map.get(str(inv.id), []))


async def get_invoice_detail(
    actor_user: Dict[str, Any],
    invoice_id: str,
) -> InvoiceResponse:
    """Retrieve single invoice detail if Admin or owning Patient (or assigned Physiotherapist read-only)."""
    async with open_pg_session() as db:
        return await _get_invoice_detail_in_db(db, actor_user, invoice_id)


async def generate_invoice_pdf_bytes(
    actor_user: Dict[str, Any],
    invoice_id: str,
) -> Tuple[bytes, str]:
    """Generate downloadable PDF invoice for Admin or owning Patient."""
    actor_role = str(actor_user.get("role", "")).strip().lower()
    if actor_role not in {UserRole.ADMIN.value, UserRole.PATIENT.value}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only administrators or the billed patient can download full invoice PDFs.",
        )

    async with open_pg_session() as db:
        invoice = await _get_invoice_detail_in_db(db, actor_user, invoice_id)
        clinic_cfg = await clinic_service.get_effective_clinic_settings_safe(session=db)

    invoice_payload = invoice.model_dump()
    invoice_payload["clinic_info"] = clinic_cfg.model_dump()
    pdf_bytes = build_invoice_pdf(invoice_payload)
    safe_num = re.sub(r"[^A-Za-z0-9_-]", "-", invoice.invoice_number or invoice.id)
    return pdf_bytes, f"{safe_num}.pdf"
