"""Phase 17 — Patient Prescribed Routine, Notifications & Recovery Milestone Tests (PostgreSQL)."""

import asyncio
import uuid

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend.app.factory import create_application
from backend.app.models.notification import NotificationType
from backend.app.services import notification_service
from backend.app.services.assignment_service import get_my_active_routine
from backend.tests.pg_test_utils import make_auth_headers, use_pg_test_db

app = create_application()
client = TestClient(app, raise_server_exceptions=False)

_MY_ROUTINE_URL = "/api/v1/assignments/my-routine"
_NOTIFICATIONS_URL = "/api/v1/notifications"


def _run_async(coro):
    return asyncio.run(coro)


class TestMyRoutineEndpoint:
    def test_unauthenticated_request_rejected(self):
        assert client.get(_MY_ROUTINE_URL).status_code == 401

    def test_authenticated_patient_gets_routine(self):
        with use_pg_test_db() as db:
            user = db.seed_user(email="patient@rehab.org", role="patient")
            res = client.get(_MY_ROUTINE_URL, headers=make_auth_headers(user))
        assert res.status_code == 200
        body = res.json()
        assert "assignments" in body
        assert body["total"] == 0

    def test_my_routine_returns_only_active_assignments(self):
        with use_pg_test_db() as db:
            patient = db.seed_user(email="patient@rehab.org", role="patient")
            pt = db.seed_user(email="pt@rehab.org", role="physiotherapist")
            ex = db.seed_exercise(slug="shoulder-abduction-scapular", name="Shoulder Abduction (Scapular Plane)")
            db.seed_assignment(
                patient_user_id=patient.id,
                therapist_user_id=pt.id,
                exercise_id=ex.id,
                status="active",
            )
            db.seed_assignment(
                patient_user_id=patient.id,
                therapist_user_id=pt.id,
                exercise_id=ex.id,
                status="paused",
            )

            results = _run_async(get_my_active_routine(str(patient.id)))
        assert len(results) == 1
        assert all(r.status == "active" for r in results)


class TestNotificationsEndpoint:
    def test_unauthenticated_request_rejected(self):
        assert client.get(_NOTIFICATIONS_URL).status_code == 401

    def test_authenticated_user_can_fetch_notifications(self):
        with use_pg_test_db() as db:
            user = db.seed_user(email="patient@rehab.org", role="patient")
            db.seed_notification(recipient_user_id=user.id, type="milestone_unlocked")
            res = client.get(_NOTIFICATIONS_URL, headers=make_auth_headers(user))
        assert res.status_code == 200
        assert res.json()["total"] == 1

    def test_notification_response_schema(self):
        with use_pg_test_db() as db:
            user = db.seed_user(email="patient@rehab.org", role="patient")
            db.seed_notification(recipient_user_id=user.id, is_read=False)
            db.seed_notification(recipient_user_id=user.id, is_read=True)
            result = _run_async(notification_service.get_patient_notifications(str(user.id)))
        assert result.total == 2
        assert result.unread_count == 1
        assert len(result.notifications) == 2


class TestMarkNotificationReadEndpoint:
    def test_unauthenticated_request_rejected(self):
        assert client.patch(f"{_NOTIFICATIONS_URL}/{uuid.uuid4()}/read").status_code == 401

    def test_invalid_id_returns_400(self):
        with use_pg_test_db() as db:
            user = db.seed_user(email="patient@rehab.org", role="patient")
            try:
                _run_async(notification_service.mark_notification_as_read(str(user.id), "not-a-valid-id"))
                raise AssertionError("Expected HTTPException")
            except HTTPException as exc:
                assert exc.status_code == 400

    def test_mark_read_ownership_enforcement(self):
        with use_pg_test_db() as db:
            owner = db.seed_user(email="owner@rehab.org", role="patient")
            other = db.seed_user(email="other@rehab.org", role="patient")
            notif = db.seed_notification(recipient_user_id=owner.id)
            try:
                _run_async(notification_service.mark_notification_as_read(str(other.id), str(notif.id)))
                raise AssertionError("Expected HTTPException")
            except HTTPException as exc:
                assert exc.status_code == 403

    def test_mark_read_not_found_returns_404(self):
        with use_pg_test_db() as db:
            user = db.seed_user(email="patient@rehab.org", role="patient")
            try:
                _run_async(notification_service.mark_notification_as_read(str(user.id), str(uuid.uuid4())))
                raise AssertionError("Expected HTTPException")
            except HTTPException as exc:
                assert exc.status_code == 404


class TestMilestoneEngine:
    def test_consistency_milestone_triggered_at_3_sessions(self):
        with use_pg_test_db() as db:
            user = db.seed_user(email="patient@rehab.org", role="patient")
            for _ in range(3):
                db.seed_session(patient_user_id=user.id, average_form_accuracy_pct=70.0, peak_angle_degrees=90.0)
            results = _run_async(
                notification_service.evaluate_recovery_milestones(
                    str(user.id),
                    {"average_form_accuracy_pct": 70.0, "peak_angle_degrees": 90.0},
                )
            )
        titles = [r.title for r in results]
        assert any("3 Sessions" in t for t in titles)

    def test_milestone_idempotency_prevents_duplicates(self):
        with use_pg_test_db() as db:
            user = db.seed_user(email="patient@rehab.org", role="patient")
            for _ in range(3):
                db.seed_session(patient_user_id=user.id, average_form_accuracy_pct=70.0, peak_angle_degrees=90.0)
            db.seed_notification(
                recipient_user_id=user.id,
                type="milestone_unlocked",
                category="progress",
                title="Activity Streak — First 3 Sessions",
                event_key="milestone:sessions_gte_3",
            )
            results = _run_async(
                notification_service.evaluate_recovery_milestones(
                    str(user.id),
                    {"average_form_accuracy_pct": 70.0, "peak_angle_degrees": 90.0},
                )
            )
        assert [r for r in results if "3 Sessions" in r.title] == []

    def test_form_milestone_triggered_at_90_percent(self):
        with use_pg_test_db() as db:
            user = db.seed_user(email="patient@rehab.org", role="patient")
            db.seed_session(patient_user_id=user.id, average_form_accuracy_pct=95.0, peak_angle_degrees=80.0)
            results = _run_async(
                notification_service.evaluate_recovery_milestones(
                    str(user.id),
                    {"average_form_accuracy_pct": 95.0, "peak_angle_degrees": 80.0},
                )
            )
        assert any("Form" in r.title for r in results)

    def test_rom_milestone_triggered_at_120_degrees(self):
        with use_pg_test_db() as db:
            user = db.seed_user(email="patient@rehab.org", role="patient")
            db.seed_session(patient_user_id=user.id, average_form_accuracy_pct=70.0, peak_angle_degrees=125.0)
            results = _run_async(
                notification_service.evaluate_recovery_milestones(
                    str(user.id),
                    {"average_form_accuracy_pct": 70.0, "peak_angle_degrees": 125.0},
                )
            )
        assert any("ROM" in r.title or "120" in r.title for r in results)

    def test_milestone_language_is_neutral(self):
        with use_pg_test_db() as db:
            user = db.seed_user(email="patient@rehab.org", role="patient")
            for _ in range(5):
                db.seed_session(patient_user_id=user.id, average_form_accuracy_pct=95.0, peak_angle_degrees=125.0)
            results = _run_async(
                notification_service.evaluate_recovery_milestones(
                    str(user.id),
                    {"average_form_accuracy_pct": 95.0, "peak_angle_degrees": 125.0},
                )
            )
        forbidden = ["cleared", "discharged", "recovered", "cured", "diagnosis", "prescribe"]
        for notif in results:
            text = (notif.title + " " + notif.message).lower()
            for phrase in forbidden:
                assert phrase not in text


class TestNotificationServiceUnit:
    def test_notification_type_enum_values(self):
        assert NotificationType.MILESTONE_UNLOCKED.value == "milestone_unlocked"
        assert NotificationType.ROUTINE_REMINDER.value == "routine_reminder"
        assert NotificationType.CLINICAL_FEEDBACK.value == "clinical_feedback"
        assert NotificationType.KINEMATIC_ALERT.value == "kinematic_alert"
        assert NotificationType.SYSTEM.value == "system"

    def test_create_notification_inserts_row(self):
        with use_pg_test_db() as db:
            user = db.seed_user(email="patient@rehab.org", role="patient")
            result = _run_async(
                notification_service.create_notification(
                    recipient_user_id=str(user.id),
                    notification_type=NotificationType.ROUTINE_REMINDER,
                    title="Test Reminder",
                    message="Time to do your exercises.",
                    action_url="#session",
                )
            )
        assert result is not None
        assert result.title == "Test Reminder"
        assert result.type == NotificationType.ROUTINE_REMINDER.value
        assert result.is_read is False
