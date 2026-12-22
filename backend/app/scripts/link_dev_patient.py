"""Development patient/therapist linking script (PostgreSQL / SQLAlchemy 2.x).

Creates a designated development test patient account and links it to
the development clinician ('clinician-dev@clinic.org').

Important:
- Targets ONLY 'patient-dev@clinic.org' (does NOT touch any real or existing user accounts).
- Idempotent: upserts profiles cleanly so running multiple times creates no duplicates.
- Never prints or exposes passwords or hashes.

Run from repository root:
    .\\backend\\venv\\Scripts\\python.exe -m backend.app.scripts.link_dev_patient
"""

import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import secrets
import string
import uuid

from sqlalchemy import select

from backend.app.core.security import hash_password
from backend.app.database.pg_connection import pg_manager
from backend.app.models.patient import AffectedSide
from backend.app.models.sql_models import PatientORM, TherapistORM, UserORM
from backend.app.models.user import UserRole, UserStatus

CLINICIAN_EMAIL = "clinician-dev@clinic.org"
DEV_PATIENT_EMAIL = "patient-dev@clinic.org"
DEV_PATIENT_NAME = "Dev Test Patient"


async def setup_dev_patient_link() -> None:
    print("Connecting to PostgreSQL database...")
    connected = await pg_manager.connect()
    if not connected or not pg_manager.is_connected:
        print("ERROR: PostgreSQL database could not be reached. Check DATABASE_URL configuration.")
        return

    try:
        async with pg_manager.session() as db:
            # 1. Locate Development Clinician
            clinician_user = (
                await db.execute(select(UserORM).where(UserORM.email == CLINICIAN_EMAIL))
            ).scalar_one_or_none()
            if clinician_user is None:
                print(f"ERROR: Clinician user '{CLINICIAN_EMAIL}' not found in 'users'.")
                print("Please ensure the development clinician account has been registered first.")
                return

            print(f"[OK] Located Clinician account: {CLINICIAN_EMAIL} (User ID: {clinician_user.id})")

            # 2. Upsert Therapist profile for Development Clinician
            now = datetime.now(timezone.utc)
            therapist_profile = (
                await db.execute(
                    select(TherapistORM).where(TherapistORM.user_id == clinician_user.id)
                )
            ).scalar_one_or_none()
            if therapist_profile is None:
                therapist_profile = TherapistORM(
                    id=uuid.uuid4(),
                    user_id=clinician_user.id,
                    license_number="DEV-PT-00123",
                    specialty="Orthopedic & Sports Physical Therapy (Dev)",
                    clinic_organization="Dev Motion Rehabilitation Clinic",
                    contact_phone="+1-555-0199",
                    is_accepting_patients=True,
                    created_at=now,
                    updated_at=now,
                )
                db.add(therapist_profile)
            else:
                therapist_profile.license_number = "DEV-PT-00123"
                therapist_profile.specialty = "Orthopedic & Sports Physical Therapy (Dev)"
                therapist_profile.clinic_organization = "Dev Motion Rehabilitation Clinic"
                therapist_profile.contact_phone = "+1-555-0199"
                therapist_profile.is_accepting_patients = True
                therapist_profile.updated_at = now
            print("[OK] Ensured therapist profile exists in 'therapists'.")

            # 3. Locate or create Development Patient User
            patient_user = (
                await db.execute(select(UserORM).where(UserORM.email == DEV_PATIENT_EMAIL))
            ).scalar_one_or_none()
            if patient_user is None:
                chars = string.ascii_letters + string.digits + "!@#$%^&*"
                dev_pwd = "Dev_" + "".join(secrets.choice(chars) for _ in range(16)) + "1!"
                patient_user = UserORM(
                    id=uuid.uuid4(),
                    email=DEV_PATIENT_EMAIL,
                    full_name=DEV_PATIENT_NAME,
                    name=DEV_PATIENT_NAME,
                    hashed_password=hash_password(dev_pwd),
                    role=UserRole.PATIENT.value,
                    status=UserStatus.ACTIVE.value,
                    is_active=True,
                    avatar_url=None,
                    created_at=now,
                    updated_at=now,
                )
                db.add(patient_user)
                await db.flush()
                print(f"[INSERT] Created development patient user in 'users': {DEV_PATIENT_EMAIL}")

                cred_path = Path("backend/credentials.json")
                if not cred_path.exists():
                    cred_path = Path("credentials.json")
                try:
                    creds = {}
                    if cred_path.exists():
                        with open(cred_path, "r", encoding="utf-8") as f:
                            try:
                                creds = json.load(f)
                            except Exception:
                                creds = {}
                    if "email" in creds and "dev_clinician" not in creds:
                        creds = {
                            "dev_clinician": {
                                "email": creds.get("email"),
                                "role": creds.get("role"),
                                "password": creds.get("password"),
                                "note": creds.get("note", "Local development clinician credentials. Gitignored."),
                            }
                        }
                    creds["dev_patient"] = {
                        "email": DEV_PATIENT_EMAIL,
                        "role": "patient",
                        "password": dev_pwd,
                        "note": "Fictional development test patient account. Gitignored.",
                    }
                    with open(cred_path, "w", encoding="utf-8") as f:
                        json.dump(creds, f, indent=2)
                    print(f"[OK] Saved dev patient credentials to gitignored '{cred_path}'.")
                except Exception as exc:
                    print(f"[WARN] Could not update local credentials file: {exc}")
            else:
                print(f"[OK] Located existing development patient user: {DEV_PATIENT_EMAIL} (User ID: {patient_user.id})")

            # 4. Upsert Patient Profile linking patient to clinician
            patient_profile = (
                await db.execute(
                    select(PatientORM).where(PatientORM.user_id == patient_user.id)
                )
            ).scalar_one_or_none()
            if patient_profile is None:
                patient_profile = PatientORM(
                    id=uuid.uuid4(),
                    user_id=patient_user.id,
                    assigned_therapist_user_id=clinician_user.id,
                    injury_condition="ACL Reconstruction & Meniscal Repair (Dev Test)",
                    affected_side=AffectedSide.RIGHT.value,
                    protocol_stage="Week 2 - Early Mobility Protocol",
                    baseline_rom_degrees=85.0,
                    target_rom_degrees=135.0,
                    medical_notes="Development test patient record for validating clinician dashboard roster and routine prescription flows.",
                    created_at=now,
                    updated_at=now,
                )
                db.add(patient_profile)
                print(f"[INSERT] Created patient profile linking '{DEV_PATIENT_EMAIL}' to '{CLINICIAN_EMAIL}'.")
            else:
                patient_profile.assigned_therapist_user_id = clinician_user.id
                patient_profile.injury_condition = "ACL Reconstruction & Meniscal Repair (Dev Test)"
                patient_profile.affected_side = AffectedSide.RIGHT.value
                patient_profile.protocol_stage = "Week 2 - Early Mobility Protocol"
                patient_profile.baseline_rom_degrees = 85.0
                patient_profile.target_rom_degrees = 135.0
                patient_profile.medical_notes = "Development test patient record for validating clinician dashboard roster and routine prescription flows."
                patient_profile.updated_at = now
                print(f"[UPDATE] Updated patient profile linking '{DEV_PATIENT_EMAIL}' to '{CLINICIAN_EMAIL}'.")

        print("\nSummary: Development patient and clinician link completed successfully.")
        print("The patient will now appear on the Clinician Dashboard active roster.")
    finally:
        await pg_manager.disconnect()


if __name__ == "__main__":
    asyncio.run(setup_dev_patient_link())
