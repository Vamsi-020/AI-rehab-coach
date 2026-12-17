"""Phase 13 — Comprehensive Security & Privacy Audit Regression Tests.

Covers:
1. Unauthenticated access (401) across protected endpoints
2. Expired, missing-claim, tampered, and pre-password-change JWT rejection (401)
3. Role-based access control & privilege escalation prevention (Admin, Physiotherapist, Patient)
4. Cross-patient & cross-physiotherapist isolation (403)
5. Unauthorized prescription modifications & session submissions (403 / 422)
6. Invalid MongoDB resource IDs handled safely (400)
7. No password hashes, secrets, or internal collection names in API responses
8. RateLimiterMiddleware User-Agent / X-Forwarded-For spoofing resistance
9. Production Settings strict JWT_SECRET_KEY / CORS wildcard rejection & Cache-Control headers
"""

from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jose import jwt

from backend.app.core.config import Settings
from backend.app.core.middleware import RateLimiterMiddleware
from backend.app.core.security import ALGORITHM, create_access_token, hash_password
from backend.app.factory import create_application

app = create_application()
client = TestClient(app, raise_server_exceptions=False)


def _make_user(role: str, email: str = None, **extra) -> dict:
    uid = ObjectId()
    return {
        "_id": uid,
        "full_name": f"Test {role.title()}",
        "name": f"Test {role.title()}",
        "email": email or f"{role}-{str(uid)[-4:]}@clinic.org",
        "hashed_password": hash_password("StrongPass123!"),
        "role": role,
        "status": "active",
        "is_active": True,
        "created_at": datetime.utcnow(),
        "updated_at": datetime.utcnow(),
        **extra,
    }


def _make_col(find_one_val=None, find_list=None, count_val=0):
    col = MagicMock()
    col.find_one = AsyncMock(return_value=find_one_val)
    cursor = MagicMock()
    cursor.to_list = AsyncMock(return_value=find_list or [])
    cursor.sort.return_value = cursor
    cursor.skip.return_value = cursor
    cursor.limit.return_value = cursor
    col.find.return_value = cursor
    col.count_documents = AsyncMock(return_value=count_val)
    col.insert_one = AsyncMock(return_value=MagicMock(inserted_id=ObjectId()))
    col.update_one = AsyncMock(return_value=MagicMock(matched_count=1, modified_count=1))
    return col


def _auth_header(user_doc: dict) -> dict:
    token = create_access_token(
        subject=str(user_doc["_id"]),
        extra_claims={"role": user_doc["role"], "email": user_doc["email"]},
    )
    return {"Authorization": f"Bearer {token}"}


class TestAuthenticationAndTokenSecurity:
    """1, 2, 3: Unauthenticated, expired, invalid, and pre-reset JWT rejection."""

    @pytest.mark.parametrize(
        "method,url",
        [
            ("GET", "/api/v1/auth/me"),
            ("POST", "/api/v1/auth/admin/users"),
            ("GET", "/api/v1/admin/overview"),
            ("GET", "/api/v1/admin/analytics"),
            ("GET", "/api/v1/admin/activity"),
            ("GET", "/api/v1/admin/users"),
            ("GET", "/api/v1/admin/patients"),
            ("GET", "/api/v1/admin/therapists"),
            ("GET", "/api/v1/therapist/dashboard"),
            ("GET", "/api/v1/therapist/patients"),
            ("GET", "/api/v1/therapist/analytics"),
            ("GET", "/api/v1/assignments/my-routine"),
            ("POST", "/api/v1/assignments"),
            ("POST", "/api/v1/sessions"),
            ("GET", "/api/v1/sessions/me"),
            ("GET", "/api/v1/progress/me"),
            ("GET", "/api/v1/progress/analytics"),
            ("GET", "/api/v1/progress/history"),
            ("GET", "/api/v1/progress/exercises"),
            ("GET", "/api/v1/progress/report/pdf"),
            ("GET", "/api/v1/notifications"),
        ],
    )
    def test_protected_endpoints_reject_unauthenticated_401(self, method, url):
        res = client.request(method, url)
        assert res.status_code == 401, f"{method} {url} returned {res.status_code}"

    def test_expired_and_tampered_jwt_rejected_with_401(self):
        expired = create_access_token(subject=str(ObjectId()), expires_delta=timedelta(seconds=-10))
        res_exp = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {expired}"})
        assert res_exp.status_code == 401

        tampered = create_access_token(subject=str(ObjectId())) + "corrupted"
        res_bad = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tampered}"})
        assert res_bad.status_code == 401

        # Token missing 'exp' claim signed directly with secret must be rejected
        from backend.app.core.config import settings
        no_exp = jwt.encode({"sub": str(ObjectId()), "type": "access"}, settings.JWT_SECRET_KEY, algorithm=ALGORITHM)
        res_no_exp = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {no_exp}"})
        assert res_no_exp.status_code == 401

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_token_issued_before_password_change_is_rejected(self, mock_get_col):
        now = datetime.utcnow()
        user = _make_user("patient", password_changed_at=now + timedelta(minutes=5))
        mock_get_col.return_value = _make_col(find_one_val=user)

        old_token = create_access_token(subject=str(user["_id"]))
        res = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {old_token}"})
        assert res.status_code == 401

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_login_does_not_leak_account_existence_or_password_hash(self, mock_get_col):
        mock_get_col.return_value = _make_col(find_one_val=None)
        res_missing = client.post(
            "/api/v1/auth/login",
            json={"email": "unknown@clinic.org", "password": "SomePassword123!"},
        )
        user = _make_user("patient", email="known@clinic.org")
        mock_get_col.return_value = _make_col(find_one_val=user)
        res_wrong = client.post(
            "/api/v1/auth/login",
            json={"email": "known@clinic.org", "password": "WrongPassword123!"},
        )
        assert res_missing.status_code == 401 and res_wrong.status_code == 401
        assert res_missing.json()["message"] == res_wrong.json()["message"]


class TestRBACAndCrossTenantIsolation:
    """4, 5, 6, 7, 8, 9, 10, 11: RBAC, patient isolation, physio isolation, role escalation."""

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_non_admin_blocked_from_admin_and_provisioning_endpoints(self, mock_get_col):
        for role in ("patient", "physiotherapist", "therapist"):
            actor = _make_user(role)
            mock_get_col.return_value = _make_col(find_one_val=actor)
            headers = _auth_header(actor)
            assert client.get("/api/v1/admin/overview", headers=headers).status_code == 403
            assert client.get("/api/v1/admin/users", headers=headers).status_code == 403
            assert client.patch(f"/api/v1/admin/users/{ObjectId()}", json={"full_name": "X"}, headers=headers).status_code == 403
            assert client.patch(
                f"/api/v1/admin/patients/{ObjectId()}/assign",
                json={"therapist_user_id": str(ObjectId())},
                headers=headers,
            ).status_code == 403
            assert client.post(
                "/api/v1/auth/admin/users",
                json={
                    "full_name": "Evil User",
                    "email": "evil@clinic.org",
                    "password": "Password123!",
                    "role": "admin",
                },
                headers=headers,
            ).status_code == 403

    @pytest.mark.parametrize("attempted_role", ["admin", "physiotherapist", "therapist"])
    def test_public_registration_rejects_privileged_roles(self, attempted_role):
        res = client.post(
            "/api/v1/auth/register",
            json={
                "full_name": "Escalation Attempt",
                "email": "esc@clinic.org",
                "password": "StrongPassword123!",
                "role": attempted_role,
            },
        )
        assert res.status_code == 403

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_admin_user_update_rejects_role_field_escalation(self, mock_get_col):
        admin = _make_user("admin")
        mock_get_col.return_value = _make_col(find_one_val=admin)
        res = client.patch(
            f"/api/v1/admin/users/{ObjectId()}",
            json={"role": "admin", "full_name": "Target User"},
            headers=_auth_header(admin),
        )
        assert res.status_code == 422

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_cross_physiotherapist_isolation(self, mock_get_col):
        physio_a = _make_user("physiotherapist", email="physioa@clinic.org")
        physio_b = _make_user("physiotherapist", email="physiob@clinic.org")
        patient_c_id = ObjectId()
        patient_c_profile = {
            "_id": patient_c_id,
            "user_id": ObjectId(),
            "assigned_therapist_id": physio_b["_id"],
        }
        other_asgn_id = ObjectId()
        other_asgn = {
            "_id": other_asgn_id,
            "patient_id": patient_c_id,
            "therapist_id": physio_b["_id"],
            "exercise_id": ObjectId(),
            "exercise_slug": "shoulder-abduction-scapular",
            "status": "active",
        }

        mock_get_col.side_effect = lambda name: {
            "users": _make_col(find_one_val=physio_a),
            "patients": _make_col(find_one_val=patient_c_profile),
            "therapists": _make_col(find_one_val=None),
            "exercise_assignments": _make_col(find_one_val=other_asgn),
        }.get(name, _make_col())

        headers = _auth_header(physio_a)
        assert client.get(f"/api/v1/therapist/patients/{patient_c_id}/progress", headers=headers).status_code == 403
        assert client.get(f"/api/v1/therapist/patients/{patient_c_id}/report/pdf", headers=headers).status_code == 403
        assert client.post(
            f"/api/v1/therapist/patients/{patient_c_id}/notes",
            json={"note": "Unauthorized clinical note"},
            headers=headers,
        ).status_code == 403
        assert client.get(f"/api/v1/assignments/{other_asgn_id}", headers=headers).status_code == 403
        assert client.put(f"/api/v1/assignments/{other_asgn_id}", json={"prescribed_reps": 20}, headers=headers).status_code == 403
        assert client.delete(f"/api/v1/assignments/{other_asgn_id}", headers=headers).status_code == 403

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_cross_patient_isolation_notifications_and_sessions(self, mock_get_col):
        patient_a = _make_user("patient", email="pa@clinic.org")
        patient_b = _make_user("patient", email="pb@clinic.org")
        notif_b_id = ObjectId()
        asgn_b_id = ObjectId()

        mock_get_col.side_effect = lambda name: {
            "users": _make_col(find_one_val=patient_a),
            "patients": _make_col(find_one_val={"_id": ObjectId(), "user_id": patient_a["_id"]}),
            "notifications": _make_col(
                find_one_val={"_id": notif_b_id, "recipient_user_id": patient_b["_id"], "is_read": False}
            ),
            "exercise_assignments": _make_col(
                find_one_val={
                    "_id": asgn_b_id,
                    "patient_id": patient_b["_id"],
                    "exercise_slug": "shoulder-abduction-scapular",
                }
            ),
            "rehabilitation_sessions": _make_col(find_one_val=None),
        }.get(name, _make_col())

        headers = _auth_header(patient_a)
        assert client.patch(f"/api/v1/notifications/{notif_b_id}/read", headers=headers).status_code == 403
        assert client.post(
            "/api/v1/sessions",
            json={
                "exercise_id": "shoulder-abduction-scapular",
                "exercise_slug": "shoulder-abduction-scapular",
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "assignment_id": str(asgn_b_id),
                "sets_completed": 1,
                "reps_completed": 10,
                "duration_seconds": 60,
            },
            headers=headers,
        ).status_code == 403

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_session_upper_bounds_and_non_patient_blocked(self, mock_get_col):
        patient = _make_user("patient")
        mock_get_col.return_value = _make_col(find_one_val=patient)
        bad_payload = client.post(
            "/api/v1/sessions",
            json={
                "exercise_id": "shoulder-abduction-scapular",
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "sets_completed": 1,
                "reps_completed": 999999,
                "peak_angle_degrees": 999.0,
            },
            headers=_auth_header(patient),
        )
        assert bad_payload.status_code == 422

        admin = _make_user("admin")
        mock_get_col.return_value = _make_col(find_one_val=admin)
        admin_sess = client.post(
            "/api/v1/sessions",
            json={
                "exercise_id": "shoulder-abduction-scapular",
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "sets_completed": 1,
                "reps_completed": 10,
            },
            headers=_auth_header(admin),
        )
        assert admin_sess.status_code == 403


class TestInvalidIdsResponseHygieneAndMiddleware:
    """12, 13 + Rate limiter & Production Config Hardening."""

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_invalid_mongodb_resource_ids_return_400_safely(self, mock_get_col):
        admin = _make_user("admin")
        mock_get_col.return_value = _make_col(find_one_val=admin)
        res_adm = client.patch("/api/v1/admin/users/bad-id", json={"full_name": "Test"}, headers=_auth_header(admin))
        assert res_adm.status_code == 400

        physio = _make_user("physiotherapist")
        mock_get_col.return_value = _make_col(find_one_val=physio)
        res_phy = client.get("/api/v1/therapist/patients/not-an-oid/progress", headers=_auth_header(physio))
        assert res_phy.status_code == 400

        patient = _make_user("patient")
        mock_get_col.return_value = _make_col(find_one_val=patient)
        res_not = client.patch("/api/v1/notifications/invalid-id/read", headers=_auth_header(patient))
        assert res_not.status_code == 400

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_sensitive_fields_never_returned_and_no_store_headers_set(self, mock_get_col):
        admin = _make_user("admin")
        sample_patient = _make_user("patient")
        mock_get_col.return_value = _make_col(find_one_val=admin, find_list=[sample_patient], count_val=1)

        res = client.get("/api/v1/admin/users", headers=_auth_header(admin))
        assert res.status_code == 200
        assert "hashed_password" not in res.text
        assert "$2b$" not in res.text
        assert "no-store" in res.headers.get("cache-control", "")

    def test_rate_limiter_cannot_be_bypassed_by_user_agent_or_xff_spoofing(self):
        test_app = FastAPI()
        test_app.add_middleware(RateLimiterMiddleware, auth_limit=2, auth_window_seconds=30, bypass_in_tests=False)

        @test_app.post("/api/v1/auth/login")
        def dummy_login():
            return {"ok": True}

        tc = TestClient(test_app)
        assert tc.post("/api/v1/auth/login", headers={"User-Agent": "testclient", "X-Forwarded-For": "1.1.1.1"}).status_code == 200
        assert tc.post("/api/v1/auth/login", headers={"User-Agent": "testclient", "X-Forwarded-For": "2.2.2.2"}).status_code == 200
        throttled = tc.post("/api/v1/auth/login", headers={"User-Agent": "testclient", "X-Forwarded-For": "3.3.3.3"})
        assert throttled.status_code == 429

    def test_production_settings_rejects_weak_jwt_secret_and_wildcard_cors(self, tmp_path, monkeypatch):
        monkeypatch.delenv("MONGODB_URI", raising=False)
        monkeypatch.delenv("JWT_SECRET_KEY", raising=False)

        weak_jwt_env = tmp_path / ".env.weak"
        weak_jwt_env.write_text(
            'ENVIRONMENT="production"\n'
            'MONGODB_URI="mongodb+srv://u:p@cluster0.example.mongodb.net/ai_rehab_coach"\n'
            'JWT_SECRET_KEY="CHANGE_ME_BEFORE_PRODUCTION"\n',
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="JWT_SECRET_KEY"):
            Settings(_env_file=str(weak_jwt_env))

        wildcard_cors_env = tmp_path / ".env.cors"
        wildcard_cors_env.write_text(
            'ENVIRONMENT="production"\n'
            'MONGODB_URI="mongodb+srv://u:p@cluster0.example.mongodb.net/ai_rehab_coach"\n'
            'JWT_SECRET_KEY="0123456789abcdef0123456789abcdef_strong_key"\n'
            'BACKEND_CORS_ORIGINS="*"\n',
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="wildcard"):
            Settings(_env_file=str(wildcard_cors_env))
