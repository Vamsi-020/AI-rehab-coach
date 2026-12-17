"""Clinic Profile & Settings service layer (Phase 22)."""

from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import HTTPException, status

from backend.app.database.collections import Collections
from backend.app.database.connection import db_manager
from backend.app.models.clinic import DEFAULT_WORKING_DAYS
from backend.app.schemas.clinic import (
    ClinicSettingsResponse,
    ClinicSettingsUpdateRequest,
    PublicClinicProfileResponse,
)

PRIMARY_SETTINGS_KEY = "primary"


def _get_col_required():
    col = db_manager.get_collection(Collections.CLINIC_SETTINGS)
    if col is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Clinic settings collection is currently unavailable.",
        )
    return col


def _default_settings_dict() -> Dict[str, Any]:
    return {
        "settings_key": PRIMARY_SETTINGS_KEY,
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


def _doc_to_settings_response(doc: Optional[Dict[str, Any]]) -> ClinicSettingsResponse:
    base = _default_settings_dict()
    if doc:
        for key in base.keys():
            if key in doc and doc[key] is not None:
                base[key] = doc[key]
    return ClinicSettingsResponse(**{k: v for k, v in base.items() if k != "settings_key"})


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


async def get_effective_clinic_settings_safe() -> ClinicSettingsResponse:
    """Return persisted clinic settings cleanly, falling back to defaults if DB/collection is absent."""
    try:
        col = db_manager.get_collection(Collections.CLINIC_SETTINGS)
        if col is None:
            return _doc_to_settings_response(None)
        doc = await col.find_one({"settings_key": PRIMARY_SETTINGS_KEY})
        return _doc_to_settings_response(doc)
    except Exception:
        return _doc_to_settings_response(None)


async def get_clinic_settings_admin() -> ClinicSettingsResponse:
    """Retrieve full clinic configuration for Clinic Admin portal."""
    col = _get_col_required()
    doc = await col.find_one({"settings_key": PRIMARY_SETTINGS_KEY})
    return _doc_to_settings_response(doc)


async def get_public_clinic_profile() -> PublicClinicProfileResponse:
    """Return read-only clinic identity, hours, and payment note for authenticated users."""
    col = _get_col_required()
    doc = await col.find_one({"settings_key": PRIMARY_SETTINGS_KEY})
    settings_resp = _doc_to_settings_response(doc)
    return _settings_to_public(settings_resp)


async def update_clinic_settings(
    admin_user: Dict[str, Any],
    payload: ClinicSettingsUpdateRequest,
) -> ClinicSettingsResponse:
    """Validate and persist Clinic Profile & Settings into MongoDB (Admin only)."""
    col = _get_col_required()
    existing = await col.find_one({"settings_key": PRIMARY_SETTINGS_KEY})
    base = _default_settings_dict()
    if existing:
        for k, v in existing.items():
            if k in base and v is not None:
                base[k] = v

    raw_updates = payload.model_dump(exclude_unset=True)
    if not raw_updates:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No valid clinic settings fields provided for update.",
        )

    merged = {**base, **raw_updates}
    if merged["closing_time"] <= merged["opening_time"]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="closing_time must be strictly after opening_time.",
        )

    now = datetime.utcnow()
    admin_name = admin_user.get("full_name") or admin_user.get("name") or "Administrator"
    merged["settings_key"] = PRIMARY_SETTINGS_KEY
    merged["updated_by_user_id"] = admin_user.get("_id")
    merged["updated_by_name"] = admin_name
    merged["updated_at"] = now
    if existing and existing.get("created_at"):
        merged["created_at"] = existing["created_at"]
    else:
        merged["created_at"] = now

    if existing and existing.get("_id"):
        await col.update_one({"_id": existing["_id"]}, {"$set": merged})
        saved = await col.find_one({"_id": existing["_id"]}) or merged
    else:
        await col.insert_one(merged)
        saved = await col.find_one({"settings_key": PRIMARY_SETTINGS_KEY}) or merged

    return _doc_to_settings_response(saved)
