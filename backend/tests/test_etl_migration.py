"""Tests for Phase E MongoDB -> PostgreSQL ETL, idempotency, FK integrity, and runtime Mongo isolation."""

from datetime import datetime, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
from bson import ObjectId
import pytest
from sqlalchemy import inspect, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.app.core.security import hash_password, verify_password
from backend.app.database.collections import Collections
from backend.app.models.sql_models import ExerciseAssignmentORM, ExerciseORM, UserORM
from backend.app.scripts.migrate_mongo_to_postgres import migrate_from_source

_REPO_ROOT = Path(__file__).resolve().parents[2]
_ALEMBIC_INI = _REPO_ROOT / "backend" / "alembic.ini"


def _make_alembic_config(sqlite_path: Path) -> Config:
    cfg = Config(str(_ALEMBIC_INI))
    db_url = f"sqlite:///{sqlite_path.as_posix()}"
    cfg.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))
    return cfg


@pytest.mark.anyio
async def test_etl_preserves_ids_relationships_passwords_and_is_idempotent(tmp_path):
    db_file = tmp_path / "etl_test.db"
    cfg = _make_alembic_config(db_file)
    command.upgrade(cfg, "head")
    # Safe repeatable Alembic upgrade check
    command.upgrade(cfg, "head")

    u_admin_id = ObjectId()
    u_pt_id = ObjectId()
    u_pat_id = ObjectId()
    pat_prof_id = ObjectId()
    ther_prof_id = ObjectId()
    ex_id = ObjectId()
    asgn_id = ObjectId()
    sess_id = ObjectId()
    notif_id = ObjectId()
    appt_id = ObjectId()
    inv_id = ObjectId()
    pay_id = ObjectId()

    now = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
    pw_hash = hash_password("PatientPass123!")

    source_docs = {
        Collections.USERS: [
            {
                "_id": u_admin_id,
                "email": "admin@clinic.org",
                "full_name": "Clinic Admin",
                "hashed_password": hash_password("AdminPass123!"),
                "role": "admin",
                "status": "active",
                "is_active": True,
                "created_at": now,
                "updated_at": now,
            },
            {
                "_id": u_pt_id,
                "email": "pt@clinic.org",
                "full_name": "Dr. Physio",
                "hashed_password": hash_password("PhysioPass123!"),
                "role": "physiotherapist",
                "status": "active",
                "is_active": True,
                "created_at": now,
                "updated_at": now,
            },
            {
                "_id": u_pat_id,
                "email": "patient@clinic.org",
                "full_name": "Alice Patient",
                "hashed_password": pw_hash,
                "role": "patient",
                "status": "active",
                "is_active": True,
                "created_at": now,
                "updated_at": now,
            },
        ],
        Collections.PATIENTS: [
            {
                "_id": pat_prof_id,
                "user_id": u_pat_id,
                "assigned_therapist_id": u_pt_id,
                "injury_condition": "Rotator Cuff",
                "affected_side": "right",
                "protocol_stage": "Phase 1",
                "baseline_rom_degrees": 75.0,
                "target_rom_degrees": 135.0,
                "created_at": now,
                "updated_at": now,
            }
        ],
        Collections.THERAPISTS: [
            {
                "_id": ther_prof_id,
                "user_id": u_pt_id,
                "license_number": "PT-9988",
                "specialty": "Orthopedics",
                "clinic_organization": "Motion Clinic",
                "is_accepting_patients": True,
                "created_at": now,
                "updated_at": now,
            }
        ],
        Collections.EXERCISES: [
            {
                "_id": ex_id,
                "slug": "shoulder-abduction-scapular",
                "name": "Shoulder Abduction (Scapular Plane)",
                "category": "Shoulder & Neck",
                "category_key": "shoulder",
                "description": "Scapular plane elevation.",
                "target_joint": "shoulder",
                "difficulty": "gentle",
                "target_angle_min": 0.0,
                "target_angle_max": 120.0,
                "target_hold_seconds": 2.0,
                "default_sets": 3,
                "default_reps": 12,
                "technique_tips": ["Thumbs up"],
                "catalog_status_source": "manual",
                "is_active": True,
                "updated_at": now,  # no created_at, matching live Atlas docs
            }
        ],
        Collections.EXERCISE_ASSIGNMENTS: [
            {
                "_id": asgn_id,
                "patient_id": pat_prof_id,  # Patient profile _id, matching live Atlas docs
                "therapist_id": u_pt_id,
                "exercise_id": ex_id,
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "exercise_slug": "shoulder-abduction-scapular",
                "target_joint": "shoulder",
                "prescribed_sets": 3,
                "prescribed_reps": 12,
                "frequency_per_week": 5,
                "start_date": "2026-12-01",
                "status": "active",
                "created_at": now,
                "updated_at": now,
            }
        ],
        Collections.REHABILITATION_SESSIONS: [
            {
                "_id": sess_id,
                "patient_id": str(u_pat_id),  # string ObjectId, matching live Atlas docs
                "exercise_id": str(ex_id),
                "exercise_slug": "shoulder-abduction-scapular",
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "assignment_id": str(asgn_id),
                "sets_completed": 3,
                "reps_completed": 12,
                "duration_seconds": 140,
                "average_form_accuracy_pct": 92.0,
                "peak_angle_degrees": None,
                "compensation_flags": [],
                "client_session_id": "offline-sync-1",
                "created_at": now,
                "updated_at": now,
            }
        ],
        Collections.PROGRESS_RECORDS: [],
        Collections.NOTIFICATIONS: [
            {
                "_id": notif_id,
                "recipient_user_id": u_pat_id,
                "type": "milestone_unlocked",
                "category": None,  # nullable in Mongo Atlas docs
                "title": "Milestone",
                "message": "Completed first set",
                "is_read": False,
                "created_at": now,
                "updated_at": now,
            }
        ],
        Collections.NOTIFICATION_PREFERENCES: [],
        Collections.APPOINTMENTS: [
            {
                "_id": appt_id,
                "patient_id": u_pat_id,
                "patient_user_id": u_pat_id,
                "therapist_user_id": u_pt_id,
                "therapist_profile_id": ther_prof_id,
                "appointment_date": "2026-12-22",
                "start_time": "10:00",
                "end_time": "10:30",
                "duration_minutes": 30,
                "timezone": "UTC",
                "timezone_offset_minutes": 0,
                "start_at_utc": now,
                "end_at_utc": now,
                "appointment_type": "rehab_session",
                "reason": "Checkup",
                "status": "scheduled",
                "created_by_user_id": u_admin_id,
                "created_by_role": "admin",
                "created_at": now,
                "updated_at": now,
            }
        ],
        Collections.INVOICES: [
            {
                "_id": inv_id,
                "invoice_number": "INV-202612-001",
                "patient_id": u_pat_id,
                "patient_user_id": u_pat_id,
                "patient_name": "Alice Patient",
                "invoice_date": "2026-12-18",
                "due_date": "2026-12-25",
                "currency": "USD",
                "description": "Rehab Session",
                "quantity": 1,
                "unit_price": 100.0,
                "discount_amount": 0.0,
                "tax_rate_pct": 0.0,
                "amount_paid": 50.0,
                "status": "partial",
                "created_by_user_id": u_admin_id,
                "created_by_role": "admin",
                "created_at": now,
                "updated_at": now,
            }
        ],
        Collections.PAYMENTS: [
            {
                "_id": pay_id,
                "payment_number": "PAY-202612-001",
                "invoice_id": inv_id,
                "invoice_number": "INV-202612-001",
                "patient_user_id": u_pat_id,
                "patient_name": "Alice Patient",
                "amount": 50.0,
                "amount_cents": 5000,
                "currency": "USD",
                "payment_method": "card",
                "payment_date": "2026-12-18",
                "status": "completed",
                "recorded_by_user_id": u_admin_id,
                "recorded_by_name": "Clinic Admin",
                "created_at": now,
                "updated_at": now,
            }
        ],
        Collections.CLINIC_SETTINGS: [
            {
                "_id": ObjectId(),
                "settings_key": "primary",
                "clinic_name": "AI Rehab Clinic",
                "created_at": now,
                "updated_at": now,
            }
        ],
    }

    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", future=True)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    try:
        async with engine.connect() as conn:
            tbl_names = await conn.run_sync(lambda c: inspect(c).get_table_names())
        assert len(tbl_names) >= 14

        # First ETL run
        async with session_factory() as db:
            report1 = await migrate_from_source(source_docs, db, dry_run=False)
            await db.commit()

        assert report1.total_errors == 0
        assert report1.total_orphans == 0
        assert report1.dest_counts[Collections.USERS] == 3
        assert report1.dest_counts[Collections.EXERCISE_ASSIGNMENTS] == 1
        assert report1.dest_counts[Collections.REHABILITATION_SESSIONS] == 1
        assert report1.dest_counts[Collections.NOTIFICATIONS] == 1
        assert report1.dest_counts[Collections.APPOINTMENTS] == 1
        assert report1.dest_counts[Collections.INVOICES] == 1
        assert report1.dest_counts[Collections.PAYMENTS] == 1
        assert report1.dest_counts[Collections.CLINIC_SETTINGS] == 1

        # Verify password hashes, legacy_mongo_id preservation, and assignment patient_user_id resolution
        async with session_factory() as db:
            pat_user = (await db.execute(select(UserORM).where(UserORM.email == "patient@clinic.org"))).scalar_one()
            assert verify_password("PatientPass123!", pat_user.hashed_password)
            assert pat_user.legacy_mongo_id == str(u_pat_id)

            asgn = (await db.execute(select(ExerciseAssignmentORM))).scalar_one()
            assert asgn.patient_user_id == pat_user.id
            ex = (await db.execute(select(ExerciseORM))).scalar_one()
            assert ex.is_active is True

        # Second ETL run must be completely idempotent (0 inserted, all matched_existing)
        async with session_factory() as db:
            report2 = await migrate_from_source(source_docs, db, dry_run=False)
            await db.commit()

        assert report2.total_errors == 0
        assert report2.total_orphans == 0
        assert sum(st.inserted for st in report2.tables.values()) == 0
        assert report2.tables[Collections.USERS].matched_existing == 3
        assert report2.dest_counts[Collections.USERS] == 3
    finally:
        await engine.dispose()


def test_runtime_services_and_routes_have_no_mongodb_dependencies():
    targets = [
        _REPO_ROOT / "backend" / "app" / "factory.py",
        _REPO_ROOT / "backend" / "app" / "core" / "dependencies.py",
        *(_REPO_ROOT / "backend" / "app" / "services").glob("*.py"),
        *(_REPO_ROOT / "backend" / "app" / "routes").glob("*.py"),
    ]
    forbidden = ("db_manager", "motor", "pymongo", "from bson", "import bson")
    offenders = []
    for file_path in targets:
        text = file_path.read_text(encoding="utf-8")
        for token in forbidden:
            if token in text:
                offenders.append(f"{file_path.name}: {token}")
    assert offenders == []


def test_frontend_bundle_never_contains_db_or_supabase_secrets():
    dist_dir = _REPO_ROOT / "frontend" / "dist"
    assert dist_dir.is_dir(), "Run frontend build before checking secret isolation"
    forbidden = ("SUPABASE_SERVICE_ROLE", "MONGODB_URI", "postgresql+psycopg://", "postgresql://postgres.")
    for asset in dist_dir.rglob("*.js"):
        content = asset.read_text(encoding="utf-8", errors="ignore")
        for token in forbidden:
            assert token not in content, f"Secret token {token} found in built asset {asset.name}"
