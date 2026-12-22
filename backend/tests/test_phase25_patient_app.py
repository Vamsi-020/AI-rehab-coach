"""Phase 25 — Separate Mobile-First Patient App Backend Isolation & Ownership Tests (PostgreSQL)."""

from fastapi.testclient import TestClient

from backend.app.factory import create_application
from backend.tests.pg_test_utils import make_auth_headers, use_pg_test_db

app = create_application()
client = TestClient(app, raise_server_exceptions=False)


def _seed_patient_app_world(db):
    admin = db.seed_user(email="admin@clinic.org", full_name="Admin", role="admin")
    physio = db.seed_user(email="pt@clinic.org", full_name="Dr. PT", role="physiotherapist")
    p1 = db.seed_user(email="p1@clinic.org", full_name="Patient One", role="patient")
    p2 = db.seed_user(email="p2@clinic.org", full_name="Patient Two", role="patient")

    db.seed_patient(user_id=p1.id, assigned_therapist_user_id=physio.id, affected_side="right")
    db.seed_patient(user_id=p2.id, assigned_therapist_user_id=physio.id, affected_side="left")

    ex_list = db.seed_default_exercises()
    active_ex = next(e for e in ex_list if e.slug == "shoulder-abduction-scapular")

    rx1 = db.seed_assignment(
        patient_user_id=p1.id,
        therapist_user_id=physio.id,
        exercise_id=active_ex.id,
        exercise_name=active_ex.name,
        exercise_slug=active_ex.slug,
        prescribed_sets=3,
        prescribed_reps=12,
        frequency_per_week=5,
    )
    rx2 = db.seed_assignment(
        patient_user_id=p2.id,
        therapist_user_id=physio.id,
        exercise_id=active_ex.id,
        exercise_name=active_ex.name,
        exercise_slug=active_ex.slug,
        prescribed_sets=3,
        prescribed_reps=15,
        frequency_per_week=4,
    )

    inv2 = db.seed_invoice(
        patient_user_id=p2.id,
        created_by_user_id=admin.id,
        patient_name="Patient Two",
        invoice_number="INV-P2-001",
        quantity=1,
        unit_price=80.0,
    )
    notif2 = db.seed_notification(
        recipient_user_id=p2.id,
        type="billing_invoice",
        category="billing",
        title="Patient 2 Invoice",
        message="Private alert",
    )
    db.seed_appointment(
        patient_user_id=p1.id,
        therapist_user_id=physio.id,
        created_by_user_id=admin.id,
        appointment_date="2026-12-28",
        start_time="10:00",
        reason="Follow-up",
    )

    return {
        "admin": admin,
        "physio": physio,
        "p1": p1,
        "p2": p2,
        "rx1": rx1,
        "rx2": rx2,
        "inv2_id": str(inv2.id),
        "notif2_id": str(notif2.id),
    }


def test_patient_only_role_guards_block_admin_and_physio():
    patient_only_gets = [
        "/api/v1/assignments/my-routine",
        "/api/v1/appointments/my",
        "/api/v1/billing/my",
        "/api/v1/sessions/me",
        "/api/v1/progress/report/pdf",
        "/api/v1/reports/patient",
        "/api/v1/reports/patient/export/pdf",
    ]

    with use_pg_test_db() as db:
        actors = _seed_patient_app_world(db)
        for url in patient_only_gets:
            assert client.get(url).status_code == 401
            assert client.get(url, headers=make_auth_headers(actors["admin"])).status_code == 403
            assert client.get(url, headers=make_auth_headers(actors["physio"])).status_code == 403


def test_patient_cross_tenant_ownership_and_session_lifecycle():
    with use_pg_test_db() as db:
        actors = _seed_patient_app_world(db)
        p1_headers = make_auth_headers(actors["p1"])

        ex_res = client.get("/api/v1/exercises")
        assert ex_res.status_code == 200
        slugs = {e["slug"] for e in ex_res.json()["exercises"]}
        assert "shoulder-abduction-scapular" in slugs
        assert "seated-knee-extension" not in slugs

        my_rx = client.get("/api/v1/assignments/my-routine", headers=p1_headers)
        assert my_rx.status_code == 200 and my_rx.json()["total"] == 1
        assert my_rx.json()["assignments"][0]["id"] == str(actors["rx1"].id)

        my_appts = client.get("/api/v1/appointments/my", headers=p1_headers)
        assert my_appts.status_code == 200 and my_appts.json()["total"] == 1

        my_bill = client.get("/api/v1/billing/my", headers=p1_headers)
        assert my_bill.status_code == 200 and my_bill.json()["invoice_count"] == 0

        assert client.get(f"/api/v1/billing/invoices/{actors['inv2_id']}", headers=p1_headers).status_code == 403
        assert client.get(f"/api/v1/billing/invoices/{actors['inv2_id']}/pdf", headers=p1_headers).status_code == 403
        assert client.patch(f"/api/v1/notifications/{actors['notif2_id']}/read", headers=p1_headers).status_code == 403
        assert (
            client.post(
                "/api/v1/sessions",
                headers=p1_headers,
                json={
                    "exercise_id": "shoulder-abduction-scapular",
                    "exercise_slug": "shoulder-abduction-scapular",
                    "exercise_name": "Shoulder Abduction (Scapular Plane)",
                    "assignment_id": str(actors["rx2"].id),
                    "sets_completed": 1,
                    "reps_completed": 5,
                },
            ).status_code
            == 403
        )

        valid_payload = {
            "exercise_id": "shoulder-abduction-scapular",
            "exercise_slug": "shoulder-abduction-scapular",
            "exercise_name": "Shoulder Abduction (Scapular Plane)",
            "assignment_id": str(actors["rx1"].id),
            "sets_completed": 3,
            "reps_completed": 12,
            "duration_seconds": 140,
            "average_form_accuracy_pct": 90.0,
            "peak_angle_degrees": 122.0,
            "client_session_id": "mobile-p1-session-001",
        }
        s1 = client.post("/api/v1/sessions", headers=p1_headers, json=valid_payload)
        s2 = client.post("/api/v1/sessions", headers=p1_headers, json=valid_payload)
        assert s1.status_code == 201 and s2.status_code == 201
        assert s1.json()["id"] == s2.json()["id"]

        p1_sessions = client.get("/api/v1/sessions/me", headers=p1_headers).json()
        assert len(p1_sessions) == 1
        p2_sessions = client.get("/api/v1/sessions/me", headers=make_auth_headers(actors["p2"])).json()
        assert len(p2_sessions) == 0
