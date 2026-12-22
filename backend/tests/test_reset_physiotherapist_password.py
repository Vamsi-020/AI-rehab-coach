"""Unit tests for backend/app/scripts/reset_physiotherapist_password.py (PostgreSQL)."""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from backend.app.core.security import verify_password
from backend.app.models.sql_models import UserORM
from backend.app.scripts.reset_physiotherapist_password import (
    TARGET_EMAIL,
    _reset_physiotherapist_password,
    validate_new_password,
)
from backend.tests.pg_test_utils import PgTestEnv


class TestPhysiotherapistPasswordValidation:
    def test_valid_password_passes(self):
        assert validate_new_password("ClinicianPass123!", "ClinicianPass123!") == "ClinicianPass123!"

    def test_mismatched_passwords_rejected(self):
        with pytest.raises(ValueError, match="do not match"):
            validate_new_password("ClinicianPass123!", "Mismatch123!")

    def test_blank_password_rejected(self):
        with pytest.raises(ValueError, match="blank"):
            validate_new_password("        ", "        ")

    def test_short_password_rejected(self):
        with pytest.raises(ValueError, match="at least 8"):
            validate_new_password("Short1!", "Short1!")

    def test_over_72_utf8_bytes_rejected(self):
        long_pwd = "p" * 73
        with pytest.raises(ValueError, match="72 UTF-8 bytes"):
            validate_new_password(long_pwd, long_pwd)


class TestResetPhysiotherapistPasswordExecution:
    @pytest.mark.parametrize("role", ["admin", "patient"])
    def test_refuses_non_physiotherapist_roles(self, role, capsys):
        env = PgTestEnv()
        env.run(env.init_schema())
        env.seed_user(email=TARGET_EMAIL, role=role, password="OldPassword123!")

        with (
            patch("backend.app.scripts.reset_physiotherapist_password.pg_manager.connect", AsyncMock(return_value=True)),
            patch("backend.app.scripts.reset_physiotherapist_password.pg_manager.disconnect", AsyncMock()),
            patch("backend.app.scripts.reset_physiotherapist_password.pg_manager.is_connected", True),
            patch("backend.app.scripts.reset_physiotherapist_password.pg_manager.session_factory", env.session_factory),
        ):
            ok = asyncio.run(_reset_physiotherapist_password("NewClinicianPass123!"))

        assert ok is False
        out = capsys.readouterr().out
        assert "Refusing password reset" in out
        assert "NewClinicianPass123!" not in out
        env.run(env.dispose())

    def test_aborts_when_account_not_found(self):
        env = PgTestEnv()
        env.run(env.init_schema())
        with (
            patch("backend.app.scripts.reset_physiotherapist_password.pg_manager.connect", AsyncMock(return_value=True)),
            patch("backend.app.scripts.reset_physiotherapist_password.pg_manager.disconnect", AsyncMock()),
            patch("backend.app.scripts.reset_physiotherapist_password.pg_manager.is_connected", True),
            patch("backend.app.scripts.reset_physiotherapist_password.pg_manager.session_factory", env.session_factory),
        ):
            ok = asyncio.run(_reset_physiotherapist_password("NewClinicianPass123!"))
        assert ok is False
        env.run(env.dispose())

    @pytest.mark.parametrize("role", ["therapist", "physiotherapist"])
    def test_updates_only_hash_and_timestamp_for_valid_clinician_roles(self, role, capsys):
        env = PgTestEnv()
        env.run(env.init_schema())
        seeded = env.seed_user(email=TARGET_EMAIL, role=role, password="OldClinicianPass123!")

        secret = "ClinicianSecret99!"
        with (
            patch("backend.app.scripts.reset_physiotherapist_password.pg_manager.connect", AsyncMock(return_value=True)),
            patch("backend.app.scripts.reset_physiotherapist_password.pg_manager.disconnect", AsyncMock()),
            patch("backend.app.scripts.reset_physiotherapist_password.pg_manager.is_connected", True),
            patch("backend.app.scripts.reset_physiotherapist_password.pg_manager.session_factory", env.session_factory),
        ):
            ok = asyncio.run(_reset_physiotherapist_password(secret))

        assert ok is True
        updated = env.all_rows(UserORM)[0]
        assert updated.id == seeded.id
        assert updated.role == role
        assert verify_password(secret, updated.hashed_password) is True
        assert updated.password_changed_at is not None

        out = capsys.readouterr().out
        assert TARGET_EMAIL in out
        assert secret not in out
        assert "$2b$" not in out
        assert updated.hashed_password not in out
        env.run(env.dispose())

    def test_handles_database_connection_and_unreachable_errors_safely(self, capsys):
        with patch(
            "backend.app.scripts.reset_physiotherapist_password.pg_manager.connect",
            AsyncMock(side_effect=RuntimeError("postgresql://dbuser:dbpass@db.supabase.co:5432/postgres")),
        ):
            ok = asyncio.run(_reset_physiotherapist_password("NewClinicianPass123!"))

        assert ok is False
        out = capsys.readouterr().out
        assert "Database connection failed" in out
        assert "dbuser:dbpass@" not in out

        with (
            patch("backend.app.scripts.reset_physiotherapist_password.pg_manager.connect", AsyncMock(return_value=False)),
            patch("backend.app.scripts.reset_physiotherapist_password.pg_manager.disconnect", AsyncMock()),
            patch("backend.app.scripts.reset_physiotherapist_password.pg_manager.is_connected", False),
        ):
            ok_unreachable = asyncio.run(_reset_physiotherapist_password("NewClinicianPass123!"))

        assert ok_unreachable is False
        assert "Database is unreachable" in capsys.readouterr().out
