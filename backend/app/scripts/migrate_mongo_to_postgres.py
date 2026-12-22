"""Safe, repeatable, non-destructive MongoDB Atlas -> PostgreSQL ETL & verification script.

Usage (from project root):
  .\\backend\\venv\\Scripts\\python.exe -m backend.app.scripts.migrate_mongo_to_postgres --dry-run
  .\\backend\\venv\\Scripts\\python.exe -m backend.app.scripts.migrate_mongo_to_postgres
  .\\backend\\venv\\Scripts\\python.exe -m backend.app.scripts.migrate_mongo_to_postgres --verify-only

Security & safety guarantees:
- Read-only on MongoDB Atlas (never writes, updates, drops, or creates indexes on source collections).
- Never drops, truncates, or overwrites existing PostgreSQL tables or non-legacy records.
- Idempotent across repeated executions (matches by legacy_mongo_id and natural unique keys).
- Never prints database URIs, passwords, hashed_password values, or PII.
"""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
import sys
from typing import Any, Dict, List, Optional, Tuple
import uuid

import motor.motor_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import settings
from backend.app.database.collections import Collections
from backend.app.database.connection import _extract_safe_host, sanitize_connection_error
from backend.app.database.pg_connection import extract_safe_pg_target, pg_manager, sanitize_postgres_error
from backend.app.models.sql_models import (
    AppointmentORM,
    ClinicSettingsORM,
    ExerciseAssignmentORM,
    ExerciseORM,
    InvoiceLineItemORM,
    InvoiceORM,
    NotificationORM,
    NotificationPreferenceORM,
    PatientORM,
    PaymentORM,
    ProgressRecordORM,
    RehabilitationSessionORM,
    TherapistORM,
    UserORM,
)
from backend.app.schemas.billing import compute_invoice_totals, to_cents, to_decimal_money

_ETL_UUID_NAMESPACE = uuid.UUID("a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d")


def deterministic_uuid(collection: str, legacy_id: Any) -> uuid.UUID:
    """Generate a deterministic UUIDv5 from a collection name and Mongo ObjectId/string."""
    return uuid.uuid5(_ETL_UUID_NAMESPACE, f"{collection}:{str(legacy_id)}")


def _legacy_str(val: Any) -> Optional[str]:
    if val is None:
        return None
    text = str(val).strip()
    return text[:24] if len(text) == 24 else None


def _utc_dt(val: Any, fallback: Optional[datetime] = None) -> datetime:
    if isinstance(val, datetime):
        return val if val.tzinfo is not None else val.replace(tzinfo=timezone.utc)
    if isinstance(val, str) and val.strip():
        try:
            parsed = datetime.fromisoformat(val.strip().replace("Z", "+00:00"))
            return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return fallback or datetime.now(timezone.utc)


def _optional_utc_dt(val: Any) -> Optional[datetime]:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val if val.tzinfo is not None else val.replace(tzinfo=timezone.utc)
    if isinstance(val, str) and val.strip():
        try:
            parsed = datetime.fromisoformat(val.strip().replace("Z", "+00:00"))
            return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def _parse_date(val: Any, fallback: Optional[date] = None) -> Optional[date]:
    if val is None:
        return fallback
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if isinstance(val, str) and val.strip():
        raw = val.strip()[:10]
        try:
            return date.fromisoformat(raw)
        except ValueError:
            return fallback
    return fallback


@dataclass
class TableMigrationStats:
    source_count: int = 0
    inserted: int = 0
    matched_existing: int = 0
    skipped: int = 0
    errors: List[str] = field(default_factory=list)


@dataclass
class MigrationReport:
    dry_run: bool = False
    verify_only: bool = False
    tables: Dict[str, TableMigrationStats] = field(default_factory=dict)
    dest_counts: Dict[str, int] = field(default_factory=dict)
    orphan_checks: Dict[str, int] = field(default_factory=dict)
    fatal_errors: List[str] = field(default_factory=list)

    def stats_for(self, name: str) -> TableMigrationStats:
        if name not in self.tables:
            self.tables[name] = TableMigrationStats()
        return self.tables[name]

    @property
    def total_errors(self) -> int:
        return len(self.fatal_errors) + sum(len(t.errors) for t in self.tables.values())

    @property
    def total_orphans(self) -> int:
        return sum(self.orphan_checks.values())


class MongoSourceReader:
    """Strictly read-only MongoDB Atlas reader (never invokes init_indexes or write operations)."""

    def __init__(self, mongo_uri: str, db_name: str, timeout_ms: int = 10000) -> None:
        self._mongo_uri = mongo_uri
        self._db_name = db_name
        self._timeout_ms = timeout_ms
        self._client: Optional[motor.motor_asyncio.AsyncIOMotorClient] = None
        self._db = None

    async def __aenter__(self) -> "MongoSourceReader":
        safe_host = _extract_safe_host(self._mongo_uri)
        print(f"Connecting read-only to MongoDB Atlas '{self._db_name}' (host: {safe_host})...")
        try:
            self._client = motor.motor_asyncio.AsyncIOMotorClient(
                self._mongo_uri,
                serverSelectionTimeoutMS=self._timeout_ms,
                connectTimeoutMS=self._timeout_ms,
            )
            await self._client.admin.command("ping")
            self._db = self._client[self._db_name]
        except Exception as exc:
            raise RuntimeError(f"MongoDB Atlas read-only connection failed: {sanitize_connection_error(exc)}") from exc
        return self

    async def __aexit__(self, *_args: Any) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None
            self._db = None

    async def fetch_all(self, collection_name: str) -> List[Dict[str, Any]]:
        assert self._db is not None
        return await self._db[collection_name].find().to_list(length=None)

    async def count(self, collection_name: str) -> int:
        assert self._db is not None
        return int(await self._db[collection_name].count_documents({}))


def _resolve_user_ref(
    raw_ref: Any,
    *,
    user_map: Dict[str, uuid.UUID],
    profile_to_user_map: Optional[Dict[str, uuid.UUID]] = None,
) -> Optional[uuid.UUID]:
    if raw_ref is None:
        return None
    key = str(raw_ref).strip()
    if not key:
        return None
    if profile_to_user_map and key in profile_to_user_map:
        return profile_to_user_map[key]
    return user_map.get(key)


async def migrate_from_source(
    source_docs: Dict[str, List[Dict[str, Any]]],
    db: Optional[AsyncSession],
    *,
    dry_run: bool = False,
) -> MigrationReport:
    """Transform and idempotently load MongoDB documents into PostgreSQL via AsyncSession."""
    report = MigrationReport(dry_run=dry_run)

    user_map: Dict[str, uuid.UUID] = {}
    patient_profile_map: Dict[str, uuid.UUID] = {}
    patient_profile_to_user: Dict[str, uuid.UUID] = {}
    therapist_profile_map: Dict[str, uuid.UUID] = {}
    therapist_profile_to_user: Dict[str, uuid.UUID] = {}
    exercise_id_map: Dict[str, uuid.UUID] = {}
    exercise_slug_map: Dict[str, uuid.UUID] = {}
    assignment_id_map: Dict[str, uuid.UUID] = {}
    invoice_id_map: Dict[str, uuid.UUID] = {}

    # Preload any existing PostgreSQL lookup rows when running live
    if db is not None and not dry_run:
        for row in (await db.execute(select(UserORM))).scalars().all():
            if row.legacy_mongo_id:
                user_map[row.legacy_mongo_id] = row.id
        for row in (await db.execute(select(PatientORM))).scalars().all():
            if row.legacy_mongo_id:
                patient_profile_map[row.legacy_mongo_id] = row.id
                patient_profile_to_user[row.legacy_mongo_id] = row.user_id
        for row in (await db.execute(select(TherapistORM))).scalars().all():
            if row.legacy_mongo_id:
                therapist_profile_map[row.legacy_mongo_id] = row.id
                therapist_profile_to_user[row.legacy_mongo_id] = row.user_id
        for row in (await db.execute(select(ExerciseORM))).scalars().all():
            if row.legacy_mongo_id:
                exercise_id_map[row.legacy_mongo_id] = row.id
            if row.slug:
                exercise_slug_map[row.slug] = row.id
        for row in (await db.execute(select(ExerciseAssignmentORM))).scalars().all():
            if row.legacy_mongo_id:
                assignment_id_map[row.legacy_mongo_id] = row.id
        for row in (await db.execute(select(InvoiceORM))).scalars().all():
            if row.legacy_mongo_id:
                invoice_id_map[row.legacy_mongo_id] = row.id

    # 1. Users
    users_docs = source_docs.get(Collections.USERS, [])
    st_users = report.stats_for(Collections.USERS)
    st_users.source_count = len(users_docs)
    for doc in users_docs:
        legacy_id = _legacy_str(doc.get("_id"))
        raw_id = str(doc.get("_id"))
        email = str(doc.get("email") or "").strip().lower()
        hashed_pw = str(doc.get("hashed_password") or "")
        if not email or not hashed_pw:
            st_users.skipped += 1
            st_users.errors.append(f"user {raw_id}: missing email or hashed_password")
            continue

        existing = None
        if db is not None and not dry_run:
            if legacy_id:
                existing = (await db.execute(select(UserORM).where(UserORM.legacy_mongo_id == legacy_id))).scalar_one_or_none()
            if existing is None:
                existing = (await db.execute(select(UserORM).where(func.lower(UserORM.email) == email))).scalar_one_or_none()
                if existing is not None and legacy_id and not existing.legacy_mongo_id:
                    existing.legacy_mongo_id = legacy_id

        if existing is not None:
            user_map[raw_id] = existing.id
            st_users.matched_existing += 1
            continue

        uid = deterministic_uuid(Collections.USERS, raw_id)
        user_map[raw_id] = uid
        if not dry_run and db is not None:
            created = _utc_dt(doc.get("created_at"))
            updated = _utc_dt(doc.get("updated_at"), fallback=created)
            full_name = str(doc.get("full_name") or doc.get("name") or "User").strip()
            db.add(
                UserORM(
                    id=uid,
                    email=email,
                    full_name=full_name,
                    name=str(doc.get("name") or full_name).strip(),
                    hashed_password=hashed_pw,
                    role=str(doc.get("role") or "patient").strip().lower(),
                    status=str(doc.get("status") or ("active" if doc.get("is_active", True) else "inactive")).strip().lower(),
                    is_active=bool(doc.get("is_active", True)),
                    avatar_url=doc.get("avatar_url"),
                    password_changed_at=_optional_utc_dt(doc.get("password_changed_at")),
                    legacy_mongo_id=legacy_id,
                    created_at=created,
                    updated_at=updated,
                )
            )
            await db.flush()
        st_users.inserted += 1

    # 2. Patients
    patient_docs = source_docs.get(Collections.PATIENTS, [])
    st_patients = report.stats_for(Collections.PATIENTS)
    st_patients.source_count = len(patient_docs)
    for doc in patient_docs:
        raw_id = str(doc.get("_id"))
        legacy_id = _legacy_str(doc.get("_id"))
        uid = _resolve_user_ref(doc.get("user_id"), user_map=user_map)
        if uid is None:
            st_patients.skipped += 1
            st_patients.errors.append(f"patient {raw_id}: user_id not found in users")
            continue

        therapist_uid = _resolve_user_ref(doc.get("assigned_therapist_id"), user_map=user_map)
        existing = None
        if db is not None and not dry_run:
            if legacy_id:
                existing = (await db.execute(select(PatientORM).where(PatientORM.legacy_mongo_id == legacy_id))).scalar_one_or_none()
            if existing is None:
                existing = (await db.execute(select(PatientORM).where(PatientORM.user_id == uid))).scalar_one_or_none()
                if existing is not None and legacy_id and not existing.legacy_mongo_id:
                    existing.legacy_mongo_id = legacy_id

        if existing is not None:
            patient_profile_map[raw_id] = existing.id
            patient_profile_to_user[raw_id] = existing.user_id
            st_patients.matched_existing += 1
            continue

        pid = deterministic_uuid(Collections.PATIENTS, raw_id)
        patient_profile_map[raw_id] = pid
        patient_profile_to_user[raw_id] = uid
        if not dry_run and db is not None:
            created = _utc_dt(doc.get("created_at"))
            updated = _utc_dt(doc.get("updated_at"), fallback=created)
            db.add(
                PatientORM(
                    id=pid,
                    user_id=uid,
                    assigned_therapist_user_id=therapist_uid,
                    injury_condition=str(doc.get("injury_condition") or "General Rehabilitation"),
                    affected_side=str(doc.get("affected_side") or "right").strip().lower(),
                    protocol_stage=str(doc.get("protocol_stage") or "Week 1 Protocol"),
                    surgery_date=_parse_date(doc.get("surgery_date")),
                    baseline_rom_degrees=float(doc.get("baseline_rom_degrees") or 90.0),
                    target_rom_degrees=float(doc.get("target_rom_degrees") or 135.0),
                    medical_notes=doc.get("medical_notes"),
                    legacy_mongo_id=legacy_id,
                    created_at=created,
                    updated_at=updated,
                )
            )
            await db.flush()
        st_patients.inserted += 1

    # 3. Therapists
    therapist_docs = source_docs.get(Collections.THERAPISTS, [])
    st_therapists = report.stats_for(Collections.THERAPISTS)
    st_therapists.source_count = len(therapist_docs)
    for doc in therapist_docs:
        raw_id = str(doc.get("_id"))
        legacy_id = _legacy_str(doc.get("_id"))
        uid = _resolve_user_ref(doc.get("user_id"), user_map=user_map)
        if uid is None:
            st_therapists.skipped += 1
            st_therapists.errors.append(f"therapist {raw_id}: user_id not found in users")
            continue

        existing = None
        if db is not None and not dry_run:
            if legacy_id:
                existing = (await db.execute(select(TherapistORM).where(TherapistORM.legacy_mongo_id == legacy_id))).scalar_one_or_none()
            if existing is None:
                existing = (await db.execute(select(TherapistORM).where(TherapistORM.user_id == uid))).scalar_one_or_none()
                if existing is not None and legacy_id and not existing.legacy_mongo_id:
                    existing.legacy_mongo_id = legacy_id

        if existing is not None:
            therapist_profile_map[raw_id] = existing.id
            therapist_profile_to_user[raw_id] = existing.user_id
            st_therapists.matched_existing += 1
            continue

        tid = deterministic_uuid(Collections.THERAPISTS, raw_id)
        therapist_profile_map[raw_id] = tid
        therapist_profile_to_user[raw_id] = uid
        if not dry_run and db is not None:
            created = _utc_dt(doc.get("created_at"))
            updated = _utc_dt(doc.get("updated_at"), fallback=created)
            db.add(
                TherapistORM(
                    id=tid,
                    user_id=uid,
                    license_number=str(doc.get("license_number") or "PT-LICENSE"),
                    specialty=str(doc.get("specialty") or "Orthopedic & Sports Physical Therapy"),
                    clinic_organization=str(doc.get("clinic_organization") or "AI Rehabilitation Coach Clinic"),
                    contact_phone=doc.get("contact_phone"),
                    is_accepting_patients=bool(doc.get("is_accepting_patients", True)),
                    legacy_mongo_id=legacy_id,
                    created_at=created,
                    updated_at=updated,
                )
            )
            await db.flush()
        st_therapists.inserted += 1

    # 4. Exercises
    exercise_docs = source_docs.get(Collections.EXERCISES, [])
    st_ex = report.stats_for(Collections.EXERCISES)
    st_ex.source_count = len(exercise_docs)
    for doc in exercise_docs:
        raw_id = str(doc.get("_id"))
        legacy_id = _legacy_str(doc.get("_id"))
        slug = str(doc.get("slug") or "").strip()
        name = str(doc.get("name") or "").strip()
        if not slug or not name:
            st_ex.skipped += 1
            st_ex.errors.append(f"exercise {raw_id}: missing slug or name")
            continue

        existing = None
        if db is not None and not dry_run:
            if legacy_id:
                existing = (await db.execute(select(ExerciseORM).where(ExerciseORM.legacy_mongo_id == legacy_id))).scalar_one_or_none()
            if existing is None:
                existing = (await db.execute(select(ExerciseORM).where(ExerciseORM.slug == slug))).scalar_one_or_none()
                if existing is not None and legacy_id and not existing.legacy_mongo_id:
                    existing.legacy_mongo_id = legacy_id

        if existing is not None:
            exercise_id_map[raw_id] = existing.id
            exercise_slug_map[slug] = existing.id
            st_ex.matched_existing += 1
            continue

        eid = deterministic_uuid(Collections.EXERCISES, raw_id)
        exercise_id_map[raw_id] = eid
        exercise_slug_map[slug] = eid
        if not dry_run and db is not None:
            updated = _utc_dt(doc.get("updated_at"))
            created = _utc_dt(doc.get("created_at"), fallback=updated)
            db.add(
                ExerciseORM(
                    id=eid,
                    slug=slug,
                    name=name,
                    category=str(doc.get("category") or "Shoulder & Neck"),
                    category_key=str(doc.get("category_key") or "shoulder"),
                    description=str(doc.get("description") or ""),
                    target_joint=str(doc.get("target_joint") or "shoulder"),
                    difficulty=str(doc.get("difficulty") or "gentle"),
                    target_angle_min=float(doc.get("target_angle_min") or 0.0),
                    target_angle_max=float(doc.get("target_angle_max") or 90.0),
                    target_hold_seconds=float(doc.get("target_hold_seconds") or 2.0),
                    default_sets=int(doc.get("default_sets") or 3),
                    default_reps=int(doc.get("default_reps") or 10),
                    technique_tips=list(doc.get("technique_tips") or []),
                    safety_precautions=list(doc.get("safety_precautions") or []),
                    supported_sides=list(doc.get("supported_sides") or ["left", "right"]),
                    media_url=doc.get("media_url"),
                    ai_configured=bool(doc.get("ai_configured", False)),
                    catalog_status_source=doc.get("catalog_status_source"),
                    is_active=bool(doc.get("is_active", True)),
                    legacy_mongo_id=legacy_id,
                    created_at=created,
                    updated_at=updated,
                )
            )
            await db.flush()
        st_ex.inserted += 1

    # 5. Exercise Assignments
    # NOTE: MongoDB Atlas exercise_assignments.patient_id stores Patient profile _id;
    # resolve via patient_profile_to_user first with fallback to user_map.
    assign_docs = source_docs.get(Collections.EXERCISE_ASSIGNMENTS, [])
    st_assign = report.stats_for(Collections.EXERCISE_ASSIGNMENTS)
    st_assign.source_count = len(assign_docs)
    for doc in assign_docs:
        raw_id = str(doc.get("_id"))
        legacy_id = _legacy_str(doc.get("_id"))
        patient_uid = _resolve_user_ref(
            doc.get("patient_id") or doc.get("patient_user_id"),
            user_map=user_map,
            profile_to_user_map=patient_profile_to_user,
        )
        therapist_uid = _resolve_user_ref(
            doc.get("therapist_id") or doc.get("therapist_user_id"),
            user_map=user_map,
            profile_to_user_map=therapist_profile_to_user,
        )
        ex_uuid = exercise_id_map.get(str(doc.get("exercise_id"))) or exercise_slug_map.get(
            str(doc.get("exercise_slug") or "").strip()
        )
        if patient_uid is None or therapist_uid is None or ex_uuid is None:
            st_assign.skipped += 1
            st_assign.errors.append(
                f"assignment {raw_id}: unresolved fk (patient={patient_uid is not None}, therapist={therapist_uid is not None}, exercise={ex_uuid is not None})"
            )
            continue

        existing = None
        if db is not None and not dry_run and legacy_id:
            existing = (await db.execute(select(ExerciseAssignmentORM).where(ExerciseAssignmentORM.legacy_mongo_id == legacy_id))).scalar_one_or_none()
        if existing is not None:
            assignment_id_map[raw_id] = existing.id
            st_assign.matched_existing += 1
            continue

        aid = deterministic_uuid(Collections.EXERCISE_ASSIGNMENTS, raw_id)
        assignment_id_map[raw_id] = aid
        if not dry_run and db is not None:
            created = _utc_dt(doc.get("created_at"))
            updated = _utc_dt(doc.get("updated_at"), fallback=created)
            s_date = _parse_date(doc.get("start_date"), fallback=created.date()) or created.date()
            e_date = _parse_date(doc.get("end_date"))
            if e_date is not None and e_date < s_date:
                e_date = None
            db.add(
                ExerciseAssignmentORM(
                    id=aid,
                    patient_user_id=patient_uid,
                    therapist_user_id=therapist_uid,
                    exercise_id=ex_uuid,
                    exercise_name=doc.get("exercise_name"),
                    exercise_slug=doc.get("exercise_slug"),
                    target_joint=doc.get("target_joint"),
                    affected_side=doc.get("affected_side"),
                    prescribed_sets=int(doc.get("prescribed_sets") or 3),
                    prescribed_reps=int(doc.get("prescribed_reps") or 10),
                    frequency_per_week=int(doc.get("frequency_per_week") or 5),
                    target_rom_degrees=doc.get("target_rom_degrees"),
                    custom_instructions=doc.get("custom_instructions"),
                    start_date=s_date,
                    end_date=e_date,
                    status=str(doc.get("status") or "active").strip().lower(),
                    legacy_mongo_id=legacy_id,
                    created_at=created,
                    updated_at=updated,
                )
            )
            await db.flush()
        st_assign.inserted += 1

    # 6. Rehabilitation Sessions
    sess_docs = source_docs.get(Collections.REHABILITATION_SESSIONS, [])
    st_sess = report.stats_for(Collections.REHABILITATION_SESSIONS)
    st_sess.source_count = len(sess_docs)
    for doc in sess_docs:
        raw_id = str(doc.get("_id"))
        legacy_id = _legacy_str(doc.get("_id"))
        patient_uid = _resolve_user_ref(
            doc.get("patient_user_id") or doc.get("patient_id"),
            user_map=user_map,
            profile_to_user_map=patient_profile_to_user,
        )
        if patient_uid is None:
            st_sess.skipped += 1
            st_sess.errors.append(f"session {raw_id}: unresolved patient_user_id")
            continue

        ex_uuid = exercise_id_map.get(str(doc.get("exercise_id"))) or exercise_slug_map.get(
            str(doc.get("exercise_slug") or "").strip()
        )
        asgn_uuid = assignment_id_map.get(str(doc.get("assignment_id"))) if doc.get("assignment_id") else None
        client_sid = doc.get("client_session_id")
        if client_sid is not None:
            client_sid = str(client_sid).strip() or None

        existing = None
        if db is not None and not dry_run:
            if legacy_id:
                existing = (await db.execute(select(RehabilitationSessionORM).where(RehabilitationSessionORM.legacy_mongo_id == legacy_id))).scalar_one_or_none()
            if existing is None and client_sid:
                existing = (
                    await db.execute(
                        select(RehabilitationSessionORM).where(
                            RehabilitationSessionORM.patient_user_id == patient_uid,
                            RehabilitationSessionORM.client_session_id == client_sid,
                        )
                    )
                ).scalar_one_or_none()
                if existing is not None and legacy_id and not existing.legacy_mongo_id:
                    existing.legacy_mongo_id = legacy_id
        if existing is not None:
            st_sess.matched_existing += 1
            continue

        sid = deterministic_uuid(Collections.REHABILITATION_SESSIONS, raw_id)
        if not dry_run and db is not None:
            created = _utc_dt(doc.get("created_at"))
            updated = _utc_dt(doc.get("updated_at"), fallback=created)
            started_at = _utc_dt(doc.get("started_at"), fallback=created)
            completed_at = _optional_utc_dt(doc.get("completed_at")) or created
            peak_val = doc.get("peak_angle_degrees")
            max_achieved = doc.get("max_angle_achieved")
            db.add(
                RehabilitationSessionORM(
                    id=sid,
                    patient_user_id=patient_uid,
                    exercise_id=ex_uuid,
                    assignment_id=asgn_uuid,
                    exercise_slug=doc.get("exercise_slug"),
                    exercise_name=str(doc.get("exercise_name") or ""),
                    started_at=started_at,
                    completed_at=completed_at,
                    duration_seconds=int(doc.get("duration_seconds") or 0),
                    sets_completed=int(doc.get("sets_completed") or 0),
                    reps_completed=int(doc.get("reps_completed") or 0),
                    average_form_accuracy_pct=doc.get("average_form_accuracy_pct"),
                    peak_angle_degrees=peak_val,
                    max_angle_achieved=float(max_achieved if max_achieved is not None else (peak_val or 0.0)),
                    min_angle_achieved=float(doc.get("min_angle_achieved") or 0.0),
                    compensation_flags=list(doc.get("compensation_flags") or []),
                    is_completed=bool(doc.get("is_completed", True)),
                    client_session_id=client_sid,
                    notes=doc.get("notes"),
                    legacy_mongo_id=legacy_id,
                    created_at=created,
                    updated_at=updated,
                )
            )
            await db.flush()
        st_sess.inserted += 1

    # 7. Progress Records
    prog_docs = source_docs.get(Collections.PROGRESS_RECORDS, [])
    st_prog = report.stats_for(Collections.PROGRESS_RECORDS)
    st_prog.source_count = len(prog_docs)
    for doc in prog_docs:
        raw_id = str(doc.get("_id"))
        patient_uid = _resolve_user_ref(
            doc.get("patient_user_id") or doc.get("patient_id"),
            user_map=user_map,
            profile_to_user_map=patient_profile_to_user,
        )
        if patient_uid is None:
            st_prog.skipped += 1
            st_prog.errors.append(f"progress_record {raw_id}: unresolved patient_user_id")
            continue

        prid = deterministic_uuid(Collections.PROGRESS_RECORDS, raw_id)
        existing = None
        if db is not None and not dry_run:
            existing = (await db.execute(select(ProgressRecordORM).where(ProgressRecordORM.id == prid))).scalar_one_or_none()
        if existing is not None:
            st_prog.matched_existing += 1
            continue

        if not dry_run and db is not None:
            created = _utc_dt(doc.get("created_at"))
            updated = _utc_dt(doc.get("updated_at"), fallback=created)
            r_date = _parse_date(doc.get("record_date"), fallback=created.date()) or created.date()
            db.add(
                ProgressRecordORM(
                    id=prid,
                    patient_user_id=patient_uid,
                    record_date=r_date,
                    overall_recovery_score=float(doc.get("overall_recovery_score") or 0.0),
                    weekly_adherence_pct=float(doc.get("weekly_adherence_pct") or 0.0),
                    max_rom_degrees=float(doc.get("max_rom_degrees") or 0.0),
                    pain_score=float(doc.get("pain_score") or 0.0),
                    active_streak_days=int(doc.get("active_streak_days") or 0),
                    milestones_unlocked=list(doc.get("milestones_unlocked") or []),
                    clinical_notes=doc.get("clinical_notes"),
                    created_at=created,
                    updated_at=updated,
                )
            )
            await db.flush()
        st_prog.inserted += 1

    # 8. Notifications
    notif_docs = source_docs.get(Collections.NOTIFICATIONS, [])
    st_notif = report.stats_for(Collections.NOTIFICATIONS)
    st_notif.source_count = len(notif_docs)
    for doc in notif_docs:
        raw_id = str(doc.get("_id"))
        legacy_id = _legacy_str(doc.get("_id"))
        recipient_uid = _resolve_user_ref(doc.get("recipient_user_id"), user_map=user_map)
        if recipient_uid is None:
            st_notif.skipped += 1
            st_notif.errors.append(f"notification {raw_id}: unresolved recipient_user_id")
            continue

        event_key = doc.get("event_key")
        if event_key is not None:
            event_key = str(event_key).strip() or None

        existing = None
        if db is not None and not dry_run:
            if legacy_id:
                existing = (await db.execute(select(NotificationORM).where(NotificationORM.legacy_mongo_id == legacy_id))).scalar_one_or_none()
            if existing is None and event_key:
                existing = (
                    await db.execute(
                        select(NotificationORM).where(
                            NotificationORM.recipient_user_id == recipient_uid,
                            NotificationORM.event_key == event_key,
                        )
                    )
                ).scalar_one_or_none()
                if existing is not None and legacy_id and not existing.legacy_mongo_id:
                    existing.legacy_mongo_id = legacy_id
        if existing is not None:
            st_notif.matched_existing += 1
            continue

        nid = deterministic_uuid(Collections.NOTIFICATIONS, raw_id)
        if not dry_run and db is not None:
            created = _utc_dt(doc.get("created_at"))
            updated = _utc_dt(doc.get("updated_at"), fallback=created)
            db.add(
                NotificationORM(
                    id=nid,
                    recipient_user_id=recipient_uid,
                    type=str(doc.get("type") or "routine_reminder"),
                    category=doc.get("category"),
                    title=str(doc.get("title") or "Notification"),
                    message=str(doc.get("message") or ""),
                    action_url=doc.get("action_url"),
                    is_read=bool(doc.get("is_read", False)),
                    read_at=_optional_utc_dt(doc.get("read_at")),
                    event_key=event_key,
                    legacy_mongo_id=legacy_id,
                    created_at=created,
                    updated_at=updated,
                )
            )
            await db.flush()
        st_notif.inserted += 1

    # 9. Notification Preferences
    pref_docs = source_docs.get(Collections.NOTIFICATION_PREFERENCES, [])
    st_pref = report.stats_for(Collections.NOTIFICATION_PREFERENCES)
    st_pref.source_count = len(pref_docs)
    for doc in pref_docs:
        raw_id = str(doc.get("_id"))
        uid = _resolve_user_ref(doc.get("user_id"), user_map=user_map)
        if uid is None:
            st_pref.skipped += 1
            st_pref.errors.append(f"notification_preference {raw_id}: unresolved user_id")
            continue

        existing = None
        if db is not None and not dry_run:
            existing = (await db.execute(select(NotificationPreferenceORM).where(NotificationPreferenceORM.user_id == uid))).scalar_one_or_none()
        if existing is not None:
            st_pref.matched_existing += 1
            continue

        if not dry_run and db is not None:
            created = _utc_dt(doc.get("created_at"))
            updated = _utc_dt(doc.get("updated_at"), fallback=created)
            db.add(
                NotificationPreferenceORM(
                    id=deterministic_uuid(Collections.NOTIFICATION_PREFERENCES, raw_id),
                    user_id=uid,
                    appointments=bool(doc.get("appointments", True)),
                    billing=bool(doc.get("billing", True)),
                    rehabilitation=bool(doc.get("rehabilitation", True)),
                    progress=bool(doc.get("progress", True)),
                    created_at=created,
                    updated_at=updated,
                )
            )
            await db.flush()
        st_pref.inserted += 1

    # 10. Appointments
    appt_docs = source_docs.get(Collections.APPOINTMENTS, [])
    st_appt = report.stats_for(Collections.APPOINTMENTS)
    st_appt.source_count = len(appt_docs)
    for doc in appt_docs:
        raw_id = str(doc.get("_id"))
        legacy_id = _legacy_str(doc.get("_id"))
        patient_uid = _resolve_user_ref(
            doc.get("patient_user_id") or doc.get("patient_id"),
            user_map=user_map,
            profile_to_user_map=patient_profile_to_user,
        )
        therapist_uid = _resolve_user_ref(
            doc.get("therapist_user_id") or doc.get("therapist_id"),
            user_map=user_map,
            profile_to_user_map=therapist_profile_to_user,
        )
        created_by_uid = _resolve_user_ref(doc.get("created_by_user_id"), user_map=user_map) or therapist_uid or patient_uid
        if patient_uid is None or therapist_uid is None or created_by_uid is None:
            st_appt.skipped += 1
            st_appt.errors.append(f"appointment {raw_id}: unresolved user FK")
            continue

        existing = None
        if db is not None and not dry_run and legacy_id:
            existing = (await db.execute(select(AppointmentORM).where(AppointmentORM.legacy_mongo_id == legacy_id))).scalar_one_or_none()
        if existing is not None:
            st_appt.matched_existing += 1
            continue

        pat_prof_uuid = patient_profile_map.get(str(doc.get("patient_profile_id"))) if doc.get("patient_profile_id") else None
        ther_prof_uuid = therapist_profile_map.get(str(doc.get("therapist_profile_id"))) if doc.get("therapist_profile_id") else None
        updated_by_uid = _resolve_user_ref(doc.get("updated_by_user_id"), user_map=user_map)

        if not dry_run and db is not None:
            created = _utc_dt(doc.get("created_at"))
            updated = _utc_dt(doc.get("updated_at"), fallback=created)
            start_utc = _utc_dt(doc.get("start_at_utc"), fallback=created)
            end_utc = _utc_dt(doc.get("end_at_utc"), fallback=start_utc)
            db.add(
                AppointmentORM(
                    id=deterministic_uuid(Collections.APPOINTMENTS, raw_id),
                    patient_user_id=patient_uid,
                    patient_profile_id=pat_prof_uuid,
                    therapist_user_id=therapist_uid,
                    therapist_profile_id=ther_prof_uuid,
                    appointment_date=str(doc.get("appointment_date") or start_utc.date().isoformat()),
                    start_time=str(doc.get("start_time") or "09:00")[:5],
                    end_time=str(doc.get("end_time") or "09:30")[:5],
                    duration_minutes=max(10, min(240, int(doc.get("duration_minutes") or 30))),
                    timezone=str(doc.get("timezone") or "UTC"),
                    timezone_offset_minutes=int(doc.get("timezone_offset_minutes") or 0),
                    start_at_utc=start_utc,
                    end_at_utc=end_utc,
                    appointment_type=str(doc.get("appointment_type") or "rehab_session"),
                    reason=str(doc.get("reason") or "Rehabilitation Appointment"),
                    clinical_notes=doc.get("clinical_notes"),
                    status=str(doc.get("status") or "scheduled"),
                    cancellation_reason=doc.get("cancellation_reason"),
                    created_by_user_id=created_by_uid,
                    created_by_role=str(doc.get("created_by_role") or "admin"),
                    updated_by_user_id=updated_by_uid,
                    rescheduled_from_start_at_utc=_optional_utc_dt(doc.get("rescheduled_from_start_at_utc")),
                    legacy_mongo_id=legacy_id,
                    created_at=created,
                    updated_at=updated,
                )
            )
            await db.flush()
        st_appt.inserted += 1

    # 11. Invoices (+ InvoiceLineItemORM if items exist)
    inv_docs = source_docs.get(Collections.INVOICES, [])
    st_inv = report.stats_for(Collections.INVOICES)
    st_inv.source_count = len(inv_docs)
    for doc in inv_docs:
        raw_id = str(doc.get("_id"))
        legacy_id = _legacy_str(doc.get("_id"))
        inv_number = str(doc.get("invoice_number") or "").strip()
        patient_uid = _resolve_user_ref(
            doc.get("patient_user_id") or doc.get("patient_id"),
            user_map=user_map,
            profile_to_user_map=patient_profile_to_user,
        )
        created_by_uid = _resolve_user_ref(doc.get("created_by_user_id"), user_map=user_map) or patient_uid
        if not inv_number or patient_uid is None or created_by_uid is None:
            st_inv.skipped += 1
            st_inv.errors.append(f"invoice {raw_id}: missing invoice_number or unresolved user FK")
            continue

        existing = None
        if db is not None and not dry_run:
            if legacy_id:
                existing = (await db.execute(select(InvoiceORM).where(InvoiceORM.legacy_mongo_id == legacy_id))).scalar_one_or_none()
            if existing is None:
                existing = (await db.execute(select(InvoiceORM).where(InvoiceORM.invoice_number == inv_number))).scalar_one_or_none()
                if existing is not None and legacy_id and not existing.legacy_mongo_id:
                    existing.legacy_mongo_id = legacy_id
        if existing is not None:
            invoice_id_map[raw_id] = existing.id
            st_inv.matched_existing += 1
            continue

        iid = deterministic_uuid(Collections.INVOICES, raw_id)
        invoice_id_map[raw_id] = iid
        pat_prof_uuid = patient_profile_map.get(str(doc.get("patient_profile_id"))) if doc.get("patient_profile_id") else None
        updated_by_uid = _resolve_user_ref(doc.get("updated_by_user_id"), user_map=user_map)
        voided_by_uid = _resolve_user_ref(doc.get("voided_by_user_id"), user_map=user_map)

        qty = max(1, int(doc.get("quantity") or 1))
        unit_price = float(doc.get("unit_price") or 0.0)
        discount_amt = float(doc.get("discount_amount") or 0.0)
        tax_rate = float(doc.get("tax_rate_pct") or 0.0)
        sub_c, disc_c, tax_r, tax_c, tot_c = compute_invoice_totals(
            quantity=qty,
            unit_price=unit_price,
            discount_amount=discount_amt,
            tax_rate_pct=tax_rate,
        )
        subtotal_cents = int(doc["subtotal_cents"]) if doc.get("subtotal_cents") is not None else sub_c
        discount_cents = int(doc["discount_cents"]) if doc.get("discount_cents") is not None else disc_c
        tax_cents = int(doc["tax_cents"]) if doc.get("tax_cents") is not None else tax_c
        total_cents = int(doc["total_cents"]) if doc.get("total_cents") is not None else tot_c
        amount_paid_cents = (
            int(doc["amount_paid_cents"])
            if doc.get("amount_paid_cents") is not None
            else to_cents(to_decimal_money(doc.get("amount_paid") or 0.0))
        )
        balance_due_cents = (
            int(doc["balance_due_cents"])
            if doc.get("balance_due_cents") is not None
            else max(0, total_cents - amount_paid_cents)
        )

        if not dry_run and db is not None:
            created = _utc_dt(doc.get("created_at"))
            updated = _utc_dt(doc.get("updated_at"), fallback=created)
            db.add(
                InvoiceORM(
                    id=iid,
                    invoice_number=inv_number,
                    patient_user_id=patient_uid,
                    patient_profile_id=pat_prof_uuid,
                    patient_name=str(doc.get("patient_name") or "Patient"),
                    patient_email=doc.get("patient_email"),
                    invoice_date=str(doc.get("invoice_date") or created.date().isoformat()),
                    due_date=str(doc.get("due_date") or created.date().isoformat()),
                    currency=str(doc.get("currency") or "USD"),
                    description=str(doc.get("description") or "Physiotherapy Service"),
                    quantity=qty,
                    unit_price=unit_price,
                    subtotal=float(doc.get("subtotal") if doc.get("subtotal") is not None else round(subtotal_cents / 100.0, 2)),
                    discount_amount=discount_amt,
                    tax_rate_pct=tax_r,
                    tax_amount=float(doc.get("tax_amount") if doc.get("tax_amount") is not None else round(tax_cents / 100.0, 2)),
                    total_amount=float(doc.get("total_amount") if doc.get("total_amount") is not None else round(total_cents / 100.0, 2)),
                    amount_paid=float(doc.get("amount_paid") if doc.get("amount_paid") is not None else round(amount_paid_cents / 100.0, 2)),
                    balance_due=float(doc.get("balance_due") if doc.get("balance_due") is not None else round(balance_due_cents / 100.0, 2)),
                    subtotal_cents=max(0, subtotal_cents),
                    discount_cents=max(0, discount_cents),
                    tax_cents=max(0, tax_cents),
                    total_cents=max(0, total_cents),
                    amount_paid_cents=max(0, amount_paid_cents),
                    balance_due_cents=max(0, balance_due_cents),
                    status=str(doc.get("status") or "unpaid"),
                    notes=doc.get("notes"),
                    void_reason=doc.get("void_reason"),
                    voided_at=_optional_utc_dt(doc.get("voided_at")),
                    voided_by_user_id=voided_by_uid,
                    created_by_user_id=created_by_uid,
                    created_by_role=str(doc.get("created_by_role") or "admin"),
                    updated_by_user_id=updated_by_uid,
                    legacy_mongo_id=legacy_id,
                    created_at=created,
                    updated_at=updated,
                )
            )
            for item in (doc.get("items") or []):
                iqty = max(1, int(item.get("quantity") or 1))
                iuprice = float(item.get("unit_price") or 0.0)
                db.add(
                    InvoiceLineItemORM(
                        id=uuid.uuid4(),
                        invoice_id=iid,
                        description=str(item.get("description") or doc.get("description") or "Service"),
                        quantity=iqty,
                        unit_price=iuprice,
                        line_total=float(item.get("line_total") if item.get("line_total") is not None else round(iqty * iuprice, 2)),
                    )
                )
            await db.flush()
        st_inv.inserted += 1

    # 12. Payments
    pay_docs = source_docs.get(Collections.PAYMENTS, [])
    st_pay = report.stats_for(Collections.PAYMENTS)
    st_pay.source_count = len(pay_docs)
    for doc in pay_docs:
        raw_id = str(doc.get("_id"))
        legacy_id = _legacy_str(doc.get("_id"))
        pay_num = str(doc.get("payment_number") or "").strip()
        inv_uuid = invoice_id_map.get(str(doc.get("invoice_id")))
        patient_uid = _resolve_user_ref(
            doc.get("patient_user_id") or doc.get("patient_id"),
            user_map=user_map,
            profile_to_user_map=patient_profile_to_user,
        )
        rec_uid = _resolve_user_ref(doc.get("recorded_by_user_id"), user_map=user_map) or patient_uid
        if not pay_num or inv_uuid is None or patient_uid is None or rec_uid is None:
            st_pay.skipped += 1
            st_pay.errors.append(f"payment {raw_id}: unresolved invoice or user FK")
            continue

        existing = None
        if db is not None and not dry_run:
            if legacy_id:
                existing = (await db.execute(select(PaymentORM).where(PaymentORM.legacy_mongo_id == legacy_id))).scalar_one_or_none()
            if existing is None:
                existing = (await db.execute(select(PaymentORM).where(PaymentORM.payment_number == pay_num))).scalar_one_or_none()
        if existing is not None:
            st_pay.matched_existing += 1
            continue

        amt = float(doc.get("amount") or 0.0)
        amt_cents = int(doc["amount_cents"]) if doc.get("amount_cents") is not None else to_cents(to_decimal_money(amt))
        if amt_cents <= 0:
            st_pay.skipped += 1
            st_pay.errors.append(f"payment {raw_id}: non-positive amount_cents")
            continue

        if not dry_run and db is not None:
            created = _utc_dt(doc.get("created_at"))
            updated = _utc_dt(doc.get("updated_at"), fallback=created)
            db.add(
                PaymentORM(
                    id=deterministic_uuid(Collections.PAYMENTS, raw_id),
                    payment_number=pay_num,
                    invoice_id=inv_uuid,
                    invoice_number=str(doc.get("invoice_number") or ""),
                    patient_user_id=patient_uid,
                    patient_name=str(doc.get("patient_name") or "Patient"),
                    amount=amt,
                    amount_cents=amt_cents,
                    currency=str(doc.get("currency") or "USD"),
                    payment_method=str(doc.get("payment_method") or "cash"),
                    transaction_reference=doc.get("transaction_reference"),
                    idempotency_key=doc.get("idempotency_key"),
                    payment_date=str(doc.get("payment_date") or created.date().isoformat()),
                    notes=doc.get("notes"),
                    status=str(doc.get("status") or "completed"),
                    recorded_by_user_id=rec_uid,
                    recorded_by_name=str(doc.get("recorded_by_name") or "Admin"),
                    legacy_mongo_id=legacy_id,
                    created_at=created,
                    updated_at=updated,
                )
            )
            await db.flush()
        st_pay.inserted += 1

    # 13. Clinic Settings
    cs_docs = source_docs.get(Collections.CLINIC_SETTINGS, [])
    st_cs = report.stats_for(Collections.CLINIC_SETTINGS)
    st_cs.source_count = len(cs_docs)
    for doc in cs_docs:
        raw_id = str(doc.get("_id"))
        skey = str(doc.get("settings_key") or "primary")
        existing = None
        if db is not None and not dry_run:
            existing = (await db.execute(select(ClinicSettingsORM).where(ClinicSettingsORM.settings_key == skey))).scalar_one_or_none()
        if existing is not None:
            st_cs.matched_existing += 1
            continue

        if not dry_run and db is not None:
            created = _utc_dt(doc.get("created_at"))
            updated = _utc_dt(doc.get("updated_at"), fallback=created)
            db.add(
                ClinicSettingsORM(
                    id=deterministic_uuid(Collections.CLINIC_SETTINGS, raw_id),
                    settings_key=skey,
                    clinic_name=str(doc.get("clinic_name") or "AI Rehabilitation Coach Clinic"),
                    logo_url=doc.get("logo_url"),
                    address=doc.get("address"),
                    phone=doc.get("phone"),
                    email=doc.get("email"),
                    website=doc.get("website"),
                    working_days=list(doc.get("working_days") or ["monday", "tuesday", "wednesday", "thursday", "friday"]),
                    opening_time=str(doc.get("opening_time") or "09:00")[:5],
                    closing_time=str(doc.get("closing_time") or "18:00")[:5],
                    timezone=str(doc.get("timezone") or "UTC"),
                    default_appointment_duration_minutes=int(doc.get("default_appointment_duration_minutes") or 30),
                    appointment_slot_interval_minutes=int(doc.get("appointment_slot_interval_minutes") or 15),
                    booking_buffer_minutes=int(doc.get("booking_buffer_minutes") or 0),
                    allow_weekend_appointments=bool(doc.get("allow_weekend_appointments", False)),
                    invoice_prefix=str(doc.get("invoice_prefix") or "INV"),
                    currency=str(doc.get("currency") or "USD"),
                    default_tax_rate_pct=float(doc.get("default_tax_rate_pct") or 0.0),
                    default_payment_due_days=int(doc.get("default_payment_due_days") or 14),
                    payment_instructions=doc.get("payment_instructions"),
                    updated_by_user_id=_resolve_user_ref(doc.get("updated_by_user_id"), user_map=user_map),
                    updated_by_name=doc.get("updated_by_name"),
                    created_at=created,
                    updated_at=updated,
                )
            )
            await db.flush()
        st_cs.inserted += 1

    if db is not None and not dry_run:
        await verify_postgres_integrity(db, report)

    return report


async def verify_postgres_integrity(db: AsyncSession, report: MigrationReport) -> None:
    """Count destination rows and verify zero orphaned foreign keys in PostgreSQL."""
    model_map = {
        Collections.USERS: UserORM,
        Collections.PATIENTS: PatientORM,
        Collections.THERAPISTS: TherapistORM,
        Collections.EXERCISES: ExerciseORM,
        Collections.EXERCISE_ASSIGNMENTS: ExerciseAssignmentORM,
        Collections.REHABILITATION_SESSIONS: RehabilitationSessionORM,
        Collections.PROGRESS_RECORDS: ProgressRecordORM,
        Collections.NOTIFICATIONS: NotificationORM,
        Collections.NOTIFICATION_PREFERENCES: NotificationPreferenceORM,
        Collections.APPOINTMENTS: AppointmentORM,
        Collections.INVOICES: InvoiceORM,
        "invoice_line_items": InvoiceLineItemORM,
        Collections.PAYMENTS: PaymentORM,
        Collections.CLINIC_SETTINGS: ClinicSettingsORM,
    }
    for name, orm_cls in model_map.items():
        cnt = await db.scalar(select(func.count()).select_from(orm_cls))
        report.dest_counts[name] = int(cnt or 0)

    # Orphan checks using left outer joins / subquery
    user_ids_sub = select(UserORM.id)
    ex_ids_sub = select(ExerciseORM.id)
    inv_ids_sub = select(InvoiceORM.id)

    report.orphan_checks["patients_missing_user"] = int(
        (await db.scalar(select(func.count()).select_from(PatientORM).where(~PatientORM.user_id.in_(user_ids_sub)))) or 0
    )
    report.orphan_checks["therapists_missing_user"] = int(
        (await db.scalar(select(func.count()).select_from(TherapistORM).where(~TherapistORM.user_id.in_(user_ids_sub)))) or 0
    )
    report.orphan_checks["assignments_missing_patient_user"] = int(
        (await db.scalar(select(func.count()).select_from(ExerciseAssignmentORM).where(~ExerciseAssignmentORM.patient_user_id.in_(user_ids_sub)))) or 0
    )
    report.orphan_checks["assignments_missing_therapist_user"] = int(
        (await db.scalar(select(func.count()).select_from(ExerciseAssignmentORM).where(~ExerciseAssignmentORM.therapist_user_id.in_(user_ids_sub)))) or 0
    )
    report.orphan_checks["assignments_missing_exercise"] = int(
        (await db.scalar(select(func.count()).select_from(ExerciseAssignmentORM).where(~ExerciseAssignmentORM.exercise_id.in_(ex_ids_sub)))) or 0
    )
    report.orphan_checks["sessions_missing_patient_user"] = int(
        (await db.scalar(select(func.count()).select_from(RehabilitationSessionORM).where(~RehabilitationSessionORM.patient_user_id.in_(user_ids_sub)))) or 0
    )
    report.orphan_checks["notifications_missing_recipient"] = int(
        (await db.scalar(select(func.count()).select_from(NotificationORM).where(~NotificationORM.recipient_user_id.in_(user_ids_sub)))) or 0
    )
    report.orphan_checks["appointments_missing_patient_or_therapist"] = int(
        (
            await db.scalar(
                select(func.count())
                .select_from(AppointmentORM)
                .where(
                    (~AppointmentORM.patient_user_id.in_(user_ids_sub))
                    | (~AppointmentORM.therapist_user_id.in_(user_ids_sub))
                )
            )
        )
        or 0
    )
    report.orphan_checks["invoices_missing_patient"] = int(
        (await db.scalar(select(func.count()).select_from(InvoiceORM).where(~InvoiceORM.patient_user_id.in_(user_ids_sub)))) or 0
    )
    report.orphan_checks["payments_missing_invoice"] = int(
        (await db.scalar(select(func.count()).select_from(PaymentORM).where(~PaymentORM.invoice_id.in_(inv_ids_sub)))) or 0
    )


def _print_report(report: MigrationReport) -> None:
    mode = "DRY-RUN" if report.dry_run else ("VERIFY-ONLY" if report.verify_only else "LIVE ETL")
    print(f"\n=== MongoDB -> PostgreSQL Migration Report ({mode}) ===")
    print(f"{'Table':<26} {'Src':>6} {'Ins':>6} {'Exist':>6} {'Skip':>6} {'Dest':>6}")
    print("-" * 62)
    ordered_tables = [
        Collections.USERS,
        Collections.PATIENTS,
        Collections.THERAPISTS,
        Collections.EXERCISES,
        Collections.EXERCISE_ASSIGNMENTS,
        Collections.REHABILITATION_SESSIONS,
        Collections.PROGRESS_RECORDS,
        Collections.NOTIFICATIONS,
        Collections.NOTIFICATION_PREFERENCES,
        Collections.APPOINTMENTS,
        Collections.INVOICES,
        Collections.PAYMENTS,
        Collections.CLINIC_SETTINGS,
    ]
    for tbl in ordered_tables:
        st = report.tables.get(tbl, TableMigrationStats())
        dest = report.dest_counts.get(tbl, "-")
        print(f"{tbl:<26} {st.source_count:>6} {st.inserted:>6} {st.matched_existing:>6} {st.skipped:>6} {str(dest):>6}")
    if "invoice_line_items" in report.dest_counts:
        print(f"{'invoice_line_items':<26} {'-':>6} {'-':>6} {'-':>6} {'-':>6} {report.dest_counts['invoice_line_items']:>6}")

    if report.orphan_checks:
        print("\nOrphan / FK Checks:")
        for chk, cnt in report.orphan_checks.items():
            print(f"  {chk}: {cnt}")

    if report.total_errors > 0:
        print("\nErrors / Skipped details:")
        for e in report.fatal_errors:
            print(f"  FATAL: {e}")
        for tbl, st in report.tables.items():
            for e in st.errors:
                print(f"  [{tbl}] {e}")


async def run_etl(*, dry_run: bool = False, verify_only: bool = False) -> MigrationReport:
    if not settings.MONGODB_URI:
        raise RuntimeError("MONGODB_URI must be configured to read source records.")
    if not dry_run and not settings.DATABASE_URL:
        raise RuntimeError("DATABASE_URL must be configured before migrating or verifying PostgreSQL.")

    source_collections = [
        Collections.USERS,
        Collections.PATIENTS,
        Collections.THERAPISTS,
        Collections.EXERCISES,
        Collections.EXERCISE_ASSIGNMENTS,
        Collections.REHABILITATION_SESSIONS,
        Collections.PROGRESS_RECORDS,
        Collections.NOTIFICATIONS,
        Collections.NOTIFICATION_PREFERENCES,
        Collections.APPOINTMENTS,
        Collections.INVOICES,
        Collections.PAYMENTS,
        Collections.CLINIC_SETTINGS,
    ]

    source_docs: Dict[str, List[Dict[str, Any]]] = {}
    async with MongoSourceReader(
        settings.MONGODB_URI,
        settings.MONGODB_DB_NAME,
        timeout_ms=settings.MONGODB_TIMEOUT_MS,
    ) as reader:
        for col in source_collections:
            source_docs[col] = await reader.fetch_all(col)

    if dry_run:
        report = await migrate_from_source(source_docs, None, dry_run=True)
        _print_report(report)
        return report

    safe_pg = extract_safe_pg_target(settings.DATABASE_URL)
    print(f"Connecting to PostgreSQL target '{safe_pg}'...")
    ok = await pg_manager.connect()
    if not ok:
        raise RuntimeError(f"Could not connect to PostgreSQL target '{safe_pg}'.")

    try:
        if verify_only:
            report = MigrationReport(verify_only=True)
            for col in source_collections:
                st = report.stats_for(col)
                st.source_count = len(source_docs[col])
            async with pg_manager.session() as db:
                await verify_postgres_integrity(db, report)
            _print_report(report)
            return report

        async with pg_manager.session() as db:
            report = await migrate_from_source(source_docs, db, dry_run=False)
            await db.commit()
        _print_report(report)
        return report
    except Exception as exc:
        raise RuntimeError(f"PostgreSQL migration failed: {sanitize_postgres_error(exc)}") from exc
    finally:
        await pg_manager.disconnect()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Safe MongoDB Atlas -> PostgreSQL ETL tool")
    parser.add_argument("--dry-run", action="store_true", help="Inspect and validate source records without writing to PostgreSQL")
    parser.add_argument("--verify-only", action="store_true", help="Compare Atlas and PostgreSQL counts and run FK orphan checks")
    args = parser.parse_args(argv)

    try:
        report = asyncio.run(run_etl(dry_run=args.dry_run, verify_only=args.verify_only))
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if report.total_errors > 0 or report.total_orphans > 0:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
