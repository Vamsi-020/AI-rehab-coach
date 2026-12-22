"""Phase 11 — Advanced Rehabilitation Analytics & PDF Report Tests (PostgreSQL)."""

from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient

from backend.app.factory import create_application
from backend.tests.pg_test_utils import make_auth_headers, use_pg_test_db

app = create_application()
client = TestClient(app, raise_server_exceptions=False)


class TestPatientPeriodAnalyticsAndPdf:
    def test_daily_weekly_monthly_periods_and_unavailable_metrics(self):
        with use_pg_test_db() as db:
            patient = db.seed_user(email="maya@clinic.org", full_name="Maya Patel", role="patient")
            physio = db.seed_user(email="pt@clinic.org", role="physiotherapist")
            db.seed_patient(user_id=patient.id, assigned_therapist_user_id=physio.id, injury_condition="Rotator Cuff")
            ex1 = db.seed_exercise(slug="shoulder-abduction-scapular", name="Shoulder Abduction (Scapular Plane)")
            ex2 = db.seed_exercise(slug="shoulder-external-rotation", name="Shoulder External Rotation")
            asgn = db.seed_assignment(
                patient_user_id=patient.id,
                therapist_user_id=physio.id,
                exercise_id=ex1.id,
                exercise_name=ex1.name,
                exercise_slug=ex1.slug,
                prescribed_sets=3,
                prescribed_reps=10,
                frequency_per_week=5,
                start_date=date.today() - timedelta(days=20),
                status="active",
            )

            now = datetime.now(timezone.utc)
            db.seed_session(
                patient_user_id=patient.id,
                exercise_id=ex1.id,
                assignment_id=asgn.id,
                exercise_name=ex1.name,
                exercise_slug=ex1.slug,
                sets_completed=3,
                reps_completed=30,
                duration_seconds=180,
                average_form_accuracy_pct=91.0,
                peak_angle_degrees=94.0,
                is_completed=True,
                created_at=now - timedelta(hours=3),
            )
            db.seed_session(
                patient_user_id=patient.id,
                exercise_id=ex2.id,
                exercise_name=ex2.name,
                exercise_slug=ex2.slug,
                sets_completed=1,
                reps_completed=5,
                duration_seconds=45,
                average_form_accuracy_pct=None,
                peak_angle_degrees=None,
                is_completed=False,
                created_at=now - timedelta(days=3),
            )
            db.seed_session(
                patient_user_id=patient.id,
                exercise_id=ex1.id,
                exercise_name=ex1.name,
                exercise_slug=ex1.slug,
                sets_completed=3,
                reps_completed=30,
                duration_seconds=160,
                average_form_accuracy_pct=87.0,
                peak_angle_degrees=92.0,
                is_completed=True,
                created_at=now - timedelta(days=15),
            )

            headers = make_auth_headers(patient)
            daily = client.get("/api/v1/progress/analytics?period=daily", headers=headers).json()
            assert daily["period"] == "daily"
            assert daily["completed_sessions_count"] == 1
            assert daily["incomplete_sessions_count"] == 0
            assert daily["total_reps_completed"] == 30
            assert daily["prescribed_reps_total"] == 30
            assert daily["measured_form_accuracy_pct"] == 91.0

            weekly = client.get("/api/v1/progress/analytics?period=weekly", headers=headers).json()
            assert weekly["period"] == "weekly"
            assert weekly["session_count"] == 2
            assert weekly["completed_sessions_count"] == 1
            assert weekly["incomplete_sessions_count"] == 1
            assert weekly["total_reps_completed"] == 35
            assert weekly["prescribed_reps_total"] == 150
            assert weekly["missed_routines_count"] == 3
            assert weekly["measured_form_accuracy_pct"] == 91.0
            assert len(weekly["quality_trend"]) == 1
            assert any("excluded from quality" in n for n in weekly["unavailable_notices"])

            monthly = client.get("/api/v1/progress/analytics?period=monthly", headers=headers).json()
            assert monthly["session_count"] == 3
            assert monthly["total_duration_seconds"] == 385
            assert monthly["measured_form_accuracy_pct"] == 89.0

    def test_patient_pdf_download_valid_and_role_restricted(self):
        with use_pg_test_db() as db:
            patient = db.seed_user(email="samira@clinic.org", full_name="Samira Rao", role="patient")
            physio = db.seed_user(email="pt@clinic.org", full_name="Dr. Physio", role="physiotherapist")
            admin = db.seed_user(email="admin@clinic.org", full_name="Admin User", role="admin")
            db.seed_patient(user_id=patient.id, assigned_therapist_user_id=physio.id, injury_condition="Shoulder Mobility")

            assert client.get("/api/v1/progress/report/pdf").status_code == 401
            assert client.get("/api/v1/progress/report/pdf", headers=make_auth_headers(physio)).status_code == 403
            assert client.get("/api/v1/progress/report/pdf", headers=make_auth_headers(admin)).status_code == 403

            pdf_res = client.get("/api/v1/progress/report/pdf?period=weekly", headers=make_auth_headers(patient))
        assert pdf_res.status_code == 200
        assert pdf_res.headers["content-type"].startswith("application/pdf")
        assert pdf_res.content.startswith(b"%PDF-1.4")
        assert b"%%EOF" in pdf_res.content
        assert b"Samira Rao" in pdf_res.content


class TestClinicianAnalyticsAndAccessIsolation:
    def test_therapist_analytics_role_restriction_and_review_alerts(self):
        with use_pg_test_db() as db:
            patient = db.seed_user(email="arjun@clinic.org", full_name="Arjun Nair", role="patient")
            physio = db.seed_user(email="kavita@clinic.org", full_name="Dr. Kavita", role="physiotherapist")
            admin = db.seed_user(email="admin@clinic.org", full_name="Admin", role="admin")
            db.seed_patient(user_id=patient.id, assigned_therapist_user_id=physio.id, injury_condition="Frozen Shoulder")
            ex = db.seed_exercise(slug="shoulder-abduction-scapular", name="Shoulder Abduction (Scapular Plane)")
            db.seed_assignment(
                patient_user_id=patient.id,
                therapist_user_id=physio.id,
                exercise_id=ex.id,
                exercise_name=ex.name,
                exercise_slug=ex.slug,
                prescribed_sets=3,
                prescribed_reps=10,
                frequency_per_week=5,
                status="active",
            )
            db.seed_session(
                patient_user_id=patient.id,
                exercise_id=ex.id,
                exercise_name=ex.name,
                exercise_slug=ex.slug,
                sets_completed=1,
                reps_completed=4,
                is_completed=False,
                average_form_accuracy_pct=None,
                created_at=datetime.now(timezone.utc) - timedelta(days=1),
            )

            assert client.get("/api/v1/therapist/analytics").status_code == 401
            assert client.get("/api/v1/therapist/analytics", headers=make_auth_headers(patient)).status_code == 403
            assert client.get("/api/v1/therapist/analytics", headers=make_auth_headers(admin)).status_code == 403

            res = client.get("/api/v1/therapist/analytics?period=weekly", headers=make_auth_headers(physio))
        assert res.status_code == 200
        body = res.json()
        assert body["assigned_patients_count"] == 1
        assert body["patients_needing_review_count"] == 1
        assert body["incomplete_sessions_count"] == 1
        assert body["patients_attention"][0]["needs_review"] is True
        assert len(body["patients_attention"][0]["review_reasons"]) >= 1

    def test_therapist_pdf_report_blocks_unassigned_patient_with_403(self):
        with use_pg_test_db() as db:
            physio1 = db.seed_user(email="pt1@clinic.org", full_name="Dr. Kavita", role="physiotherapist")
            physio2 = db.seed_user(email="pt2@clinic.org", full_name="Dr. Other", role="physiotherapist")
            patient = db.seed_user(email="pat@clinic.org", role="patient")
            prof = db.seed_patient(user_id=patient.id, assigned_therapist_user_id=physio2.id)

            res = client.get(
                f"/api/v1/therapist/patients/{prof.id}/report/pdf?period=weekly",
                headers=make_auth_headers(physio1),
            )
        assert res.status_code == 403


class TestAdminClinicAnalytics:
    def test_admin_analytics_role_enforcement_and_summary(self):
        with use_pg_test_db() as db:
            patient = db.seed_user(email="p@clinic.org", full_name="P", role="patient")
            physio = db.seed_user(email="t@clinic.org", full_name="T", role="physiotherapist")
            admin = db.seed_user(email="admin@clinic.org", full_name="Clinic Admin", role="admin")

            assert client.get("/api/v1/admin/analytics").status_code == 401
            assert client.get("/api/v1/admin/analytics", headers=make_auth_headers(patient)).status_code == 403
            assert client.get("/api/v1/admin/analytics", headers=make_auth_headers(physio)).status_code == 403

            db.seed_patient(user_id=patient.id, assigned_therapist_user_id=physio.id)
            ex_list = db.seed_default_exercises()
            ex1 = next(e for e in ex_list if e.slug == "shoulder-abduction-scapular")
            db.seed_assignment(
                patient_user_id=patient.id,
                therapist_user_id=physio.id,
                exercise_id=ex1.id,
                exercise_slug=ex1.slug,
                exercise_name=ex1.name,
            )
            db.seed_session(
                patient_user_id=patient.id,
                exercise_id=ex1.id,
                exercise_slug=ex1.slug,
                exercise_name=ex1.name,
                sets_completed=3,
                reps_completed=36,
                duration_seconds=150,
                average_form_accuracy_pct=92.0,
                peak_angle_degrees=95.0,
                created_at=datetime.now(timezone.utc) - timedelta(days=1),
            )

            res = client.get("/api/v1/admin/analytics?period=weekly", headers=make_auth_headers(admin))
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
    def test_zero_rep_incomplete_sessions_do_not_expose_legacy_88_percent_quality(self):
        with use_pg_test_db() as db:
            patient = db.seed_user(email="dev@clinic.org", full_name="Dev Patient", role="patient")
            physio = db.seed_user(email="pt@clinic.org", role="physiotherapist")
            db.seed_patient(user_id=patient.id, assigned_therapist_user_id=physio.id)
            ex_list = db.seed_default_exercises()
            ex_abd = next(e for e in ex_list if e.slug == "shoulder-abduction-scapular")
            ex_knee = next(e for e in ex_list if e.slug == "seated-knee-extension")
            ex_glute = next(e for e in ex_list if e.slug == "glute-bridge-pelvic-tilt")

            db.seed_assignment(
                patient_user_id=patient.id,
                therapist_user_id=physio.id,
                exercise_id=ex_abd.id,
                exercise_slug=ex_abd.slug,
                exercise_name=ex_abd.name,
                prescribed_sets=3,
                prescribed_reps=10,
                frequency_per_week=5,
                start_date=date(2026, 9, 28),
            )
            db.seed_assignment(
                patient_user_id=patient.id,
                therapist_user_id=physio.id,
                exercise_id=ex_knee.id,
                exercise_slug=ex_knee.slug,
                exercise_name=ex_knee.name,
                prescribed_sets=3,
                prescribed_reps=12,
                frequency_per_week=5,
                start_date=date(2026, 12, 16),
            )
            db.seed_assignment(
                patient_user_id=patient.id,
                therapist_user_id=physio.id,
                exercise_id=ex_glute.id,
                exercise_slug=ex_glute.slug,
                exercise_name=ex_glute.name,
                prescribed_sets=3,
                prescribed_reps=12,
                frequency_per_week=5,
                start_date=date(2026, 9, 28),
            )

            now = datetime.now(timezone.utc)
            for _ in range(2):
                db.seed_session(
                    patient_user_id=patient.id,
                    exercise_id=ex_abd.id,
                    exercise_name=ex_abd.name,
                    exercise_slug=ex_abd.slug,
                    sets_completed=0,
                    reps_completed=0,
                    duration_seconds=539,
                    average_form_accuracy_pct=88.0,
                    peak_angle_degrees=None,
                    is_completed=False,
                    created_at=now - timedelta(hours=1),
                )

            res = client.get("/api/v1/progress/analytics?period=weekly", headers=make_auth_headers(patient))
        assert res.status_code == 200
        body = res.json()
        assert body["completed_sessions_count"] == 0
        assert body["incomplete_sessions_count"] == 2
        assert body["total_reps_completed"] == 0
        assert body["prescribed_reps_total"] == 150
        assert body["missed_routines_count"] == 5
        assert body["measured_form_accuracy_pct"] is None
        assert body["peak_angle_degrees"] is None
        assert body["quality_trend"] == []
        assert body["recent_sessions"][0]["performance_label"] == "Unavailable"

    def test_incomplete_session_with_measured_reps_preserves_valid_quality_score(self):
        with use_pg_test_db() as db:
            patient = db.seed_user(email="partial@clinic.org", full_name="Partial Patient", role="patient")
            physio = db.seed_user(email="pt@clinic.org", role="physiotherapist")
            db.seed_patient(user_id=patient.id, assigned_therapist_user_id=physio.id)
            ex = db.seed_exercise(slug="shoulder-abduction-scapular", name="Shoulder Abduction (Scapular Plane)")
            asgn = db.seed_assignment(
                patient_user_id=patient.id,
                therapist_user_id=physio.id,
                exercise_id=ex.id,
                exercise_slug=ex.slug,
                exercise_name=ex.name,
                prescribed_sets=3,
                prescribed_reps=10,
                frequency_per_week=5,
                start_date=date(2026, 9, 28),
            )
            db.seed_session(
                patient_user_id=patient.id,
                exercise_id=ex.id,
                assignment_id=asgn.id,
                exercise_name=ex.name,
                exercise_slug=ex.slug,
                sets_completed=1,
                reps_completed=6,
                duration_seconds=90,
                average_form_accuracy_pct=84.5,
                peak_angle_degrees=88.0,
                is_completed=False,
                created_at=datetime.now(timezone.utc) - timedelta(hours=2),
            )

            res = client.get("/api/v1/progress/analytics?period=weekly", headers=make_auth_headers(patient))
        assert res.status_code == 200
        body = res.json()
        assert body["completed_sessions_count"] == 0
        assert body["incomplete_sessions_count"] == 1
        assert body["total_reps_completed"] == 6
        assert body["missed_routines_count"] == 4
        assert body["measured_form_accuracy_pct"] == 84.5
        assert body["peak_angle_degrees"] == 88.0
        assert len(body["quality_trend"]) == 1

    def test_completed_sessions_without_measured_scores_report_unavailable_and_exclude_inactive_history(self):
        with use_pg_test_db() as db:
            patient = db.seed_user(email="unscored@clinic.org", full_name="Unscored Patient", role="patient")
            physio = db.seed_user(email="maya@clinic.org", full_name="Dr. Maya", role="physiotherapist")
            prof = db.seed_patient(user_id=patient.id, assigned_therapist_user_id=physio.id)
            ex_list = db.seed_default_exercises()
            ex_abd = next(e for e in ex_list if e.slug == "shoulder-abduction-scapular")
            ex_knee = next(e for e in ex_list if e.slug == "seated-knee-extension")

            db.seed_assignment(
                patient_user_id=patient.id,
                therapist_user_id=physio.id,
                exercise_id=ex_abd.id,
                exercise_slug=ex_abd.slug,
                exercise_name=ex_abd.name,
                prescribed_sets=3,
                prescribed_reps=10,
                frequency_per_week=5,
                start_date=date(2026, 9, 28),
            )
            db.seed_assignment(
                patient_user_id=patient.id,
                therapist_user_id=physio.id,
                exercise_id=ex_knee.id,
                exercise_slug=ex_knee.slug,
                exercise_name=ex_knee.name,
                prescribed_sets=3,
                prescribed_reps=12,
                frequency_per_week=5,
            )

            now = datetime.now(timezone.utc)
            db.seed_session(
                patient_user_id=patient.id,
                exercise_id=ex_abd.id,
                exercise_name=ex_abd.name,
                exercise_slug=ex_abd.slug,
                sets_completed=3,
                reps_completed=30,
                duration_seconds=140,
                average_form_accuracy_pct=None,
                peak_angle_degrees=None,
                created_at=now - timedelta(days=1),
            )
            db.seed_session(
                patient_user_id=patient.id,
                exercise_id=ex_knee.id,
                exercise_name=ex_knee.name,
                exercise_slug=ex_knee.slug,
                sets_completed=3,
                reps_completed=36,
                duration_seconds=180,
                average_form_accuracy_pct=95.0,
                peak_angle_degrees=170.0,
                created_at=now - timedelta(days=2),
            )

            res = client.get("/api/v1/progress/analytics?period=weekly", headers=make_auth_headers(patient))
            assert res.status_code == 200
            body = res.json()
            assert body["completed_sessions_count"] == 1
            assert body["total_reps_completed"] == 30
            assert body["measured_form_accuracy_pct"] is None
            assert body["peak_angle_degrees"] is None
            assert body["quality_trend"] == []
            assert any("inactive exercises" in n for n in body["unavailable_notices"])

            rev_res = client.get(
                f"/api/v1/therapist/patients/{prof.id}/progress?period=weekly",
                headers=make_auth_headers(physio),
            )
        assert rev_res.status_code == 200
        assert rev_res.json()["patient"]["active_assignments_count"] == 1
