"""Pydantic schemas for Stage 2 Patient Registration & Approval workflow.

Deliberately exposes only minimal patient registration details needed for triage
and audit tracking—never passwords, clinical history, billing, or session telemetry.
"""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PatientRegistrationItem(BaseModel):
    """Minimal patient registration record for Admin / Physiotherapist review."""

    user_id: str
    patient_profile_id: Optional[str] = None
    full_name: str
    email: str
    status: str = "pending"
    is_active: bool = False
    injury_condition: Optional[str] = None
    requested_therapist_user_id: Optional[str] = None
    requested_therapist_name: Optional[str] = None
    assigned_therapist_user_id: Optional[str] = None
    assigned_therapist_name: Optional[str] = None
    clinic_organization: Optional[str] = None
    created_at: Optional[datetime] = None
    approval_reviewed_by_user_id: Optional[str] = None
    approval_reviewed_at: Optional[datetime] = None
    approval_rejection_reason: Optional[str] = None


class PatientRegistrationListResponse(BaseModel):
    """Admin pending/filtered patient registration list."""

    registrations: List[PatientRegistrationItem] = Field(default_factory=list)
    total: int = 0


class TherapistRegistrationListResponse(BaseModel):
    """Scoped physiotherapist patient registration review list."""

    registrations: List[PatientRegistrationItem] = Field(default_factory=list)
    total: int = 0
    referral_code: Optional[str] = None


class PatientApproveRequest(BaseModel):
    """Optional payload when approving a pending patient registration."""

    model_config = ConfigDict(extra="forbid")

    therapist_user_id: Optional[str] = Field(
        default=None,
        max_length=64,
        description="Optional physiotherapist assignment (Admin only).",
    )

    @field_validator("therapist_user_id", mode="before")
    @classmethod
    def strip_tid(cls, v: Optional[str]) -> Optional[str]:
        if isinstance(v, str):
            cleaned = v.strip()
            return cleaned or None
        return v


class PatientRejectRequest(BaseModel):
    """Optional reason when rejecting a pending patient registration."""

    model_config = ConfigDict(extra="forbid")

    reason: Optional[str] = Field(
        default=None,
        max_length=400,
        description="Optional clinical or administrative reason for rejection.",
    )

    @field_validator("reason", mode="before")
    @classmethod
    def strip_reason(cls, v: Optional[str]) -> Optional[str]:
        if isinstance(v, str):
            cleaned = v.strip()
            return cleaned or None
        return v


class PatientApprovalDecisionResponse(BaseModel):
    """Response returned after approving or rejecting a pending patient registration."""

    message: str
    registration: PatientRegistrationItem
