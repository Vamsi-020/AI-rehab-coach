"""Unit tests for backend/app/scripts/reset_patient_password.py (PostgreSQL)."""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from backend.app.core.security import verify_password
from backend.app.models.sql_models import UserORM
from backend.app.scripts.reset_patient_password import (
    TARGET_EMAIL,
    _reset_patient_password,
    validate_new_password,
)
from backend.tests.pg_test_utils import PgTestEnv


class TestPasswordValidation:
    def test_valid_password_passes(self):
        assert validate_new_password("ValidPass123!", "ValidPass123!") == "ValidPass123!"

    def test_mismatched_passwords_rejected(self):
        with pytest.raises(ValueError, match="do not match"):
            validate_new_password("ValidPass123!", "Different123!")

    def test_blank_password_rejected(self):
        with pytest.raises(ValueError, match="blank"):
            validate_new_password("        ", "        ")

    def test_short_password_rejected(self):
        with pytest.raises(ValueError, match="at least 8"):
            validate_new_password("Short1!", "Short1!")

    def test_over_72_utf8_bytes_rejected(self):
        long_pwd = "a" * 73
        with pytest.raises(ValueError, match="72 UTF-8 bytes"):
            validate_new_password(long_pwd, long_pwd)


class TestResetPatientPasswordExecution:
    def test_refuses_non_patient_role(self, capsys):
        env = PgTestEnv()
        env.run(env.init_schema())
        env.seed_user(email=TARGET_EMAIL, role="admin", password="OldAdminPassword123!")

        with (
            patch("backend.app.scripts.reset_patient_password.pg_manager.connect", AsyncMock(return_value=True)),
            patch("backend.app.scripts.reset_patient_password.pg_manager.disconnect", AsyncMock()),
            patch("backend.app.scripts.reset_patient_password.pg_manager.is_connected", True),
            patch("backend.app.scripts.reset_patient_password.pg_manager.session_factory", env.session_factory),
        ):
            ok = asyncio.run(_reset_patient_password("NewSecretPass123!"))

        assert ok is False
        out = capsys.readouterr().out
        assert "Refusing password reset" in out
        assert "NewSecretPass123!" not in out
        env.run(env.dispose())

    def test_updates_only_hash_and_timestamp_and_never_prints_secrets(self, capsys):
        env = PgTestEnv()
        env.run(env.init_schema())
        seeded = env.seed_user(email=TARGET_EMAIL, role="patient", password="OldPatientPass123!")

        secret = "PatientNewPass99!"
        with (
            patch("backend.app.scripts.reset_patient_password.pg_manager.connect", AsyncMock(return_value=True)),
            patch("backend.app.scripts.reset_patient_password.pg_manager.disconnect", AsyncMock()),
            patch("backend.app.scripts.reset_patient_password.pg_manager.is_connected", True),
            patch("backend.app.scripts.reset_patient_password.pg_manager.session_factory", env.session_factory),
        ):
            ok = asyncio.run(_reset_patient_password(secret))

        assert ok is True
        rows = env.all_rows(UserORM)
        assert len(rows) == 1
        updated = rows[0]
        assert updated.id == seeded.id
        assert updated.role == "patient"
        assert verify_password(secret, updated.hashed_password) is True
        assert updated.password_changed_at is not None

        out = capsys.readouterr().out
        assert TARGET_EMAIL in out
        assert secret not in out
        assert "$2b$" not in out
        assert updated.hashed_password not in out
        env.run(env.dispose())

    def test_handles_connection_failure_safely(self, capsys):
        with patch(
            "backend.app.scripts.reset_patient_password.pg_manager.connect",
            AsyncMock(side_effect=RuntimeError("postgresql://user:pass@db.supabase.co:5432/postgres failed")),
        ):
            ok = asyncio.run(_reset_patient_password("NewSecretPass123!"))

        assert ok is False
        out = capsys.readouterr().out
        assert "Database connection failed" in out
        assert "user:pass@" not in out
