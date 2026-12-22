"""Phase 24 — Notifications & Communication Enhancements Backend Tests (PostgreSQL)."""

import asyncio

from fastapi.testclient import TestClient

from backend.app.factory import create_application
from backend.app.models.notification import NotificationType
from backend.app.models.sql_models import NotificationORM
from backend.app.schemas.admin import AdminAssignPatientRequest
from backend.app.schemas.assignment import AssignmentCreateRequest, AssignmentUpdateRequest
from backend.app.schemas.billing import InvoiceCreateRequest, InvoiceUpdateRequest, InvoiceVoidRequest
from backend.app.schemas.session import SessionCreateRequest
from backend.app.services import (
    admin_service,
    assignment_service,
    billing_service,
    notification_service,
    session_service,
)
from backend.tests.pg_test_utils import make_auth_headers, use_pg_test_db

app = create_application()
client = TestClient(app, raise_server_exceptions=False)


def _seed_store(db):
    admin = db.seed_user(email="admin@clinic.org", full_name="Clinic Admin", role="admin")
    physio = db.seed_user(email="physio@clinic.org", full_name="Dr. Physio", role="physiotherapist")
    patient = db.seed_user(email="patient@clinic.org", full_name="Jane Patient", role="patient")
    other_patient = db.seed_user(email="other@clinic.org", full_name="Other Patient", role="patient")
    profile = db.seed_patient(
        user_id=patient.id,
        assigned_therapist_user_id=physio.id,
        injury_condition="Rotator Cuff",
        affected_side="right",
        protocol_stage="Phase 1",
    )
    db.seed_therapist(user_id=physio.id)
    ex = db.seed_exercise(slug="shoulder-abduction-scapular", name="Shoulder Abduction (Scapular Plane)")
    return {
        "admin": admin,
        "physio": physio,
        "patient": patient,
        "other_patient": other_patient,
        "profile": profile,
        "exercise": ex,
    }


def _run(coro):
    return asyncio.run(coro)


def test_unified_multi_role_notifications_filtering_and_isolation():
    with use_pg_test_db() as db:
        actors = _seed_store(db)

        n_pat_appt = _run(
            notification_service.create_notification(
                str(actors["patient"].id),
                NotificationType.APPOINTMENT_CREATED,
                "Appt Scheduled",
                "Session booked for tomorrow.",
                action_url="#patient-dashboard",
                event_key="appt:1",
            )
        )
        n_pat_bill = _run(
            notification_service.create_notification(
                str(actors["patient"].id),
                NotificationType.BILLING_INVOICE,
                "Invoice Issued",
                "INV-001 ready.",
                action_url="#patient-billing",
                event_key="bill:1",
            )
        )
        _run(
            notification_service.create_notification(
                str(actors["physio"].id),
                NotificationType.PATIENT_ASSIGNED,
                "Patient Assigned",
                "Jane Patient added to caseload.",
                action_url="#physio-dashboard",
                event_key="pt:1",
            )
        )
        _run(
            notification_service.create_notification(
                str(actors["admin"].id),
                NotificationType.APPOINTMENT_CANCELLED,
                "Appointment Cancelled",
                "Check clinic schedule.",
                action_url="#admin-appointments",
                event_key="adm:1",
            )
        )

        assert client.get("/api/v1/notifications/unread-count").status_code == 401
        assert client.patch("/api/v1/notifications/read-all").status_code == 401
        assert client.get("/api/v1/notifications/preferences").status_code == 401

        pat_res = client.get("/api/v1/notifications", headers=make_auth_headers(actors["patient"]))
        assert pat_res.status_code == 200
        pat_body = pat_res.json()
        assert pat_body["total"] == 2
        assert pat_body["unread_count"] == 2
        assert pat_body["category_unread_counts"]["appointments"] == 1
        assert pat_body["category_unread_counts"]["billing"] == 1

        bill_only = client.get("/api/v1/notifications?category=billing", headers=make_auth_headers(actors["patient"]))
        assert bill_only.status_code == 200
        assert bill_only.json()["total"] == 1
        assert bill_only.json()["notifications"][0]["category"] == "billing"

        bad_cat = client.get("/api/v1/notifications?category=unknown_cat", headers=make_auth_headers(actors["patient"]))
        assert bad_cat.status_code == 422

        other_list = client.get("/api/v1/notifications", headers=make_auth_headers(actors["other_patient"]))
        assert other_list.status_code == 200 and other_list.json()["total"] == 0
        assert (
            client.patch(
                f"/api/v1/notifications/{n_pat_appt.id}/read",
                headers=make_auth_headers(actors["other_patient"]),
            ).status_code
            == 403
        )

        assert (
            client.get("/api/v1/notifications/unread-count", headers=make_auth_headers(actors["physio"])).json()["unread_count"]
            == 1
        )
        assert (
            client.get("/api/v1/notifications/unread-count", headers=make_auth_headers(actors["admin"])).json()["unread_count"]
            == 1
        )

        mark_cat = client.patch(
            "/api/v1/notifications/read-all?category=billing",
            headers=make_auth_headers(actors["patient"]),
        )
        assert mark_cat.status_code == 200
        assert mark_cat.json()["updated_count"] == 1
        assert mark_cat.json()["unread_count"] == 1

        unread_only = client.get("/api/v1/notifications?unread_only=true", headers=make_auth_headers(actors["patient"]))
        assert unread_only.status_code == 200
        assert unread_only.json()["total"] == 1
        assert unread_only.json()["notifications"][0]["id"] == n_pat_appt.id

        all_history = client.get("/api/v1/notifications", headers=make_auth_headers(actors["patient"]))
        assert all_history.json()["total"] == 2
        assert any(
            n["id"] == n_pat_bill.id and n["is_read"] is True and n["read_at"] is not None
            for n in all_history.json()["notifications"]
        )


def test_preferences_deduplication_and_history_preservation():
    with use_pg_test_db() as db:
        actors = _seed_store(db)
        pat_uid = str(actors["patient"].id)

        pref_get = client.get("/api/v1/notifications/preferences", headers=make_auth_headers(actors["patient"]))
        assert pref_get.status_code == 200
        assert pref_get.json()["appointments"] is True
        assert pref_get.json()["billing"] is True
        assert pref_get.json()["rehabilitation"] is True
        assert pref_get.json()["progress"] is True

        _run(
            notification_service.create_notification(
                pat_uid,
                NotificationType.BILLING_INVOICE,
                "Initial Invoice",
                "Existing invoice alert.",
                event_key="inv:initial",
            )
        )

        pref_put = client.put(
            "/api/v1/notifications/preferences",
            headers=make_auth_headers(actors["patient"]),
            json={"billing": False},
        )
        assert pref_put.status_code == 200
        assert pref_put.json()["billing"] is False
        assert pref_put.json()["appointments"] is True

        suppressed = _run(
            notification_service.create_notification(
                pat_uid,
                NotificationType.BILLING_PAYMENT,
                "Suppressed Payment",
                "Should not be inserted while billing=False.",
                event_key="pay:suppressed",
            )
        )
        assert suppressed is None

        prog = _run(
            notification_service.create_notification(
                pat_uid,
                NotificationType.SESSION_COMPLETED,
                "Workout Done",
                "Progress alert still works.",
                event_key="sess:dedup",
            )
        )
        assert prog is not None

        prog_dup = _run(
            notification_service.create_notification(
                pat_uid,
                NotificationType.SESSION_COMPLETED,
                "Workout Done",
                "Duplicate attempt.",
                event_key="sess:dedup",
            )
        )
        assert prog_dup.id == prog.id
        assert len(db.all_rows(NotificationORM)) == 2


def test_event_emitters_for_rehab_billing_and_progress():
    with use_pg_test_db() as db:
        actors = _seed_store(db)
        pat_uid = str(actors["patient"].id)
        physio_uid = str(actors["physio"].id)

        created_rx = _run(
            assignment_service.create_prescription(
                physio_uid,
                AssignmentCreateRequest(
                    patient_id=str(actors["profile"].id),
                    exercise_id=str(actors["exercise"].id),
                    prescribed_sets=3,
                    prescribed_reps=12,
                    frequency_per_week=5,
                ),
            )
        )
        _run(
            assignment_service.update_prescription(
                physio_uid,
                created_rx.id,
                AssignmentUpdateRequest(prescribed_reps=15),
            )
        )

        _run(
            admin_service.assign_patient_to_therapist(
                str(actors["profile"].id),
                AdminAssignPatientRequest(therapist_user_id=physio_uid),
            )
        )

        admin_dict = {"_id": str(actors["admin"].id), "role": "admin", "full_name": "Clinic Admin"}
        inv = _run(
            billing_service.create_invoice(
                admin_dict,
                InvoiceCreateRequest(
                    patient_id=pat_uid,
                    invoice_date="2026-12-17",
                    due_date="2026-12-31",
                    description="Physio Session",
                    quantity=1,
                    unit_price=100.0,
                ),
            )
        )
        _run(billing_service.update_invoice(admin_dict, inv.id, InvoiceUpdateRequest(unit_price=120.0)))
        _run(billing_service.void_invoice(admin_dict, inv.id, InvoiceVoidRequest(void_reason="Entered in error")))

        _run(
            session_service.create_session(
                SessionCreateRequest(
                    exercise_id=str(actors["exercise"].id),
                    exercise_slug="shoulder-abduction-scapular",
                    exercise_name="Shoulder Abduction (Scapular Plane)",
                    sets_completed=3,
                    reps_completed=12,
                    duration_seconds=95,
                    average_form_accuracy_pct=85.0,
                    peak_angle_degrees=110.0,
                ),
                patient_id=pat_uid,
            )
        )

        types_by_recipient = [
            (str(n.recipient_user_id), n.type, n.category)
            for n in db.all_rows(NotificationORM)
        ]
        assert (pat_uid, NotificationType.PRESCRIPTION_ASSIGNED.value, "rehabilitation") in types_by_recipient
        assert (pat_uid, NotificationType.PRESCRIPTION_UPDATED.value, "rehabilitation") in types_by_recipient
        assert (pat_uid, NotificationType.PATIENT_ASSIGNED.value, "rehabilitation") in types_by_recipient
        assert (physio_uid, NotificationType.PATIENT_ASSIGNED.value, "rehabilitation") in types_by_recipient
        assert (pat_uid, NotificationType.BILLING_INVOICE.value, "billing") in types_by_recipient
        assert (pat_uid, NotificationType.SESSION_COMPLETED.value, "progress") in types_by_recipient
        assert (physio_uid, NotificationType.SESSION_COMPLETED.value, "progress") in types_by_recipient
