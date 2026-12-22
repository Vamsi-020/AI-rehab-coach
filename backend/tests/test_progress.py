"""Phase 15 — Progress Analytics Endpoint Tests (PostgreSQL)."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from backend.app.factory import create_application
from backend.tests.pg_test_utils import make_auth_headers, use_pg_test_db

app = create_application()
client = TestClient(app, raise_server_exceptions=False)

_ANALYTICS_URL = "/api/v1/progress/analytics"
_HISTORY_URL = "/api/v1/progress/history"
_EXERCISES_URL = "/api/v1/progress/exercises"
_ME_URL = "/api/v1/progress/me"


class TestPhase15AuthGuards:
    def test_analytics_requires_auth(self):
        assert client.get(_ANALYTICS_URL).status_code == 401

    def test_history_requires_auth(self):
        assert client.get(_HISTORY_URL).status_code == 401

    def test_exercises_requires_auth(self):
        assert client.get(_EXERCISES_URL).status_code == 401

    def test_analytics_bad_token_returns_401(self):
        assert client.get(_ANALYTICS_URL, headers={"Authorization": "Bearer bad.jwt"}).status_code == 401

    def test_history_bad_token_returns_401(self):
        assert client.get(_HISTORY_URL, headers={"Authorization": "Bearer not.a.token"}).status_code == 401

    def test_exercises_bad_token_returns_401(self):
        assert client.get(_EXERCISES_URL, headers={"Authorization": "Bearer garbage"}).status_code == 401


class TestPhase14Regression:
    def test_progress_me_still_requires_auth(self):
        assert client.get(_ME_URL).status_code == 401

    def test_progress_me_bad_token_still_401(self):
        assert client.get(_ME_URL, headers={"Authorization": "Bearer bad.token"}).status_code == 401


class TestAnalyticsEmptyHistory:
    def test_analytics_empty_returns_zero_state(self):
        with use_pg_test_db() as db:
            user = db.seed_user(email="patient@test.com", full_name="Test Patient")
            res = client.get(_ANALYTICS_URL, headers=make_auth_headers(user))
        assert res.status_code == 200
        data = res.json()
        assert data["session_count"] == 0
        assert data["total_reps_completed"] == 0
        assert data["avg_form_accuracy_pct"] == 0.0
        assert data["quality_trend"] == []
        assert data["reps_trend"] == []
        assert data["exercise_breakdown"] == []
        assert data["recent_sessions"] == []
        assert "disclaimer" in data


class TestAnalyticsWithData:
    def test_analytics_computes_correct_counts(self):
        with use_pg_test_db() as db:
            user = db.seed_user(email="patient@test.com", full_name="Test Patient")
            now = datetime.now(timezone.utc)
            db.seed_session(
                patient_user_id=user.id,
                exercise_slug="shoulder-abduction-scapular",
                exercise_name="Shoulder Abduction (Scapular Plane)",
                average_form_accuracy_pct=90.0,
                reps_completed=12,
                created_at=now,
            )
            db.seed_session(
                patient_user_id=user.id,
                exercise_slug="shoulder-abduction-scapular",
                exercise_name="Shoulder Abduction (Scapular Plane)",
                average_form_accuracy_pct=80.0,
                reps_completed=10,
                created_at=now - timedelta(days=1),
            )
            db.seed_session(
                patient_user_id=user.id,
                exercise_slug="shoulder-abduction-scapular",
                exercise_name="Shoulder Abduction (Scapular Plane)",
                average_form_accuracy_pct=85.0,
                reps_completed=11,
                created_at=now - timedelta(days=2),
            )
            res = client.get(_ANALYTICS_URL, headers=make_auth_headers(user))

        assert res.status_code == 200
        data = res.json()
        assert data["session_count"] == 3
        assert data["total_reps_completed"] == 33
        assert abs(data["avg_form_accuracy_pct"] - 85.0) < 0.5
        assert len(data["quality_trend"]) == 3
        assert len(data["reps_trend"]) == 3
        assert "disclaimer" in data

    def test_analytics_response_schema_valid(self):
        with use_pg_test_db() as db:
            user = db.seed_user(email="patient@test.com", full_name="Test Patient")
            db.seed_session(patient_user_id=user.id, average_form_accuracy_pct=92.0, reps_completed=10)
            res = client.get(_ANALYTICS_URL, headers=make_auth_headers(user))
        assert res.status_code == 200
        data = res.json()
        for field in (
            "patient_id",
            "session_count",
            "total_reps_completed",
            "avg_form_accuracy_pct",
            "weekly_adherence_pct",
            "active_streak_days",
            "overall_score",
            "quality_trend",
            "reps_trend",
            "exercise_breakdown",
            "recent_sessions",
            "disclaimer",
        ):
            assert field in data, f"Missing field: {field}"


class TestSessionHistory:
    def test_history_requires_auth(self):
        assert client.get(_HISTORY_URL).status_code == 401

    def test_history_returns_paginated_sessions(self):
        with use_pg_test_db() as db:
            user = db.seed_user(email="patient@test.com", full_name="Test Patient")
            now = datetime.now(timezone.utc)
            for i in range(5):
                db.seed_session(
                    patient_user_id=user.id,
                    exercise_slug="shoulder-abduction-scapular",
                    exercise_name="Shoulder Abduction (Scapular Plane)",
                    created_at=now - timedelta(days=i),
                )
            res = client.get(f"{_HISTORY_URL}?page=1&page_size=10", headers=make_auth_headers(user))
        assert res.status_code == 200
        data = res.json()
        assert data["page"] == 1
        assert data["page_size"] == 10
        assert data["total"] == 5
        assert len(data["sessions"]) == 5

    def test_history_invalid_pagination_returns_422(self):
        with use_pg_test_db() as db:
            user = db.seed_user(email="patient@test.com", full_name="Test Patient")
            res = client.get(f"{_HISTORY_URL}?page=0", headers=make_auth_headers(user))
        assert res.status_code == 422


class TestExerciseProgress:
    def test_exercises_returns_breakdown(self):
        with use_pg_test_db() as db:
            user = db.seed_user(email="patient@test.com", full_name="Test Patient")
            db.seed_session(
                patient_user_id=user.id,
                exercise_slug="shoulder-abduction-scapular",
                exercise_name="Shoulder Abduction (Scapular Plane)",
                average_form_accuracy_pct=91.0,
                reps_completed=12,
            )
            db.seed_session(
                patient_user_id=user.id,
                exercise_slug="shoulder-abduction-scapular",
                exercise_name="Shoulder Abduction (Scapular Plane)",
                average_form_accuracy_pct=88.0,
                reps_completed=12,
            )
            db.seed_session(
                patient_user_id=user.id,
                exercise_slug="shoulder-external-rotation",
                exercise_name="Shoulder External Rotation",
                average_form_accuracy_pct=82.0,
                reps_completed=10,
            )
            res = client.get(_EXERCISES_URL, headers=make_auth_headers(user))
        assert res.status_code == 200
        data = res.json()
        assert isinstance(data, list)
        abd = next((e for e in data if "Abduction" in e["exercise_name"]), None)
        assert abd is not None
        assert abd["session_count"] == 2
        assert abd["total_reps"] == 24

    def test_exercises_empty_returns_empty_list(self):
        with use_pg_test_db() as db:
            user = db.seed_user(email="patient@test.com", full_name="Test Patient")
            res = client.get(_EXERCISES_URL, headers=make_auth_headers(user))
        assert res.status_code == 200
        assert res.json() == []


class TestPatientDataIsolation:
    def test_analytics_has_no_patient_id_param(self):
        assert client.get(f"{_ANALYTICS_URL}?patient_id=someotherid").status_code == 401

    def test_history_has_no_patient_id_param(self):
        assert client.get(f"{_HISTORY_URL}?patient_id=someotherid").status_code == 401

    def test_exercises_has_no_patient_id_param(self):
        assert client.get(f"{_EXERCISES_URL}?patient_id=someotherid").status_code == 401


class TestPerformanceLabel:
    def test_label_for_accuracy(self):
        from backend.app.services.analytics_service import _performance_label

        assert _performance_label(98.0) == "Excellent"
        assert _performance_label(95.0) == "Excellent"
        assert _performance_label(90.0) == "Good"
        assert _performance_label(85.0) == "Good"
        assert _performance_label(75.0) == "Fair"
        assert _performance_label(70.0) == "Fair"
        assert _performance_label(60.0) == "Needs Improvement"
        assert _performance_label(0.0) == "Needs Improvement"


class TestStreakComputation:
    def test_streak_with_no_sessions(self):
        from backend.app.services.analytics_service import _compute_streak

        assert _compute_streak([]) == 0

    def test_streak_with_consecutive_days(self):
        from backend.app.services.analytics_service import _compute_streak

        today = datetime.now(timezone.utc)
        docs = [
            {"created_at": today},
            {"created_at": today - timedelta(days=1)},
            {"created_at": today - timedelta(days=2)},
        ]
        assert _compute_streak(docs) == 3

    def test_streak_breaks_on_gap(self):
        from backend.app.services.analytics_service import _compute_streak

        today = datetime.now(timezone.utc)
        docs = [
            {"created_at": today},
            {"created_at": today - timedelta(days=2)},
        ]
        assert _compute_streak(docs) == 1
