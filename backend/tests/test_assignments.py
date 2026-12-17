"""Phase 16 — Physiotherapist Dashboard and Exercise Prescription Endpoint Tests.

Covers:
- Clinician role authentication and authorization (RBAC)
- Patient role rejection (HTTP 403 Forbidden)
- Clinician dashboard metrics and patient roster retrieval
- Prescription creation, validation, retrieval, update, and deactivation
- Clinician-patient relationship isolation checks
"""

from unittest.mock import AsyncMock, MagicMock, patch
from bson import ObjectId
import pytest
from fastapi.testclient import TestClient

from backend.app.core.security import create_access_token
from backend.app.factory import create_application

app = create_application()
client = TestClient(app, raise_server_exceptions=False)

_DASHBOARD_URL = "/api/v1/therapist/dashboard"
_PATIENTS_URL = "/api/v1/therapist/patients"
_ASSIGNMENTS_URL = "/api/v1/assignments"


def _make_user(role: str = "therapist", user_id: str = None) -> dict:
    return {
        "_id": ObjectId(user_id) if user_id else ObjectId(),
        "full_name": "Dr. Sarah Clinician",
        "email": f"{role}@clinic.org",
        "hashed_password": "hashedpassword123",
        "role": role,
        "is_active": True,
    }


def _auth_header_for(user: dict) -> dict:
    token = create_access_token(str(user["_id"]))
    return {"Authorization": f"Bearer {token}"}


def _make_mock_col(find_one_val=None, find_list=None):
    col = MagicMock()
    col.find_one = AsyncMock(return_value=find_one_val)
    cursor = MagicMock()
    cursor.to_list = AsyncMock(return_value=find_list or [])
    cursor.sort.return_value = cursor
    col.find.return_value = cursor
    col.count_documents = AsyncMock(return_value=len(find_list or []))
    col.insert_one = AsyncMock(return_value=MagicMock(inserted_id=ObjectId()))
    col.update_one = AsyncMock(return_value=MagicMock(modified_count=1))
    return col


# ---------------------------------------------------------------------------
# 1. RBAC & Authorization Tests
# ---------------------------------------------------------------------------

class TestClinicianAuthAndRBAC:
    """Verify role-based access control protecting clinician endpoints."""

    def test_dashboard_unauthenticated_returns_401(self):
        """Unauthenticated requests must return 401."""
        res = client.get(_DASHBOARD_URL)
        assert res.status_code == 401

    def test_patients_unauthenticated_returns_401(self):
        """Unauthenticated patient roster request must return 401."""
        res = client.get(_PATIENTS_URL)
        assert res.status_code == 401

    def test_assignments_post_unauthenticated_returns_401(self):
        """Unauthenticated prescription creation must return 401."""
        res = client.post(_ASSIGNMENTS_URL, json={})
        assert res.status_code == 401

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_patient_role_rejected_from_dashboard_with_403(self, mock_col):
        """Patient user attempting to access clinician dashboard receives 403."""
        patient_user = _make_user(role="patient")
        users_col = _make_mock_col(find_one_val=patient_user)
        mock_col.return_value = users_col

        headers = _auth_header_for(patient_user)
        res = client.get(_DASHBOARD_URL, headers=headers)
        assert res.status_code == 403
        assert "Clinician role required" in res.text

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_patient_role_rejected_from_prescribing_with_403(self, mock_col):
        """Patient user attempting to create a prescription receives 403."""
        patient_user = _make_user(role="patient")
        users_col = _make_mock_col(find_one_val=patient_user)
        mock_col.return_value = users_col

        headers = _auth_header_for(patient_user)
        res = client.post(
            _ASSIGNMENTS_URL,
            headers=headers,
            json={
                "patient_id": str(ObjectId()),
                "exercise_id": "knee-flexion",
                "prescribed_sets": 3,
                "prescribed_reps": 10,
            },
        )
        assert res.status_code == 403
        assert "Clinician role required" in res.text


# ---------------------------------------------------------------------------
# 2. Clinician Dashboard & Roster Tests
# ---------------------------------------------------------------------------

class TestClinicianDashboard:
    """Verify live clinician dashboard metrics and patient roster aggregation."""

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_therapist_accesses_dashboard_empty_roster(self, mock_col):
        """Clinician with no assigned patients receives zeroed KPIs and empty list."""
        therapist_user = _make_user(role="therapist")

        mock_users = _make_mock_col(find_one_val=therapist_user)
        mock_patients = _make_mock_col(find_list=[])
        mock_therapists = _make_mock_col(find_one_val=None)

        def col_router(name):
            if name == "users":
                return mock_users
            if name == "patients":
                return mock_patients
            if name == "therapists":
                return mock_therapists
            return _make_mock_col()

        mock_col.side_effect = col_router

        headers = _auth_header_for(therapist_user)
        res = client.get(_DASHBOARD_URL, headers=headers)
        assert res.status_code == 200
        data = res.json()
        assert "metrics" in data
        assert data["metrics"]["active_patients_count"] == 0
        assert data["metrics"]["average_compliance_rate"] == 0.0
        assert data["patients"] == []
        assert data["total_patients"] == 0

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_physiotherapist_role_accepted(self, mock_col):
        """User with role 'physiotherapist' is accepted as clinician."""
        physio_user = _make_user(role="physiotherapist")

        mock_users = _make_mock_col(find_one_val=physio_user)
        mock_patients = _make_mock_col(find_list=[])
        mock_therapists = _make_mock_col(find_one_val=None)

        def col_router(name):
            if name == "users":
                return mock_users
            if name == "patients":
                return mock_patients
            if name == "therapists":
                return mock_therapists
            return _make_mock_col()

        mock_col.side_effect = col_router

        headers = _auth_header_for(physio_user)
        res = client.get(_DASHBOARD_URL, headers=headers)
        assert res.status_code == 200


# ---------------------------------------------------------------------------
# 3. Prescription CRUD & Validation Tests
# ---------------------------------------------------------------------------

class TestExercisePrescriptionCRUD:
    """Verify prescription creation, validation, update, and deactivation."""

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_create_prescription_validation_error(self, mock_col):
        """Sets < 1 or Reps < 1 must be rejected by Pydantic schema validation."""
        therapist_user = _make_user(role="therapist")
        mock_users = _make_mock_col(find_one_val=therapist_user)
        mock_col.return_value = mock_users

        headers = _auth_header_for(therapist_user)
        res = client.post(
            _ASSIGNMENTS_URL,
            headers=headers,
            json={
                "patient_id": str(ObjectId()),
                "exercise_id": "squat",
                "prescribed_sets": 0,  # invalid (ge=1)
                "prescribed_reps": 10,
            },
        )
        assert res.status_code == 422

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_create_prescription_exercise_not_found(self, mock_col):
        """Prescribing an exercise not in the catalog returns 404."""
        therapist_user = _make_user(role="therapist")
        patient_id = str(ObjectId())

        mock_users = _make_mock_col(find_one_val=therapist_user)
        mock_patients = _make_mock_col(find_one_val={
            "_id": ObjectId(patient_id),
            "user_id": ObjectId(),
            "assigned_therapist_id": therapist_user["_id"],
        })
        mock_exercises = _make_mock_col(find_one_val=None)

        def col_router(name):
            if name == "users":
                return mock_users
            if name == "patients":
                return mock_patients
            if name == "exercises":
                return mock_exercises
            return _make_mock_col()

        mock_col.side_effect = col_router

        headers = _auth_header_for(therapist_user)
        res = client.post(
            _ASSIGNMENTS_URL,
            headers=headers,
            json={
                "patient_id": patient_id,
                "exercise_id": "non-existent-exercise",
                "prescribed_sets": 3,
                "prescribed_reps": 10,
            },
        )
        assert res.status_code == 404
        assert "not found in exercise catalog" in res.text

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_create_prescription_success(self, mock_col):
        """Successfully create exercise prescription with populated response."""
        therapist_user = _make_user(role="therapist")
        patient_id = str(ObjectId())
        exercise_id = str(ObjectId())

        mock_users = _make_mock_col(find_one_val=therapist_user)
        mock_patients = _make_mock_col(find_one_val={
            "_id": ObjectId(patient_id),
            "user_id": ObjectId(),
            "assigned_therapist_id": therapist_user["_id"],
        })
        mock_exercises = _make_mock_col(find_one_val={
            "_id": ObjectId(exercise_id),
            "slug": "knee-flexion",
            "name": "Knee Flexion Extension",
            "target_joint": "knee",
        })

        inserted_id = ObjectId()
        mock_assignments = _make_mock_col()
        mock_assignments.insert_one = AsyncMock(return_value=MagicMock(inserted_id=inserted_id))

        def col_router(name):
            if name == "users":
                return mock_users
            if name == "patients":
                return mock_patients
            if name == "exercises":
                return mock_exercises
            if name == "exercise_assignments":
                return mock_assignments
            return _make_mock_col()

        mock_col.side_effect = col_router

        headers = _auth_header_for(therapist_user)
        payload = {
            "patient_id": patient_id,
            "exercise_id": "knee-flexion",
            "prescribed_sets": 3,
            "prescribed_reps": 12,
            "frequency_per_week": 4,
            "target_rom_degrees": 120.0,
            "custom_instructions": "Maintain upright posture; stop if sharp pain.",
        }
        res = client.post(_ASSIGNMENTS_URL, headers=headers, json=payload)
        assert res.status_code == 201
        data = res.json()
        assert data["id"] == str(inserted_id)
        assert data["prescribed_sets"] == 3
        assert data["prescribed_reps"] == 12
        assert data["target_rom_degrees"] == 120.0
        assert data["exercise_name"] == "Knee Flexion Extension"
        assert data["status"] == "active"

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_deactivate_prescription(self, mock_col):
        """Clinician deactivates (completes) an assignment."""
        therapist_user = _make_user(role="therapist")
        assignment_id = str(ObjectId())

        mock_users = _make_mock_col(find_one_val=therapist_user)

        existing_assignment = {
            "_id": ObjectId(assignment_id),
            "therapist_id": therapist_user["_id"],
            "patient_id": ObjectId(),
            "exercise_id": ObjectId(),
            "status": "completed",
            "prescribed_sets": 3,
            "prescribed_reps": 10,
            "frequency_per_week": 5,
        }

        mock_assignments = _make_mock_col(find_one_val=existing_assignment)
        mock_patients = _make_mock_col(find_one_val={
            "_id": existing_assignment["patient_id"],
            "user_id": ObjectId(),
            "assigned_therapist_id": therapist_user["_id"],
        })
        mock_exercises = _make_mock_col(find_one_val=None)

        def col_router(name):
            if name == "users":
                return mock_users
            if name == "patients":
                return mock_patients
            if name == "exercise_assignments":
                return mock_assignments
            if name == "exercises":
                return mock_exercises
            return _make_mock_col()

        mock_col.side_effect = col_router

        headers = _auth_header_for(therapist_user)
        res = client.delete(f"{_ASSIGNMENTS_URL}/{assignment_id}", headers=headers)
        assert res.status_code == 200
        assert res.json()["status"] == "completed"


# ---------------------------------------------------------------------------
# 4. Clinician-Patient Ownership & Access Control Tests
# ---------------------------------------------------------------------------

class TestPatientAccessControl:
    """Verify strict clinician-patient ownership enforcement (no bypass)."""

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_prescribe_rejected_when_patient_has_no_assigned_therapist(self, mock_col):
        """Clinician must not prescribe to a patient whose assigned_therapist_id is missing/None."""
        therapist_user = _make_user(role="physiotherapist")
        patient_id = str(ObjectId())

        mock_users = _make_mock_col(find_one_val=therapist_user)
        mock_patients = _make_mock_col(find_one_val={
            "_id": ObjectId(patient_id),
            "user_id": ObjectId(),
            "assigned_therapist_id": None,
        })

        def col_router(name):
            if name == "users":
                return mock_users
            if name == "patients":
                return mock_patients
            return _make_mock_col()

        mock_col.side_effect = col_router

        res = client.post(
            _ASSIGNMENTS_URL,
            headers=_auth_header_for(therapist_user),
            json={
                "patient_id": patient_id,
                "exercise_id": "seated-knee-extension",
                "prescribed_sets": 3,
                "prescribed_reps": 10,
            },
        )
        assert res.status_code == 403

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_prescribe_rejected_when_patient_profile_is_missing(self, mock_col):
        """Clinician must not bypass authorization when patient profile document is missing."""
        therapist_user = _make_user(role="therapist")
        patient_user = _make_user(role="patient")

        mock_users = MagicMock()
        mock_users.find_one = AsyncMock(side_effect=[therapist_user, patient_user])
        mock_patients = _make_mock_col(find_one_val=None)

        def col_router(name):
            if name == "users":
                return mock_users
            if name == "patients":
                return mock_patients
            return _make_mock_col()

        mock_col.side_effect = col_router

        res = client.post(
            _ASSIGNMENTS_URL,
            headers=_auth_header_for(therapist_user),
            json={
                "patient_id": str(patient_user["_id"]),
                "exercise_id": "seated-knee-extension",
                "prescribed_sets": 3,
                "prescribed_reps": 10,
            },
        )
        assert res.status_code == 403

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_get_patient_prescriptions_rejected_for_other_therapists_patient(self, mock_col):
        """Clinician must not view prescriptions of a patient assigned to another clinician."""
        therapist_user = _make_user(role="physiotherapist")
        other_therapist_id = ObjectId()
        patient_id = str(ObjectId())

        mock_users = _make_mock_col(find_one_val=therapist_user)
        mock_patients = _make_mock_col(find_one_val={
            "_id": ObjectId(patient_id),
            "user_id": ObjectId(),
            "assigned_therapist_id": other_therapist_id,
        })
        mock_therapists = _make_mock_col(find_one_val=None)

        def col_router(name):
            if name == "users":
                return mock_users
            if name == "patients":
                return mock_patients
            if name == "therapists":
                return mock_therapists
            return _make_mock_col()

        mock_col.side_effect = col_router

        res = client.get(
            f"{_ASSIGNMENTS_URL}/patient/{patient_id}",
            headers=_auth_header_for(therapist_user),
        )
        assert res.status_code == 403

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_get_prescription_by_id_rejected_when_patient_unassigned(self, mock_col):
        """Clinician cannot read an assignment if the patient is unassigned or reassigned."""
        therapist_user = _make_user(role="therapist")
        assignment_id = str(ObjectId())
        patient_id = ObjectId()

        mock_users = _make_mock_col(find_one_val=therapist_user)
        mock_assignments = _make_mock_col(find_one_val={
            "_id": ObjectId(assignment_id),
            "therapist_id": therapist_user["_id"],
            "patient_id": patient_id,
            "exercise_id": ObjectId(),
            "status": "active",
            "prescribed_sets": 3,
            "prescribed_reps": 10,
        })
        mock_patients = _make_mock_col(find_one_val={
            "_id": patient_id,
            "user_id": ObjectId(),
            "assigned_therapist_id": ObjectId(),  # assigned to someone else now
        })
        mock_therapists = _make_mock_col(find_one_val=None)

        def col_router(name):
            if name == "users":
                return mock_users
            if name == "exercise_assignments":
                return mock_assignments
            if name == "patients":
                return mock_patients
            if name == "therapists":
                return mock_therapists
            return _make_mock_col()

        mock_col.side_effect = col_router

        res = client.get(
            f"{_ASSIGNMENTS_URL}/{assignment_id}",
            headers=_auth_header_for(therapist_user),
        )
        assert res.status_code == 403


# ---------------------------------------------------------------------------
# 5. Step 3 — Patient Progress Review, Notes, & Prescription Edit Tests
# ---------------------------------------------------------------------------


class TestStep3PhysiotherapistWorkflows:
    """Verify Step 3 dashboard sessions, patient progress review, notes, and prescription edits."""

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_dashboard_includes_real_recent_sessions_and_counts(self, mock_col):
        """Clinician dashboard aggregates real session counts and recent assigned patient sessions."""
        from datetime import datetime

        physio_user = _make_user(role="physiotherapist")
        patient_user = _make_user(role="patient")
        patient_id = ObjectId()

        p_doc = {
            "_id": patient_id,
            "user_id": patient_user["_id"],
            "assigned_therapist_id": physio_user["_id"],
            "injury_condition": "Rotator Cuff Tear",
            "protocol_stage": "Week 3 Mobility",
            "affected_side": "left",
        }
        sess_doc = {
            "_id": ObjectId(),
            "patient_id": str(patient_user["_id"]),
            "exercise_name": "Shoulder Abduction",
            "sets_completed": 3,
            "reps_completed": 12,
            "average_form_accuracy_pct": 88.5,
            "peak_angle_degrees": 132.0,
            "created_at": datetime.utcnow(),
        }

        mock_users = MagicMock()
        mock_users.find_one = AsyncMock(side_effect=[physio_user, patient_user])
        mock_patients = _make_mock_col(find_list=[p_doc])
        mock_sessions = _make_mock_col(find_list=[sess_doc])
        mock_assignments = _make_mock_col(find_list=[])
        mock_assignments.count_documents = AsyncMock(return_value=2)
        mock_therapists = _make_mock_col(find_one_val=None)

        def col_router(name):
            return {
                "users": mock_users,
                "patients": mock_patients,
                "rehabilitation_sessions": mock_sessions,
                "exercise_assignments": mock_assignments,
                "therapists": mock_therapists,
            }.get(name, _make_mock_col())

        mock_col.side_effect = col_router

        res = client.get(_DASHBOARD_URL, headers=_auth_header_for(physio_user))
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
    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_patient_progress_review_requires_physiotherapist_role(self, mock_col, role):
        """Only physiotherapist/therapist roles can access patient progress review endpoints."""
        caller = _make_user(role=role)
        mock_col.return_value = _make_mock_col(find_one_val=caller)

        res = client.get(
            f"/api/v1/therapist/patients/{ObjectId()}/progress",
            headers=_auth_header_for(caller),
        )
        assert res.status_code == 403

        note_res = client.post(
            f"/api/v1/therapist/patients/{ObjectId()}/notes",
            headers=_auth_header_for(caller),
            json={"note": "Attempted unauthorized feedback"},
        )
        assert note_res.status_code == 403

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_patient_progress_review_blocks_unassigned_patient(self, mock_col):
        """Physiotherapist cannot view progress of a patient assigned to another clinician."""
        physio_user = _make_user(role="physiotherapist")
        other_physio_id = ObjectId()
        patient_id = str(ObjectId())

        mock_users = _make_mock_col(find_one_val=physio_user)
        mock_patients = _make_mock_col(find_one_val={
            "_id": ObjectId(patient_id),
            "user_id": ObjectId(),
            "assigned_therapist_id": other_physio_id,
        })
        mock_therapists = _make_mock_col(find_one_val=None)

        mock_col.side_effect = lambda name: {
            "users": mock_users,
            "patients": mock_patients,
            "therapists": mock_therapists,
        }.get(name, _make_mock_col())

        res = client.get(
            f"/api/v1/therapist/patients/{patient_id}/progress",
            headers=_auth_header_for(physio_user),
        )
        assert res.status_code == 403

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_patient_progress_review_rejects_invalid_patient_id(self, mock_col):
        """Malformed non-ObjectId patient identifier returns HTTP 400."""
        physio_user = _make_user(role="physiotherapist")
        mock_col.return_value = _make_mock_col(find_one_val=physio_user)

        res = client.get(
            "/api/v1/therapist/patients/not-a-valid-object-id/progress",
            headers=_auth_header_for(physio_user),
        )
        assert res.status_code == 400

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_patient_progress_review_returns_charts_history_prescriptions_and_notes(self, mock_col):
        """Assigned patient review returns profile, trends, sessions, prescriptions, and previous notes."""
        from datetime import datetime, timedelta

        physio_user = _make_user(role="physiotherapist")
        patient_user = _make_user(role="patient")
        patient_oid = ObjectId()
        exercise_oid = ObjectId()
        now = datetime.utcnow()

        patient_doc = {
            "_id": patient_oid,
            "user_id": patient_user["_id"],
            "assigned_therapist_id": physio_user["_id"],
            "injury_condition": "ACL Reconstruction",
            "protocol_stage": "Week 4 Strength",
            "affected_side": "right",
            "baseline_rom_degrees": 85.0,
            "target_rom_degrees": 135.0,
            "medical_notes": "Good quad activation during extension.",
            "updated_at": now,
        }
        sessions = [
            {
                "_id": ObjectId(),
                "patient_id": str(patient_user["_id"]),
                "exercise_name": "Knee Flexion Extension",
                "sets_completed": 3,
                "reps_completed": 15,
                "average_form_accuracy_pct": 92.0,
                "peak_angle_degrees": 124.0,
                "created_at": now,
            },
            {
                "_id": ObjectId(),
                "patient_id": str(patient_user["_id"]),
                "exercise_name": "Knee Flexion Extension",
                "sets_completed": 3,
                "reps_completed": 12,
                "average_form_accuracy_pct": 84.0,
                "peak_angle_degrees": 116.0,
                "created_at": now - timedelta(days=1),
            },
        ]
        assignments = [
            {
                "_id": ObjectId(),
                "patient_id": patient_oid,
                "therapist_id": physio_user["_id"],
                "exercise_id": exercise_oid,
                "exercise_name": "Knee Flexion Extension",
                "exercise_slug": "knee-flexion",
                "target_joint": "knee",
                "affected_side": "right",
                "prescribed_sets": 3,
                "prescribed_reps": 15,
                "frequency_per_week": 5,
                "custom_instructions": "Control lowering phase.",
                "status": "active",
                "created_at": now,
                "updated_at": now,
            }
        ]
        notif_doc = {
            "_id": ObjectId(),
            "recipient_user_id": str(patient_user["_id"]),
            "type": "clinical_feedback",
            "title": "Clinical Feedback",
            "message": "Increase ROM goal by 5 degrees next week.",
            "created_at": now,
        }

        mock_users = MagicMock()
        mock_users.find_one = AsyncMock(side_effect=[physio_user, patient_user])
        mock_patients = _make_mock_col(find_one_val=patient_doc)
        mock_sessions = _make_mock_col(find_list=sessions)
        mock_assignments = _make_mock_col(find_list=assignments)
        mock_exercises = _make_mock_col(find_one_val={
            "_id": exercise_oid,
            "name": "Knee Flexion Extension",
            "slug": "knee-flexion",
            "target_joint": "knee",
        })
        mock_notifications = _make_mock_col(find_list=[notif_doc])
        mock_therapists = _make_mock_col(find_one_val=None)

        mock_col.side_effect = lambda name: {
            "users": mock_users,
            "patients": mock_patients,
            "rehabilitation_sessions": mock_sessions,
            "exercise_assignments": mock_assignments,
            "exercises": mock_exercises,
            "notifications": mock_notifications,
            "therapists": mock_therapists,
        }.get(name, _make_mock_col())

        res = client.get(
            f"/api/v1/therapist/patients/{patient_oid}/progress",
            headers=_auth_header_for(physio_user),
        )
        assert res.status_code == 200
        body = res.json()
        assert body["patient"]["name"] == patient_user["full_name"]
        assert body["summary"]["session_count"] == 2
        assert body["summary"]["total_reps_completed"] == 27
        assert body["summary"]["avg_form_accuracy_pct"] == 88.0
        assert body["summary"]["peak_angle_degrees"] == 124.0
        assert len(body["quality_trend"]) == 2
        assert len(body["reps_trend"]) == 2
        assert len(body["sessions"]) == 2
        assert len(body["prescriptions"]) == 1
        assert len(body["feedback_notes"]) == 3

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_edit_and_reactivate_prescription_with_side_and_schedule(self, mock_col):
        """Clinician can edit exercise, affected side, reps, sets, schedule, and activate/pause status."""
        physio_user = _make_user(role="physiotherapist")
        assignment_id = ObjectId()
        patient_id = ObjectId()
        old_ex_id = ObjectId()
        new_ex_id = ObjectId()

        existing_doc = {
            "_id": assignment_id,
            "therapist_id": physio_user["_id"],
            "patient_id": patient_id,
            "exercise_id": old_ex_id,
            "exercise_name": "Knee Flexion Extension",
            "exercise_slug": "knee-flexion",
            "target_joint": "knee",
            "affected_side": "right",
            "prescribed_sets": 3,
            "prescribed_reps": 10,
            "frequency_per_week": 5,
            "start_date": "2026-12-01",
            "end_date": None,
            "status": "paused",
        }
        updated_doc = {
            **existing_doc,
            "exercise_id": new_ex_id,
            "exercise_name": "Bodyweight Squat",
            "exercise_slug": "squat",
            "target_joint": "knee",
            "affected_side": "bilateral",
            "prescribed_sets": 4,
            "prescribed_reps": 15,
            "frequency_per_week": 4,
            "start_date": "2026-12-15",
            "end_date": "2027-01-15",
            "status": "active",
        }

        mock_users = _make_mock_col(find_one_val=physio_user)
        mock_assignments = MagicMock()
        mock_assignments.find_one = AsyncMock(side_effect=[existing_doc, updated_doc])
        mock_assignments.update_one = AsyncMock(return_value=MagicMock(modified_count=1))
        mock_patients = _make_mock_col(find_one_val={
            "_id": patient_id,
            "user_id": ObjectId(),
            "assigned_therapist_id": physio_user["_id"],
        })
        mock_exercises = _make_mock_col(find_one_val={
            "_id": new_ex_id,
            "name": "Bodyweight Squat",
            "slug": "squat",
            "target_joint": "knee",
        })
        mock_therapists = _make_mock_col(find_one_val=None)

        mock_col.side_effect = lambda name: {
            "users": mock_users,
            "exercise_assignments": mock_assignments,
            "patients": mock_patients,
            "exercises": mock_exercises,
            "therapists": mock_therapists,
        }.get(name, _make_mock_col())

        res = client.put(
            f"{_ASSIGNMENTS_URL}/{assignment_id}",
            headers=_auth_header_for(physio_user),
            json={
                "exercise_id": "squat",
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
        assert data["exercise_slug"] == "squat"
        assert data["affected_side"] == "bilateral"
        assert data["prescribed_sets"] == 4
        assert data["prescribed_reps"] == 15
        assert data["frequency_per_week"] == 4
        assert data["start_date"] == "2026-12-15"
        assert data["end_date"] == "2027-01-15"
        assert data["status"] == "active"

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_create_prescription_rejects_end_date_before_start_date(self, mock_col):
        """Schedule validation rejects end_date earlier than start_date."""
        physio_user = _make_user(role="physiotherapist")
        patient_id = ObjectId()

        mock_users = _make_mock_col(find_one_val=physio_user)
        mock_patients = _make_mock_col(find_one_val={
            "_id": patient_id,
            "user_id": ObjectId(),
            "assigned_therapist_id": physio_user["_id"],
        })
        mock_col.side_effect = lambda name: {
            "users": mock_users,
            "patients": mock_patients,
        }.get(name, _make_mock_col())

        res = client.post(
            _ASSIGNMENTS_URL,
            headers=_auth_header_for(physio_user),
            json={
                "patient_id": str(patient_id),
                "exercise_id": "knee-flexion",
                "affected_side": "left",
                "prescribed_sets": 3,
                "prescribed_reps": 10,
                "start_date": "2026-12-20",
                "end_date": "2026-12-10",
            },
        )
        assert res.status_code == 422

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_save_clinical_note_updates_profile_and_notifies_patient(self, mock_col):
        """Physiotherapist clinical note updates patient medical_notes and dispatches notification."""
        physio_user = _make_user(role="physiotherapist")
        patient_oid = ObjectId()
        patient_user_oid = ObjectId()

        mock_users = _make_mock_col(find_one_val=physio_user)
        mock_patients = _make_mock_col(find_one_val={
            "_id": patient_oid,
            "user_id": patient_user_oid,
            "assigned_therapist_id": physio_user["_id"],
        })
        mock_notifications = _make_mock_col()
        mock_therapists = _make_mock_col(find_one_val=None)

        mock_col.side_effect = lambda name: {
            "users": mock_users,
            "patients": mock_patients,
            "notifications": mock_notifications,
            "therapists": mock_therapists,
        }.get(name, _make_mock_col())

        res = client.post(
            f"/api/v1/therapist/patients/{patient_oid}/notes",
            headers=_auth_header_for(physio_user),
            json={
                "note": "Excellent symmetry; keep knee extension tempo slow.",
                "send_notification": True,
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["patient_id"] == str(patient_oid)
        assert body["medical_notes"] == "Excellent symmetry; keep knee extension tempo slow."
        assert body["notification_sent"] is True
        mock_patients.update_one.assert_awaited_once()
        mock_notifications.insert_one.assert_awaited_once()

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_patient_progress_review_preserves_none_accuracy_without_fabricating_zero(self, mock_col):
        """Clinician progress review preserves None accuracy and 'Unavailable' label when unmeasured."""
        from datetime import datetime
        physio_user = _make_user(role="physiotherapist")
        patient_oid = ObjectId()
        patient_user_oid = ObjectId()
        now = datetime.utcnow()

        mock_users = _make_mock_col(
            find_one_val=physio_user,
        )
        mock_users.find_one = AsyncMock(
            side_effect=[
                physio_user,
                {"_id": patient_user_oid, "full_name": "Ram", "email": "ram@clinic.org"},
            ]
        )
        mock_patients = _make_mock_col(find_one_val={
            "_id": patient_oid,
            "user_id": patient_user_oid,
            "assigned_therapist_id": physio_user["_id"],
            "injury_condition": "Shoulder Rehab",
            "protocol_stage": "Phase 1",
        })
        unscored_session = {
            "_id": ObjectId(),
            "patient_id": str(patient_user_oid),
            "exercise_name": "Shoulder Abduction (Scapular Plane)",
            "sets_completed": 2,
            "reps_completed": 20,
            "average_form_accuracy_pct": None,
            "peak_angle_degrees": 91.5,
            "duration_seconds": 95,
            "compensation_flags": [],
            "created_at": now,
        }
        mock_sessions = _make_mock_col(find_list=[unscored_session])
        mock_assignments = _make_mock_col(find_list=[])
        mock_exercises = _make_mock_col()
        mock_notifications = _make_mock_col(find_list=[])
        mock_therapists = _make_mock_col(find_one_val=None)

        mock_col.side_effect = lambda name: {
            "users": mock_users,
            "patients": mock_patients,
            "rehabilitation_sessions": mock_sessions,
            "exercise_assignments": mock_assignments,
            "exercises": mock_exercises,
            "notifications": mock_notifications,
            "therapists": mock_therapists,
        }.get(name, _make_mock_col())

        res = client.get(
            f"/api/v1/therapist/patients/{patient_oid}/progress",
            headers=_auth_header_for(physio_user),
        )
        assert res.status_code == 200
        body = res.json()
        assert len(body["sessions"]) == 1
        assert body["sessions"][0]["average_form_accuracy_pct"] is None
        assert body["sessions"][0]["performance_label"] == "Unavailable"

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_prescribe_blocks_inactive_exercises_and_allows_active_shoulder_exercises(self, mock_col):
        """Clinicians cannot prescribe the 4 inactive exercises but can prescribe the 2 active shoulder exercises."""
        physio_user = _make_user(role="physiotherapist")
        patient_id = ObjectId()
        active_ex_id = ObjectId()

        mock_users = _make_mock_col(find_one_val=physio_user)
        mock_patients = _make_mock_col(find_one_val={
            "_id": patient_id,
            "user_id": ObjectId(),
            "assigned_therapist_id": physio_user["_id"],
        })
        mock_therapists = _make_mock_col(find_one_val=None)
        mock_exercises = _make_mock_col(find_one_val={
            "_id": active_ex_id,
            "slug": "shoulder-abduction-scapular",
            "name": "Shoulder Abduction (Scapular Plane)",
            "target_joint": "shoulder",
            "is_active": True,
        })
        mock_assignments = _make_mock_col()

        mock_col.side_effect = lambda name: {
            "users": mock_users,
            "patients": mock_patients,
            "therapists": mock_therapists,
            "exercises": mock_exercises,
            "exercise_assignments": mock_assignments,
        }.get(name, _make_mock_col())

        for inactive_slug in (
            "seated-knee-extension",
            "supine-straight-leg-raise",
            "wall-slide-squat",
            "glute-bridge-pelvic-tilt",
        ):
            blocked_res = client.post(
                _ASSIGNMENTS_URL,
                headers=_auth_header_for(physio_user),
                json={
                    "patient_id": str(patient_id),
                    "exercise_id": inactive_slug,
                    "prescribed_sets": 3,
                    "prescribed_reps": 10,
                },
            )
            assert blocked_res.status_code == 400

        ok_res = client.post(
            _ASSIGNMENTS_URL,
            headers=_auth_header_for(physio_user),
            json={
                "patient_id": str(patient_id),
                "exercise_id": "shoulder-abduction-scapular",
                "prescribed_sets": 3,
                "prescribed_reps": 12,
            },
        )
        assert ok_res.status_code == 201
        assert ok_res.json()["exercise_slug"] == "shoulder-abduction-scapular"
        assert ok_res.json()["exercise_is_active"] is True

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_historical_inactive_assignment_preserved_but_cannot_reactivate(self, mock_col):
        """Existing historical assignment for inactive exercise stays readable and pausable, but cannot be reactivated."""
        physio_user = _make_user(role="physiotherapist")
        patient_user = _make_user(role="patient")
        patient_id = ObjectId()
        assignment_id = ObjectId()
        old_ex_id = ObjectId()

        historical_doc = {
            "_id": assignment_id,
            "therapist_id": physio_user["_id"],
            "patient_id": patient_user["_id"],
            "exercise_id": old_ex_id,
            "exercise_name": "Seated Knee Extension",
            "exercise_slug": "seated-knee-extension",
            "target_joint": "knee",
            "prescribed_sets": 3,
            "prescribed_reps": 12,
            "frequency_per_week": 5,
            "status": "active",
        }
        inactive_ex_doc = {
            "_id": old_ex_id,
            "slug": "seated-knee-extension",
            "name": "Seated Knee Extension",
            "target_joint": "knee",
            "is_active": False,
        }

        mock_users_patient = _make_mock_col(find_one_val=patient_user)
        mock_patients_patient = _make_mock_col(find_one_val={
            "_id": patient_id,
            "user_id": patient_user["_id"],
            "assigned_therapist_id": physio_user["_id"],
        })
        mock_assignments_list = _make_mock_col(find_list=[historical_doc])
        mock_exercises = _make_mock_col(find_one_val=inactive_ex_doc)

        mock_col.side_effect = lambda name: {
            "users": mock_users_patient,
            "patients": mock_patients_patient,
            "exercise_assignments": mock_assignments_list,
            "exercises": mock_exercises,
        }.get(name, _make_mock_col())

        my_routine_res = client.get(
            f"{_ASSIGNMENTS_URL}/my-routine",
            headers=_auth_header_for(patient_user),
        )
        assert my_routine_res.status_code == 200
        items = my_routine_res.json()["assignments"]
        assert len(items) == 1
        assert items[0]["exercise_slug"] == "seated-knee-extension"
        assert items[0]["exercise_is_active"] is False

        # Clinician trying to reactivate historical inactive prescription without changing exercise_id is blocked
        paused_historical = {**historical_doc, "status": "paused"}
        mock_users_physio = _make_mock_col(find_one_val=physio_user)
        mock_assignments_single = _make_mock_col(find_one_val=paused_historical)
        mock_therapists = _make_mock_col(find_one_val=None)
        mock_col.side_effect = lambda name: {
            "users": mock_users_physio,
            "patients": mock_patients_patient,
            "therapists": mock_therapists,
            "exercise_assignments": mock_assignments_single,
            "exercises": mock_exercises,
        }.get(name, _make_mock_col())

        reactivate_res = client.put(
            f"{_ASSIGNMENTS_URL}/{assignment_id}",
            headers=_auth_header_for(physio_user),
            json={"status": "active"},
        )
        assert reactivate_res.status_code == 400
