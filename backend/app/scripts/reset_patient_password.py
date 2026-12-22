"""One-time CLI utility to reset the password of the existing patient account (PostgreSQL).

Targets strictly the verified patient account (patient-dev@clinic.org) with
role 'patient', reusing the application's bcrypt password-hashing utility while
preserving all profile, prescription, assignment, and session records.

Usage (from project root directory):
    .\\backend\\venv\\Scripts\\python.exe -m backend.app.scripts.reset_patient_password

Passwords are read securely via getpass.getpass() and are never logged or printed.
"""

import asyncio
from datetime import datetime, timezone
import getpass
import sys

from sqlalchemy import select

from backend.app.core.security import hash_password, verify_password
from backend.app.database.pg_connection import pg_manager, sanitize_postgres_error
from backend.app.models.sql_models import UserORM
from backend.app.models.user import UserRole

TARGET_EMAIL = "patient-dev@clinic.org"
TARGET_ROLE = UserRole.PATIENT.value
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_BYTES = 72


def validate_new_password(password: str, confirm: str) -> str:
    """Validate password confirmation and application password policy."""
    if not isinstance(password, str) or not isinstance(confirm, str):
        raise ValueError("Password input must be text.")
    if password != confirm:
        raise ValueError("Passwords do not match.")
    if not password.strip():
        raise ValueError("Password cannot be blank or whitespace only.")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.")
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise ValueError(f"Password must not exceed {MAX_PASSWORD_BYTES} UTF-8 bytes.")
    return password


def _prompt_new_password() -> str:
    """Prompt twice via getpass without echoing and validate password rules."""
    password = getpass.getpass(
        f"Enter new password for {TARGET_EMAIL} "
        f"(min {MIN_PASSWORD_LENGTH} characters, max {MAX_PASSWORD_BYTES} UTF-8 bytes): "
    )
    confirm = getpass.getpass("Confirm new password: ")
    return validate_new_password(password, confirm)


async def _reset_patient_password(new_password: str) -> bool:
    """Connect to PostgreSQL, verify exact patient account & role, update hash/timestamp, and verify."""
    try:
        connected = await pg_manager.connect()
    except Exception as exc:
        print(f"ERROR: Database connection failed: {sanitize_postgres_error(exc)}")
        return False

    try:
        if not connected or not pg_manager.is_connected:
            print("ERROR: Database is unreachable. Cannot reset password.")
            return False

        async with pg_manager.session() as db:
            matches = (
                await db.execute(select(UserORM).where(UserORM.email == TARGET_EMAIL).limit(5))
            ).scalars().all()

            if len(matches) == 0:
                print(f"ERROR: Account '{TARGET_EMAIL}' was not found. Aborting without changes.")
                return False
            if len(matches) > 1:
                print(
                    f"ERROR: Multiple ({len(matches)}) accounts matched '{TARGET_EMAIL}'. "
                    "Aborting without changes."
                )
                return False

            target = matches[0]
            actual_role = str(target.role or "").strip().lower()
            if actual_role != TARGET_ROLE:
                print(
                    f"ERROR: Refusing password reset — account '{TARGET_EMAIL}' has role "
                    f"'{actual_role or 'unknown'}', expected '{TARGET_ROLE}'."
                )
                return False

            new_hash = hash_password(new_password)
            now = datetime.now(timezone.utc)
            target.hashed_password = new_hash
            target.password_changed_at = now
            target.updated_at = now
            await db.flush()
            await db.refresh(target)

            if not verify_password(new_password, target.hashed_password or ""):
                print("ERROR: Password verification check failed after update.")
                return False

            print(
                "Password reset and verified successfully for patient account: "
                f"id={target.id}, "
                f"email={target.email}, "
                f"role={target.role}, "
                f"is_active={target.is_active}, "
                f"status={target.status}"
            )
            return True
    except Exception as exc:
        print(f"ERROR: Password reset failed safely: {sanitize_postgres_error(exc)}")
        return False
    finally:
        try:
            await pg_manager.disconnect()
        except Exception:
            pass


def main() -> int:
    try:
        new_password = _prompt_new_password()
    except (ValueError, EOFError, KeyboardInterrupt) as exc:
        print(f"Aborted: {exc}")
        return 1

    ok = asyncio.run(_reset_patient_password(new_password))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
