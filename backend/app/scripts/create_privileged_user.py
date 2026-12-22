"""Administrative CLI utility to provision privileged user accounts (PostgreSQL / SQLAlchemy 2.x).

Allows an operator with direct server/environment access to bootstrap an
admin, therapist, or physiotherapist account without exposing public
self-registration.

Usage (from repository root):
    python -m backend.app.scripts.create_privileged_user \
        --email admin@clinic.org \
        --name "Clinic Admin" \
        --role admin

Password is read securely via prompt (never hardcoded or logged).
"""

import argparse
import asyncio
from getpass import getpass

from backend.app.database.pg_connection import pg_manager
from backend.app.models.user import UserRole
from backend.app.schemas.auth import AdminUserCreateRequest
from backend.app.services.auth_service import create_privileged_user


async def _run(email: str, full_name: str, role: UserRole, password: str) -> None:
    connected = await pg_manager.connect()
    try:
        if not connected or not pg_manager.is_connected:
            print("ERROR: PostgreSQL database is unreachable. Cannot provision account.")
            return

        payload = AdminUserCreateRequest(
            email=email,
            full_name=full_name,
            password=password,
            role=role,
        )
        user = await create_privileged_user(payload=payload, created_by_admin_id="cli-bootstrap")
        print(f"Created privileged account: id={user.id}, email={user.email}, role={user.role.value}")
    finally:
        await pg_manager.disconnect()


def main() -> None:
    parser = argparse.ArgumentParser(description="Provision a privileged user account.")
    parser.add_argument("--email", required=True, help="Account email address")
    parser.add_argument("--name", required=True, help="Full name of the account holder")
    parser.add_argument(
        "--role",
        required=True,
        choices=[UserRole.ADMIN.value, UserRole.THERAPIST.value, UserRole.PHYSIOTHERAPIST.value],
        help="Privileged role to assign",
    )
    args = parser.parse_args()

    password = getpass("Enter password (min 8 characters): ")
    confirm = getpass("Confirm password: ")
    if password != confirm:
        print("ERROR: Passwords do not match.")
        return

    asyncio.run(_run(args.email, args.name, UserRole(args.role), password))


if __name__ == "__main__":
    main()
