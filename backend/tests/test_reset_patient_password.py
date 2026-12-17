"""Unit tests for backend/app/scripts/reset_patient_password.py."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from bson import ObjectId
import pytest

from backend.app.core.security import verify_password
from backend.app.scripts.reset_patient_password import (
    TARGET_EMAIL,
    _reset_patient_password,
    validate_new_password,
)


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
    @staticmethod
    def _mock_cursor(docs):
        cursor = MagicMock()
        cursor.to_list = AsyncMock(return_value=docs)
        return cursor

    def test_refuses_non_patient_role(self, capsys):
        admin_doc = {
            "_id": ObjectId(),
            "email": TARGET_EMAIL,
            "role": "admin",
            "is_active": True,
            "status": "active",
        }
        users_col = MagicMock()
        users_col.find.return_value = self._mock_cursor([admin_doc])
        users_col.update_one = AsyncMock()

        with (
            patch("backend.app.scripts.reset_patient_password.db_manager.connect", AsyncMock()),
            patch("backend.app.scripts.reset_patient_password.db_manager.disconnect", AsyncMock()),
            patch("backend.app.scripts.reset_patient_password.db_manager.is_connected", True),
            patch("backend.app.scripts.reset_patient_password.db_manager.get_collection", return_value=users_col),
        ):
            ok = asyncio.run(_reset_patient_password("NewSecretPass123!"))

        assert ok is False
        users_col.update_one.assert_not_awaited()
        out = capsys.readouterr().out
        assert "Refusing password reset" in out
        assert "NewSecretPass123!" not in out

    def test_updates_only_hash_and_timestamp_and_never_prints_secrets(self, capsys):
        patient_id = ObjectId()
        patient_doc = {
            "_id": patient_id,
            "email": TARGET_EMAIL,
            "role": "patient",
            "is_active": True,
            "status": "active",
        }
        captured_update = {}

        async def _fake_update_one(filter_q, update_doc):
            captured_update["filter"] = filter_q
            captured_update["update"] = update_doc
            return MagicMock(matched_count=1, modified_count=1)

        async def _fake_find_one(filter_q, projection):
            return {
                **patient_doc,
                "hashed_password": captured_update["update"]["$set"]["hashed_password"],
            }

        users_col = MagicMock()
        users_col.find.return_value = self._mock_cursor([patient_doc])
        users_col.update_one = AsyncMock(side_effect=_fake_update_one)
        users_col.find_one = AsyncMock(side_effect=_fake_find_one)

        secret = "PatientNewPass99!"
        with (
            patch("backend.app.scripts.reset_patient_password.db_manager.connect", AsyncMock()),
            patch("backend.app.scripts.reset_patient_password.db_manager.disconnect", AsyncMock()),
            patch("backend.app.scripts.reset_patient_password.db_manager.is_connected", True),
            patch("backend.app.scripts.reset_patient_password.db_manager.get_collection", return_value=users_col),
        ):
            ok = asyncio.run(_reset_patient_password(secret))

        assert ok is True
        set_fields = captured_update["update"]["$set"]
        assert set(set_fields.keys()) == {"hashed_password", "updated_at"}
        assert verify_password(secret, set_fields["hashed_password"]) is True

        out = capsys.readouterr().out
        assert TARGET_EMAIL in out
        assert secret not in out
        assert "$2b$" not in out
        assert set_fields["hashed_password"] not in out

    def test_handles_connection_failure_safely(self, capsys):
        with (
            patch(
                "backend.app.scripts.reset_patient_password.db_manager.connect",
                AsyncMock(side_effect=RuntimeError("mongodb+srv://user:pass@cluster.mongodb.net failed")),
            ),
        ):
            ok = asyncio.run(_reset_patient_password("NewSecretPass123!"))

        assert ok is False
        out = capsys.readouterr().out
        assert "Database connection failed" in out
        assert "user:pass@" not in out
