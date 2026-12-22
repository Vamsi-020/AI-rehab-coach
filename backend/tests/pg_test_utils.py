"""Reusable PostgreSQL-compatible Async SQLAlchemy test harness for pytest.

Uses SQLite+aiosqlite (:memory:) with full Base.metadata schema creation (all 14 tables,
foreign keys, check constraints, and indexes) so backend services and FastAPI routes
execute real SQLAlchemy queries with zero dependency on MongoDB or external databases.
"""

import asyncio
from contextlib import asynccontextmanager, contextmanager
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from backend.app.core.security import create_access_token, hash_password
from backend.app.database.pg_base import Base
from backend.app.database.pg_connection import pg_manager
from backend.app.models.sql_models import (
    AppointmentORM,
    ClinicSettingsORM,
    ExerciseAssignmentORM,
    ExerciseORM,
    InvoiceORM,
    NotificationORM,
    NotificationPreferenceORM,
    PatientORM,
    PaymentORM,
    RehabilitationSessionORM,
    TherapistORM,
    UserORM,
)
from backend.app.schemas.appointment import parse_appointment_window
from backend.app.schemas.billing import (
    cents_to_float,
    compute_invoice_totals,
    to_cents,
    to_decimal_money,
)


class PgTestEnv:
    """Isolated async SQLite test database wired into global pg_manager."""

    def __init__(self) -> None:
        self.engine = create_async_engine(
            "sqlite+aiosqlite:///:memory:",
            future=True,
            poolclass=StaticPool,
            connect_args={"check_same_thread": False},
        )
        self.session_factory = async_sessionmaker(
            bind=self.engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )

    def run(self, coro):
        return asyncio.run(coro)

    async def init_schema(self) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    async def dispose(self) -> None:
        await self.engine.dispose()

    def seed_user(
        self,
        *,
        email: str,
        full_name: str = "Test User",
        role: str = "patient",
        password: str = "SecurePass123!",
        is_active: bool = True,
        status: str = "active",
        user_id: Optional[uuid.UUID] = None,
        password_changed_at: Optional[datetime] = None,
        created_at: Optional[datetime] = None,
    ) -> UserORM:
        uid = user_id or uuid.uuid4()
        now = created_at or datetime.now(timezone.utc)
        user = UserORM(
            id=uid,
            email=email.strip().lower(),
            full_name=full_name,
            name=full_name,
            hashed_password=hash_password(password),
            role=role,
            status=status,
            is_active=is_active,
            avatar_url=None,
            password_changed_at=password_changed_at,
            created_at=now,
            updated_at=now,
        )

        async def _op():
            async with self.session_factory() as db:
                db.add(user)
                await db.commit()
                await db.refresh(user)
                return user

        return self.run(_op())

    def seed_patient(
        self,
        *,
        user_id: uuid.UUID,
        assigned_therapist_user_id: Optional[uuid.UUID] = None,
        injury_condition: str = "Rotator Cuff Rehab",
        affected_side: str = "right",
        protocol_stage: str = "Week 1 Protocol",
        medical_notes: Optional[str] = None,
        profile_id: Optional[uuid.UUID] = None,
    ) -> PatientORM:
        now = datetime.now(timezone.utc)
        row = PatientORM(
            id=profile_id or uuid.uuid4(),
            user_id=user_id,
            assigned_therapist_user_id=assigned_therapist_user_id,
            injury_condition=injury_condition,
            affected_side=affected_side,
            protocol_stage=protocol_stage,
            baseline_rom_degrees=90.0,
            target_rom_degrees=135.0,
            medical_notes=medical_notes,
            created_at=now,
            updated_at=now,
        )

        async def _op():
            async with self.session_factory() as db:
                db.add(row)
                await db.commit()
                await db.refresh(row)
                return row

        return self.run(_op())

    def seed_therapist(
        self,
        *,
        user_id: uuid.UUID,
        license_number: str = "PT-1001",
        specialty: str = "Orthopedic & Sports Physical Therapy",
        clinic_organization: str = "AI Rehab Clinic",
        referral_code: Optional[str] = None,
        is_accepting_patients: bool = True,
        profile_id: Optional[uuid.UUID] = None,
    ) -> TherapistORM:
        now = datetime.now(timezone.utc)
        row = TherapistORM(
            id=profile_id or uuid.uuid4(),
            user_id=user_id,
            license_number=license_number,
            specialty=specialty,
            clinic_organization=clinic_organization,
            referral_code=referral_code,
            is_accepting_patients=is_accepting_patients,
            created_at=now,
            updated_at=now,
        )

        async def _op():
            async with self.session_factory() as db:
                db.add(row)
                await db.commit()
                await db.refresh(row)
                return row

        return self.run(_op())

    def seed_exercise(
        self,
        *,
        slug: str,
        name: str,
        category: str = "Shoulder & Neck",
        category_key: str = "shoulder",
        description: str = "Guided rehabilitation movement.",
        target_joint: str = "shoulder",
        difficulty: str = "gentle",
        target_angle_min: float = 0.0,
        target_angle_max: float = 120.0,
        is_active: bool = True,
        catalog_status_source: Optional[str] = None,
        exercise_id: Optional[uuid.UUID] = None,
    ) -> ExerciseORM:
        now = datetime.now(timezone.utc)
        row = ExerciseORM(
            id=exercise_id or uuid.uuid4(),
            slug=slug,
            name=name,
            category=category,
            category_key=category_key,
            description=description,
            target_joint=target_joint,
            difficulty=difficulty,
            target_angle_min=target_angle_min,
            target_angle_max=target_angle_max,
            target_hold_seconds=2.0,
            default_sets=3,
            default_reps=12,
            technique_tips=["Move smoothly"],
            safety_precautions=[],
            supported_sides=["left", "right"],
            ai_configured=True,
            catalog_status_source=catalog_status_source,
            is_active=is_active,
            created_at=now,
            updated_at=now,
        )

        async def _op():
            async with self.session_factory() as db:
                db.add(row)
                await db.commit()
                await db.refresh(row)
                return row

        return self.run(_op())

    def seed_default_exercises(self) -> List[ExerciseORM]:
        from backend.app.scripts.seed_exercises import EXERCISES

        return [
            self.seed_exercise(
                slug=ex["slug"],
                name=ex["name"],
                category=ex["category"],
                category_key=ex["category_key"],
                description=ex["description"],
                target_joint=ex["target_joint"],
                difficulty=ex["difficulty"],
                target_angle_min=ex["target_angle_min"],
                target_angle_max=ex["target_angle_max"],
                is_active=bool(ex.get("is_active", True)),
            )
            for ex in EXERCISES
        ]

    def seed_assignment(
        self,
        *,
        patient_user_id: uuid.UUID,
        therapist_user_id: uuid.UUID,
        exercise_id: uuid.UUID,
        exercise_name: str = "Shoulder Abduction (Scapular Plane)",
        exercise_slug: str = "shoulder-abduction-scapular",
        target_joint: str = "shoulder",
        affected_side: str = "right",
        prescribed_sets: int = 3,
        prescribed_reps: int = 12,
        frequency_per_week: int = 5,
        status: str = "active",
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        custom_instructions: Optional[str] = None,
        assignment_id: Optional[uuid.UUID] = None,
    ) -> ExerciseAssignmentORM:
        now = datetime.now(timezone.utc)
        row = ExerciseAssignmentORM(
            id=assignment_id or uuid.uuid4(),
            patient_user_id=patient_user_id,
            therapist_user_id=therapist_user_id,
            exercise_id=exercise_id,
            exercise_name=exercise_name,
            exercise_slug=exercise_slug,
            target_joint=target_joint,
            affected_side=affected_side,
            prescribed_sets=prescribed_sets,
            prescribed_reps=prescribed_reps,
            frequency_per_week=frequency_per_week,
            custom_instructions=custom_instructions,
            start_date=start_date or date.today(),
            end_date=end_date,
            status=status,
            created_at=now,
            updated_at=now,
        )

        async def _op():
            async with self.session_factory() as db:
                db.add(row)
                await db.commit()
                await db.refresh(row)
                return row

        return self.run(_op())

    def seed_session(
        self,
        *,
        patient_user_id: uuid.UUID,
        exercise_id: Optional[uuid.UUID] = None,
        assignment_id: Optional[uuid.UUID] = None,
        exercise_slug: str = "shoulder-abduction-scapular",
        exercise_name: str = "Shoulder Abduction (Scapular Plane)",
        sets_completed: int = 3,
        reps_completed: int = 12,
        duration_seconds: int = 120,
        average_form_accuracy_pct: Optional[float] = 90.0,
        peak_angle_degrees: Optional[float] = 120.0,
        compensation_flags: Optional[List[str]] = None,
        is_completed: bool = True,
        client_session_id: Optional[str] = None,
        notes: Optional[str] = None,
        created_at: Optional[datetime] = None,
        session_id: Optional[uuid.UUID] = None,
    ) -> RehabilitationSessionORM:
        now = created_at or datetime.now(timezone.utc)
        row = RehabilitationSessionORM(
            id=session_id or uuid.uuid4(),
            patient_user_id=patient_user_id,
            exercise_id=exercise_id,
            assignment_id=assignment_id,
            exercise_slug=exercise_slug,
            exercise_name=exercise_name,
            started_at=now,
            completed_at=now,
            duration_seconds=duration_seconds,
            sets_completed=sets_completed,
            reps_completed=reps_completed,
            average_form_accuracy_pct=average_form_accuracy_pct,
            peak_angle_degrees=peak_angle_degrees,
            max_angle_achieved=float(peak_angle_degrees or 0.0),
            min_angle_achieved=0.0,
            compensation_flags=list(compensation_flags or []),
            is_completed=is_completed,
            client_session_id=client_session_id,
            notes=notes,
            created_at=now,
            updated_at=now,
        )

        async def _op():
            async with self.session_factory() as db:
                db.add(row)
                await db.commit()
                await db.refresh(row)
                return row

        return self.run(_op())

    def seed_notification(
        self,
        *,
        recipient_user_id: uuid.UUID,
        type: str = "routine_reminder",
        category: Optional[str] = "rehabilitation",
        title: str = "Reminder",
        message: str = "Time for exercise",
        is_read: bool = False,
        event_key: Optional[str] = None,
        created_at: Optional[datetime] = None,
    ) -> NotificationORM:
        now = created_at or datetime.now(timezone.utc)
        row = NotificationORM(
            id=uuid.uuid4(),
            recipient_user_id=recipient_user_id,
            type=type,
            category=category,
            title=title,
            message=message,
            is_read=is_read,
            event_key=event_key,
            created_at=now,
            updated_at=now,
        )

        async def _op():
            async with self.session_factory() as db:
                db.add(row)
                await db.commit()
                await db.refresh(row)
                return row

        return self.run(_op())

    def seed_appointment(
        self,
        *,
        patient_user_id: uuid.UUID,
        therapist_user_id: uuid.UUID,
        created_by_user_id: uuid.UUID,
        appointment_date: str = "2026-12-28",
        start_time: str = "10:00",
        duration_minutes: int = 30,
        status: str = "scheduled",
        appointment_type: str = "rehab_session",
        reason: str = "Shoulder reassessment",
        clinical_notes: Optional[str] = None,
        timezone_name: str = "UTC",
    ) -> AppointmentORM:
        (
            appt_date,
            start_hm,
            end_hm,
            dur_min,
            tz_label,
            tz_offset,
            start_utc,
            end_utc,
        ) = parse_appointment_window(
            appointment_date,
            start_time,
            duration_minutes=duration_minutes,
            timezone_name=timezone_name,
        )
        now = datetime.now(timezone.utc)
        row = AppointmentORM(
            id=uuid.uuid4(),
            patient_user_id=patient_user_id,
            therapist_user_id=therapist_user_id,
            appointment_date=appt_date,
            start_time=start_hm,
            end_time=end_hm,
            duration_minutes=dur_min,
            timezone=tz_label,
            timezone_offset_minutes=tz_offset,
            start_at_utc=start_utc.replace(tzinfo=timezone.utc) if start_utc.tzinfo is None else start_utc,
            end_at_utc=end_utc.replace(tzinfo=timezone.utc) if end_utc.tzinfo is None else end_utc,
            appointment_type=appointment_type,
            reason=reason,
            clinical_notes=clinical_notes,
            status=status,
            created_by_user_id=created_by_user_id,
            created_by_role="admin",
            created_at=now,
            updated_at=now,
        )

        async def _op():
            async with self.session_factory() as db:
                db.add(row)
                await db.commit()
                await db.refresh(row)
                return row

        return self.run(_op())

    def seed_invoice(
        self,
        *,
        patient_user_id: uuid.UUID,
        created_by_user_id: uuid.UUID,
        patient_name: str = "Patient User",
        invoice_number: str = "INV-TEST-001",
        quantity: int = 1,
        unit_price: float = 100.0,
        discount_amount: float = 0.0,
        tax_rate_pct: float = 0.0,
        amount_paid: float = 0.0,
        status: str = "unpaid",
        invoice_date: Optional[str] = None,
        due_date: Optional[str] = None,
        currency: str = "USD",
    ) -> InvoiceORM:
        sub_c, disc_c, tax_r, tax_c, tot_c = compute_invoice_totals(
            quantity=quantity,
            unit_price=unit_price,
            discount_amount=discount_amount,
            tax_rate_pct=tax_rate_pct,
        )
        paid_c = to_cents(to_decimal_money(amount_paid))
        bal_c = max(0, tot_c - paid_c)
        now = datetime.now(timezone.utc)
        inv_date = invoice_date or date.today().isoformat()
        d_date = due_date or date.today().isoformat()

        row = InvoiceORM(
            id=uuid.uuid4(),
            invoice_number=invoice_number,
            patient_user_id=patient_user_id,
            patient_name=patient_name,
            invoice_date=inv_date,
            due_date=d_date,
            currency=currency,
            description="Physiotherapy Consultation",
            quantity=quantity,
            unit_price=unit_price,
            subtotal=cents_to_float(sub_c),
            discount_amount=cents_to_float(disc_c),
            tax_rate_pct=tax_r,
            tax_amount=cents_to_float(tax_c),
            total_amount=cents_to_float(tot_c),
            amount_paid=cents_to_float(paid_c),
            balance_due=cents_to_float(bal_c),
            subtotal_cents=sub_c,
            discount_cents=disc_c,
            tax_cents=tax_c,
            total_cents=tot_c,
            amount_paid_cents=paid_c,
            balance_due_cents=bal_c,
            status=status,
            created_by_user_id=created_by_user_id,
            created_by_role="admin",
            created_at=now,
            updated_at=now,
        )

        async def _op():
            async with self.session_factory() as db:
                db.add(row)
                await db.commit()
                await db.refresh(row)
                return row

        return self.run(_op())

    def all_rows(self, model) -> list:
        async def _op():
            async with self.session_factory() as db:
                return (await db.execute(select(model))).scalars().all()

        return self.run(_op())


def make_auth_headers(user: UserORM) -> Dict[str, str]:
    token = create_access_token(
        subject=str(user.id),
        extra_claims={"role": user.role, "email": user.email},
    )
    return {"Authorization": f"Bearer {token}"}


@contextmanager
def use_pg_test_db():
    """Bind an isolated in-memory SQLite AsyncSession DB to pg_manager for tests."""
    env = PgTestEnv()
    env.run(env.init_schema())

    orig_engine = pg_manager.engine
    orig_factory = pg_manager.session_factory
    orig_connected = pg_manager.is_connected

    pg_manager.engine = env.engine
    pg_manager.session_factory = env.session_factory
    pg_manager.is_connected = True

    try:
        yield env
    finally:
        pg_manager.engine = orig_engine
        pg_manager.session_factory = orig_factory
        pg_manager.is_connected = orig_connected
        env.run(env.dispose())


@asynccontextmanager
async def async_pg_test_db():
    """Async context manager version of use_pg_test_db for @pytest.mark.anyio tests."""
    env = PgTestEnv()
    await env.init_schema()

    orig_engine = pg_manager.engine
    orig_factory = pg_manager.session_factory
    orig_connected = pg_manager.is_connected

    pg_manager.engine = env.engine
    pg_manager.session_factory = env.session_factory
    pg_manager.is_connected = True

    try:
        yield env
    finally:
        pg_manager.engine = orig_engine
        pg_manager.session_factory = orig_factory
        pg_manager.is_connected = orig_connected
        await env.dispose()
