"""Phase 15 — Stateful End-to-End Cross-Role Integration Tests (PostgreSQL)."""

from fastapi.testclient import TestClient

from backend.app.factory import create_application
from backend.tests.pg_test_utils import use_pg_test_db

app = create_application()


def test_complete_cross_role_end_to_end_workflow():
    client = TestClient(app, raise_server_exceptions=False)

    with use_pg_test_db() as db:
        db.seed_user(
            email="admin-e2e@clinic.org",
            full_name="Clinic Admin",
            role="admin",
            password="AdminPass123!",
        )
        db.seed_user(
            email="other-physio@clinic.org",
            full_name="Other Physio",
            role="physiotherapist",
            password="PhysioPass123!",
        )
        db.seed_default_exercises()

        # 1. Public patient registration & Admin login
        reg_res = client.post(
            "/api/v1/auth/register",
            json={
                "full_name": "E2E Patient",
                "email": "e2e-patient@clinic.org",
                "password": "PatientPass123!",
                "role": "patient",
            },
        )
        assert reg_res.status_code == 201
        assert reg_res.json()["user"]["status"] == "pending"
        assert reg_res.json()["user"]["is_active"] is False
        patient_uid = reg_res.json()["user"]["id"]

        # Pending patient cannot log in prior to clinical approval
        assert (
            client.post(
                "/api/v1/auth/login",
                json={"email": "e2e-patient@clinic.org", "password": "PatientPass123!"},
            ).status_code
            == 403
        )

        admin_login = client.post(
            "/api/v1/auth/login",
            json={"email": "admin-e2e@clinic.org", "password": "AdminPass123!"},
        )
        assert admin_login.status_code == 200
        admin_headers = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}

        # Admin provisions physiotherapist & assigns pending patient, then approves registration
        prov_res = client.post(
            "/api/v1/auth/admin/users",
            json={
                "full_name": "Dr. E2E Physio",
                "email": "e2e-physio@clinic.org",
                "password": "PhysioPass123!",
                "role": "physiotherapist",
            },
            headers=admin_headers,
        )
        assert prov_res.status_code == 201
        physio_uid = prov_res.json()["user"]["id"]

        assign_res = client.patch(
            f"/api/v1/admin/patients/{patient_uid}/assign",
            json={"therapist_user_id": physio_uid, "injury_condition": "Rotator Cuff Rehab"},
            headers=admin_headers,
        )
        assert assign_res.status_code == 200
        patient_profile_id = assign_res.json()["patient_profile_id"]
        assert assign_res.json()["assigned_therapist_id"] == physio_uid

        approve_res = client.post(
            f"/api/v1/admin/registrations/{patient_uid}/approve",
            headers=admin_headers,
        )
        assert approve_res.status_code == 200
        assert approve_res.json()["registration"]["status"] == "active"
        assert approve_res.json()["registration"]["is_active"] is True

        # Account deactivation & reactivation check
        deact = client.patch(
            f"/api/v1/admin/users/{physio_uid}",
            json={"is_active": False},
            headers=admin_headers,
        )
        assert deact.status_code == 200 and deact.json()["is_active"] is False
        assert (
            client.post(
                "/api/v1/auth/login",
                json={"email": "e2e-physio@clinic.org", "password": "PhysioPass123!"},
            ).status_code
            == 403
        )

        react = client.patch(
            f"/api/v1/admin/users/{physio_uid}",
            json={"is_active": True},
            headers=admin_headers,
        )
        assert react.status_code == 200 and react.json()["is_active"] is True

        # 2. Physiotherapist login, clinical note & prescription lifecycle
        physio_login = client.post(
            "/api/v1/auth/login",
            json={"email": "e2e-physio@clinic.org", "password": "PhysioPass123!"},
        )
        assert physio_login.status_code == 200
        physio_headers = {"Authorization": f"Bearer {physio_login.json()['access_token']}"}

        other_login = client.post(
            "/api/v1/auth/login",
            json={"email": "other-physio@clinic.org", "password": "PhysioPass123!"},
        )
        other_headers = {"Authorization": f"Bearer {other_login.json()['access_token']}"}
        assert (
            client.get(
                f"/api/v1/therapist/patients/{patient_profile_id}/progress",
                headers=other_headers,
            ).status_code
            == 403
        )

        note_res = client.post(
            f"/api/v1/therapist/patients/{patient_profile_id}/notes",
            json={"note": "Raise slowly to 90 degrees without shrugging.", "send_notification": True},
            headers=physio_headers,
        )
        assert note_res.status_code == 200 and note_res.json()["notification_sent"] is True

        inactive_rx = client.post(
            "/api/v1/assignments",
            json={
                "patient_id": patient_profile_id,
                "exercise_id": "seated-knee-extension",
                "prescribed_sets": 3,
                "prescribed_reps": 10,
                "frequency_per_week": 5,
            },
            headers=physio_headers,
        )
        assert inactive_rx.status_code in (400, 404)

        rx_create = client.post(
            "/api/v1/assignments",
            json={
                "patient_id": patient_profile_id,
                "exercise_id": "shoulder-abduction-scapular",
                "affected_side": "left",
                "prescribed_sets": 3,
                "prescribed_reps": 10,
                "frequency_per_week": 5,
                "target_rom_degrees": 90,
            },
            headers=physio_headers,
        )
        assert rx_create.status_code == 201
        rx_id = rx_create.json()["id"]

        assert (
            client.put(f"/api/v1/assignments/{rx_id}", json={"prescribed_reps": 12}, headers=physio_headers).json()["prescribed_reps"]
            == 12
        )
        assert (
            client.put(f"/api/v1/assignments/{rx_id}", json={"status": "paused"}, headers=physio_headers).json()["status"]
            == "paused"
        )
        assert (
            client.put(f"/api/v1/assignments/{rx_id}", json={"status": "active"}, headers=physio_headers).json()["status"]
            == "active"
        )

        # 3. Patient workflow, active catalog check, session persistence & idempotency
        ex_list = client.get("/api/v1/exercises").json()
        assert ex_list["total"] == 2
        assert {e["slug"] for e in ex_list["exercises"]} == {
            "shoulder-abduction-scapular",
            "shoulder-external-rotation",
        }

        pat_login = client.post(
            "/api/v1/auth/login",
            json={"email": "e2e-patient@clinic.org", "password": "PatientPass123!"},
        )
        assert pat_login.status_code == 200
        pat_headers = {"Authorization": f"Bearer {pat_login.json()['access_token']}"}

        routine = client.get("/api/v1/assignments/my-routine", headers=pat_headers).json()
        assert routine["total"] == 1 and routine["assignments"][0]["exercise_slug"] == "shoulder-abduction-scapular"

        notifs = client.get("/api/v1/notifications", headers=pat_headers).json()
        assert notifs["unread_count"] >= 1
        notif_types = {n["type"] for n in notifs["notifications"]}
        assert "clinical_feedback" in notif_types
        assert "prescription_assigned" in notif_types
        assert (
            client.patch(f"/api/v1/notifications/{notifs['notifications'][0]['id']}/read", headers=pat_headers).status_code
            == 200
        )

        session_payload = {
            "exercise_id": "shoulder-abduction-scapular",
            "exercise_slug": "shoulder-abduction-scapular",
            "exercise_name": "Shoulder Abduction (Scapular Plane)",
            "assignment_id": rx_id,
            "sets_completed": 3,
            "reps_completed": 36,
            "duration_seconds": 180,
            "average_form_accuracy_pct": 89.5,
            "peak_angle_degrees": 94.0,
            "compensation_flags": [],
            "client_session_id": "e2e-idem-001",
        }
        s1 = client.post("/api/v1/sessions", json=session_payload, headers=pat_headers)
        s2_dup = client.post("/api/v1/sessions", json=session_payload, headers=pat_headers)
        assert s1.status_code == 201 and s2_dup.status_code == 201
        assert s1.json()["id"] == s2_dup.json()["id"]

        assert client.delete(f"/api/v1/assignments/{rx_id}", headers=physio_headers).json()["status"] == "completed"

        # 4. Cross-role consistency verification
        p_an = client.get("/api/v1/progress/analytics?period=weekly", headers=pat_headers).json()
        ph_rev = client.get(
            f"/api/v1/therapist/patients/{patient_profile_id}/progress?period=weekly",
            headers=physio_headers,
        ).json()
        adm_an = client.get("/api/v1/admin/analytics?period=weekly", headers=admin_headers).json()

        assert p_an["completed_sessions_count"] == 1
        assert ph_rev["summary"]["completed_sessions_count"] == 1
        assert adm_an["completed_sessions_count"] == 1
        assert p_an["total_reps_completed"] == ph_rev["summary"]["total_reps_completed"] == adm_an["total_reps_completed"] == 36
        assert p_an["measured_form_accuracy_pct"] == ph_rev["summary"]["measured_form_accuracy_pct"] == adm_an["measured_form_accuracy_pct"] == 89.5
        assert p_an["peak_angle_degrees"] == ph_rev["summary"]["peak_angle_degrees"] == adm_an["peak_angle_degrees"] == 94.0
