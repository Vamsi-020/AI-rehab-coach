"""Phase 11 — Advanced Rehabilitation Analytics & PDF Report Tests.

Covers:
1. Patient period analytics (daily, weekly, monthly), prescribed vs completed volume,
   incomplete sessions, missed routines, and unavailable metrics handling.
2. Per-exercise breakdown preserving active shoulder exercises and historical data.
3. Downloadable binary PDF report validation (%PDF-1.4 header, %%EOF, single-patient scope).
4. Physiotherapist analytics & needs-review highlighting scoped strictly to assigned patients.
5. Admin clinic analytics & role restrictions across all three roles (patient, physiotherapist, admin).
"""

from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

from bson import ObjectId
from fastapi.testclient import TestClient

from backend.app.core.security import create_access_token
from backend.app.factory import create_application

app = create_application()
client = TestClient(app, raise_server_exceptions=False)


def _make_user(role: str, name: str = "Test User") -> dict:
    return {
        "_id": ObjectId(),
        "full_name": name,
        "email": f"{role}-{ObjectId()}@clinic.org",
        "role": role,
        "status": "active",
        "is_active": True,
    }


def _auth_header(user: dict) -> dict:
    token = create_access_token(
        subject=str(user["_id"]),
        extra_claims={"role": user["role"], "email": user["email"]},
    )
    return {"Authorization": f"Bearer {token}"}


def _make_col(find_one_val=None, find_list=None, count_val=None):
    col = MagicMock()
    col.find_one = AsyncMock(return_value=find_one_val)
    cursor = MagicMock()
    cursor.sort.return_value = cursor
    cursor.skip.return_value = cursor
    cursor.limit.return_value = cursor
    cursor.to_list = AsyncMock(return_value=find_list if find_list is not None else [])
    col.find.return_value = cursor
    col.count_documents = AsyncMock(
        return_value=count_val if count_val is not None else len(find_list or [])
    )
    return col


class TestPatientPeriodAnalyticsAndPdf:
    """Patient period filtering, prescribed vs completed, unavailable metrics, and PDF download."""

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_daily_weekly_monthly_periods_and_unavailable_metrics(self, mock_get_col):
        patient = _make_user("patient", "Maya Patel")
        now = datetime.utcnow()
        asgn_id = ObjectId()

        assignments = [
            {
                "_id": asgn_id,
                "patient_id": patient["_id"],
                "therapist_id": ObjectId(),
                "exercise_id": ObjectId(),
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "exercise_slug": "shoulder-abduction-scapular",
                "prescribed_sets": 3,
                "prescribed_reps": 10,
                "frequency_per_week": 5,
                "status": "active",
                "created_at": now - timedelta(days=20),
            }
        ]
        sessions = [
            {
                "_id": ObjectId(),
                "patient_id": str(patient["_id"]),
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "exercise_slug": "shoulder-abduction-scapular",
                "assignment_id": str(asgn_id),
                "sets_completed": 3,
                "reps_completed": 30,
                "duration_seconds": 180,
                "average_form_accuracy_pct": 91.0,
                "peak_angle_degrees": 94.0,
                "created_at": now - timedelta(hours=3),  # inside daily, weekly, monthly
            },
            {
                "_id": ObjectId(),
                "patient_id": str(patient["_id"]),
                "exercise_name": "Shoulder External Rotation",
                "exercise_slug": "shoulder-external-rotation",
                "sets_completed": 1,
                "reps_completed": 5,
                "duration_seconds": 45,
                "average_form_accuracy_pct": None,  # unavailable
                "peak_angle_degrees": None,  # unavailable
                "is_completed": False,
                "created_at": now - timedelta(days=3),  # inside weekly, monthly
            },
            {
                "_id": ObjectId(),
                "patient_id": str(patient["_id"]),
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "exercise_slug": "shoulder-abduction-scapular",
                "sets_completed": 3,
                "reps_completed": 30,
                "duration_seconds": 160,
                "average_form_accuracy_pct": 87.0,
                "peak_angle_degrees": 92.0,
                "created_at": now - timedelta(days=15),  # inside monthly only
            },
        ]

        mock_users = _make_col(find_one_val=patient)
        mock_patients = _make_col(find_one_val={"_id": ObjectId(), "user_id": patient["_id"], "injury_condition": "Rotator Cuff"})
        mock_sessions = _make_col(find_list=sessions)
        mock_assignments = _make_col(find_list=assignments)

        mock_get_col.side_effect = lambda name: {
            "users": mock_users,
            "patients": mock_patients,
            "rehabilitation_sessions": mock_sessions,
            "exercise_assignments": mock_assignments,
        }.get(name, _make_col())

        headers = _auth_header(patient)

        daily_res = client.get("/api/v1/progress/analytics?period=daily", headers=headers)
        assert daily_res.status_code == 200
        daily = daily_res.json()
        assert daily["period"] == "daily"
        assert daily["completed_sessions_count"] == 1
        assert daily["incomplete_sessions_count"] == 0
        assert daily["total_reps_completed"] == 30
        assert daily["prescribed_reps_total"] == 30  # 1 session * 3 sets * 10 reps
        assert daily["measured_form_accuracy_pct"] == 91.0

        weekly_res = client.get("/api/v1/progress/analytics?period=weekly", headers=headers)
        assert weekly_res.status_code == 200
        weekly = weekly_res.json()
        assert weekly["period"] == "weekly"
        assert weekly["session_count"] == 2
        assert weekly["completed_sessions_count"] == 1
        assert weekly["incomplete_sessions_count"] == 1
        assert weekly["total_reps_completed"] == 35
        assert weekly["prescribed_reps_total"] == 150  # 5/week * 3 * 10
        assert weekly["missed_routines_count"] == 3  # 5 scheduled days - 2 active days
        assert weekly["measured_form_accuracy_pct"] == 91.0
        assert len(weekly["quality_trend"]) == 1  # unmeasured session excluded from quality trend!
        assert any("excluded from quality" in n for n in weekly["unavailable_notices"])

        monthly_res = client.get("/api/v1/progress/analytics?period=monthly", headers=headers)
        assert monthly_res.status_code == 200
        monthly = monthly_res.json()
        assert monthly["session_count"] == 3
        assert monthly["total_duration_seconds"] == 385
        assert monthly["measured_form_accuracy_pct"] == 89.0  # (91 + 87) / 2

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_patient_pdf_download_valid_and_role_restricted(self, mock_get_col):
        patient = _make_user("patient", "Samira Rao")
        physio = _make_user("physiotherapist", "Dr. Physio")
        admin = _make_user("admin", "Admin User")

        def router_for_user(user_doc):
            return lambda name: {
                "users": _make_col(find_one_val=user_doc),
                "patients": _make_col(find_one_val={"_id": ObjectId(), "user_id": user_doc["_id"], "injury_condition": "Shoulder Mobility"}),
                "rehabilitation_sessions": _make_col(find_list=[]),
                "exercise_assignments": _make_col(find_list=[]),
            }.get(name, _make_col())

        # Unauthenticated -> 401
        assert client.get("/api/v1/progress/report/pdf").status_code == 401

        # Clinician & admin blocked from patient self-report endpoint -> 403
        with patch("backend.app.database.connection.db_manager.get_collection", side_effect=router_for_user(physio)):
            assert client.get("/api/v1/progress/report/pdf", headers=_auth_header(physio)).status_code == 403
        with patch("backend.app.database.connection.db_manager.get_collection", side_effect=router_for_user(admin)):
            assert client.get("/api/v1/progress/report/pdf", headers=_auth_header(admin)).status_code == 403

        # Patient receives valid binary PDF with %PDF-1.4 and %%EOF
        with patch("backend.app.database.connection.db_manager.get_collection", side_effect=router_for_user(patient)):
            pdf_res = client.get("/api/v1/progress/report/pdf?period=weekly", headers=_auth_header(patient))
        assert pdf_res.status_code == 200
        assert pdf_res.headers["content-type"].startswith("application/pdf")
        assert pdf_res.content.startswith(b"%PDF-1.4")
        assert b"%%EOF" in pdf_res.content
        assert b"Samira Rao" in pdf_res.content


class TestClinicianAnalyticsAndAccessIsolation:
    """Physiotherapist period analytics, review alerts, and strict patient assignment ownership."""

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_therapist_analytics_role_restriction_and_review_alerts(self, mock_get_col):
        patient = _make_user("patient", "Arjun Nair")
        physio = _make_user("physiotherapist", "Dr. Kavita")
        admin = _make_user("admin", "Admin")
        p_oid = ObjectId()
        now = datetime.utcnow()

        # Role enforcement: unauthenticated 401; patient & admin -> 403
        assert client.get("/api/v1/therapist/analytics").status_code == 401
        with patch("backend.app.database.connection.db_manager.get_collection", return_value=_make_col(find_one_val=patient)):
            assert client.get("/api/v1/therapist/analytics", headers=_auth_header(patient)).status_code == 403
        with patch("backend.app.database.connection.db_manager.get_collection", return_value=_make_col(find_one_val=admin)):
            assert client.get("/api/v1/therapist/analytics", headers=_auth_header(admin)).status_code == 403

        # Physio analytics scoped to assigned patients, flagging missed/incomplete sessions
        patient_doc = {
            "_id": p_oid,
            "user_id": patient["_id"],
            "assigned_therapist_id": physio["_id"],
            "injury_condition": "Frozen Shoulder",
        }
        assignments = [
            {
                "_id": ObjectId(),
                "patient_id": p_oid,
                "therapist_id": physio["_id"],
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "exercise_slug": "shoulder-abduction-scapular",
                "prescribed_sets": 3,
                "prescribed_reps": 10,
                "frequency_per_week": 5,
                "status": "active",
            }
        ]
        sessions = [
            {
                "_id": ObjectId(),
                "patient_id": str(patient["_id"]),
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "exercise_slug": "shoulder-abduction-scapular",
                "sets_completed": 1,
                "reps_completed": 4,
                "is_completed": False,
                "average_form_accuracy_pct": None,
                "created_at": now - timedelta(days=1),
            }
        ]

        mock_users = MagicMock()
        mock_users.find_one = AsyncMock(side_effect=[physio, patient])
        mock_get_col.side_effect = lambda name: {
            "users": mock_users,
            "patients": _make_col(find_list=[patient_doc]),
            "therapists": _make_col(find_one_val=None),
            "rehabilitation_sessions": _make_col(find_list=sessions),
            "exercise_assignments": _make_col(find_list=assignments),
        }.get(name, _make_col())

        res = client.get("/api/v1/therapist/analytics?period=weekly", headers=_auth_header(physio))
        assert res.status_code == 200
        body = res.json()
        assert body["assigned_patients_count"] == 1
        assert body["patients_needing_review_count"] == 1
        assert body["incomplete_sessions_count"] == 1
        assert body["patients_attention"][0]["needs_review"] is True
        assert len(body["patients_attention"][0]["review_reasons"]) >= 1

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_therapist_pdf_report_blocks_unassigned_patient_with_403(self, mock_get_col):
        physio = _make_user("physiotherapist", "Dr. Kavita")
        other_physio_id = ObjectId()
        unassigned_patient_id = ObjectId()

        mock_get_col.side_effect = lambda name: {
            "users": _make_col(find_one_val=physio),
            "patients": _make_col(
                find_one_val={
                    "_id": unassigned_patient_id,
                    "user_id": ObjectId(),
                    "assigned_therapist_id": other_physio_id,
                }
            ),
            "therapists": _make_col(find_one_val=None),
        }.get(name, _make_col())

        res = client.get(
            f"/api/v1/therapist/patients/{unassigned_patient_id}/report/pdf?period=weekly",
            headers=_auth_header(physio),
        )
        assert res.status_code == 403


class TestAdminClinicAnalytics:
    """Admin-only clinic analytics summary, exercise usage, and role isolation."""

    def test_admin_analytics_role_enforcement_and_summary(self):
        patient = _make_user("patient", "P")
        physio = _make_user("physiotherapist", "T")
        admin = _make_user("admin", "Clinic Admin")
        now = datetime.utcnow()

        assert client.get("/api/v1/admin/analytics").status_code == 401
        with patch("backend.app.database.connection.db_manager.get_collection", return_value=_make_col(find_one_val=patient)):
            assert client.get("/api/v1/admin/analytics", headers=_auth_header(patient)).status_code == 403
        with patch("backend.app.database.connection.db_manager.get_collection", return_value=_make_col(find_one_val=physio)):
            assert client.get("/api/v1/admin/analytics", headers=_auth_header(physio)).status_code == 403

        p_uid = patient["_id"]
        t_uid = physio["_id"]
        p_profile_id = ObjectId()

        users_col = _make_col(find_one_val=admin, find_list=[physio], count_val=3)
        patients_col = _make_col(
            find_list=[{"_id": p_profile_id, "user_id": p_uid, "assigned_therapist_id": t_uid}],
            count_val=0,
        )
        therapists_col = _make_col(find_list=[])
        exercises_col = _make_col(
            find_list=[
                {"_id": ObjectId(), "slug": "shoulder-abduction-scapular", "name": "Shoulder Abduction (Scapular Plane)", "is_active": True},
                {"_id": ObjectId(), "slug": "shoulder-external-rotation", "name": "Shoulder External Rotation", "is_active": True},
                {"_id": ObjectId(), "slug": "seated-knee-extension", "name": "Seated Knee Extension", "is_active": False},
            ]
        )
        assignments_col = _make_col(
            find_list=[
                {"_id": ObjectId(), "therapist_id": t_uid, "patient_id": p_profile_id, "exercise_slug": "shoulder-abduction-scapular", "status": "active"}
            ]
        )
        sessions_col = _make_col(
            find_list=[
                {
                    "_id": ObjectId(),
                    "patient_id": str(p_uid),
                    "exercise_slug": "shoulder-abduction-scapular",
                    "exercise_name": "Shoulder Abduction (Scapular Plane)",
                    "sets_completed": 3,
                    "reps_completed": 36,
                    "duration_seconds": 150,
                    "average_form_accuracy_pct": 92.0,
                    "peak_angle_degrees": 95.0,
                    "created_at": now - timedelta(days=1),
                }
            ]
        )

        with patch(
            "backend.app.database.connection.db_manager.get_collection",
            side_effect=lambda name: {
                "users": users_col,
                "patients": patients_col,
                "therapists": therapists_col,
                "exercises": exercises_col,
                "exercise_assignments": assignments_col,
                "rehabilitation_sessions": sessions_col,
            }.get(name, _make_col()),
        ):
            res = client.get("/api/v1/admin/analytics?period=weekly", headers=_auth_header(admin))

        assert res.status_code == 200
        body = res.json()
        assert body["period"] == "weekly"
        assert body["completed_sessions_count"] == 1
        assert body["incomplete_sessions_count"] == 0
        assert body["total_reps_completed"] == 36
        assert body["measured_form_accuracy_pct"] == 92.0
        assert len(body["therapist_activity"]) == 1
        assert body["therapist_activity"][0]["sessions_in_period"] == 1
        assert len(body["exercise_usage"]) >= 3


class TestDashboardMetricIntegrityRegressions:
    """Regressions for zero completed sessions, zero-rep legacy accuracy, partial measured reps, and inactive rx filtering."""

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_zero_rep_incomplete_sessions_do_not_expose_legacy_88_percent_quality(self, mock_get_col):
        """Legacy 0-rep incomplete sessions with stored 88% must report measured_form_accuracy_pct=None (Unavailable)."""
        patient = _make_user("patient", "Dev Patient")
        p_oid = ObjectId()
        now = datetime.utcnow()

        assignments = [
            {
                "_id": ObjectId(),
                "patient_id": p_oid,
                "exercise_slug": "shoulder-abduction-scapular",
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "prescribed_sets": 3,
                "prescribed_reps": 10,
                "frequency_per_week": 5,
                "start_date": "2026-09-28",
                "status": "active",
            },
            {
                "_id": ObjectId(),
                "patient_id": p_oid,
                "exercise_slug": "seated-knee-extension",
                "exercise_name": "Seated Knee Extension",
                "prescribed_sets": 3,
                "prescribed_reps": 12,
                "frequency_per_week": 5,
                "start_date": "2026-12-16",
                "status": "active",
            },
            {
                "_id": ObjectId(),
                "patient_id": p_oid,
                "exercise_slug": "glute-bridge-pelvic-tilt",
                "exercise_name": "Glute Bridge & Pelvic Tilt",
                "prescribed_sets": 3,
                "prescribed_reps": 12,
                "frequency_per_week": 5,
                "start_date": "2026-09-28",
                "status": "active",
            },
        ]
        # Reproduce exact DB pattern: 2 incomplete 0-rep sessions carrying legacy 88.0 accuracy
        sessions = [
            {
                "_id": ObjectId(),
                "patient_id": str(patient["_id"]),
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "exercise_slug": "shoulder-abduction-scapular",
                "sets_completed": 0,
                "reps_completed": 0,
                "duration_seconds": 539,
                "average_form_accuracy_pct": 88.0,
                "peak_angle_degrees": None,
                "created_at": now - timedelta(hours=1),
            },
            {
                "_id": ObjectId(),
                "patient_id": str(patient["_id"]),
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "exercise_slug": "shoulder-abduction-scapular",
                "sets_completed": 0,
                "reps_completed": 0,
                "duration_seconds": 539,
                "average_form_accuracy_pct": 88.0,
                "peak_angle_degrees": None,
                "created_at": now - timedelta(hours=1),
            },
        ]

        mock_get_col.side_effect = lambda name: {
            "users": _make_col(find_one_val=patient),
            "patients": _make_col(find_one_val={"_id": p_oid, "user_id": patient["_id"]}),
            "rehabilitation_sessions": _make_col(find_list=sessions),
            "exercise_assignments": _make_col(find_list=assignments),
        }.get(name, _make_col())

        res = client.get("/api/v1/progress/analytics?period=weekly", headers=_auth_header(patient))
        assert res.status_code == 200
        body = res.json()
        assert body["completed_sessions_count"] == 0
        assert body["incomplete_sessions_count"] == 2
        assert body["total_reps_completed"] == 0
        assert body["prescribed_reps_total"] == 150  # only active shoulder-abduction-scapular counts
        assert body["missed_routines_count"] == 5  # 0-rep sessions do not count as completed workout days
        assert body["measured_form_accuracy_pct"] is None
        assert body["peak_angle_degrees"] is None
        assert body["quality_trend"] == []
        assert body["recent_sessions"][0]["performance_label"] == "Unavailable"

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_incomplete_session_with_measured_reps_preserves_valid_quality_score(self, mock_get_col):
        """An incomplete session that actually recorded >=1 rep preserves its measured quality score."""
        patient = _make_user("patient", "Partial Patient")
        p_oid = ObjectId()
        now = datetime.utcnow()
        asgn_id = ObjectId()

        assignments = [
            {
                "_id": asgn_id,
                "patient_id": p_oid,
                "exercise_slug": "shoulder-abduction-scapular",
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "prescribed_sets": 3,
                "prescribed_reps": 10,
                "frequency_per_week": 5,
                "start_date": "2026-09-28",
                "status": "active",
            }
        ]
        sessions = [
            {
                "_id": ObjectId(),
                "patient_id": str(patient["_id"]),
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "exercise_slug": "shoulder-abduction-scapular",
                "assignment_id": str(asgn_id),
                "sets_completed": 1,
                "reps_completed": 6,  # < 30 prescribed, so incomplete, but has measured reps!
                "duration_seconds": 90,
                "average_form_accuracy_pct": 84.5,
                "peak_angle_degrees": 88.0,
                "created_at": now - timedelta(hours=2),
            }
        ]

        mock_get_col.side_effect = lambda name: {
            "users": _make_col(find_one_val=patient),
            "patients": _make_col(find_one_val={"_id": p_oid, "user_id": patient["_id"]}),
            "rehabilitation_sessions": _make_col(find_list=sessions),
            "exercise_assignments": _make_col(find_list=assignments),
        }.get(name, _make_col())

        res = client.get("/api/v1/progress/analytics?period=weekly", headers=_auth_header(patient))
        assert res.status_code == 200
        body = res.json()
        assert body["completed_sessions_count"] == 0
        assert body["incomplete_sessions_count"] == 1
        assert body["total_reps_completed"] == 6
        assert body["missed_routines_count"] == 4
        assert body["measured_form_accuracy_pct"] == 84.5
        assert body["peak_angle_degrees"] == 88.0
        assert len(body["quality_trend"]) == 1

    @patch("backend.app.database.connection.db_manager.get_collection")
    def test_completed_sessions_without_measured_scores_report_unavailable_and_exclude_inactive_history(self, mock_get_col):
        """Sessions without scores report Unavailable, and inactive-exercise history does not inflate active metrics."""
        patient = _make_user("patient", "Unscored Patient")
        physio = _make_user("physiotherapist", "Dr. Maya")
        p_oid = ObjectId()
        now = datetime.utcnow()

        assignments = [
            {
                "_id": ObjectId(),
                "patient_id": p_oid,
                "therapist_id": physio["_id"],
                "exercise_id": ObjectId(),
                "exercise_slug": "shoulder-abduction-scapular",
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "prescribed_sets": 3,
                "prescribed_reps": 10,
                "frequency_per_week": 5,
                "start_date": "2026-09-28",
                "status": "active",
            },
            {
                "_id": ObjectId(),
                "patient_id": p_oid,
                "therapist_id": physio["_id"],
                "exercise_id": ObjectId(),
                "exercise_slug": "seated-knee-extension",
                "exercise_name": "Seated Knee Extension",
                "prescribed_sets": 3,
                "prescribed_reps": 12,
                "frequency_per_week": 5,
                "status": "active",
            },
        ]
        sessions = [
            {
                "_id": ObjectId(),
                "patient_id": str(patient["_id"]),
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "exercise_slug": "shoulder-abduction-scapular",
                "sets_completed": 3,
                "reps_completed": 30,
                "duration_seconds": 140,
                "average_form_accuracy_pct": None,
                "peak_angle_degrees": None,
                "created_at": now - timedelta(days=1),
            },
            {
                "_id": ObjectId(),
                "patient_id": str(patient["_id"]),
                "exercise_name": "Seated Knee Extension",
                "exercise_slug": "seated-knee-extension",
                "sets_completed": 3,
                "reps_completed": 36,
                "duration_seconds": 180,
                "average_form_accuracy_pct": 95.0,
                "peak_angle_degrees": 170.0,
                "created_at": now - timedelta(days=2),
            },
        ]

        mock_get_col.side_effect = lambda name: {
            "users": _make_col(find_one_val=patient),
            "patients": _make_col(find_one_val={"_id": p_oid, "user_id": patient["_id"], "assigned_therapist_id": physio["_id"]}),
            "rehabilitation_sessions": _make_col(find_list=sessions),
            "exercise_assignments": _make_col(find_list=assignments),
        }.get(name, _make_col())

        res = client.get("/api/v1/progress/analytics?period=weekly", headers=_auth_header(patient))
        assert res.status_code == 200
        body = res.json()
        assert body["completed_sessions_count"] == 1
        assert body["total_reps_completed"] == 30  # inactive knee session excluded from active reps
        assert body["measured_form_accuracy_pct"] is None
        assert body["peak_angle_degrees"] is None
        assert body["quality_trend"] == []
        assert any("inactive exercises" in n for n in body["unavailable_notices"])

        # Verify clinician progress review counts only active-catalog prescriptions (1, not 2)
        mock_users_physio = MagicMock()
        mock_users_physio.find_one = AsyncMock(side_effect=[physio, patient])
        mock_get_col.side_effect = lambda name: {
            "users": mock_users_physio,
            "patients": _make_col(find_one_val={"_id": p_oid, "user_id": patient["_id"], "assigned_therapist_id": physio["_id"]}),
            "therapists": _make_col(find_one_val=None),
            "rehabilitation_sessions": _make_col(find_list=sessions),
            "exercise_assignments": _make_col(find_list=assignments),
            "exercises": _make_col(find_one_val=None),
            "notifications": _make_col(find_list=[]),
        }.get(name, _make_col())

        rev_res = client.get(f"/api/v1/therapist/patients/{p_oid}/progress?period=weekly", headers=_auth_header(physio))
        assert rev_res.status_code == 200
        assert rev_res.json()["patient"]["active_assignments_count"] == 1

