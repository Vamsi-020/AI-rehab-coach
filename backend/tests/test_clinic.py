"""Backend tests for Clinic Profile & Settings and cross-module integration (PostgreSQL)."""

from fastapi.testclient import TestClient

from backend.app.factory import create_application
from backend.app.models.sql_models import ClinicSettingsORM, InvoiceORM, NotificationORM
from backend.tests.pg_test_utils import make_auth_headers, use_pg_test_db

app = create_application()
client = TestClient(app)


def test_clinic_settings_rbac_and_validation():
    """Only Admin can view/modify full clinic settings; Patient & PT get read-only /profile."""
    with use_pg_test_db() as db:
        admin = db.seed_user(email="admin@clinic.org", full_name="Clinic Admin", role="admin")
        pt = db.seed_user(email="pt@clinic.org", full_name="Dr. Sarah PT", role="physiotherapist")
        pat = db.seed_user(email="alice@clinic.org", full_name="Alice Patient", role="patient")

        assert client.get("/api/v1/clinic/settings").status_code == 401
        assert client.get("/api/v1/clinic/profile").status_code == 401

        assert client.get("/api/v1/clinic/settings", headers=make_auth_headers(pat)).status_code == 403
        assert client.get("/api/v1/clinic/settings", headers=make_auth_headers(pt)).status_code == 403
        assert (
            client.patch(
                "/api/v1/clinic/settings",
                headers=make_auth_headers(pt),
                json={"clinic_name": "Unauthorized Change"},
            ).status_code
            == 403
        )

        prof_pat = client.get("/api/v1/clinic/profile", headers=make_auth_headers(pat))
        assert prof_pat.status_code == 200
        assert "clinic_name" in prof_pat.json()
        assert "updated_by_name" not in prof_pat.json()

        assert (
            client.patch(
                "/api/v1/clinic/settings",
                headers=make_auth_headers(admin),
                json={"opening_time": "17:00", "closing_time": "09:00"},
            ).status_code
            == 422
        )
        assert (
            client.patch(
                "/api/v1/clinic/settings",
                headers=make_auth_headers(admin),
                json={"website": "javascript:alert(1)"},
            ).status_code
            == 422
        )
        assert (
            client.patch(
                "/api/v1/clinic/settings",
                headers=make_auth_headers(admin),
                json={"working_days": ["funday"]},
            ).status_code
            == 422
        )


def test_clinic_settings_persist_and_apply_to_future_invoices_and_pdfs():
    """Updating clinic settings persists in PostgreSQL and flows into future invoices & PDFs."""
    with use_pg_test_db() as db:
        admin = db.seed_user(email="admin@clinic.org", full_name="Clinic Admin", role="admin")
        pt = db.seed_user(email="pt@clinic.org", full_name="Dr. Sarah PT", role="physiotherapist")
        pat = db.seed_user(email="alice@clinic.org", full_name="Alice Patient", role="patient")
        db.seed_patient(user_id=pat.id, assigned_therapist_user_id=pt.id)

        first_inv = client.post(
            "/api/v1/billing/invoices",
            headers=make_auth_headers(admin),
            json={
                "patient_id": str(pat.id),
                "invoice_date": "2026-12-01",
                "description": "Initial Session",
                "quantity": 1,
                "unit_price": 100.0,
            },
        )
        assert first_inv.status_code == 201
        first_inv_data = first_inv.json()
        assert first_inv_data["invoice_number"].startswith("INV-")
        assert first_inv_data["currency"] == "USD"
        assert first_inv_data["tax_amount"] == 0.0

        upd = client.patch(
            "/api/v1/clinic/settings",
            headers=make_auth_headers(admin),
            json={
                "clinic_name": "SunRidge Physiotherapy & Rehab",
                "address": "420 Wellness Ave, Suite 200",
                "phone": "+1-555-0199",
                "email": "care@sunridgerehab.org",
                "website": "https://sunridgerehab.org",
                "working_days": ["monday", "tuesday", "wednesday", "thursday", "saturday"],
                "opening_time": "08:00",
                "closing_time": "19:00",
                "timezone": "Asia/Kolkata",
                "default_appointment_duration_minutes": 45,
                "invoice_prefix": "SUNR",
                "currency": "INR",
                "default_tax_rate_pct": 18.0,
                "default_payment_due_days": 7,
                "payment_instructions": "Pay via UPI or front desk within 7 days.",
                "notify_patient_on_invoice": False,
            },
        )
        assert upd.status_code == 200
        cfg = upd.json()
        assert cfg["clinic_name"] == "SunRidge Physiotherapy & Rehab"
        assert cfg["invoice_prefix"] == "SUNR"
        assert cfg["currency"] == "INR"
        assert cfg["default_tax_rate_pct"] == 18.0
        assert len(db.all_rows(ClinicSettingsORM)) == 1

        notif_count_before = len(db.all_rows(NotificationORM))
        second_inv = client.post(
            "/api/v1/billing/invoices",
            headers=make_auth_headers(admin),
            json={
                "patient_id": str(pat.id),
                "invoice_date": "2026-12-10",
                "description": "Updated Protocol Package",
                "quantity": 1,
                "unit_price": 100.0,
            },
        )
        assert second_inv.status_code == 201
        second_data = second_inv.json()
        assert second_data["invoice_number"].startswith("SUNR-")
        assert second_data["currency"] == "INR"
        assert second_data["tax_rate_pct"] == 18.0
        assert second_data["tax_amount"] == 18.0
        assert second_data["total_amount"] == 118.0
        assert second_data["due_date"] == "2026-12-17"
        assert second_data["notes"] == "Pay via UPI or front desk within 7 days."
        assert len(db.all_rows(NotificationORM)) == notif_count_before

        invoices_by_num = {inv.invoice_number: inv for inv in db.all_rows(InvoiceORM)}
        assert invoices_by_num[first_inv_data["invoice_number"]].currency == "USD"
        assert invoices_by_num[first_inv_data["invoice_number"]].total_amount == 100.0

        pdf_res = client.get(
            f"/api/v1/billing/invoices/{second_data['id']}/pdf",
            headers=make_auth_headers(pat),
        )
        assert pdf_res.status_code == 200
        assert b"SUNRIDGE PHYSIOTHERAPY & REHAB" in pdf_res.content
        assert b"care@sunridgerehab.org" in pdf_res.content
