"""Step 2 — Administrator Portal API & RBAC Tests.

Covers:
- Admin authentication and strict require_admin_user authorization (401 / 403)
- Clinic overview metrics and recent activity (real DB records only)
- Paginated user listing (no password hashes exposed)
- Safe user update & status toggle (privilege escalation & self-lockout prevention)
- Patient listing and physiotherapist listing
- Patient-to-physiotherapist assignment validation and profile upsert
"""

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

from bson import ObjectId
import pytest
from fastapi.testclient import TestClient
from pymongo.errors import DuplicateKeyError, PyMongoError

from backend.app.core.security import create_access_token
from backend.app.database.collections import Collections
from backend.app.factory import create_application

app = create_application()
client = TestClient(app, raise_server_exceptions=False)


def _make_user(role: str = "admin", user_id: ObjectId = None, is_active: bool = True) -> dict:
    uid = user_id or ObjectId()
    return {
        "_id": uid,
        "full_name": f"Test {role.title()}",
        "name": f"Test {role.title()}",
        "email": f"{role}.{str(uid)[-4:]}@clinic.org",
        "hashed_password": "$2b$12$fakehashedpasswordvalue",
        "role": role,
        "status": "active" if is_active else "inactive",
        "is_active": is_active,
        "created_at": datetime.utcnow(),
        "updated_at": datetime.utcnow(),
    }


def _auth_headers(user: dict) -> dict:
    return {"Authorization": f"Bearer {create_access_token(str(user['_id']))}"}


def _make_cursor(docs: list):
    cursor = MagicMock()
    cursor.sort.return_value = cursor
    cursor.skip.return_value = cursor
    cursor.limit.return_value = cursor
    cursor.to_list = AsyncMock(return_value=docs)
    return cursor


def _make_col(find_one_val=None, find_list=None, count_val: int = 0):
    col = MagicMock()
    col.find_one = AsyncMock(return_value=find_one_val)
    col.find.return_value = _make_cursor(find_list or [])
    col.count_documents = AsyncMock(return_value=count_val)
    col.insert_one = AsyncMock(return_value=MagicMock(inserted_id=ObjectId()))
    col.update_one = AsyncMock(return_value=MagicMock(modified_count=1))
    return col


# ---------------------------------------------------------------------------
# 1. Authentication & Role Authorization Tests
# ---------------------------------------------------------------------------


class TestAdminAuthAndRBAC:
    @pytest.mark.parametrize(
        "method,path",
        [
            ("GET", "/api/v1/admin/overview"),
            ("GET", "/api/v1/admin/activity"),
            ("GET", "/api/v1/admin/users"),
            ("PATCH", f"/api/v1/admin/users/{ObjectId()}"),
            ("GET", "/api/v1/admin/patients"),
            ("GET", "/api/v1/admin/therapists"),
            ("GET", "/api/v1/admin/sessions"),
            ("GET", "/api/v1/admin/exercises"),
            ("POST", "/api/v1/admin/exercises"),
            ("PATCH", f"/api/v1/admin/patients/{ObjectId()}/assign"),
            ("PATCH", f"/api/v1/admin/patients/{ObjectId()}"),
            ("PATCH", f"/api/v1/admin/therapists/{ObjectId()}"),
            ("PATCH", f"/api/v1/admin/exercises/{ObjectId()}"),
            ("PATCH", f"/api/v1/admin/exercises/{ObjectId()}/status"),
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
            ("PATCH", f"/api/v1/admin/users/{ObjectId()}", {"is_active": False}),
            ("GET", "/api/v1/admin/patients", None),
            ("GET", "/api/v1/admin/therapists", None),
            ("GET", "/api/v1/admin/sessions", None),
            ("GET", "/api/v1/admin/exercises", None),
            ("POST", "/api/v1/admin/exercises", {
                "name": "Wrist Flexion",
                "slug": "wrist-flexion",
                "category": "Arm Rehab",
                "description": "Gentle wrist flexion movement.",
                "target_joint": "elbow",
            }),
            ("PATCH", f"/api/v1/admin/patients/{ObjectId()}/assign", {"therapist_user_id": str(ObjectId())}),
            ("PATCH", f"/api/v1/admin/patients/{ObjectId()}", {"full_name": "Updated Patient"}),
            ("PATCH", f"/api/v1/admin/therapists/{ObjectId()}", {"specialty": "Shoulder Rehab"}),
            ("PATCH", f"/api/v1/admin/exercises/{ObjectId()}", {"description": "Updated instructions."}),
            ("PATCH", f"/api/v1/admin/exercises/{ObjectId()}/status", {"is_active": False}),
        ],
    )
    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_non_admin_roles_receive_403(self, mock_get_col, role, method, path, body):
        caller = _make_user(role=role)
        mock_get_col.return_value = _make_col(find_one_val=caller)

        res = client.request(method, path, headers=_auth_headers(caller), json=body)
        assert res.status_code == 403
        assert "Administrator role required" in res.text


# ---------------------------------------------------------------------------
# 2. Clinic Overview & Activity Tests
# ---------------------------------------------------------------------------


class TestAdminOverviewAndActivity:
    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_overview_returns_real_counts_and_activity(self, mock_get_col):
        admin_user = _make_user(role="admin")
        patient_user = _make_user(role="patient")
        session_doc = {
            "_id": ObjectId(),
            "patient_id": str(patient_user["_id"]),
            "exercise_name": "Seated Knee Extension",
            "reps_completed": 12,
            "sets_completed": 3,
            "average_form_accuracy_pct": 91.5,
            "created_at": datetime.utcnow(),
        }

        users_col = MagicMock()
        users_col.find_one = AsyncMock(return_value=admin_user)
        users_col.count_documents = AsyncMock(side_effect=[5, 4, 3, 1])
        users_col.find = MagicMock(
            side_effect=[
                _make_cursor([patient_user]),  # recent users in _fetch_recent_activity
                _make_cursor([patient_user]),  # name map lookup
            ]
        )

        patients_col = _make_col(count_val=2)
        sessions_col = _make_col(find_list=[session_doc], count_val=7)
        assignments_col = _make_col(find_list=[], count_val=4)

        def router(name):
            return {
                Collections.USERS: users_col,
                Collections.PATIENTS: patients_col,
                Collections.REHABILITATION_SESSIONS: sessions_col,
                Collections.EXERCISE_ASSIGNMENTS: assignments_col,
            }.get(name, _make_col())

        mock_get_col.side_effect = router

        res = client.get("/api/v1/admin/overview", headers=_auth_headers(admin_user))
        assert res.status_code == 200
        data = res.json()
        assert data["total_users"] == 5
        assert data["active_users"] == 4
        assert data["total_patients"] == 3
        assert data["total_physiotherapists"] == 1
        assert data["unassigned_patients"] == 1
        assert data["total_sessions"] == 7
        assert data["active_prescriptions"] == 4
        assert len(data["recent_activity"]) >= 2
        assert "hashed_password" not in str(data)

    @patch("backend.app.database.connection.db_manager.get_collection", return_value=None)
    def test_overview_returns_503_when_db_unavailable(self, _mock_get_col):
        admin_user = _make_user(role="admin")
        # Auth dependency also calls get_collection; return admin for auth, None for overview
        users_col = _make_col(find_one_val=admin_user)
        with patch(
            "backend.app.database.connection.db_manager.get_collection",
            side_effect=[users_col, None],
        ):
            res = client.get("/api/v1/admin/overview", headers=_auth_headers(admin_user))
        assert res.status_code == 503

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_activity_endpoint_returns_chronological_records_without_secrets(self, mock_get_col):
        admin_user = _make_user(role="admin")
        patient_user = _make_user(role="patient")

        users_col = MagicMock()
        users_col.find_one = AsyncMock(return_value=admin_user)
        users_col.find = MagicMock(
            side_effect=[
                _make_cursor([patient_user]),
                _make_cursor([patient_user]),
            ]
        )
        sessions_col = _make_col(find_list=[])
        assignments_col = _make_col(find_list=[])

        def router(name):
            return {
                Collections.USERS: users_col,
                Collections.REHABILITATION_SESSIONS: sessions_col,
                Collections.EXERCISE_ASSIGNMENTS: assignments_col,
            }.get(name, _make_col())

        mock_get_col.side_effect = router

        res = client.get("/api/v1/admin/activity?limit=10", headers=_auth_headers(admin_user))
        assert res.status_code == 200
        data = res.json()
        assert data["total"] == 1
        assert data["activities"][0]["event_type"] == "user_registered"
        assert "hashed_password" not in res.text


# ---------------------------------------------------------------------------
# 3. User Listing & Safe Account Update Tests
# ---------------------------------------------------------------------------


class TestAdminUsersManagement:
    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_list_users_paginated_excludes_password_hash(self, mock_get_col):
        admin_user = _make_user(role="admin")
        p1 = _make_user(role="patient")
        t1 = _make_user(role="physiotherapist")

        users_col = _make_col(find_one_val=admin_user, find_list=[p1, t1], count_val=2)
        mock_get_col.return_value = users_col

        res = client.get("/api/v1/admin/users?page=1&page_size=10", headers=_auth_headers(admin_user))
        assert res.status_code == 200
        data = res.json()
        assert data["total"] == 2
        assert len(data["users"]) == 2
        assert "hashed_password" not in res.text
        assert "$2b$" not in res.text

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_update_user_prevents_privilege_escalation(self, mock_get_col):
        admin_user = _make_user(role="admin")
        target_user = _make_user(role="patient")
        mock_get_col.return_value = _make_col(find_one_val=admin_user)

        # Attempting to inject "role": "admin" must be rejected by schema (extra="forbid")
        res = client.patch(
            f"/api/v1/admin/users/{target_user['_id']}",
            headers=_auth_headers(admin_user),
            json={"role": "admin"},
        )
        assert res.status_code == 422

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_update_user_status_success(self, mock_get_col):
        admin_user = _make_user(role="admin")
        target_user = _make_user(role="patient", is_active=True)
        updated_user = {**target_user, "is_active": False, "status": "inactive"}

        users_col = MagicMock()
        users_col.find_one = AsyncMock(side_effect=[admin_user, target_user, updated_user])
        users_col.update_one = AsyncMock(return_value=MagicMock(modified_count=1))
        mock_get_col.return_value = users_col

        res = client.patch(
            f"/api/v1/admin/users/{target_user['_id']}",
            headers=_auth_headers(admin_user),
            json={"is_active": False},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["is_active"] is False
        assert data["status"] == "inactive"

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_update_user_full_name_success(self, mock_get_col):
        admin_user = _make_user(role="admin")
        target_user = _make_user(role="patient", is_active=True)
        updated_user = {**target_user, "full_name": "Updated Patient Name", "name": "Updated Patient Name"}

        users_col = MagicMock()
        users_col.find_one = AsyncMock(side_effect=[admin_user, target_user, updated_user])
        users_col.update_one = AsyncMock(return_value=MagicMock(modified_count=1))
        mock_get_col.return_value = users_col

        res = client.patch(
            f"/api/v1/admin/users/{target_user['_id']}",
            headers=_auth_headers(admin_user),
            json={"full_name": "Updated Patient Name"},
        )
        assert res.status_code == 200
        assert res.json()["full_name"] == "Updated Patient Name"

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_admin_cannot_deactivate_self(self, mock_get_col):
        admin_user = _make_user(role="admin")
        users_col = MagicMock()
        users_col.find_one = AsyncMock(side_effect=[admin_user, admin_user])
        mock_get_col.return_value = users_col

        res = client.patch(
            f"/api/v1/admin/users/{admin_user['_id']}",
            headers=_auth_headers(admin_user),
            json={"is_active": False},
        )
        assert res.status_code == 400
        assert "cannot deactivate their own" in res.text


# ---------------------------------------------------------------------------
# 4. Patient Listing, Therapist Listing & Assignment Tests
# ---------------------------------------------------------------------------


class TestAdminPatientsTherapistsAndAssignments:
    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_list_patients_and_therapists(self, mock_get_col):
        admin_user = _make_user(role="admin")
        pt_user = _make_user(role="physiotherapist")
        pat_user = _make_user(role="patient")
        pat_profile = {
            "_id": ObjectId(),
            "user_id": pat_user["_id"],
            "assigned_therapist_id": pt_user["_id"],
            "injury_condition": "ACL Reconstruction",
            "affected_side": "right",
            "protocol_stage": "Week 3",
        }
        ther_profile = {
            "_id": ObjectId(),
            "user_id": pt_user["_id"],
            "license_number": "PT-9901",
            "specialty": "Orthopedics",
            "clinic_organization": "Rehab Center",
            "is_accepting_patients": True,
        }

        users_col = MagicMock()
        users_col.find_one = AsyncMock(return_value=admin_user)
        users_col.find = MagicMock(
            side_effect=[
                _make_cursor([pat_user]),  # list_patients -> patient_users
                _make_cursor([pt_user]),   # list_patients -> clinician_users
                _make_cursor([pt_user]),   # list_therapists -> clinicians
            ]
        )

        patients_col = _make_col(find_list=[pat_profile], count_val=1)
        therapists_col = _make_col(find_list=[ther_profile])
        sessions_col = _make_col(count_val=3)
        assignments_col = _make_col(count_val=2)

        def router(name):
            return {
                Collections.USERS: users_col,
                Collections.PATIENTS: patients_col,
                Collections.THERAPISTS: therapists_col,
                Collections.REHABILITATION_SESSIONS: sessions_col,
                Collections.EXERCISE_ASSIGNMENTS: assignments_col,
            }.get(name, _make_col())

        mock_get_col.side_effect = router

        pat_res = client.get("/api/v1/admin/patients", headers=_auth_headers(admin_user))
        assert pat_res.status_code == 200
        pat_data = pat_res.json()
        assert pat_data["total"] == 1
        assert pat_data["patients"][0]["assigned_therapist_name"] == pt_user["full_name"]
        assert pat_data["patients"][0]["sessions_count"] == 3
        assert pat_data["patients"][0]["active_assignments_count"] == 2

        ther_res = client.get("/api/v1/admin/therapists", headers=_auth_headers(admin_user))
        assert ther_res.status_code == 200
        ther_data = ther_res.json()
        assert ther_data["total"] == 1
        assert ther_data["therapists"][0]["license_number"] == "PT-9901"
        assert ther_data["therapists"][0]["assigned_patients_count"] == 1

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_assign_patient_to_valid_physiotherapist(self, mock_get_col):
        admin_user = _make_user(role="admin")
        pt_user = _make_user(role="physiotherapist")
        pat_user = _make_user(role="patient")

        users_col = MagicMock()
        users_col.find_one = AsyncMock(side_effect=[admin_user, pat_user, pt_user])

        patients_col = MagicMock()
        patients_col.find_one = AsyncMock(return_value=None)  # no profile yet -> auto-created
        patients_col.insert_one = AsyncMock(return_value=MagicMock(inserted_id=ObjectId()))

        therapists_col = _make_col()

        def router(name):
            return {
                Collections.USERS: users_col,
                Collections.PATIENTS: patients_col,
                Collections.THERAPISTS: therapists_col,
            }.get(name, _make_col())

        mock_get_col.side_effect = router

        res = client.patch(
            f"/api/v1/admin/patients/{pat_user['_id']}/assign",
            headers=_auth_headers(admin_user),
            json={"therapist_user_id": str(pt_user["_id"]), "injury_condition": "Rotator Cuff"},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["assigned_therapist_id"] == str(pt_user["_id"])
        assert data["assigned_therapist_name"] == pt_user["full_name"]
        assert data["injury_condition"] == "Rotator Cuff"
        patients_col.insert_one.assert_awaited_once()

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_assign_patient_rejects_non_clinician_target(self, mock_get_col):
        admin_user = _make_user(role="admin")
        pat_user = _make_user(role="patient")
        other_patient = _make_user(role="patient")

        users_col = MagicMock()
        users_col.find_one = AsyncMock(side_effect=[admin_user, pat_user, other_patient])
        patients_col = _make_col(find_one_val=None)

        def router(name):
            return {
                Collections.USERS: users_col,
                Collections.PATIENTS: patients_col,
            }.get(name, _make_col())

        mock_get_col.side_effect = router

        res = client.patch(
            f"/api/v1/admin/patients/{pat_user['_id']}/assign",
            headers=_auth_headers(admin_user),
            json={"therapist_user_id": str(other_patient["_id"])},
        )
        assert res.status_code == 400
        assert "physiotherapist" in res.text.lower()

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_assign_patient_rejects_inactive_therapist(self, mock_get_col):
        admin_user = _make_user(role="admin")
        pat_user = _make_user(role="patient")
        inactive_pt = _make_user(role="physiotherapist", is_active=False)

        users_col = MagicMock()
        users_col.find_one = AsyncMock(side_effect=[admin_user, pat_user, inactive_pt])
        patients_col = _make_col(find_one_val=None)

        def router(name):
            return {
                Collections.USERS: users_col,
                Collections.PATIENTS: patients_col,
            }.get(name, _make_col())

        mock_get_col.side_effect = router

        res = client.patch(
            f"/api/v1/admin/patients/{pat_user['_id']}/assign",
            headers=_auth_headers(admin_user),
            json={"therapist_user_id": str(inactive_pt["_id"])},
        )
        assert res.status_code == 400
        assert "inactive physiotherapist" in res.text.lower()

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_assign_patient_via_therapist_profile_id(self, mock_get_col):
        admin_user = _make_user(role="admin")
        pt_user = _make_user(role="physiotherapist")
        pat_user = _make_user(role="patient")
        ther_profile_id = ObjectId()
        ther_profile = {"_id": ther_profile_id, "user_id": pt_user["_id"]}

        users_col = MagicMock()
        users_col.find_one = AsyncMock(side_effect=[admin_user, pat_user, None, pt_user])
        patients_col = _make_col(find_one_val=None)
        therapists_col = _make_col(find_one_val=ther_profile)

        def router(name):
            return {
                Collections.USERS: users_col,
                Collections.PATIENTS: patients_col,
                Collections.THERAPISTS: therapists_col,
            }.get(name, _make_col())

        mock_get_col.side_effect = router

        res = client.patch(
            f"/api/v1/admin/patients/{pat_user['_id']}/assign",
            headers={**_auth_headers(admin_user), "Origin": "http://localhost:5173"},
            json={"therapist_user_id": str(ther_profile_id), "injury_condition": "Shoulder Rehab"},
        )
        assert res.status_code == 200
        assert res.headers.get("access-control-allow-origin") == "http://localhost:5173"
        assert res.json()["assigned_therapist_id"] == str(pt_user["_id"])

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_assign_patient_recovers_from_duplicate_key_error(self, mock_get_col):
        admin_user = _make_user(role="admin")
        pt_user = _make_user(role="physiotherapist")
        pat_user = _make_user(role="patient")
        existing_profile = {
            "_id": ObjectId(),
            "user_id": pat_user["_id"],
            "assigned_therapist_id": None,
            "injury_condition": "General Rehabilitation",
            "affected_side": "right",
            "protocol_stage": "Phase 1 Protocol",
        }
        updated_profile = {**existing_profile, "assigned_therapist_id": pt_user["_id"]}

        users_col = MagicMock()
        users_col.find_one = AsyncMock(side_effect=[admin_user, pat_user, pt_user])
        patients_col = MagicMock()
        patients_col.find_one = AsyncMock(side_effect=[None, existing_profile, updated_profile])
        patients_col.insert_one = AsyncMock(side_effect=DuplicateKeyError("duplicate user_id"))
        patients_col.update_one = AsyncMock(return_value=MagicMock(modified_count=1))

        def router(name):
            return {
                Collections.USERS: users_col,
                Collections.PATIENTS: patients_col,
            }.get(name, _make_col())

        mock_get_col.side_effect = router

        res = client.patch(
            f"/api/v1/admin/patients/{pat_user['_id']}/assign",
            headers={**_auth_headers(admin_user), "Origin": "http://localhost:5173"},
            json={"therapist_user_id": str(pt_user["_id"])},
        )
        assert res.status_code == 200
        assert res.json()["assigned_therapist_id"] == str(pt_user["_id"])
        patients_col.update_one.assert_awaited_once()

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_assign_patient_db_error_returns_503_with_cors_headers(self, mock_get_col):
        admin_user = _make_user(role="admin")
        users_col = MagicMock()
        users_col.find_one = AsyncMock(return_value=admin_user)
        patients_col = MagicMock()
        patients_col.find_one = AsyncMock(side_effect=PyMongoError("atlas timeout"))

        def router(name):
            return {
                Collections.USERS: users_col,
                Collections.PATIENTS: patients_col,
            }.get(name, _make_col())

        mock_get_col.side_effect = router

        res = client.patch(
            f"/api/v1/admin/patients/{ObjectId()}/assign",
            headers={**_auth_headers(admin_user), "Origin": "http://localhost:5173"},
            json={"therapist_user_id": str(ObjectId())},
        )
        assert res.status_code == 503
        assert res.headers.get("access-control-allow-origin") == "http://localhost:5173"
        assert "database error" in res.json()["message"].lower()

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_unhandled_500_on_assign_preserves_cors_headers(self, mock_get_col):
        admin_user = _make_user(role="admin")
        users_col = _make_col(find_one_val=admin_user)
        mock_get_col.return_value = users_col

        with patch(
            "backend.app.services.admin_service.assign_patient_to_therapist",
            side_effect=RuntimeError("unexpected failure"),
        ):
            res = client.patch(
                f"/api/v1/admin/patients/{ObjectId()}/assign",
                headers={**_auth_headers(admin_user), "Origin": "http://localhost:5173"},
                json={"therapist_user_id": str(ObjectId())},
            )

        assert res.status_code == 500
        assert res.headers.get("access-control-allow-origin") == "http://localhost:5173"
        assert res.headers.get("x-content-type-options") == "nosniff"
        assert res.json()["status"] == "error"


# ---------------------------------------------------------------------------
# 6. Phase 18 Clinic CRM Patient/Clinician Edit & Session Monitor Tests
# ---------------------------------------------------------------------------


class TestAdminClinicCRMExtensions:
    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_update_patient_rejects_role_escalation(self, mock_get_col):
        admin_user = _make_user(role="admin")
        pat_user = _make_user(role="patient")
        mock_get_col.return_value = _make_col(find_one_val=admin_user)

        res = client.patch(
            f"/api/v1/admin/patients/{pat_user['_id']}",
            headers=_auth_headers(admin_user),
            json={"role": "admin"},
        )
        assert res.status_code == 422

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_update_patient_updates_permitted_profile_and_status(self, mock_get_col):
        admin_user = _make_user(role="admin")
        pat_user = _make_user(role="patient")
        pat_profile = {
            "_id": ObjectId(),
            "user_id": pat_user["_id"],
            "injury_condition": "Shoulder Pain",
            "affected_side": "right",
            "protocol_stage": "Phase 1",
            "assigned_therapist_id": None,
        }
        updated_pat = {**pat_user, "full_name": "Updated Patient", "name": "Updated Patient"}
        updated_profile = {**pat_profile, "injury_condition": "Rotator Cuff", "affected_side": "left"}

        users_col = MagicMock()
        users_col.find_one = AsyncMock(side_effect=[admin_user, pat_user, updated_pat])
        users_col.update_one = AsyncMock(return_value=MagicMock(modified_count=1))

        patients_col = MagicMock()
        patients_col.find_one = AsyncMock(side_effect=[pat_profile, updated_profile])
        patients_col.update_one = AsyncMock(return_value=MagicMock(modified_count=1))

        sessions_col = _make_col(count_val=2)
        assignments_col = _make_col(count_val=1)

        def router(name):
            return {
                Collections.USERS: users_col,
                Collections.PATIENTS: patients_col,
                Collections.REHABILITATION_SESSIONS: sessions_col,
                Collections.EXERCISE_ASSIGNMENTS: assignments_col,
            }.get(name, _make_col())

        mock_get_col.side_effect = router

        res = client.patch(
            f"/api/v1/admin/patients/{pat_user['_id']}",
            headers=_auth_headers(admin_user),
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

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_update_therapist_updates_specialty_and_availability(self, mock_get_col):
        admin_user = _make_user(role="admin")
        pt_user = _make_user(role="physiotherapist")
        pt_profile = {
            "_id": ObjectId(),
            "user_id": pt_user["_id"],
            "specialty": "General PT",
            "clinic_organization": "Main Clinic",
            "license_number": "PT-100",
            "is_accepting_patients": True,
        }
        updated_profile = {
            **pt_profile,
            "specialty": "Shoulder Rehabilitation",
            "is_accepting_patients": False,
        }

        users_col = MagicMock()
        users_col.find_one = AsyncMock(side_effect=[admin_user, pt_user])

        therapists_col = MagicMock()
        therapists_col.find_one = AsyncMock(side_effect=[pt_profile, updated_profile])
        therapists_col.update_one = AsyncMock(return_value=MagicMock(modified_count=1))

        patients_col = _make_col(count_val=3)

        def router(name):
            return {
                Collections.USERS: users_col,
                Collections.THERAPISTS: therapists_col,
                Collections.PATIENTS: patients_col,
            }.get(name, _make_col())

        mock_get_col.side_effect = router

        res = client.patch(
            f"/api/v1/admin/therapists/{pt_user['_id']}",
            headers=_auth_headers(admin_user),
            json={"specialty": "Shoulder Rehabilitation", "is_accepting_patients": False},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["specialty"] == "Shoulder Rehabilitation"
        assert data["is_accepting_patients"] is False
        assert data["assigned_patients_count"] == 3

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_list_clinic_sessions_returns_real_sessions_with_nullable_metrics(self, mock_get_col):
        admin_user = _make_user(role="admin")
        pat_user = _make_user(role="patient")
        pt_user = _make_user(role="physiotherapist")
        pat_profile = {
            "_id": ObjectId(),
            "user_id": pat_user["_id"],
            "assigned_therapist_id": pt_user["_id"],
        }
        session_doc = {
            "_id": ObjectId(),
            "patient_id": str(pat_user["_id"]),
            "exercise_name": "Shoulder Abduction (Scapular Plane)",
            "exercise_slug": "shoulder-abduction-scapular",
            "reps_completed": 10,
            "sets_completed": 2,
            "duration_seconds": 140,
            "average_form_accuracy_pct": None,
            "max_angle_achieved": None,
            "created_at": datetime.utcnow(),
        }

        users_col = MagicMock()
        users_col.find_one = AsyncMock(return_value=admin_user)
        users_col.find = MagicMock(return_value=_make_cursor([pat_user, pt_user]))

        patients_col = _make_col(find_list=[pat_profile])
        sessions_col = _make_col(find_list=[session_doc])

        def router(name):
            return {
                Collections.USERS: users_col,
                Collections.PATIENTS: patients_col,
                Collections.REHABILITATION_SESSIONS: sessions_col,
            }.get(name, _make_col())

        mock_get_col.side_effect = router

        res = client.get("/api/v1/admin/sessions", headers=_auth_headers(admin_user))
        assert res.status_code == 200
        data = res.json()
        assert data["total"] == 1
        item = data["sessions"][0]
        assert item["patient_name"] == pat_user["full_name"]
        assert item["therapist_name"] == pt_user["full_name"]
        assert item["average_form_accuracy_pct"] is None
        assert item["peak_angle_degrees"] is None
        assert item["is_incomplete"] is False


# ---------------------------------------------------------------------------
# 7. Phase 19 Admin Exercise Catalogue & Activation Tests
# ---------------------------------------------------------------------------


class TestAdminExerciseManagement:
    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_list_all_exercises_returns_active_and_inactive_with_counts(self, mock_get_col):
        admin_user = _make_user(role="admin")
        ex_docs = [
            {
                "_id": ObjectId(),
                "slug": "shoulder-abduction-scapular",
                "name": "Shoulder Abduction (Scapular Plane)",
                "category": "Shoulder & Neck",
                "description": "Raise arm in scapular plane.",
                "target_joint": "shoulder",
                "difficulty": "gentle",
                "target_angle_min": 0.0,
                "target_angle_max": 120.0,
                "is_active": True,
            },
            {
                "_id": ObjectId(),
                "slug": "seated-knee-extension",
                "name": "Seated Knee Extension",
                "category": "Knee Rehab",
                "description": "Extend knee smoothly.",
                "target_joint": "knee",
                "difficulty": "gentle",
                "target_angle_min": 0.0,
                "target_angle_max": 175.0,
                "is_active": False,
            },
        ]
        users_col = _make_col(find_one_val=admin_user)
        ex_col = _make_col(find_list=ex_docs)
        mock_get_col.side_effect = lambda name: {
            Collections.USERS: users_col,
            Collections.EXERCISES: ex_col,
        }.get(name, _make_col())

        res = client.get("/api/v1/admin/exercises", headers=_auth_headers(admin_user))
        assert res.status_code == 200
        data = res.json()
        assert data["total"] == 2
        assert data["active_count"] == 1
        assert data["inactive_count"] == 1
        assert data["exercises"][0]["ai_configured"] is True
        assert data["exercises"][0]["ai_status"] == "ready"

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_create_exercise_honestly_marks_custom_slug_requiring_ai_and_rejects_duplicate(self, mock_get_col):
        admin_user = _make_user(role="admin")
        users_col = _make_col(find_one_val=admin_user)

        ex_col = _make_col(find_one_val=None)
        mock_get_col.side_effect = lambda name: {
            Collections.USERS: users_col,
            Collections.EXERCISES: ex_col,
        }.get(name, _make_col())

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
        create_res = client.post(
            "/api/v1/admin/exercises",
            headers=_auth_headers(admin_user),
            json=payload,
        )
        assert create_res.status_code == 201
        created = create_res.json()
        assert created["slug"] == "scapular-wall-angels"
        assert created["is_active"] is False
        assert created["ai_configured"] is False
        assert created["ai_status"] == "requires_ai_configuration"
        ex_col.insert_one.assert_awaited_once()

        # Duplicate slug rejection
        ex_col.find_one = AsyncMock(return_value={"_id": ObjectId(), "slug": "scapular-wall-angels"})
        dup_res = client.post(
            "/api/v1/admin/exercises",
            headers=_auth_headers(admin_user),
            json=payload,
        )
        assert dup_res.status_code == 409

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_edit_and_toggle_exercise_status_without_deleting_history(self, mock_get_col):
        admin_user = _make_user(role="admin")
        ex_id = ObjectId()
        existing = {
            "_id": ex_id,
            "slug": "shoulder-abduction-scapular",
            "name": "Shoulder Abduction (Scapular Plane)",
            "category": "Shoulder & Neck",
            "category_key": "shoulder",
            "description": "Raise arm smoothly in scapular plane.",
            "target_joint": "shoulder",
            "difficulty": "gentle",
            "target_angle_min": 0.0,
            "target_angle_max": 120.0,
            "default_sets": 3,
            "default_reps": 12,
            "technique_tips": ["Keep trunk upright"],
            "is_active": True,
        }
        edited_doc = {**existing, "description": "Raise arm steadily in 30° scapular plane."}
        deactivated_doc = {**edited_doc, "is_active": False, "catalog_status_source": "admin"}

        users_col = _make_col(find_one_val=admin_user)
        ex_col = MagicMock()
        ex_col.find_one = AsyncMock(side_effect=[existing, edited_doc, existing, deactivated_doc])
        ex_col.update_one = AsyncMock(return_value=MagicMock(modified_count=1))

        mock_get_col.side_effect = lambda name: {
            Collections.USERS: users_col,
            Collections.EXERCISES: ex_col,
        }.get(name, _make_col())

        # Attempt to inject slug on edit must be rejected (extra="forbid")
        bad_edit = client.patch(
            f"/api/v1/admin/exercises/{ex_id}",
            headers=_auth_headers(admin_user),
            json={"slug": "new-slug"},
        )
        assert bad_edit.status_code == 422

        ok_edit = client.patch(
            f"/api/v1/admin/exercises/{ex_id}",
            headers=_auth_headers(admin_user),
            json={"description": "Raise arm steadily in 30° scapular plane."},
        )
        assert ok_edit.status_code == 200
        assert ok_edit.json()["description"] == "Raise arm steadily in 30° scapular plane."

        status_res = client.patch(
            f"/api/v1/admin/exercises/{ex_id}/status",
            headers=_auth_headers(admin_user),
            json={"is_active": False},
        )
        assert status_res.status_code == 200
        assert status_res.json()["is_active"] is False

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_admin_reactivated_exercise_is_accepted_while_deactivated_one_is_blocked(self, mock_get_col):
        """Admin-activated exercise becomes prescribable/playable; admin-deactivated exercise is blocked."""
        from backend.app.services.exercise_service import is_exercise_active

        reactivated = {
            "_id": ObjectId(),
            "slug": "seated-knee-extension",
            "is_active": True,
            "catalog_status_source": "admin",
        }
        deactivated = {
            "_id": ObjectId(),
            "slug": "shoulder-abduction-scapular",
            "is_active": False,
            "catalog_status_source": "admin",
        }
        assert is_exercise_active(reactivated, "seated-knee-extension") is True
        assert is_exercise_active(deactivated, "shoulder-abduction-scapular") is False
