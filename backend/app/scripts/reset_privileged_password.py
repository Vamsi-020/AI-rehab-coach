"""Administrative CLI utility to reset the password of the existing Admin account.

Allows an operator with direct server/environment access to reset the password
for the designated Admin account (vamsibobbili33@gmail.com) using the canonical
bcrypt hashing helper while preserving all existing account metadata.

Usage (from repository root):
    .\\backend\\venv\\Scripts\\python.exe -m backend.app.scripts.reset_privileged_password

Passwords are read securely via getpass.getpass() and are never logged or printed.
"""

import asyncio
from datetime import datetime
import getpass
import sys

from backend.app.core.security import hash_password, verify_password
from backend.app.database.collections import Collections
from backend.app.database.connection import db_manager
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
    """Connect to MongoDB, update only hashed_password and updated_at, and verify."""
    await db_manager.connect()
    try:
        if not db_manager.is_connected:
            print("ERROR: Database is unreachable. Cannot reset password.")
            return False

        users_col = db_manager.get_collection(Collections.USERS)
        if users_col is None:
            print("ERROR: Users collection is unavailable.")
            return False

        query = {"email": TARGET_EMAIL, "role": TARGET_ROLE}
        matches = await users_col.find(
            query,
            {"_id": 1, "email": 1, "role": 1, "is_active": 1, "status": 1},
        ).to_list(length=5)

        if len(matches) == 0:
            print(f"ERROR: No matching admin account found for email={TARGET_EMAIL}, role={TARGET_ROLE}. Aborting.")
            return False
        if len(matches) > 1:
            print(
                f"ERROR: Multiple ({len(matches)}) matching admin accounts found for "
                f"email={TARGET_EMAIL}, role={TARGET_ROLE}. Aborting without changes."
            )
            return False

        target_doc = matches[0]
        target_id = target_doc["_id"]

        new_hash = hash_password(new_password)
        now = datetime.utcnow()

        update_result = await users_col.update_one(
            {"_id": target_id, "email": TARGET_EMAIL, "role": TARGET_ROLE},
            {"$set": {"hashed_password": new_hash, "updated_at": now}},
        )

        if update_result.matched_count != 1 or update_result.modified_count != 1:
            print("ERROR: Password update did not modify the target record as expected.")
            return False

        updated_doc = await users_col.find_one(
            {"_id": target_id},
            {"_id": 1, "email": 1, "role": 1, "is_active": 1, "status": 1, "hashed_password": 1},
        )
        if updated_doc is None:
            print("ERROR: Target account could not be re-read after update.")
            return False

        if not verify_password(new_password, updated_doc.get("hashed_password", "")):
            print("ERROR: Password verification check failed after update.")
            return False

        print(
            "Password reset and verified successfully for admin account: "
            f"id={updated_doc['_id']}, "
            f"email={updated_doc.get('email')}, "
            f"role={updated_doc.get('role')}, "
            f"is_active={updated_doc.get('is_active')}, "
            f"status={updated_doc.get('status')}"
        )
        return True
    finally:
        await db_manager.disconnect()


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
