"""Step 2, Phase 18 & Phase 19 — Administrator Portal API & RBAC Tests (PostgreSQL)."""

import uuid
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from backend.app.factory import create_application
from backend.app.models.sql_models import ExerciseORM
from backend.tests.pg_test_utils import make_auth_headers, use_pg_test_db

app = create_application()
client = TestClient(app, raise_server_exceptions=False)


class TestAdminAuthAndRBAC:
    @pytest.mark.parametrize(
        "method,path",
        [
            ("GET", "/api/v1/admin/overview"),
            ("GET", "/api/v1/admin/activity"),
            ("GET", "/api/v1/admin/users"),
            ("PATCH", f"/api/v1/admin/users/{uuid.uuid4()}"),
            ("GET", "/api/v1/admin/patients"),
            ("GET", "/api/v1/admin/therapists"),
            ("GET", "/api/v1/admin/sessions"),
            ("GET", "/api/v1/admin/exercises"),
            ("POST", "/api/v1/admin/exercises"),
            ("PATCH", f"/api/v1/admin/patients/{uuid.uuid4()}/assign"),
            ("PATCH", f"/api/v1/admin/patients/{uuid.uuid4()}"),
            ("PATCH", f"/api/v1/admin/therapists/{uuid.uuid4()}"),
            ("PATCH", f"/api/v1/admin/exercises/{uuid.uuid4()}"),
            ("PATCH", f"/api/v1/admin/exercises/{uuid.uuid4()}/status"),
        ],
    )
    def test_unauthenticated_returns_401(self, method, path):
        res = client.request(method, path, json={})
        assert res.status_code == 401

    @pytest.mark.parametrize("role", ["patient", "therapist", "physiotherapist"])
    @pytest.mark.parametrize(
        "method,path,body",
        [
            ("GET", "/api/v1/admin/overview", None),
            ("GET", "/api/v1/admin/activity", None),
            ("GET", "/api/v1/admin/users", None),
            ("PATCH", f"/api/v1/admin/users/{uuid.uuid4()}", {"is_active": False}),
            ("GET", "/api/v1/admin/patients", None),
            ("GET", "/api/v1/admin/therapists", None),
            ("GET", "/api/v1/admin/sessions", None),
            ("GET", "/api/v1/admin/exercises", None),
            (
                "POST",
                "/api/v1/admin/exercises",
                {
                    "name": "Wrist Flexion",
                    "slug": "wrist-flexion",
                    "category": "Arm Rehab",
                    "description": "Gentle wrist flexion movement.",
                    "target_joint": "elbow",
                },
            ),
            ("PATCH", f"/api/v1/admin/patients/{uuid.uuid4()}/assign", {"therapist_user_id": str(uuid.uuid4())}),
            ("PATCH", f"/api/v1/admin/patients/{uuid.uuid4()}", {"full_name": "Updated Patient"}),
            ("PATCH", f"/api/v1/admin/therapists/{uuid.uuid4()}", {"specialty": "Shoulder Rehab"}),
            ("PATCH", f"/api/v1/admin/exercises/{uuid.uuid4()}", {"description": "Updated instructions."}),
            ("PATCH", f"/api/v1/admin/exercises/{uuid.uuid4()}/status", {"is_active": False}),
        ],
    )
    def test_non_admin_roles_receive_403(self, role, method, path, body):
        with use_pg_test_db() as db:
            caller = db.seed_user(email=f"{role}@clinic.org", role=role)
            res = client.request(method, path, headers=make_auth_headers(caller), json=body)
        assert res.status_code == 403
        assert "Administrator role required" in res.text


class TestAdminOverviewAndActivity:
    def test_overview_returns_real_counts_and_activity(self):
        with use_pg_test_db() as db:
            admin_user = db.seed_user(email="admin@clinic.org", full_name="Clinic Admin", role="admin")
            p1 = db.seed_user(email="p1@clinic.org", full_name="Pat One", role="patient")
            p2 = db.seed_user(email="p2@clinic.org", full_name="Pat Two", role="patient", is_active=False, status="inactive")
            p3 = db.seed_user(email="p3@clinic.org", full_name="Pat Three", role="patient")
            pt = db.seed_user(email="pt@clinic.org", full_name="Dr. Physio", role="physiotherapist")
            ex = db.seed_exercise(slug="shoulder-abduction-scapular", name="Shoulder Abduction (Scapular Plane)")

            db.seed_patient(user_id=p1.id, assigned_therapist_user_id=pt.id)
            db.seed_patient(user_id=p2.id, assigned_therapist_user_id=pt.id)
            db.seed_assignment(patient_user_id=p1.id, therapist_user_id=pt.id, exercise_id=ex.id)
            db.seed_session(
                patient_user_id=p1.id,
                exercise_id=ex.id,
                exercise_slug=ex.slug,
                exercise_name=ex.name,
                average_form_accuracy_pct=91.5,
                reps_completed=12,
                sets_completed=3,
            )

            res = client.get("/api/v1/admin/overview", headers=make_auth_headers(admin_user))
        assert res.status_code == 200
        data = res.json()
        assert data["total_users"] == 5
        assert data["active_users"] == 4
        assert data["total_patients"] == 3
        assert data["total_physiotherapists"] == 1
        assert data["unassigned_patients"] == 1
        assert data["total_sessions"] == 1
        assert data["active_prescriptions"] == 1
        assert len(data["recent_activity"]) >= 3
        assert "hashed_password" not in str(data)

    def test_overview_returns_503_when_db_unavailable(self):
        with use_pg_test_db() as db:
            admin_user = db.seed_user(email="admin@clinic.org", role="admin")
            headers = make_auth_headers(admin_user)
            with patch(
                "backend.app.services.admin_service.open_pg_session",
                side_effect=lambda *a, **kw: _raise_503(),
            ):
                res = client.get("/api/v1/admin/overview", headers=headers)
        assert res.status_code == 503

    def test_activity_endpoint_returns_chronological_records_without_secrets(self):
        with use_pg_test_db() as db:
            admin_user = db.seed_user(email="admin@clinic.org", role="admin")
            db.seed_user(email="p@clinic.org", full_name="Pat One", role="patient")
            res = client.get("/api/v1/admin/activity?limit=10", headers=make_auth_headers(admin_user))
        assert res.status_code == 200
        data = res.json()
        assert data["total"] == 2
        assert any(item["event_type"] == "user_registered" for item in data["activities"])
        assert "hashed_password" not in res.text


def _raise_503():
    from fastapi import HTTPException

    raise HTTPException(status_code=503, detail="Database is currently unavailable.")


class TestAdminUsersManagement:
    def test_list_users_paginated_excludes_password_hash(self):
        with use_pg_test_db() as db:
            admin_user = db.seed_user(email="admin@clinic.org", role="admin")
            db.seed_user(email="p1@clinic.org", role="patient")
            db.seed_user(email="pt1@clinic.org", role="physiotherapist")
            res = client.get("/api/v1/admin/users?page=1&page_size=10", headers=make_auth_headers(admin_user))
        assert res.status_code == 200
        data = res.json()
        assert data["total"] == 3
        assert len(data["users"]) == 3
        assert "hashed_password" not in res.text
        assert "$2b$" not in res.text

    def test_update_user_prevents_privilege_escalation(self):
        with use_pg_test_db() as db:
            admin_user = db.seed_user(email="admin@clinic.org", role="admin")
            target_user = db.seed_user(email="p@clinic.org", role="patient")
            res = client.patch(
                f"/api/v1/admin/users/{target_user.id}",
                headers=make_auth_headers(admin_user),
                json={"role": "admin"},
            )
        assert res.status_code == 422

    def test_update_user_status_success(self):
        with use_pg_test_db() as db:
            admin_user = db.seed_user(email="admin@clinic.org", role="admin")
            target_user = db.seed_user(email="p@clinic.org", role="patient", is_active=True)
            res = client.patch(
                f"/api/v1/admin/users/{target_user.id}",
                headers=make_auth_headers(admin_user),
                json={"is_active": False},
            )
        assert res.status_code == 200
        data = res.json()
        assert data["is_active"] is False
        assert data["status"] == "inactive"

    def test_update_user_full_name_success(self):
        with use_pg_test_db() as db:
            admin_user = db.seed_user(email="admin@clinic.org", role="admin")
            target_user = db.seed_user(email="p@clinic.org", role="patient")
            res = client.patch(
                f"/api/v1/admin/users/{target_user.id}",
                headers=make_auth_headers(admin_user),
                json={"full_name": "Updated Patient Name"},
            )
        assert res.status_code == 200
        assert res.json()["full_name"] == "Updated Patient Name"

    def test_admin_cannot_deactivate_self(self):
        with use_pg_test_db() as db:
            admin_user = db.seed_user(email="admin@clinic.org", role="admin")
            res = client.patch(
                f"/api/v1/admin/users/{admin_user.id}",
                headers=make_auth_headers(admin_user),
                json={"is_active": False},
            )
        assert res.status_code == 400
        assert "cannot deactivate their own" in res.text


class TestAdminPatientsTherapistsAndAssignments:
    def test_list_patients_and_therapists(self):
        with use_pg_test_db() as db:
            admin_user = db.seed_user(email="admin@clinic.org", role="admin")
            pt_user = db.seed_user(email="pt@clinic.org", full_name="Dr. Physio", role="physiotherapist")
            pat_user = db.seed_user(email="pat@clinic.org", full_name="Pat One", role="patient")
            ex = db.seed_exercise(slug="shoulder-abduction-scapular", name="Shoulder Abduction (Scapular Plane)")

            db.seed_therapist(user_id=pt_user.id, license_number="PT-9901", specialty="Orthopedics")
            db.seed_patient(
                user_id=pat_user.id,
                assigned_therapist_user_id=pt_user.id,
                injury_condition="ACL Reconstruction",
            )
            for _ in range(3):
                db.seed_session(patient_user_id=pat_user.id, exercise_id=ex.id)
            for _ in range(2):
                db.seed_assignment(patient_user_id=pat_user.id, therapist_user_id=pt_user.id, exercise_id=ex.id)

            pat_res = client.get("/api/v1/admin/patients", headers=make_auth_headers(admin_user))
            ther_res = client.get("/api/v1/admin/therapists", headers=make_auth_headers(admin_user))

        assert pat_res.status_code == 200
        pat_data = pat_res.json()
        assert pat_data["total"] == 1
        assert pat_data["patients"][0]["assigned_therapist_name"] == "Dr. Physio"
        assert pat_data["patients"][0]["sessions_count"] == 3
        assert pat_data["patients"][0]["active_assignments_count"] == 2

        assert ther_res.status_code == 200
        ther_data = ther_res.json()
        assert ther_data["total"] == 1
        assert ther_data["therapists"][0]["license_number"] == "PT-9901"
        assert ther_data["therapists"][0]["assigned_patients_count"] == 1

    def test_assign_patient_to_valid_physiotherapist(self):
        with use_pg_test_db() as db:
            admin_user = db.seed_user(email="admin@clinic.org", role="admin")
            pt_user = db.seed_user(email="pt@clinic.org", full_name="Dr. Physio", role="physiotherapist")
            pat_user = db.seed_user(email="pat@clinic.org", full_name="Pat One", role="patient")

            res = client.patch(
                f"/api/v1/admin/patients/{pat_user.id}/assign",
                headers=make_auth_headers(admin_user),
                json={"therapist_user_id": str(pt_user.id), "injury_condition": "Rotator Cuff"},
            )
        assert res.status_code == 200
        data = res.json()
        assert data["assigned_therapist_id"] == str(pt_user.id)
        assert data["assigned_therapist_name"] == "Dr. Physio"
        assert data["injury_condition"] == "Rotator Cuff"

    def test_assign_patient_rejects_non_clinician_target(self):
        with use_pg_test_db() as db:
            admin_user = db.seed_user(email="admin@clinic.org", role="admin")
            pat_user = db.seed_user(email="p1@clinic.org", role="patient")
            other_patient = db.seed_user(email="p2@clinic.org", role="patient")
            res = client.patch(
                f"/api/v1/admin/patients/{pat_user.id}/assign",
                headers=make_auth_headers(admin_user),
                json={"therapist_user_id": str(other_patient.id)},
            )
        assert res.status_code == 400
        assert "physiotherapist" in res.text.lower()

    def test_assign_patient_rejects_inactive_therapist(self):
        with use_pg_test_db() as db:
            admin_user = db.seed_user(email="admin@clinic.org", role="admin")
            pat_user = db.seed_user(email="p1@clinic.org", role="patient")
            inactive_pt = db.seed_user(email="pt@clinic.org", role="physiotherapist", is_active=False, status="inactive")
            res = client.patch(
                f"/api/v1/admin/patients/{pat_user.id}/assign",
                headers=make_auth_headers(admin_user),
                json={"therapist_user_id": str(inactive_pt.id)},
            )
        assert res.status_code == 400
        assert "inactive physiotherapist" in res.text.lower()

    def test_assign_patient_via_therapist_profile_id(self):
        with use_pg_test_db() as db:
            admin_user = db.seed_user(email="admin@clinic.org", role="admin")
            pt_user = db.seed_user(email="pt@clinic.org", role="physiotherapist")
            pat_user = db.seed_user(email="p1@clinic.org", role="patient")
            tp = db.seed_therapist(user_id=pt_user.id)

            res = client.patch(
                f"/api/v1/admin/patients/{pat_user.id}/assign",
                headers={**make_auth_headers(admin_user), "Origin": "http://localhost:5173"},
                json={"therapist_user_id": str(tp.id), "injury_condition": "Shoulder Rehab"},
            )
        assert res.status_code == 200
        assert res.headers.get("access-control-allow-origin") == "http://localhost:5173"
        assert res.json()["assigned_therapist_id"] == str(pt_user.id)

    def test_assign_patient_db_error_returns_503_with_cors_headers(self):
        with use_pg_test_db() as db:
            admin_user = db.seed_user(email="admin@clinic.org", role="admin")
            pat_user = db.seed_user(email="p1@clinic.org", role="patient")
            pt_user = db.seed_user(email="pt@clinic.org", role="physiotherapist")

            with patch(
                "backend.app.services.admin_service._resolve_patient_user_and_profile",
                side_effect=SQLAlchemyError("db timeout"),
            ):
                res = client.patch(
                    f"/api/v1/admin/patients/{pat_user.id}/assign",
                    headers={**make_auth_headers(admin_user), "Origin": "http://localhost:5173"},
                    json={"therapist_user_id": str(pt_user.id)},
                )
        assert res.status_code == 503
        assert res.headers.get("access-control-allow-origin") == "http://localhost:5173"
        assert "database error" in res.json()["message"].lower()

    def test_unhandled_500_on_assign_preserves_cors_headers(self):
        with use_pg_test_db() as db:
            admin_user = db.seed_user(email="admin@clinic.org", role="admin")
            with patch(
                "backend.app.services.admin_service.assign_patient_to_therapist",
                side_effect=RuntimeError("unexpected failure"),
            ):
                res = client.patch(
                    f"/api/v1/admin/patients/{uuid.uuid4()}/assign",
                    headers={**make_auth_headers(admin_user), "Origin": "http://localhost:5173"},
                    json={"therapist_user_id": str(uuid.uuid4())},
                )
        assert res.status_code == 500
        assert res.headers.get("access-control-allow-origin") == "http://localhost:5173"
        assert res.headers.get("x-content-type-options") == "nosniff"
        assert res.json()["status"] == "error"


class TestAdminClinicCRMExtensions:
    def test_update_patient_rejects_role_escalation(self):
        with use_pg_test_db() as db:
            admin_user = db.seed_user(email="admin@clinic.org", role="admin")
            pat_user = db.seed_user(email="p@clinic.org", role="patient")
            res = client.patch(
                f"/api/v1/admin/patients/{pat_user.id}",
                headers=make_auth_headers(admin_user),
                json={"role": "admin"},
            )
        assert res.status_code == 422

    def test_update_patient_updates_permitted_profile_and_status(self):
        with use_pg_test_db() as db:
            admin_user = db.seed_user(email="admin@clinic.org", role="admin")
            pt_user = db.seed_user(email="pt@clinic.org", role="physiotherapist")
            pat_user = db.seed_user(email="p@clinic.org", role="patient")
            db.seed_patient(user_id=pat_user.id, injury_condition="Shoulder Pain", affected_side="right")
            ex = db.seed_exercise(slug="shoulder-abduction-scapular", name="Shoulder Abduction (Scapular Plane)")
            db.seed_session(patient_user_id=pat_user.id, exercise_id=ex.id)
            db.seed_session(patient_user_id=pat_user.id, exercise_id=ex.id)
            db.seed_assignment(patient_user_id=pat_user.id, therapist_user_id=pt_user.id, exercise_id=ex.id)

            res = client.patch(
                f"/api/v1/admin/patients/{pat_user.id}",
                headers=make_auth_headers(admin_user),
                json={
                    "full_name": "Updated Patient",
                    "injury_condition": "Rotator Cuff",
                    "affected_side": "left",
                },
            )
        assert res.status_code == 200
        data = res.json()
        assert data["full_name"] == "Updated Patient"
        assert data["injury_condition"] == "Rotator Cuff"
        assert data["affected_side"] == "left"
        assert data["sessions_count"] == 2
        assert data["active_assignments_count"] == 1

    def test_update_therapist_updates_specialty_and_availability(self):
        with use_pg_test_db() as db:
            admin_user = db.seed_user(email="admin@clinic.org", role="admin")
            pt_user = db.seed_user(email="pt@clinic.org", role="physiotherapist")
            db.seed_therapist(user_id=pt_user.id, specialty="General PT", is_accepting_patients=True)
            for idx in range(3):
                pu = db.seed_user(email=f"pat{idx}@clinic.org", role="patient")
                db.seed_patient(user_id=pu.id, assigned_therapist_user_id=pt_user.id)

            res = client.patch(
                f"/api/v1/admin/therapists/{pt_user.id}",
                headers=make_auth_headers(admin_user),
                json={"specialty": "Shoulder Rehabilitation", "is_accepting_patients": False},
            )
        assert res.status_code == 200
        data = res.json()
        assert data["specialty"] == "Shoulder Rehabilitation"
        assert data["is_accepting_patients"] is False
        assert data["assigned_patients_count"] == 3

    def test_list_clinic_sessions_returns_real_sessions_with_nullable_metrics(self):
        with use_pg_test_db() as db:
            admin_user = db.seed_user(email="admin@clinic.org", role="admin")
            pt_user = db.seed_user(email="pt@clinic.org", full_name="Dr. PT", role="physiotherapist")
            pat_user = db.seed_user(email="pat@clinic.org", full_name="Pat One", role="patient")
            db.seed_patient(user_id=pat_user.id, assigned_therapist_user_id=pt_user.id)
            ex = db.seed_exercise(slug="shoulder-abduction-scapular", name="Shoulder Abduction (Scapular Plane)")
            db.seed_session(
                patient_user_id=pat_user.id,
                exercise_id=ex.id,
                exercise_slug=ex.slug,
                exercise_name=ex.name,
                reps_completed=10,
                sets_completed=2,
                duration_seconds=140,
                average_form_accuracy_pct=None,
                peak_angle_degrees=None,
                is_completed=True,
            )
            res = client.get("/api/v1/admin/sessions", headers=make_auth_headers(admin_user))
        assert res.status_code == 200
        data = res.json()
        assert data["total"] == 1
        item = data["sessions"][0]
        assert item["patient_name"] == "Pat One"
        assert item["therapist_name"] == "Dr. PT"
        assert item["average_form_accuracy_pct"] is None
        assert item["peak_angle_degrees"] is None
        assert item["is_incomplete"] is False


class TestAdminExerciseManagement:
    def test_list_all_exercises_returns_active_and_inactive_with_counts(self):
        with use_pg_test_db() as db:
            admin_user = db.seed_user(email="admin@clinic.org", role="admin")
            db.seed_exercise(slug="shoulder-abduction-scapular", name="Shoulder Abduction (Scapular Plane)", is_active=True)
            db.seed_exercise(slug="seated-knee-extension", name="Seated Knee Extension", category="Knee Rehab", category_key="knee", target_joint="knee", is_active=False)

            res = client.get("/api/v1/admin/exercises", headers=make_auth_headers(admin_user))
        assert res.status_code == 200
        data = res.json()
        assert data["total"] == 2
        assert data["active_count"] == 1
        assert data["inactive_count"] == 1
        assert all(item["ai_configured"] is True and item["ai_status"] == "ready" for item in data["exercises"])

    def test_create_exercise_honestly_marks_custom_slug_requiring_ai_and_rejects_duplicate(self):
        with use_pg_test_db() as db:
            admin_user = db.seed_user(email="admin@clinic.org", role="admin")
            payload = {
                "name": "Scapular Wall Angels",
                "slug": "scapular-wall-angels",
                "category": "Shoulder & Neck",
                "description": "Slide arms slowly upward along wall keeping shoulders depressed.",
                "target_joint": "shoulder",
                "difficulty": "gentle",
                "target_angle_min": 20.0,
                "target_angle_max": 120.0,
                "default_sets": 3,
                "default_reps": 10,
                "technique_tips": ["Keep ribs neutral", "Avoid shrugging shoulders"],
                "safety_precautions": ["Stop if sharp anterior pinch occurs"],
                "is_active": False,
            }
            create_res = client.post("/api/v1/admin/exercises", headers=make_auth_headers(admin_user), json=payload)
            assert create_res.status_code == 201
            created = create_res.json()
            assert created["slug"] == "scapular-wall-angels"
            assert created["is_active"] is False
            assert created["ai_configured"] is False
            assert created["ai_status"] == "requires_ai_configuration"

            dup_res = client.post("/api/v1/admin/exercises", headers=make_auth_headers(admin_user), json=payload)
            assert dup_res.status_code == 409

    def test_edit_and_toggle_exercise_status_without_deleting_history(self):
        with use_pg_test_db() as db:
            admin_user = db.seed_user(email="admin@clinic.org", role="admin")
            ex = db.seed_exercise(slug="shoulder-abduction-scapular", name="Shoulder Abduction (Scapular Plane)", is_active=True)

            bad_edit = client.patch(
                f"/api/v1/admin/exercises/{ex.id}",
                headers=make_auth_headers(admin_user),
                json={"slug": "new-slug"},
            )
            assert bad_edit.status_code == 422

            ok_edit = client.patch(
                f"/api/v1/admin/exercises/{ex.id}",
                headers=make_auth_headers(admin_user),
                json={"description": "Raise arm steadily in 30° scapular plane."},
            )
            assert ok_edit.status_code == 200
            assert ok_edit.json()["description"] == "Raise arm steadily in 30° scapular plane."

            status_res = client.patch(
                f"/api/v1/admin/exercises/{ex.id}/status",
                headers=make_auth_headers(admin_user),
                json={"is_active": False},
            )
            assert status_res.status_code == 200
            assert status_res.json()["is_active"] is False

    def test_admin_reactivated_exercise_is_accepted_while_deactivated_one_is_blocked(self):
        from backend.app.services.exercise_service import is_exercise_active

        reactivated = ExerciseORM(
            slug="seated-knee-extension",
            name="Seated Knee Extension",
            category="Knee Rehab",
            category_key="knee",
            description="Extend knee",
            target_joint="knee",
            target_angle_min=0.0,
            target_angle_max=175.0,
            is_active=True,
            catalog_status_source="admin",
        )
        deactivated = ExerciseORM(
            slug="shoulder-abduction-scapular",
            name="Shoulder Abduction (Scapular Plane)",
            category="Shoulder & Neck",
            category_key="shoulder",
            description="Raise arm",
            target_joint="shoulder",
            target_angle_min=0.0,
            target_angle_max=120.0,
            is_active=False,
            catalog_status_source="admin",
        )
        assert is_exercise_active(reactivated, "seated-knee-extension") is True
        assert is_exercise_active(deactivated, "shoulder-abduction-scapular") is False
