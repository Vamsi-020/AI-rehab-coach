"""Clinic Profile & Settings service layer (SQLAlchemy 2.x Async PostgreSQL)."""

from datetime import datetime, timezone
from typing import Any, Dict, Optional
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database.pg_helpers import ensure_aware_utc, open_pg_session, parse_uuid
from backend.app.models.clinic import DEFAULT_WORKING_DAYS
from backend.app.models.sql_models import ClinicSettingsORM
from backend.app.schemas.clinic import (
    ClinicSettingsResponse,
    ClinicSettingsUpdateRequest,
    PublicClinicProfileResponse,
)

PRIMARY_SETTINGS_KEY = "primary"


def _default_settings_dict() -> Dict[str, Any]:
    return {
        "clinic_name": "AI Rehabilitation Coach Clinic",
        "logo_url": None,
        "address": None,
        "phone": None,
        "email": None,
        "website": None,
        "working_days": list(DEFAULT_WORKING_DAYS),
        "opening_time": "09:00",
        "closing_time": "18:00",
        "timezone": "UTC",
        "default_appointment_duration_minutes": 30,
        "appointment_slot_interval_minutes": 15,
        "booking_buffer_minutes": 0,
        "allow_weekend_appointments": False,
        "invoice_prefix": "INV",
        "currency": "USD",
        "default_tax_rate_pct": 0.0,
        "default_payment_due_days": 14,
        "payment_instructions": None,
        "notify_patient_on_appointment": True,
        "notify_therapist_on_appointment": True,
        "notify_patient_on_invoice": True,
        "notify_patient_on_payment": True,
        "notify_patient_on_clinical_note": True,
        "updated_by_name": None,
        "updated_at": None,
    }


def _orm_to_settings_response(row: Optional[ClinicSettingsORM]) -> ClinicSettingsResponse:
    base = _default_settings_dict()
    if row is not None:
        for key in base.keys():
            val = getattr(row, key, None)
            if val is not None:
                base[key] = ensure_aware_utc(val) if key == "updated_at" else val
    return ClinicSettingsResponse(**base)


def _settings_to_public(settings_resp: ClinicSettingsResponse) -> PublicClinicProfileResponse:
    return PublicClinicProfileResponse(
        clinic_name=settings_resp.clinic_name,
        logo_url=settings_resp.logo_url,
        address=settings_resp.address,
        phone=settings_resp.phone,
        email=settings_resp.email,
        website=settings_resp.website,
        working_days=settings_resp.working_days,
        opening_time=settings_resp.opening_time,
        closing_time=settings_resp.closing_time,
        timezone=settings_resp.timezone,
        default_appointment_duration_minutes=settings_resp.default_appointment_duration_minutes,
        appointment_slot_interval_minutes=settings_resp.appointment_slot_interval_minutes,
        allow_weekend_appointments=settings_resp.allow_weekend_appointments,
        currency=settings_resp.currency,
        payment_instructions=settings_resp.payment_instructions,
    )


async def get_effective_clinic_settings_safe(
    session: Optional[AsyncSession] = None,
) -> ClinicSettingsResponse:
    """Return persisted clinic settings cleanly, falling back to defaults if DB is unavailable."""
    try:
        async with open_pg_session(session) as db:
            if session is not None:
                async with db.begin_nested():
                    row = (
                        await db.execute(
                            select(ClinicSettingsORM).where(
                                ClinicSettingsORM.settings_key == PRIMARY_SETTINGS_KEY
                            )
                        )
                    ).scalar_one_or_none()
            else:
                row = (
                    await db.execute(
                        select(ClinicSettingsORM).where(
                            ClinicSettingsORM.settings_key == PRIMARY_SETTINGS_KEY
                        )
                    )
                ).scalar_one_or_none()
            return _orm_to_settings_response(row)
    except Exception:
        return _orm_to_settings_response(None)


async def get_clinic_settings_admin() -> ClinicSettingsResponse:
    """Retrieve full clinic configuration for Clinic Admin portal."""
    async with open_pg_session() as db:
        row = (
            await db.execute(
                select(ClinicSettingsORM).where(
                    ClinicSettingsORM.settings_key == PRIMARY_SETTINGS_KEY
                )
            )
        ).scalar_one_or_none()
        return _orm_to_settings_response(row)


async def get_public_clinic_profile() -> PublicClinicProfileResponse:
    """Return read-only clinic identity, hours, and payment note for authenticated users."""
    async with open_pg_session() as db:
        row = (
            await db.execute(
                select(ClinicSettingsORM).where(
                    ClinicSettingsORM.settings_key == PRIMARY_SETTINGS_KEY
                )
            )
        ).scalar_one_or_none()
        return _settings_to_public(_orm_to_settings_response(row))


async def update_clinic_settings(
    admin_user: Dict[str, Any],
    payload: ClinicSettingsUpdateRequest,
) -> ClinicSettingsResponse:
    """Validate and persist Clinic Profile & Settings into PostgreSQL (Admin only)."""
    raw_updates = payload.model_dump(exclude_unset=True)
    if not raw_updates:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No valid clinic settings fields provided for update.",
        )

    async with open_pg_session() as db:
        existing = (
            await db.execute(
                select(ClinicSettingsORM).where(
                    ClinicSettingsORM.settings_key == PRIMARY_SETTINGS_KEY
                )
            )
        ).scalar_one_or_none()

        base = _default_settings_dict()
        if existing is not None:
            for k in base.keys():
                val = getattr(existing, k, None)
                if val is not None:
                    base[k] = val

        merged = {**base, **raw_updates}
        if merged["closing_time"] <= merged["opening_time"]:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="closing_time must be strictly after opening_time.",
            )

        now = datetime.now(timezone.utc)
        admin_name = admin_user.get("full_name") or admin_user.get("name") or "Administrator"
        admin_uuid = parse_uuid(admin_user.get("_id") or admin_user.get("id"))

        if existing is not None:
            for k, v in merged.items():
                if k in ("updated_at", "updated_by_name"):
                    continue
                if hasattr(existing, k):
                    setattr(existing, k, v)
            existing.updated_by_user_id = admin_uuid
            existing.updated_by_name = admin_name
            existing.updated_at = now
            await db.flush()
            await db.refresh(existing)
            return _orm_to_settings_response(existing)

        row_kwargs = {
            k: v
            for k, v in merged.items()
            if k not in ("updated_at", "updated_by_name") and hasattr(ClinicSettingsORM, k)
        }
        new_row = ClinicSettingsORM(
            id=uuid.uuid4(),
            settings_key=PRIMARY_SETTINGS_KEY,
            updated_by_user_id=admin_uuid,
            updated_by_name=admin_name,
            created_at=now,
            updated_at=now,
            **row_kwargs,
        )
        db.add(new_row)
        await db.flush()
        await db.refresh(new_row)
        return _orm_to_settings_response(new_row)
