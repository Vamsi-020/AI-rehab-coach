"""Administrative CLI utility to reset the password of the existing Admin account (PostgreSQL).

Allows an operator with direct server/environment access to reset the password
for the designated Admin account (vamsibobbili33@gmail.com) using the canonical
bcrypt hashing helper while preserving all existing account metadata.

Usage (from repository root):
    .\\backend\\venv\\Scripts\\python.exe -m backend.app.scripts.reset_privileged_password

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

TARGET_EMAIL = "vamsibobbili33@gmail.com"
TARGET_ROLE = UserRole.ADMIN.value
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_BYTES = 72


def _prompt_new_password() -> str:
    """Prompt twice via getpass without echoing and validate password rules."""
    password = getpass.getpass(
        f"Enter new password (min {MIN_PASSWORD_LENGTH} characters, max {MAX_PASSWORD_BYTES} UTF-8 bytes): "
    )
    confirm = getpass.getpass("Confirm new password: ")

    if password != confirm:
        raise ValueError("Passwords do not match.")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.")
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise ValueError(f"Password must not exceed {MAX_PASSWORD_BYTES} UTF-8 bytes.")

    return password


async def _reset_admin_password(new_password: str) -> bool:
    """Connect to PostgreSQL, update password fields securely, and verify."""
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
                await db.execute(
                    select(UserORM)
                    .where(UserORM.email == TARGET_EMAIL, UserORM.role == TARGET_ROLE)
                    .limit(5)
                )
            ).scalars().all()

            if len(matches) == 0:
                print(f"ERROR: No matching admin account found for email={TARGET_EMAIL}, role={TARGET_ROLE}. Aborting.")
                return False
            if len(matches) > 1:
                print(
                    f"ERROR: Multiple ({len(matches)}) matching admin accounts found for "
                    f"email={TARGET_EMAIL}, role={TARGET_ROLE}. Aborting without changes."
                )
                return False

            target = matches[0]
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
                "Password reset and verified successfully for admin account: "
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
        await pg_manager.disconnect()


def main() -> int:
    try:
        new_password = _prompt_new_password()
    except (ValueError, EOFError, KeyboardInterrupt) as exc:
        print(f"Aborted: {exc}")
        return 1

    ok = asyncio.run(_reset_admin_password(new_password))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
