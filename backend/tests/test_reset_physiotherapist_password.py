"""Unit tests for backend/app/scripts/reset_physiotherapist_password.py."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from bson import ObjectId
import pytest

from backend.app.core.security import verify_password
from backend.app.scripts.reset_physiotherapist_password import (
    TARGET_EMAIL,
    _reset_physiotherapist_password,
    validate_new_password,
)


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
    @staticmethod
    def _mock_cursor(docs):
        cursor = MagicMock()
        cursor.to_list = AsyncMock(return_value=docs)
        return cursor

    @pytest.mark.parametrize("role", ["admin", "patient", "guest", ""])
    def test_refuses_non_physiotherapist_roles(self, role, capsys):
        wrong_doc = {
            "_id": ObjectId(),
            "email": TARGET_EMAIL,
            "role": role,
            "is_active": True,
            "status": "active",
        }
        users_col = MagicMock()
        users_col.find.return_value = self._mock_cursor([wrong_doc])
        users_col.update_one = AsyncMock()

        with (
            patch("backend.app.scripts.reset_physiotherapist_password.db_manager.connect", AsyncMock()),
            patch("backend.app.scripts.reset_physiotherapist_password.db_manager.disconnect", AsyncMock()),
            patch("backend.app.scripts.reset_physiotherapist_password.db_manager.is_connected", True),
            patch(
                "backend.app.scripts.reset_physiotherapist_password.db_manager.get_collection",
                return_value=users_col,
            ),
        ):
            ok = asyncio.run(_reset_physiotherapist_password("NewClinicianPass123!"))

        assert ok is False
        users_col.update_one.assert_not_awaited()
        out = capsys.readouterr().out
        assert "Refusing password reset" in out
        assert "NewClinicianPass123!" not in out

    def test_aborts_when_account_not_found_or_duplicated(self, capsys):
        for matches in ([], [{"_id": ObjectId(), "email": TARGET_EMAIL, "role": "therapist"}] * 2):
            users_col = MagicMock()
            users_col.find.return_value = self._mock_cursor(matches)
            users_col.update_one = AsyncMock()

            with (
                patch("backend.app.scripts.reset_physiotherapist_password.db_manager.connect", AsyncMock()),
                patch("backend.app.scripts.reset_physiotherapist_password.db_manager.disconnect", AsyncMock()),
                patch("backend.app.scripts.reset_physiotherapist_password.db_manager.is_connected", True),
                patch(
                    "backend.app.scripts.reset_physiotherapist_password.db_manager.get_collection",
                    return_value=users_col,
                ),
            ):
                ok = asyncio.run(_reset_physiotherapist_password("NewClinicianPass123!"))

            assert ok is False
            users_col.update_one.assert_not_awaited()

    @pytest.mark.parametrize("role", ["therapist", "physiotherapist"])
    def test_updates_only_hash_and_timestamp_for_valid_clinician_roles(self, role, capsys):
        clinician_id = ObjectId()
        clinician_doc = {
            "_id": clinician_id,
            "email": TARGET_EMAIL,
            "role": role,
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
                **clinician_doc,
                "hashed_password": captured_update["update"]["$set"]["hashed_password"],
            }

        users_col = MagicMock()
        users_col.find.return_value = self._mock_cursor([clinician_doc])
        users_col.update_one = AsyncMock(side_effect=_fake_update_one)
        users_col.find_one = AsyncMock(side_effect=_fake_find_one)

        secret = "ClinicianSecret99!"
        with (
            patch("backend.app.scripts.reset_physiotherapist_password.db_manager.connect", AsyncMock()),
            patch("backend.app.scripts.reset_physiotherapist_password.db_manager.disconnect", AsyncMock()),
            patch("backend.app.scripts.reset_physiotherapist_password.db_manager.is_connected", True),
            patch(
                "backend.app.scripts.reset_physiotherapist_password.db_manager.get_collection",
                return_value=users_col,
            ),
        ):
            ok = asyncio.run(_reset_physiotherapist_password(secret))

        assert ok is True
        assert captured_update["filter"] == {
            "_id": clinician_id,
            "email": TARGET_EMAIL,
            "role": role,
        }
        set_fields = captured_update["update"]["$set"]
        assert set(set_fields.keys()) == {"hashed_password", "updated_at"}
        assert verify_password(secret, set_fields["hashed_password"]) is True

        out = capsys.readouterr().out
        assert TARGET_EMAIL in out
        assert secret not in out
        assert "$2b$" not in out
        assert set_fields["hashed_password"] not in out

    def test_handles_database_connection_and_unreachable_errors_safely(self, capsys):
        with patch(
            "backend.app.scripts.reset_physiotherapist_password.db_manager.connect",
            AsyncMock(side_effect=RuntimeError("mongodb+srv://dbuser:dbpass@cluster0.mongodb.net/ai_rehab_coach")),
        ):
            ok = asyncio.run(_reset_physiotherapist_password("NewClinicianPass123!"))

        assert ok is False
        out = capsys.readouterr().out
        assert "Database connection failed" in out
        assert "dbuser:dbpass@" not in out

        with (
            patch("backend.app.scripts.reset_physiotherapist_password.db_manager.connect", AsyncMock()),
            patch("backend.app.scripts.reset_physiotherapist_password.db_manager.disconnect", AsyncMock()),
            patch("backend.app.scripts.reset_physiotherapist_password.db_manager.is_connected", False),
        ):
            ok_unreachable = asyncio.run(_reset_physiotherapist_password("NewClinicianPass123!"))

        assert ok_unreachable is False
        assert "Database is unreachable" in capsys.readouterr().out
