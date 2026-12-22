"""Phase 13 — Comprehensive Security & Privacy Audit Regression Tests (PostgreSQL)."""

from datetime import datetime, timedelta, timezone
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jose import jwt

from backend.app.core.config import Settings
from backend.app.core.middleware import RateLimiterMiddleware
from backend.app.core.security import ALGORITHM, create_access_token
from backend.app.factory import create_application
from backend.tests.pg_test_utils import make_auth_headers, use_pg_test_db

app = create_application()
client = TestClient(app, raise_server_exceptions=False)


class TestAuthenticationAndTokenSecurity:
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
        expired = create_access_token(subject=str(uuid.uuid4()), expires_delta=timedelta(seconds=-10))
        assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401

        tampered = create_access_token(subject=str(uuid.uuid4())) + "corrupted"
        assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tampered}"}).status_code == 401

        from backend.app.core.config import settings

        no_exp = jwt.encode({"sub": str(uuid.uuid4()), "type": "access"}, settings.JWT_SECRET_KEY, algorithm=ALGORITHM)
        assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {no_exp}"}).status_code == 401

    def test_token_issued_before_password_change_is_rejected(self):
        with use_pg_test_db() as db:
            future_reset = datetime.now(timezone.utc) + timedelta(minutes=5)
            user = db.seed_user(email="pat@clinic.org", role="patient", password_changed_at=future_reset)
            old_token = create_access_token(subject=str(user.id))
            res = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {old_token}"})
        assert res.status_code == 401

    def test_login_does_not_leak_account_existence_or_password_hash(self):
        with use_pg_test_db() as db:
            db.seed_user(email="known@clinic.org", role="patient", password="StrongPassword123!")
            res_missing = client.post(
                "/api/v1/auth/login",
                json={"email": "unknown@clinic.org", "password": "SomePassword123!"},
            )
            res_wrong = client.post(
                "/api/v1/auth/login",
                json={"email": "known@clinic.org", "password": "WrongPassword123!"},
            )
        assert res_missing.status_code == 401 and res_wrong.status_code == 401
        assert res_missing.json()["message"] == res_wrong.json()["message"]


class TestRBACAndCrossTenantIsolation:
    def test_non_admin_blocked_from_admin_and_provisioning_endpoints(self):
        with use_pg_test_db() as db:
            for role in ("patient", "physiotherapist", "therapist"):
                actor = db.seed_user(email=f"{role}@clinic.org", role=role)
                headers = make_auth_headers(actor)
                assert client.get("/api/v1/admin/overview", headers=headers).status_code == 403
                assert client.get("/api/v1/admin/users", headers=headers).status_code == 403
                assert client.patch(f"/api/v1/admin/users/{uuid.uuid4()}", json={"full_name": "X"}, headers=headers).status_code == 403
                assert (
                    client.patch(
                        f"/api/v1/admin/patients/{uuid.uuid4()}/assign",
                        json={"therapist_user_id": str(uuid.uuid4())},
                        headers=headers,
                    ).status_code
                    == 403
                )
                assert (
                    client.post(
                        "/api/v1/auth/admin/users",
                        json={
                            "full_name": "Evil User",
                            "email": "evil@clinic.org",
                            "password": "Password123!",
                            "role": "admin",
                        },
                        headers=headers,
                    ).status_code
                    == 403
                )

    @pytest.mark.parametrize("attempted_role", ["admin", "physiotherapist", "therapist"])
    def test_public_registration_rejects_privileged_roles(self, attempted_role):
        with use_pg_test_db():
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

    def test_admin_user_update_rejects_role_field_escalation(self):
        with use_pg_test_db() as db:
            admin = db.seed_user(email="admin@clinic.org", role="admin")
            res = client.patch(
                f"/api/v1/admin/users/{uuid.uuid4()}",
                json={"role": "admin", "full_name": "Target User"},
                headers=make_auth_headers(admin),
            )
        assert res.status_code == 422

    def test_cross_physiotherapist_isolation(self):
        with use_pg_test_db() as db:
            physio_a = db.seed_user(email="physioa@clinic.org", role="physiotherapist")
            physio_b = db.seed_user(email="physiob@clinic.org", role="physiotherapist")
            pat_c = db.seed_user(email="patc@clinic.org", role="patient")
            prof_c = db.seed_patient(user_id=pat_c.id, assigned_therapist_user_id=physio_b.id)
            ex = db.seed_exercise(slug="shoulder-abduction-scapular", name="Shoulder Abduction (Scapular Plane)")
            other_asgn = db.seed_assignment(
                patient_user_id=pat_c.id,
                therapist_user_id=physio_b.id,
                exercise_id=ex.id,
                exercise_slug=ex.slug,
                exercise_name=ex.name,
            )

            headers = make_auth_headers(physio_a)
            assert client.get(f"/api/v1/therapist/patients/{prof_c.id}/progress", headers=headers).status_code == 403
            assert client.get(f"/api/v1/therapist/patients/{prof_c.id}/report/pdf", headers=headers).status_code == 403
            assert (
                client.post(
                    f"/api/v1/therapist/patients/{prof_c.id}/notes",
                    json={"note": "Unauthorized clinical note"},
                    headers=headers,
                ).status_code
                == 403
            )
            assert client.get(f"/api/v1/assignments/{other_asgn.id}", headers=headers).status_code == 403
            assert client.put(f"/api/v1/assignments/{other_asgn.id}", json={"prescribed_reps": 20}, headers=headers).status_code == 403
            assert client.delete(f"/api/v1/assignments/{other_asgn.id}", headers=headers).status_code == 403

    def test_cross_patient_isolation_notifications_and_sessions(self):
        with use_pg_test_db() as db:
            patient_a = db.seed_user(email="pa@clinic.org", role="patient")
            patient_b = db.seed_user(email="pb@clinic.org", role="patient")
            physio = db.seed_user(email="pt@clinic.org", role="physiotherapist")
            notif_b = db.seed_notification(recipient_user_id=patient_b.id)
            ex = db.seed_exercise(slug="shoulder-abduction-scapular", name="Shoulder Abduction (Scapular Plane)")
            asgn_b = db.seed_assignment(
                patient_user_id=patient_b.id,
                therapist_user_id=physio.id,
                exercise_id=ex.id,
                exercise_slug=ex.slug,
                exercise_name=ex.name,
            )

            headers = make_auth_headers(patient_a)
            assert client.patch(f"/api/v1/notifications/{notif_b.id}/read", headers=headers).status_code == 403
            assert (
                client.post(
                    "/api/v1/sessions",
                    json={
                        "exercise_id": "shoulder-abduction-scapular",
                        "exercise_slug": "shoulder-abduction-scapular",
                        "exercise_name": "Shoulder Abduction (Scapular Plane)",
                        "assignment_id": str(asgn_b.id),
                        "sets_completed": 1,
                        "reps_completed": 10,
                        "duration_seconds": 60,
                    },
                    headers=headers,
                ).status_code
                == 403
            )

    def test_session_upper_bounds_and_non_patient_blocked(self):
        with use_pg_test_db() as db:
            patient = db.seed_user(email="p@clinic.org", role="patient")
            bad_payload = client.post(
                "/api/v1/sessions",
                json={
                    "exercise_id": "shoulder-abduction-scapular",
                    "exercise_name": "Shoulder Abduction (Scapular Plane)",
                    "sets_completed": 1,
                    "reps_completed": 999999,
                    "peak_angle_degrees": 999.0,
                },
                headers=make_auth_headers(patient),
            )
            assert bad_payload.status_code == 422

            admin = db.seed_user(email="admin@clinic.org", role="admin")
            admin_sess = client.post(
                "/api/v1/sessions",
                json={
                    "exercise_id": "shoulder-abduction-scapular",
                    "exercise_name": "Shoulder Abduction (Scapular Plane)",
                    "sets_completed": 1,
                    "reps_completed": 10,
                },
                headers=make_auth_headers(admin),
            )
            assert admin_sess.status_code == 403


class TestInvalidIdsResponseHygieneAndMiddleware:
    def test_invalid_resource_ids_return_400_safely(self):
        with use_pg_test_db() as db:
            admin = db.seed_user(email="admin@clinic.org", role="admin")
            physio = db.seed_user(email="pt@clinic.org", role="physiotherapist")
            patient = db.seed_user(email="pat@clinic.org", role="patient")

            assert (
                client.patch(
                    "/api/v1/admin/users/bad-id",
                    json={"full_name": "Test"},
                    headers=make_auth_headers(admin),
                ).status_code
                == 400
            )
            assert (
                client.get(
                    "/api/v1/therapist/patients/not-a-uuid/progress",
                    headers=make_auth_headers(physio),
                ).status_code
                == 400
            )
            assert (
                client.patch(
                    "/api/v1/notifications/invalid-id/read",
                    headers=make_auth_headers(patient),
                ).status_code
                == 400
            )

    def test_sensitive_fields_never_returned_and_no_store_headers_set(self):
        with use_pg_test_db() as db:
            admin = db.seed_user(email="admin@clinic.org", role="admin")
            db.seed_user(email="pat@clinic.org", role="patient")
            res = client.get("/api/v1/admin/users", headers=make_auth_headers(admin))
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
        assert tc.post("/api/v1/auth/login", headers={"User-Agent": "testclient", "X-Forwarded-For": "3.3.3.3"}).status_code == 429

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
