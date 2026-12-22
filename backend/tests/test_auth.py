"""Authentication & RBAC tests (SQLAlchemy 2.x Async PostgreSQL)."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from backend.app.core.security import create_access_token, hash_password, verify_password
from backend.app.factory import create_application
from backend.tests.pg_test_utils import make_auth_headers, use_pg_test_db

app = create_application()
client = TestClient(app, raise_server_exceptions=False)

_REGISTER_URL = "/api/v1/auth/register"
_LOGIN_URL = "/api/v1/auth/login"
_ME_URL = "/api/v1/auth/me"

_SAMPLE_USER = {
    "full_name": "Alice Rehab",
    "email": "alice@rehab.com",
    "password": "SecurePass123!",
}


class TestPasswordHashing:
    def test_hash_is_not_plain_text(self):
        hashed = hash_password("MySecret99")
        assert hashed != "MySecret99"
        assert hashed.startswith("$2b$") or hashed.startswith("$2a$")

    def test_correct_password_verifies(self):
        hashed = hash_password("MySecret99")
        assert verify_password("MySecret99", hashed) is True

    def test_wrong_password_fails(self):
        hashed = hash_password("MySecret99")
        assert verify_password("WrongPassword", hashed) is False

    def test_different_hashes_for_same_password(self):
        assert hash_password("SamePass") != hash_password("SamePass")


class TestJWTTokens:
    def test_token_contains_subject(self):
        from backend.app.core.security import decode_access_token

        token = create_access_token(subject="user123")
        assert decode_access_token(token)["sub"] == "user123"

    def test_token_contains_extra_claims(self):
        from backend.app.core.security import decode_access_token

        token = create_access_token(subject="u1", extra_claims={"role": "patient"})
        assert decode_access_token(token)["role"] == "patient"

    def test_expired_token_raises(self):
        from jose import JWTError
        from backend.app.core.security import decode_access_token

        expired = create_access_token(subject="u1", expires_delta=timedelta(seconds=-1))
        with pytest.raises(JWTError):
            decode_access_token(expired)

    def test_tampered_token_raises(self):
        from jose import JWTError
        from backend.app.core.security import decode_access_token

        token = create_access_token(subject="u1")
        with pytest.raises(JWTError):
            decode_access_token(token[:-5] + "XXXXX")


class TestRegisterEndpoint:
    def test_successful_registration(self):
        with use_pg_test_db():
            resp = client.post(_REGISTER_URL, json=_SAMPLE_USER)

        assert resp.status_code == 201
        data = resp.json()
        assert data["requires_approval"] is True
        assert "access_token" not in data
        assert data["user"]["email"] == _SAMPLE_USER["email"]
        assert data["user"]["full_name"] == _SAMPLE_USER["full_name"]
        assert data["user"]["role"] == "patient"
        assert data["user"]["status"] == "pending"
        assert data["user"]["is_active"] is False
        assert "password" not in str(data)
        assert "hashed_password" not in str(data)

    def test_duplicate_email_returns_409(self):
        with use_pg_test_db() as db:
            db.seed_user(email=_SAMPLE_USER["email"], full_name=_SAMPLE_USER["full_name"])
            resp = client.post(_REGISTER_URL, json=_SAMPLE_USER)
        assert resp.status_code == 409

    def test_invalid_email_returns_422(self):
        resp = client.post(_REGISTER_URL, json={**_SAMPLE_USER, "email": "not-an-email"})
        assert resp.status_code == 422

    def test_short_password_returns_422(self):
        resp = client.post(_REGISTER_URL, json={**_SAMPLE_USER, "password": "short"})
        assert resp.status_code == 422

    def test_response_never_contains_password_hash(self):
        with use_pg_test_db():
            resp = client.post(_REGISTER_URL, json=_SAMPLE_USER)
        assert "hashed_password" not in resp.text
        assert "$2b$" not in resp.text

    @pytest.mark.parametrize("privileged_role", ["admin", "therapist", "physiotherapist"])
    def test_public_registration_rejects_privileged_roles(self, privileged_role):
        with use_pg_test_db():
            resp = client.post(
                _REGISTER_URL,
                json={
                    "name": "Privileged Attempt",
                    "email": f"{privileged_role}@rehab.com",
                    "password": "SecurePassword99!",
                    "role": privileged_role,
                },
            )
        assert resp.status_code == 403


class TestAdminUserProvisioning:
    _ADMIN_USERS_URL = "/api/v1/auth/admin/users"

    def test_admin_create_user_requires_authentication(self):
        resp = client.post(
            self._ADMIN_USERS_URL,
            json={
                "full_name": "Dr. Sarah",
                "email": "sarah.physio@rehab.com",
                "password": "SecurePassword99!",
                "role": "physiotherapist",
            },
        )
        assert resp.status_code == 401

    @pytest.mark.parametrize("caller_role", ["patient", "therapist", "physiotherapist"])
    def test_admin_create_user_rejects_non_admin(self, caller_role):
        with use_pg_test_db() as db:
            caller = db.seed_user(email=f"{caller_role}@rehab.com", role=caller_role)
            resp = client.post(
                self._ADMIN_USERS_URL,
                headers=make_auth_headers(caller),
                json={
                    "full_name": "Dr. Sarah",
                    "email": "sarah.physio@rehab.com",
                    "password": "SecurePassword99!",
                    "role": "physiotherapist",
                },
            )
        assert resp.status_code == 403

    @pytest.mark.parametrize("target_role", ["physiotherapist", "therapist", "admin"])
    def test_admin_can_provision_privileged_user(self, target_role):
        with use_pg_test_db() as db:
            admin = db.seed_user(email="admin@rehab.com", role="admin")
            resp = client.post(
                self._ADMIN_USERS_URL,
                headers=make_auth_headers(admin),
                json={
                    "full_name": "Dr. Sarah",
                    "email": f"new.{target_role}@rehab.com",
                    "password": "SecurePassword99!",
                    "role": target_role,
                },
            )
        assert resp.status_code == 201
        data = resp.json()
        assert data["user"]["role"] == target_role
        assert "hashed_password" not in str(data)


class TestLoginEndpoint:
    def test_successful_login_returns_token(self):
        with use_pg_test_db() as db:
            db.seed_user(
                email=_SAMPLE_USER["email"],
                full_name=_SAMPLE_USER["full_name"],
                password=_SAMPLE_USER["password"],
            )
            resp = client.post(
                _LOGIN_URL,
                json={"email": _SAMPLE_USER["email"], "password": _SAMPLE_USER["password"]},
            )
        assert resp.status_code == 200
        data = resp.json()
        assert "access_token" in data
        assert data["token_type"] == "bearer"
        assert data["user"]["email"] == _SAMPLE_USER["email"]
        assert "hashed_password" not in str(data)

    def test_wrong_password_returns_401(self):
        with use_pg_test_db() as db:
            db.seed_user(email=_SAMPLE_USER["email"], password=_SAMPLE_USER["password"])
            resp = client.post(
                _LOGIN_URL,
                json={"email": _SAMPLE_USER["email"], "password": "WrongPass999"},
            )
        assert resp.status_code == 401

    def test_unknown_email_returns_401(self):
        with use_pg_test_db():
            resp = client.post(
                _LOGIN_URL,
                json={"email": "ghost@nowhere.com", "password": "irrelevant"},
            )
        assert resp.status_code == 401

    def test_disabled_account_returns_403(self):
        with use_pg_test_db() as db:
            db.seed_user(
                email=_SAMPLE_USER["email"],
                password=_SAMPLE_USER["password"],
                is_active=False,
                status="inactive",
            )
            resp = client.post(
                _LOGIN_URL,
                json={"email": _SAMPLE_USER["email"], "password": _SAMPLE_USER["password"]},
            )
        assert resp.status_code == 403

    def test_admin_login_returns_admin_role_and_token(self):
        from backend.app.core.security import decode_access_token

        with use_pg_test_db() as db:
            db.seed_user(
                email="clinic.admin@rehab.com",
                full_name="Clinic Admin",
                role="admin",
                password=_SAMPLE_USER["password"],
            )
            resp = client.post(
                _LOGIN_URL,
                json={"email": "clinic.admin@rehab.com", "password": _SAMPLE_USER["password"]},
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["user"]["role"] == "admin"
            assert decode_access_token(data["access_token"])["role"] == "admin"
            assert "hashed_password" not in str(data)

            me_resp = client.get(_ME_URL, headers={"Authorization": f"Bearer {data['access_token']}"})
            assert me_resp.status_code == 200
            assert me_resp.json()["role"] == "admin"


class TestMeEndpoint:
    def test_me_with_valid_token_returns_profile(self):
        with use_pg_test_db() as db:
            user = db.seed_user(email=_SAMPLE_USER["email"], full_name=_SAMPLE_USER["full_name"])
            resp = client.get(_ME_URL, headers=make_auth_headers(user))
        assert resp.status_code == 200
        assert resp.json()["email"] == _SAMPLE_USER["email"]
        assert "hashed_password" not in str(resp.json())

    def test_me_without_token_returns_401(self):
        assert client.get(_ME_URL).status_code == 401

    def test_me_with_invalid_token_returns_401(self):
        assert client.get(_ME_URL, headers={"Authorization": "Bearer this.is.garbage"}).status_code == 401

    def test_me_with_expired_token_returns_401(self):
        expired_token = create_access_token(subject="someuser", expires_delta=timedelta(seconds=-10))
        assert client.get(_ME_URL, headers={"Authorization": f"Bearer {expired_token}"}).status_code == 401

    def test_me_with_tampered_token_returns_401(self):
        token = create_access_token(subject="someuser")
        assert client.get(_ME_URL, headers={"Authorization": f"Bearer {token[:-8]}tampered"}).status_code == 401


class TestHealthRegression:
    def test_root_health_still_works(self):
        assert client.get("/api/health").status_code == 200

    def test_v1_health_still_works(self):
        assert client.get("/api/v1/health").status_code == 200
