"""SQLAlchemy 2.x relational ORM models mirroring all existing MongoDB domain collections."""

import uuid
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.database.pg_base import Base, JSONType, TimestampMixin


class UserORM(TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "role IN ('patient', 'physiotherapist', 'therapist', 'admin')",
            name="valid_user_role",
        ),
        CheckConstraint(
            "status IN ('active', 'inactive', 'pending', 'rejected')",
            name="valid_user_status",
        ),
        Index("ix_users_role", "role"),
        Index("ix_users_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), default="patient", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    avatar_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    password_changed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    approval_reviewed_by_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approval_reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    approval_rejection_reason: Mapped[Optional[str]] = mapped_column(String(400), nullable=True)
    legacy_mongo_id: Mapped[Optional[str]] = mapped_column(String(24), unique=True, nullable=True)

    patient_profile: Mapped[Optional["PatientORM"]] = relationship(
        back_populates="user",
        foreign_keys="PatientORM.user_id",
        uselist=False,
    )
    therapist_profile: Mapped[Optional["TherapistORM"]] = relationship(
        back_populates="user",
        foreign_keys="TherapistORM.user_id",
        uselist=False,
    )
    notification_preference: Mapped[Optional["NotificationPreferenceORM"]] = relationship(
        back_populates="user",
        uselist=False,
    )


class PatientORM(TimestampMixin, Base):
    __tablename__ = "patients"
    __table_args__ = (
        CheckConstraint(
            "affected_side IN ('left', 'right', 'bilateral', 'central')",
            name="valid_patient_affected_side",
        ),
        Index("ix_patients_assigned_therapist_user_id", "assigned_therapist_user_id"),
        Index("ix_patients_requested_therapist_user_id", "requested_therapist_user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    assigned_therapist_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    requested_therapist_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    clinic_organization: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    injury_condition: Mapped[str] = mapped_column(String(255), nullable=False)
    affected_side: Mapped[str] = mapped_column(String(32), default="right", nullable=False)
    protocol_stage: Mapped[str] = mapped_column(String(120), default="Week 1 Protocol", nullable=False)
    surgery_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    baseline_rom_degrees: Mapped[float] = mapped_column(Float, default=90.0, nullable=False)
    target_rom_degrees: Mapped[float] = mapped_column(Float, default=135.0, nullable=False)
    medical_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    legacy_mongo_id: Mapped[Optional[str]] = mapped_column(String(24), unique=True, nullable=True)

    user: Mapped["UserORM"] = relationship(
        back_populates="patient_profile",
        foreign_keys=[user_id],
    )


class TherapistORM(TimestampMixin, Base):
    __tablename__ = "therapists"
    __table_args__ = (
        Index("ix_therapists_clinic_organization", "clinic_organization"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    license_number: Mapped[str] = mapped_column(String(120), nullable=False)
    specialty: Mapped[str] = mapped_column(
        String(255),
        default="Orthopedic & Sports Physical Therapy",
        nullable=False,
    )
    clinic_organization: Mapped[str] = mapped_column(String(255), nullable=False)
    contact_phone: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    referral_code: Mapped[Optional[str]] = mapped_column(String(32), unique=True, nullable=True)
    is_accepting_patients: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    legacy_mongo_id: Mapped[Optional[str]] = mapped_column(String(24), unique=True, nullable=True)

    user: Mapped["UserORM"] = relationship(
        back_populates="therapist_profile",
        foreign_keys=[user_id],
    )


class ExerciseORM(TimestampMixin, Base):
    __tablename__ = "exercises"
    __table_args__ = (
        CheckConstraint("target_angle_min <= target_angle_max", name="valid_target_angle_range"),
        Index("ix_exercises_target_joint", "target_joint"),
        Index("ix_exercises_category_key", "category_key"),
        Index("ix_exercises_is_active", "is_active"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    slug: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    category: Mapped[str] = mapped_column(String(120), nullable=False)
    category_key: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    target_joint: Mapped[str] = mapped_column(String(64), nullable=False)
    difficulty: Mapped[str] = mapped_column(String(32), default="gentle", nullable=False)
    target_angle_min: Mapped[float] = mapped_column(Float, nullable=False)
    target_angle_max: Mapped[float] = mapped_column(Float, nullable=False)
    target_hold_seconds: Mapped[float] = mapped_column(Float, default=2.0, nullable=False)
    default_sets: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    default_reps: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    technique_tips: Mapped[List[str]] = mapped_column(JSONType, default=list, nullable=False)
    safety_precautions: Mapped[List[str]] = mapped_column(JSONType, default=list, nullable=False)
    supported_sides: Mapped[List[str]] = mapped_column(
        JSONType,
        default=lambda: ["left", "right"],
        nullable=False,
    )
    media_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    ai_configured: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    catalog_status_source: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    legacy_mongo_id: Mapped[Optional[str]] = mapped_column(String(24), unique=True, nullable=True)


class ExerciseAssignmentORM(TimestampMixin, Base):
    __tablename__ = "exercise_assignments"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'completed', 'paused')",
            name="valid_assignment_status",
        ),
        CheckConstraint(
            "end_date IS NULL OR end_date >= start_date",
            name="valid_assignment_date_range",
        ),
        Index("ix_assignments_patient_user_id", "patient_user_id"),
        Index("ix_assignments_therapist_user_id", "therapist_user_id"),
        Index("ix_assignments_patient_status", "patient_user_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    patient_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    therapist_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    exercise_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("exercises.id", ondelete="RESTRICT"),
        nullable=False,
    )
    exercise_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    exercise_slug: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    target_joint: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    affected_side: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    prescribed_sets: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    prescribed_reps: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    frequency_per_week: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    target_rom_degrees: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    custom_instructions: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    start_date: Mapped[date] = mapped_column(Date, default=date.today, nullable=False)
    end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    legacy_mongo_id: Mapped[Optional[str]] = mapped_column(String(24), unique=True, nullable=True)


class RehabilitationSessionORM(TimestampMixin, Base):
    __tablename__ = "rehabilitation_sessions"
    __table_args__ = (
        Index("ix_sessions_patient_created_at", "patient_user_id", "created_at"),
        Index("ix_sessions_created_at", "created_at"),
        Index("ix_sessions_exercise_slug_created_at", "exercise_slug", "created_at"),
        Index(
            "uq_sessions_patient_client_session_id",
            "patient_user_id",
            "client_session_id",
            unique=True,
            sqlite_where=text("client_session_id IS NOT NULL"),
            postgresql_where=text("client_session_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    patient_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    exercise_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("exercises.id", ondelete="SET NULL"),
        nullable=True,
    )
    assignment_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("exercise_assignments.id", ondelete="SET NULL"),
        nullable=True,
    )
    exercise_slug: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    exercise_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sets_completed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reps_completed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    average_form_accuracy_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    peak_angle_degrees: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    max_angle_achieved: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    min_angle_achieved: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    compensation_flags: Mapped[List[str]] = mapped_column(JSONType, default=list, nullable=False)
    is_completed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    client_session_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    legacy_mongo_id: Mapped[Optional[str]] = mapped_column(String(24), unique=True, nullable=True)


class ProgressRecordORM(TimestampMixin, Base):
    __tablename__ = "progress_records"
    __table_args__ = (
        Index("ix_progress_patient_date", "patient_user_id", "record_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    patient_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    record_date: Mapped[date] = mapped_column(Date, default=date.today, nullable=False)
    overall_recovery_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    weekly_adherence_pct: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    max_rom_degrees: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    pain_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    active_streak_days: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    milestones_unlocked: Mapped[List[str]] = mapped_column(JSONType, default=list, nullable=False)
    clinical_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class NotificationORM(TimestampMixin, Base):
    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notifications_recipient_read", "recipient_user_id", "is_read"),
        Index("ix_notifications_recipient_created", "recipient_user_id", "created_at"),
        Index("ix_notifications_recipient_type", "recipient_user_id", "type"),
        Index(
            "uq_notifications_recipient_event_key",
            "recipient_user_id",
            "event_key",
            unique=True,
            sqlite_where=text("event_key IS NOT NULL"),
            postgresql_where=text("event_key IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    recipient_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    type: Mapped[str] = mapped_column(String(64), default="routine_reminder", nullable=False)
    category: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    action_url: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    event_key: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    legacy_mongo_id: Mapped[Optional[str]] = mapped_column(String(24), unique=True, nullable=True)


class NotificationPreferenceORM(TimestampMixin, Base):
    __tablename__ = "notification_preferences"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    appointments: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    billing: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    rehabilitation: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    progress: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    user: Mapped["UserORM"] = relationship(back_populates="notification_preference")


class AppointmentORM(TimestampMixin, Base):
    __tablename__ = "appointments"
    __table_args__ = (
        CheckConstraint(
            "duration_minutes >= 10 AND duration_minutes <= 240",
            name="valid_appointment_duration",
        ),
        CheckConstraint(
            "status IN ('scheduled', 'confirmed', 'completed', 'cancelled', 'no_show', 'rescheduled')",
            name="valid_appointment_status",
        ),
        Index("ix_appointments_therapist_start", "therapist_user_id", "start_at_utc"),
        Index("ix_appointments_patient_start", "patient_user_id", "start_at_utc"),
        Index("ix_appointments_date_status", "appointment_date", "status"),
        Index("ix_appointments_status_start", "status", "start_at_utc"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    patient_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    patient_profile_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("patients.id", ondelete="SET NULL"),
        nullable=True,
    )
    therapist_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    therapist_profile_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("therapists.id", ondelete="SET NULL"),
        nullable=True,
    )
    appointment_date: Mapped[str] = mapped_column(String(10), nullable=False)
    start_time: Mapped[str] = mapped_column(String(5), nullable=False)
    end_time: Mapped[str] = mapped_column(String(5), nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), default="UTC", nullable=False)
    timezone_offset_minutes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    start_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    appointment_type: Mapped[str] = mapped_column(String(48), default="rehab_session", nullable=False)
    reason: Mapped[str] = mapped_column(String(300), nullable=False)
    clinical_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="scheduled", nullable=False)
    cancellation_reason: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    created_by_role: Mapped[str] = mapped_column(String(32), nullable=False)
    updated_by_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    rescheduled_from_start_at_utc: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    legacy_mongo_id: Mapped[Optional[str]] = mapped_column(String(24), unique=True, nullable=True)


class InvoiceORM(TimestampMixin, Base):
    __tablename__ = "invoices"
    __table_args__ = (
        CheckConstraint("status IN ('unpaid', 'partial', 'paid', 'void')", name="valid_invoice_status"),
        CheckConstraint(
            "subtotal_cents >= 0 AND discount_cents >= 0 AND tax_cents >= 0 "
            "AND total_cents >= 0 AND amount_paid_cents >= 0 AND balance_due_cents >= 0",
            name="non_negative_invoice_cents",
        ),
        Index("ix_invoices_patient_date", "patient_user_id", "invoice_date"),
        Index("ix_invoices_status_due", "status", "due_date"),
        Index("ix_invoices_patient_profile_date", "patient_profile_id", "invoice_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    invoice_number: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    patient_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    patient_profile_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("patients.id", ondelete="SET NULL"),
        nullable=True,
    )
    patient_name: Mapped[str] = mapped_column(String(255), nullable=False)
    patient_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    invoice_date: Mapped[str] = mapped_column(String(10), nullable=False)
    due_date: Mapped[str] = mapped_column(String(10), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="USD", nullable=False)
    description: Mapped[str] = mapped_column(String(300), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[float] = mapped_column(Float, nullable=False)
    subtotal: Mapped[float] = mapped_column(Float, nullable=False)
    discount_amount: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    tax_rate_pct: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    tax_amount: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    total_amount: Mapped[float] = mapped_column(Float, nullable=False)
    amount_paid: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    balance_due: Mapped[float] = mapped_column(Float, nullable=False)
    subtotal_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    discount_cents: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    tax_cents: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    total_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    amount_paid_cents: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    balance_due_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="unpaid", nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    void_reason: Mapped[Optional[str]] = mapped_column(String(400), nullable=True)
    voided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    voided_by_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    created_by_role: Mapped[str] = mapped_column(String(32), nullable=False)
    updated_by_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    legacy_mongo_id: Mapped[Optional[str]] = mapped_column(String(24), unique=True, nullable=True)

    line_items: Mapped[List["InvoiceLineItemORM"]] = relationship(
        back_populates="invoice",
        cascade="all, delete-orphan",
    )
    payments: Mapped[List["PaymentORM"]] = relationship(
        back_populates="invoice",
    )


class InvoiceLineItemORM(Base):
    __tablename__ = "invoice_line_items"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("invoices.id", ondelete="CASCADE"),
        nullable=False,
    )
    description: Mapped[str] = mapped_column(String(300), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[float] = mapped_column(Float, nullable=False)
    line_total: Mapped[float] = mapped_column(Float, nullable=False)

    invoice: Mapped["InvoiceORM"] = relationship(back_populates="line_items")


class PaymentORM(TimestampMixin, Base):
    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("amount_cents > 0", name="positive_payment_cents"),
        CheckConstraint(
            "payment_method IN ('cash', 'upi', 'bank_transfer', 'card')",
            name="valid_payment_method",
        ),
        Index("ix_payments_invoice_created", "invoice_id", "created_at"),
        Index("ix_payments_patient_created", "patient_user_id", "created_at"),
        Index(
            "uq_payments_invoice_idempotency_key",
            "invoice_id",
            "idempotency_key",
            unique=True,
            sqlite_where=text("idempotency_key IS NOT NULL"),
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
        Index(
            "uq_payments_invoice_transaction_reference",
            "invoice_id",
            "transaction_reference",
            unique=True,
            sqlite_where=text("transaction_reference IS NOT NULL"),
            postgresql_where=text("transaction_reference IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    payment_number: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("invoices.id", ondelete="RESTRICT"),
        nullable=False,
    )
    invoice_number: Mapped[str] = mapped_column(String(64), nullable=False)
    patient_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    patient_name: Mapped[str] = mapped_column(String(255), nullable=False)
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="USD", nullable=False)
    payment_method: Mapped[str] = mapped_column(String(32), nullable=False)
    transaction_reference: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    payment_date: Mapped[str] = mapped_column(String(10), nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(String(400), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="completed", nullable=False)
    recorded_by_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    recorded_by_name: Mapped[str] = mapped_column(String(255), nullable=False)
    legacy_mongo_id: Mapped[Optional[str]] = mapped_column(String(24), unique=True, nullable=True)

    invoice: Mapped["InvoiceORM"] = relationship(back_populates="payments")


class ClinicSettingsORM(TimestampMixin, Base):
    __tablename__ = "clinic_settings"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    settings_key: Mapped[str] = mapped_column(String(32), unique=True, default="primary", nullable=False)
    clinic_name: Mapped[str] = mapped_column(
        String(150),
        default="AI Rehabilitation Coach Clinic",
        nullable=False,
    )
    logo_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    address: Mapped[Optional[str]] = mapped_column(String(400), nullable=True)
    phone: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    email: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    website: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    working_days: Mapped[List[str]] = mapped_column(
        JSONType,
        default=lambda: ["monday", "tuesday", "wednesday", "thursday", "friday"],
        nullable=False,
    )
    opening_time: Mapped[str] = mapped_column(String(5), default="09:00", nullable=False)
    closing_time: Mapped[str] = mapped_column(String(5), default="18:00", nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), default="UTC", nullable=False)
    default_appointment_duration_minutes: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    appointment_slot_interval_minutes: Mapped[int] = mapped_column(Integer, default=15, nullable=False)
    booking_buffer_minutes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    allow_weekend_appointments: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    invoice_prefix: Mapped[str] = mapped_column(String(12), default="INV", nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="USD", nullable=False)
    default_tax_rate_pct: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    default_payment_due_days: Mapped[int] = mapped_column(Integer, default=14, nullable=False)
    payment_instructions: Mapped[Optional[str]] = mapped_column(String(600), nullable=True)
    notify_patient_on_appointment: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_therapist_on_appointment: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_patient_on_invoice: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_patient_on_payment: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_patient_on_clinical_note: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    updated_by_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    updated_by_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)


SQL_MODELS: List[Any] = [
    UserORM,
    PatientORM,
    TherapistORM,
    ExerciseORM,
    ExerciseAssignmentORM,
    RehabilitationSessionORM,
    ProgressRecordORM,
    NotificationORM,
    NotificationPreferenceORM,
    AppointmentORM,
    InvoiceORM,
    InvoiceLineItemORM,
    PaymentORM,
    ClinicSettingsORM,
]
