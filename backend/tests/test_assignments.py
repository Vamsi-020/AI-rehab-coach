"""Phase 16 & Step 3 — Physiotherapist Dashboard and Exercise Prescription Tests (PostgreSQL)."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend.app.factory import create_application
from backend.app.models.sql_models import NotificationORM, PatientORM
from backend.tests.pg_test_utils import make_auth_headers, use_pg_test_db

app = create_application()
client = TestClient(app, raise_server_exceptions=False)

_DASHBOARD_URL = "/api/v1/therapist/dashboard"
_PATIENTS_URL = "/api/v1/therapist/patients"
_ASSIGNMENTS_URL = "/api/v1/assignments"


class TestClinicianAuthAndRBAC:
    def test_dashboard_unauthenticated_returns_401(self):
        assert client.get(_DASHBOARD_URL).status_code == 401

    def test_patients_unauthenticated_returns_401(self):
        assert client.get(_PATIENTS_URL).status_code == 401

    def test_assignments_post_unauthenticated_returns_401(self):
        assert client.post(_ASSIGNMENTS_URL, json={}).status_code == 401

    def test_patient_role_rejected_from_dashboard_with_403(self):
        with use_pg_test_db() as db:
            patient = db.seed_user(email="patient@clinic.org", role="patient")
            res = client.get(_DASHBOARD_URL, headers=make_auth_headers(patient))
        assert res.status_code == 403
        assert "Clinician role required" in res.text

    def test_patient_role_rejected_from_prescribing_with_403(self):
        with use_pg_test_db() as db:
            patient = db.seed_user(email="patient@clinic.org", role="patient")
            res = client.post(
                _ASSIGNMENTS_URL,
                headers=make_auth_headers(patient),
                json={
                    "patient_id": str(uuid.uuid4()),
                    "exercise_id": "shoulder-abduction-scapular",
                    "prescribed_sets": 3,
                    "prescribed_reps": 10,
                },
            )
        assert res.status_code == 403
        assert "Clinician role required" in res.text


class TestClinicianDashboard:
    def test_therapist_accesses_dashboard_empty_roster(self):
        with use_pg_test_db() as db:
            therapist = db.seed_user(email="therapist@clinic.org", role="therapist")
            res = client.get(_DASHBOARD_URL, headers=make_auth_headers(therapist))
        assert res.status_code == 200
        data = res.json()
        assert data["metrics"]["active_patients_count"] == 0
        assert data["metrics"]["average_compliance_rate"] == 0.0
        assert data["patients"] == []
        assert data["total_patients"] == 0

    def test_physiotherapist_role_accepted(self):
        with use_pg_test_db() as db:
            physio = db.seed_user(email="physio@clinic.org", role="physiotherapist")
            res = client.get(_DASHBOARD_URL, headers=make_auth_headers(physio))
        assert res.status_code == 200


class TestExercisePrescriptionCRUD:
    def test_create_prescription_validation_error(self):
        with use_pg_test_db() as db:
            therapist = db.seed_user(email="therapist@clinic.org", role="therapist")
            res = client.post(
                _ASSIGNMENTS_URL,
                headers=make_auth_headers(therapist),
                json={
                    "patient_id": str(uuid.uuid4()),
                    "exercise_id": "shoulder-abduction-scapular",
                    "prescribed_sets": 0,
                    "prescribed_reps": 10,
                },
            )
        assert res.status_code == 422

    def test_create_prescription_exercise_not_found(self):
        with use_pg_test_db() as db:
            therapist = db.seed_user(email="therapist@clinic.org", role="therapist")
            patient = db.seed_user(email="pat@clinic.org", role="patient")
            prof = db.seed_patient(user_id=patient.id, assigned_therapist_user_id=therapist.id)

            res = client.post(
                _ASSIGNMENTS_URL,
                headers=make_auth_headers(therapist),
                json={
                    "patient_id": str(prof.id),
                    "exercise_id": "non-existent-exercise",
                    "prescribed_sets": 3,
                    "prescribed_reps": 10,
                },
            )
        assert res.status_code == 404
        assert "not found in exercise catalog" in res.text

    def test_create_prescription_success(self):
        with use_pg_test_db() as db:
            therapist = db.seed_user(email="therapist@clinic.org", role="therapist")
            patient = db.seed_user(email="pat@clinic.org", role="patient")
            prof = db.seed_patient(user_id=patient.id, assigned_therapist_user_id=therapist.id)
            ex = db.seed_exercise(
                slug="shoulder-abduction-scapular",
                name="Shoulder Abduction (Scapular Plane)",
                target_joint="shoulder",
            )

            res = client.post(
                _ASSIGNMENTS_URL,
                headers=make_auth_headers(therapist),
                json={
                    "patient_id": str(prof.id),
                    "exercise_id": str(ex.id),
                    "prescribed_sets": 3,
                    "prescribed_reps": 12,
                    "frequency_per_week": 4,
                    "target_rom_degrees": 120.0,
                    "custom_instructions": "Maintain upright posture; stop if sharp pain.",
                },
            )
        assert res.status_code == 201
        data = res.json()
        assert data["prescribed_sets"] == 3
        assert data["prescribed_reps"] == 12
        assert data["target_rom_degrees"] == 120.0
        assert data["exercise_name"] == "Shoulder Abduction (Scapular Plane)"
        assert data["status"] == "active"

    def test_deactivate_prescription(self):
        with use_pg_test_db() as db:
            therapist = db.seed_user(email="therapist@clinic.org", role="therapist")
            patient = db.seed_user(email="pat@clinic.org", role="patient")
            db.seed_patient(user_id=patient.id, assigned_therapist_user_id=therapist.id)
            ex = db.seed_exercise(slug="shoulder-abduction-scapular", name="Shoulder Abduction (Scapular Plane)")
            asgn = db.seed_assignment(
                patient_user_id=patient.id,
                therapist_user_id=therapist.id,
                exercise_id=ex.id,
            )

            res = client.delete(f"{_ASSIGNMENTS_URL}/{asgn.id}", headers=make_auth_headers(therapist))
        assert res.status_code == 200
        assert res.json()["status"] == "completed"


class TestPatientAccessControl:
    def test_prescribe_rejected_when_patient_has_no_assigned_therapist(self):
        with use_pg_test_db() as db:
            physio = db.seed_user(email="physio@clinic.org", role="physiotherapist")
            patient = db.seed_user(email="pat@clinic.org", role="patient")
            prof = db.seed_patient(user_id=patient.id, assigned_therapist_user_id=None)

            res = client.post(
                _ASSIGNMENTS_URL,
                headers=make_auth_headers(physio),
                json={
                    "patient_id": str(prof.id),
                    "exercise_id": "shoulder-abduction-scapular",
                    "prescribed_sets": 3,
                    "prescribed_reps": 10,
                },
            )
        assert res.status_code == 403

    def test_prescribe_rejected_when_patient_profile_is_missing(self):
        with use_pg_test_db() as db:
            therapist = db.seed_user(email="therapist@clinic.org", role="therapist")
            patient = db.seed_user(email="pat@clinic.org", role="patient")

            res = client.post(
                _ASSIGNMENTS_URL,
                headers=make_auth_headers(therapist),
                json={
                    "patient_id": str(patient.id),
                    "exercise_id": "shoulder-abduction-scapular",
                    "prescribed_sets": 3,
                    "prescribed_reps": 10,
                },
            )
        assert res.status_code == 403

    def test_get_patient_prescriptions_rejected_for_other_therapists_patient(self):
        with use_pg_test_db() as db:
            physio1 = db.seed_user(email="pt1@clinic.org", role="physiotherapist")
            physio2 = db.seed_user(email="pt2@clinic.org", role="physiotherapist")
            patient = db.seed_user(email="pat@clinic.org", role="patient")
            prof = db.seed_patient(user_id=patient.id, assigned_therapist_user_id=physio2.id)

            res = client.get(
                f"{_ASSIGNMENTS_URL}/patient/{prof.id}",
                headers=make_auth_headers(physio1),
            )
        assert res.status_code == 403

    def test_get_prescription_by_id_rejected_when_patient_unassigned(self):
        with use_pg_test_db() as db:
            therapist1 = db.seed_user(email="pt1@clinic.org", role="therapist")
            therapist2 = db.seed_user(email="pt2@clinic.org", role="therapist")
            patient = db.seed_user(email="pat@clinic.org", role="patient")
            # Currently assigned to therapist2, even though assignment was created by therapist1
            db.seed_patient(user_id=patient.id, assigned_therapist_user_id=therapist2.id)
            ex = db.seed_exercise(slug="shoulder-abduction-scapular", name="Shoulder Abduction (Scapular Plane)")
            asgn = db.seed_assignment(
                patient_user_id=patient.id,
                therapist_user_id=therapist1.id,
                exercise_id=ex.id,
            )

            res = client.get(f"{_ASSIGNMENTS_URL}/{asgn.id}", headers=make_auth_headers(therapist1))
        assert res.status_code == 403


class TestStep3PhysiotherapistWorkflows:
    def test_dashboard_includes_real_recent_sessions_and_counts(self):
        with use_pg_test_db() as db:
            physio = db.seed_user(email="pt@clinic.org", role="physiotherapist")
            patient = db.seed_user(email="pat@clinic.org", full_name="Alice Patient", role="patient")
            db.seed_patient(
                user_id=patient.id,
                assigned_therapist_user_id=physio.id,
                injury_condition="Rotator Cuff Tear",
                protocol_stage="Week 3 Mobility",
                affected_side="left",
            )
            ex = db.seed_exercise(slug="shoulder-abduction-scapular", name="Shoulder Abduction (Scapular Plane)")
            db.seed_assignment(patient_user_id=patient.id, therapist_user_id=physio.id, exercise_id=ex.id)
            db.seed_assignment(patient_user_id=patient.id, therapist_user_id=physio.id, exercise_id=ex.id)
            db.seed_session(
                patient_user_id=patient.id,
                exercise_id=ex.id,
                exercise_slug=ex.slug,
                exercise_name="Shoulder Abduction",
                sets_completed=3,
                reps_completed=12,
                average_form_accuracy_pct=88.5,
                peak_angle_degrees=132.0,
            )

            res = client.get(_DASHBOARD_URL, headers=make_auth_headers(physio))
        assert res.status_code == 200
        body = res.json()
        assert body["metrics"]["active_patients_count"] == 1
        assert body["metrics"]["total_sessions_count"] == 1
        assert body["metrics"]["active_prescriptions_count"] == 2
        assert body["patients"][0]["assignment_status"] == "Assigned"
        assert len(body["recent_sessions"]) == 1
        assert body["recent_sessions"][0]["exercise_name"] == "Shoulder Abduction"
        assert body["recent_sessions"][0]["peak_angle_degrees"] == 132.0

    @pytest.mark.parametrize("role", ["patient", "admin"])
    def test_patient_progress_review_requires_physiotherapist_role(self, role):
        with use_pg_test_db() as db:
            caller = db.seed_user(email=f"{role}@clinic.org", role=role)
            headers = make_auth_headers(caller)
            res = client.get(f"/api/v1/therapist/patients/{uuid.uuid4()}/progress", headers=headers)
            note_res = client.post(
                f"/api/v1/therapist/patients/{uuid.uuid4()}/notes",
                headers=headers,
                json={"note": "Attempted unauthorized feedback"},
            )
        assert res.status_code == 403
        assert note_res.status_code == 403

    def test_patient_progress_review_blocks_unassigned_patient(self):
        with use_pg_test_db() as db:
            physio1 = db.seed_user(email="pt1@clinic.org", role="physiotherapist")
            physio2 = db.seed_user(email="pt2@clinic.org", role="physiotherapist")
            patient = db.seed_user(email="pat@clinic.org", role="patient")
            prof = db.seed_patient(user_id=patient.id, assigned_therapist_user_id=physio2.id)

            res = client.get(
                f"/api/v1/therapist/patients/{prof.id}/progress",
                headers=make_auth_headers(physio1),
            )
        assert res.status_code == 403

    def test_patient_progress_review_rejects_invalid_patient_id(self):
        with use_pg_test_db() as db:
            physio = db.seed_user(email="pt@clinic.org", role="physiotherapist")
            res = client.get(
                "/api/v1/therapist/patients/not-a-valid-uuid/progress",
                headers=make_auth_headers(physio),
            )
        assert res.status_code == 400

    def test_patient_progress_review_returns_charts_history_prescriptions_and_notes(self):
        with use_pg_test_db() as db:
            physio = db.seed_user(email="pt@clinic.org", role="physiotherapist")
            patient = db.seed_user(email="pat@clinic.org", full_name="Alice Patient", role="patient")
            prof = db.seed_patient(
                user_id=patient.id,
                assigned_therapist_user_id=physio.id,
                injury_condition="Shoulder Rehab",
                protocol_stage="Week 4 Strength",
                medical_notes="Good scapular activation.",
            )
            ex = db.seed_exercise(slug="shoulder-abduction-scapular", name="Shoulder Abduction (Scapular Plane)")
            now = datetime.now(timezone.utc)
            db.seed_session(
                patient_user_id=patient.id,
                exercise_id=ex.id,
                exercise_slug=ex.slug,
                exercise_name=ex.name,
                sets_completed=3,
                reps_completed=15,
                average_form_accuracy_pct=92.0,
                peak_angle_degrees=124.0,
                created_at=now,
            )
            db.seed_session(
                patient_user_id=patient.id,
                exercise_id=ex.id,
                exercise_slug=ex.slug,
                exercise_name=ex.name,
                sets_completed=3,
                reps_completed=12,
                average_form_accuracy_pct=84.0,
                peak_angle_degrees=116.0,
                created_at=now - timedelta(days=1),
            )
            db.seed_assignment(
                patient_user_id=patient.id,
                therapist_user_id=physio.id,
                exercise_id=ex.id,
                exercise_name=ex.name,
                exercise_slug=ex.slug,
                custom_instructions="Control lowering phase.",
            )
            db.seed_notification(
                recipient_user_id=patient.id,
                type="clinical_feedback",
                category="progress",
                title="Clinical Feedback",
                message="Increase ROM goal by 5 degrees next week.",
            )

            res = client.get(
                f"/api/v1/therapist/patients/{prof.id}/progress",
                headers=make_auth_headers(physio),
            )
        assert res.status_code == 200
        body = res.json()
        assert body["patient"]["name"] == "Alice Patient"
        assert body["summary"]["session_count"] == 2
        assert body["summary"]["total_reps_completed"] == 27
        assert body["summary"]["avg_form_accuracy_pct"] == 88.0
        assert body["summary"]["peak_angle_degrees"] == 124.0
        assert len(body["quality_trend"]) == 2
        assert len(body["reps_trend"]) == 2
        assert len(body["sessions"]) == 2
        assert len(body["prescriptions"]) == 1
        assert len(body["feedback_notes"]) == 3

    def test_edit_and_reactivate_prescription_with_side_and_schedule(self):
        with use_pg_test_db() as db:
            physio = db.seed_user(email="pt@clinic.org", role="physiotherapist")
            patient = db.seed_user(email="pat@clinic.org", role="patient")
            db.seed_patient(user_id=patient.id, assigned_therapist_user_id=physio.id)
            ex1 = db.seed_exercise(slug="shoulder-abduction-scapular", name="Shoulder Abduction (Scapular Plane)")
            ex2 = db.seed_exercise(slug="shoulder-external-rotation", name="Shoulder External Rotation")
            asgn = db.seed_assignment(
                patient_user_id=patient.id,
                therapist_user_id=physio.id,
                exercise_id=ex1.id,
                status="paused",
            )

            res = client.put(
                f"{_ASSIGNMENTS_URL}/{asgn.id}",
                headers=make_auth_headers(physio),
                json={
                    "exercise_id": "shoulder-external-rotation",
                    "affected_side": "bilateral",
                    "prescribed_sets": 4,
                    "prescribed_reps": 15,
                    "frequency_per_week": 4,
                    "start_date": "2026-12-15",
                    "end_date": "2027-01-15",
                    "status": "active",
                },
            )
        assert res.status_code == 200
        data = res.json()
        assert data["exercise_id"] == str(ex2.id)
        assert data["exercise_slug"] == "shoulder-external-rotation"
        assert data["affected_side"] == "bilateral"
        assert data["prescribed_sets"] == 4
        assert data["prescribed_reps"] == 15
        assert data["frequency_per_week"] == 4
        assert data["start_date"] == "2026-12-15"
        assert data["end_date"] == "2027-01-15"
        assert data["status"] == "active"

    def test_create_prescription_rejects_end_date_before_start_date(self):
        with use_pg_test_db() as db:
            physio = db.seed_user(email="pt@clinic.org", role="physiotherapist")
            patient = db.seed_user(email="pat@clinic.org", role="patient")
            prof = db.seed_patient(user_id=patient.id, assigned_therapist_user_id=physio.id)

            res = client.post(
                _ASSIGNMENTS_URL,
                headers=make_auth_headers(physio),
                json={
                    "patient_id": str(prof.id),
                    "exercise_id": "shoulder-abduction-scapular",
                    "affected_side": "left",
                    "prescribed_sets": 3,
                    "prescribed_reps": 10,
                    "start_date": "2026-12-20",
                    "end_date": "2026-12-10",
                },
            )
        assert res.status_code == 422

    def test_save_clinical_note_updates_profile_and_notifies_patient(self):
        with use_pg_test_db() as db:
            physio = db.seed_user(email="pt@clinic.org", role="physiotherapist")
            patient = db.seed_user(email="pat@clinic.org", role="patient")
            prof = db.seed_patient(user_id=patient.id, assigned_therapist_user_id=physio.id)

            res = client.post(
                f"/api/v1/therapist/patients/{prof.id}/notes",
                headers=make_auth_headers(physio),
                json={
                    "note": "Excellent symmetry; keep shoulder tempo slow.",
                    "send_notification": True,
                },
            )
            assert res.status_code == 200
            body = res.json()
            assert body["patient_id"] == str(prof.id)
            assert body["medical_notes"] == "Excellent symmetry; keep shoulder tempo slow."
            assert body["notification_sent"] is True
            assert db.all_rows(PatientORM)[0].medical_notes == "Excellent symmetry; keep shoulder tempo slow."
            assert len(db.all_rows(NotificationORM)) == 1

    def test_patient_progress_review_preserves_none_accuracy_without_fabricating_zero(self):
        with use_pg_test_db() as db:
            physio = db.seed_user(email="pt@clinic.org", role="physiotherapist")
            patient = db.seed_user(email="ram@clinic.org", full_name="Ram", role="patient")
            prof = db.seed_patient(user_id=patient.id, assigned_therapist_user_id=physio.id)
            ex = db.seed_exercise(slug="shoulder-abduction-scapular", name="Shoulder Abduction (Scapular Plane)")
            db.seed_session(
                patient_user_id=patient.id,
                exercise_id=ex.id,
                exercise_slug=ex.slug,
                exercise_name=ex.name,
                sets_completed=2,
                reps_completed=20,
                average_form_accuracy_pct=None,
                peak_angle_degrees=91.5,
            )

            res = client.get(
                f"/api/v1/therapist/patients/{prof.id}/progress",
                headers=make_auth_headers(physio),
            )
        assert res.status_code == 200
        body = res.json()
        assert len(body["sessions"]) == 1
        assert body["sessions"][0]["average_form_accuracy_pct"] is None
        assert body["sessions"][0]["performance_label"] == "Unavailable"

    def test_prescribe_blocks_inactive_exercises_and_allows_active_shoulder_exercises(self):
        with use_pg_test_db() as db:
            physio = db.seed_user(email="pt@clinic.org", role="physiotherapist")
            patient = db.seed_user(email="pat@clinic.org", role="patient")
            prof = db.seed_patient(user_id=patient.id, assigned_therapist_user_id=physio.id)
            db.seed_default_exercises()
            headers = make_auth_headers(physio)

            for inactive_slug in (
                "seated-knee-extension",
                "supine-straight-leg-raise",
                "wall-slide-squat",
                "glute-bridge-pelvic-tilt",
            ):
                blocked_res = client.post(
                    _ASSIGNMENTS_URL,
                    headers=headers,
                    json={
                        "patient_id": str(prof.id),
                        "exercise_id": inactive_slug,
                        "prescribed_sets": 3,
                        "prescribed_reps": 10,
                    },
                )
                assert blocked_res.status_code == 400

            ok_res = client.post(
                _ASSIGNMENTS_URL,
                headers=headers,
                json={
                    "patient_id": str(prof.id),
                    "exercise_id": "shoulder-abduction-scapular",
                    "prescribed_sets": 3,
                    "prescribed_reps": 12,
                },
            )
        assert ok_res.status_code == 201
        assert ok_res.json()["exercise_slug"] == "shoulder-abduction-scapular"
        assert ok_res.json()["exercise_is_active"] is True

    def test_historical_inactive_assignment_preserved_but_cannot_reactivate(self):
        with use_pg_test_db() as db:
            physio = db.seed_user(email="pt@clinic.org", role="physiotherapist")
            patient = db.seed_user(email="pat@clinic.org", role="patient")
            db.seed_patient(user_id=patient.id, assigned_therapist_user_id=physio.id)
            inactive_ex = db.seed_exercise(
                slug="seated-knee-extension",
                name="Seated Knee Extension",
                category="Knee Rehab",
                category_key="knee",
                target_joint="knee",
                is_active=False,
            )
            asgn = db.seed_assignment(
                patient_user_id=patient.id,
                therapist_user_id=physio.id,
                exercise_id=inactive_ex.id,
                exercise_name=inactive_ex.name,
                exercise_slug=inactive_ex.slug,
                target_joint="knee",
                status="active",
            )

            my_routine_res = client.get(
                f"{_ASSIGNMENTS_URL}/my-routine",
                headers=make_auth_headers(patient),
            )
            assert my_routine_res.status_code == 200
            items = my_routine_res.json()["assignments"]
            assert len(items) == 1
            assert items[0]["exercise_slug"] == "seated-knee-extension"
            assert items[0]["exercise_is_active"] is False

            # Pause then verify clinician cannot reactivate inactive exercise prescription
            pause_res = client.put(
                f"{_ASSIGNMENTS_URL}/{asgn.id}",
                headers=make_auth_headers(physio),
                json={"status": "paused"},
            )
            assert pause_res.status_code == 200

            reactivate_res = client.put(
                f"{_ASSIGNMENTS_URL}/{asgn.id}",
                headers=make_auth_headers(physio),
                json={"status": "active"},
            )
            assert reactivate_res.status_code == 400
