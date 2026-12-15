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
            ("PATCH", f"/api/v1/admin/patients/{ObjectId()}/assign"),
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
            ("PATCH", f"/api/v1/admin/patients/{ObjectId()}/assign", {"therapist_user_id": str(ObjectId())}),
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
