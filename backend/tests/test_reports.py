"""Backend tests for Phase 23 Advanced Reports & Exports (PostgreSQL)."""

from datetime import datetime, timezone
import io
import zipfile

from fastapi.testclient import TestClient

from backend.app.factory import create_application
from backend.app.utils.exporters import sanitize_spreadsheet_cell
from backend.tests.pg_test_utils import make_auth_headers, use_pg_test_db

app = create_application()
client = TestClient(app)


def _seed_report_world(db):
    admin = db.seed_user(
        email="admin@clinic.org",
        full_name="Clinic Admin",
        role="admin",
        created_at=datetime(2026, 11, 1, tzinfo=timezone.utc),
    )
    pt1 = db.seed_user(
        email="pt1@clinic.org",
        full_name="Dr. Sarah PT",
        role="physiotherapist",
        created_at=datetime(2026, 11, 2, tzinfo=timezone.utc),
    )
    pt2 = db.seed_user(
        email="pt2@clinic.org",
        full_name="Dr. Mike Therapist",
        role="therapist",
        created_at=datetime(2026, 11, 3, tzinfo=timezone.utc),
    )
    pat1 = db.seed_user(
        email="alice@clinic.org",
        full_name="Alice Patient",
        role="patient",
        created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
    )
    pat2 = db.seed_user(
        email="bob@clinic.org",
        full_name="=CMD|FormulaInject",
        role="patient",
        created_at=datetime(2026, 12, 2, tzinfo=timezone.utc),
    )

    prof1 = db.seed_patient(
        user_id=pat1.id,
        assigned_therapist_user_id=pt1.id,
        injury_condition="Rotator Cuff",
        protocol_stage="Phase 2",
    )
    prof2 = db.seed_patient(
        user_id=pat2.id,
        assigned_therapist_user_id=pt2.id,
        injury_condition="Shoulder Mobility",
        protocol_stage="Phase 1",
    )
    db.seed_therapist(user_id=pt1.id, specialty="Orthopedics")
    db.seed_therapist(user_id=pt2.id, specialty="Sports PT")

    ex = db.seed_exercise(
        slug="shoulder-abduction-scapular",
        name="Shoulder Abduction (Scapular Plane)",
        is_active=True,
    )
    db.seed_assignment(
        patient_user_id=pat1.id,
        therapist_user_id=pt1.id,
        exercise_id=ex.id,
        exercise_slug=ex.slug,
        exercise_name=ex.name,
        prescribed_reps=12,
        prescribed_sets=3,
    )
    db.seed_session(
        patient_user_id=pat1.id,
        exercise_id=ex.id,
        exercise_slug=ex.slug,
        exercise_name=ex.name,
        reps_completed=15,
        sets_completed=3,
        average_form_accuracy_pct=91.5,
        peak_angle_degrees=124.0,
        is_completed=True,
        created_at=datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc),
    )
    db.seed_session(
        patient_user_id=pat2.id,
        exercise_id=ex.id,
        exercise_slug=ex.slug,
        exercise_name=ex.name,
        reps_completed=8,
        sets_completed=1,
        average_form_accuracy_pct=None,
        peak_angle_degrees=None,
        is_completed=False,
        created_at=datetime(2026, 12, 12, 11, 0, tzinfo=timezone.utc),
    )
    db.seed_appointment(
        patient_user_id=pat1.id,
        therapist_user_id=pt1.id,
        created_by_user_id=admin.id,
        appointment_date="2026-12-10",
        start_time="09:00",
        status="completed",
        reason="Shoulder review",
    )
    db.seed_appointment(
        patient_user_id=pat2.id,
        therapist_user_id=pt2.id,
        created_by_user_id=admin.id,
        appointment_date="2026-12-11",
        start_time="14:00",
        status="no_show",
        reason="Checkup",
    )

    inv = db.seed_invoice(
        patient_user_id=pat1.id,
        created_by_user_id=admin.id,
        patient_name="Alice Patient",
        invoice_number="INV-202612-AAA111",
        quantity=1,
        unit_price=200.0,
        amount_paid=0.0,
        status="unpaid",
        invoice_date="2026-12-10",
        due_date="2026-12-20",
    )
    # Record a real 150.00 partial payment so PaymentORM also contributes to collected revenue
    pay_res = client.post(
        f"/api/v1/billing/invoices/{inv.id}/payments",
        headers=make_auth_headers(admin),
        json={
            "amount": 150.0,
            "payment_method": "card",
            "payment_date": "2026-12-10",
            "transaction_reference": "REP-PAY-001",
        },
    )
    assert pay_res.status_code == 201

    return {
        "admin": admin,
        "pt1": pt1,
        "pt2": pt2,
        "pat1": pat1,
        "pat2": pat2,
        "prof1": prof1,
        "prof2": prof2,
    }


def test_admin_comprehensive_reports_date_filters_and_exports():
    with use_pg_test_db() as db:
        actors = _seed_report_world(db)

        bad = client.get(
            "/api/v1/reports/admin?date_from=2026-12-20&date_to=2026-12-01",
            headers=make_auth_headers(actors["admin"]),
        )
        assert bad.status_code == 422

        res = client.get(
            "/api/v1/reports/admin?date_from=2026-12-01&date_to=2026-12-31&granularity=monthly",
            headers=make_auth_headers(actors["admin"]),
        )
        assert res.status_code == 200
        body = res.json()
        assert body["clinic_overview"]["total_patients"] == 2
        assert body["clinic_overview"]["new_patients_in_period"] == 2
        assert body["clinic_overview"]["total_sessions"] == 2
        assert body["clinic_overview"]["completed_sessions"] == 1
        assert body["appointment_stats"]["completed_count"] == 1
        assert body["appointment_stats"]["no_show_count"] == 1
        assert body["billing_summary"]["total_revenue"] == 200.0
        assert body["billing_summary"]["total_paid"] == 150.0
        assert body["billing_summary"]["outstanding_balance"] == 50.0
        assert body["exercise_usage"][0]["total_sessions"] == 2
        assert body["exercise_usage"][0]["avg_form_accuracy_pct"] == 91.5
        assert body["period_comparisons"][0]["period_label"] == "2026-12"
        assert body["period_comparisons"][0]["billed_revenue"] == 200.0

        yr = client.get("/api/v1/reports/admin?granularity=yearly", headers=make_auth_headers(actors["admin"]))
        assert yr.status_code == 200
        assert yr.json()["period_comparisons"][0]["period_label"] == "2026"

        assert sanitize_spreadsheet_cell("=CMD|FormulaInject") == "'=CMD|FormulaInject"
        csv_res = client.get(
            "/api/v1/reports/admin/export/csv?section=patients",
            headers=make_auth_headers(actors["admin"]),
        )
        assert csv_res.status_code == 200
        assert "text/csv" in csv_res.headers["content-type"]
        assert b"'=CMD|FormulaInject" in csv_res.content

        xlsx_res = client.get(
            "/api/v1/reports/admin/export/xlsx",
            headers=make_auth_headers(actors["admin"]),
        )
        assert xlsx_res.status_code == 200
        assert "spreadsheetml.sheet" in xlsx_res.headers["content-type"]
        zf = zipfile.ZipFile(io.BytesIO(xlsx_res.content))
        names = zf.namelist()
        assert "xl/workbook.xml" in names
        assert "xl/worksheets/sheet1.xml" in names
        assert "xl/worksheets/sheet5.xml" in names

        pdf_res = client.get(
            "/api/v1/reports/admin/export/pdf",
            headers=make_auth_headers(actors["admin"]),
        )
        assert pdf_res.status_code == 200
        assert pdf_res.headers["content-type"] == "application/pdf"
        assert pdf_res.content.startswith(b"%PDF-1.4")


def test_physiotherapist_and_patient_report_isolation_and_pdfs():
    with use_pg_test_db() as db:
        actors = _seed_report_world(db)

        assert client.get("/api/v1/reports/admin", headers=make_auth_headers(actors["pt1"])).status_code == 403
        assert client.get("/api/v1/reports/admin/export/csv", headers=make_auth_headers(actors["pt1"])).status_code == 403
        assert client.get("/api/v1/reports/admin/export/xlsx", headers=make_auth_headers(actors["pat1"])).status_code == 403

        pt_res = client.get("/api/v1/reports/therapist", headers=make_auth_headers(actors["pt1"]))
        assert pt_res.status_code == 200
        pt_body = pt_res.json()
        assert pt_body["assigned_patients_count"] == 1
        assert pt_body["patient_reports"][0]["patient_name"] == "Alice Patient"
        assert pt_body["patient_reports"][0]["avg_accuracy_pct"] == 91.5
        assert pt_body["patient_reports"][0]["peak_angle_degrees"] == 124.0
        assert pt_body["appointment_summary"]["completed_count"] == 1
        assert pt_body["appointment_summary"]["no_show_count"] == 0

        ok_pt_pdf = client.get(
            f"/api/v1/reports/therapist/patients/{actors['prof1'].id}/export/pdf?period=weekly",
            headers=make_auth_headers(actors["pt1"]),
        )
        assert ok_pt_pdf.status_code == 200
        assert ok_pt_pdf.content.startswith(b"%PDF-1.4")

        denied_pt_pdf = client.get(
            f"/api/v1/reports/therapist/patients/{actors['prof2'].id}/export/pdf",
            headers=make_auth_headers(actors["pt1"]),
        )
        assert denied_pt_pdf.status_code == 403

        assert client.get("/api/v1/reports/therapist", headers=make_auth_headers(actors["pat1"])).status_code == 403

        pat_res = client.get("/api/v1/reports/patient?period=all", headers=make_auth_headers(actors["pat1"]))
        assert pat_res.status_code == 200
        pat_body = pat_res.json()
        assert pat_body["patient_name"] == "Alice Patient"
        assert pat_body["progress_summary"]["session_count"] == 1
        assert pat_body["appointment_summary"]["completed_count"] == 1
        assert len(pat_body["appointments"]) == 1

        pat_pdf = client.get(
            "/api/v1/reports/patient/export/pdf?period=weekly",
            headers=make_auth_headers(actors["pat1"]),
        )
        assert pat_pdf.status_code == 200
        assert pat_pdf.content.startswith(b"%PDF-1.4")
