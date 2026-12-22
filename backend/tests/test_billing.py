"""Backend unit and integration tests for Clinic Billing & Payments (PostgreSQL)."""

import asyncio
import uuid

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend.app.factory import create_application
from backend.app.models.notification import NotificationType
from backend.app.models.sql_models import InvoiceORM, NotificationORM
from backend.app.schemas.billing import PaymentCreateRequest, cents_to_float, compute_invoice_totals
from backend.app.services import billing_service
from backend.tests.pg_test_utils import async_pg_test_db, make_auth_headers, use_pg_test_db

app = create_application()
client = TestClient(app)


def _seed_billing_actors(db):
    admin = db.seed_user(email="admin@clinic.org", full_name="Clinic Admin", role="admin")
    pt1 = db.seed_user(email="pt1@clinic.org", full_name="Dr. Sarah PT", role="physiotherapist")
    pt2 = db.seed_user(email="pt2@clinic.org", full_name="Dr. Mike Therapist", role="therapist")
    pat1 = db.seed_user(email="alice@clinic.org", full_name="Alice Patient", role="patient")
    pat2 = db.seed_user(email="bob@clinic.org", full_name="Bob Patient", role="patient")
    inactive_pat = db.seed_user(
        email="inactive@clinic.org",
        full_name="Inactive Patient",
        role="patient",
        is_active=False,
        status="inactive",
    )

    db.seed_patient(user_id=pat1.id, assigned_therapist_user_id=pt1.id, injury_condition="Rotator Cuff")
    db.seed_patient(user_id=pat2.id, assigned_therapist_user_id=pt2.id, injury_condition="Shoulder Pain")
    db.seed_patient(user_id=inactive_pat.id, assigned_therapist_user_id=pt1.id)
    db.seed_therapist(user_id=pt1.id)
    db.seed_therapist(user_id=pt2.id)

    return {
        "admin": admin,
        "pt1": pt1,
        "pt2": pt2,
        "pat1": pat1,
        "pat2": pat2,
        "inactive_pat": inactive_pat,
    }


def test_decimal_safe_invoice_totals_and_validation():
    sub_c, disc_c, tax_rate, tax_c, tot_c = compute_invoice_totals(
        quantity=3,
        unit_price=33.33,
        discount_amount=10.00,
        tax_rate_pct=18.0,
    )
    assert sub_c == 9999
    assert disc_c == 1000
    assert tax_rate == 18.0
    assert tax_c == 1620
    assert tot_c == 10619
    assert cents_to_float(tot_c) == 106.19

    with pytest.raises(ValueError):
        compute_invoice_totals(quantity=1, unit_price=50.0, discount_amount=60.0)
    with pytest.raises(ValueError):
        compute_invoice_totals(quantity=1, unit_price=-10.0)


def test_admin_invoice_lifecycle_partial_and_full_payments():
    with use_pg_test_db() as db:
        actors = _seed_billing_actors(db)

        spoofed = client.post(
            "/api/v1/billing/invoices",
            headers=make_auth_headers(actors["admin"]),
            json={
                "patient_id": str(actors["pat1"].id),
                "description": "PT Evaluation",
                "quantity": 2,
                "unit_price": 75.0,
                "total_amount": 1.0,
            },
        )
        assert spoofed.status_code == 422

        inactive_res = client.post(
            "/api/v1/billing/invoices",
            headers=make_auth_headers(actors["admin"]),
            json={
                "patient_id": str(actors["inactive_pat"].id),
                "description": "Inactive check",
                "quantity": 1,
                "unit_price": 50.0,
            },
        )
        assert inactive_res.status_code == 400

        create_res = client.post(
            "/api/v1/billing/invoices",
            headers=make_auth_headers(actors["admin"]),
            json={
                "patient_id": str(actors["pat1"].id),
                "invoice_date": "2026-12-10",
                "due_date": "2026-12-25",
                "description": "Shoulder Rehab Session Pack",
                "quantity": 2,
                "unit_price": 100.0,
                "discount_amount": 20.0,
                "tax_rate_pct": 10.0,
                "notes": "Standard outpatient billing package",
            },
        )
        assert create_res.status_code == 201
        inv = create_res.json()
        inv_id = inv["id"]
        assert inv["subtotal"] == 200.0
        assert inv["discount_amount"] == 20.0
        assert inv["tax_amount"] == 18.0
        assert inv["total_amount"] == 198.0
        assert inv["balance_due"] == 198.0
        assert inv["status"] == "unpaid"

        assert any(
            n.recipient_user_id == actors["pat1"].id and n.type == NotificationType.BILLING_INVOICE.value
            for n in db.all_rows(NotificationORM)
        )

        edit_res = client.patch(
            f"/api/v1/billing/invoices/{inv_id}",
            headers=make_auth_headers(actors["admin"]),
            json={"unit_price": 110.0},
        )
        assert edit_res.status_code == 200
        assert edit_res.json()["total_amount"] == 220.0
        assert edit_res.json()["balance_due"] == 220.0

        pay1 = client.post(
            f"/api/v1/billing/invoices/{inv_id}/payments",
            headers=make_auth_headers(actors["admin"]),
            json={
                "amount": 100.0,
                "payment_method": "upi",
                "transaction_reference": "UTR-998811",
                "idempotency_key": "idem-pay-1",
                "payment_date": "2026-12-11",
            },
        )
        assert pay1.status_code == 201
        assert pay1.json()["invoice"]["status"] == "partial"
        assert pay1.json()["invoice"]["amount_paid"] == 100.0
        assert pay1.json()["invoice"]["balance_due"] == 120.0

        edit_after_pay = client.patch(
            f"/api/v1/billing/invoices/{inv_id}",
            headers=make_auth_headers(actors["admin"]),
            json={"unit_price": 50.0},
        )
        assert edit_after_pay.status_code == 400

        void_after_pay = client.post(
            f"/api/v1/billing/invoices/{inv_id}/void",
            headers=make_auth_headers(actors["admin"]),
            json={"void_reason": "Cannot delete paid records"},
        )
        assert void_after_pay.status_code == 400

        pay2 = client.post(
            f"/api/v1/billing/invoices/{inv_id}/payments",
            headers=make_auth_headers(actors["admin"]),
            json={
                "amount": 120.0,
                "payment_method": "card",
                "transaction_reference": "AUTH-4455",
                "payment_date": "2026-12-12",
            },
        )
        assert pay2.status_code == 201
        assert pay2.json()["invoice"]["status"] == "paid"
        assert pay2.json()["invoice"]["amount_paid"] == 220.0
        assert pay2.json()["invoice"]["balance_due"] == 0.0

        dash = client.get("/api/v1/billing/dashboard", headers=make_auth_headers(actors["admin"]))
        assert dash.status_code == 200
        d = dash.json()
        assert d["total_revenue"] == 220.0
        assert d["total_paid"] == 220.0
        assert d["outstanding_balance"] == 0.0
        assert d["paid_invoices_count"] == 1
        assert len(d["monthly_revenue"]) == 1
        assert d["patient_directory"][0]["patient_name"] == "Alice Patient"


def test_duplicate_payment_overpayment_and_card_pan_protection():
    with use_pg_test_db() as db:
        actors = _seed_billing_actors(db)

        inv = client.post(
            "/api/v1/billing/invoices",
            headers=make_auth_headers(actors["admin"]),
            json={
                "patient_id": str(actors["pat1"].id),
                "description": "Balance Therapy",
                "quantity": 1,
                "unit_price": 150.0,
            },
        ).json()
        inv_id = inv["id"]

        raw_pan = client.post(
            f"/api/v1/billing/invoices/{inv_id}/payments",
            headers=make_auth_headers(actors["admin"]),
            json={
                "amount": 50.0,
                "payment_method": "card",
                "transaction_reference": "4111222233334444",
            },
        )
        assert raw_pan.status_code == 422

        over = client.post(
            f"/api/v1/billing/invoices/{inv_id}/payments",
            headers=make_auth_headers(actors["admin"]),
            json={"amount": 160.0, "payment_method": "cash"},
        )
        assert over.status_code == 400
        assert "Overpayment is not allowed" in over.json()["message"]

        ok = client.post(
            f"/api/v1/billing/invoices/{inv_id}/payments",
            headers=make_auth_headers(actors["admin"]),
            json={
                "amount": 50.0,
                "payment_method": "bank_transfer",
                "transaction_reference": "NEFT-1001",
                "idempotency_key": "idem-neft-1001",
            },
        )
        assert ok.status_code == 201

        dup_idem = client.post(
            f"/api/v1/billing/invoices/{inv_id}/payments",
            headers=make_auth_headers(actors["admin"]),
            json={
                "amount": 50.0,
                "payment_method": "bank_transfer",
                "transaction_reference": "NEFT-DIFFERENT",
                "idempotency_key": "idem-neft-1001",
            },
        )
        assert dup_idem.status_code == 409

        dup_ref = client.post(
            f"/api/v1/billing/invoices/{inv_id}/payments",
            headers=make_auth_headers(actors["admin"]),
            json={
                "amount": 50.0,
                "payment_method": "bank_transfer",
                "transaction_reference": "NEFT-1001",
            },
        )
        assert dup_ref.status_code == 409


@pytest.mark.anyio
async def test_concurrent_payments_never_overpay_invoice():
    async with async_pg_test_db() as env:
        from backend.app.core.security import hash_password
        from backend.app.models.sql_models import PatientORM, UserORM
        from backend.app.schemas.billing import InvoiceCreateRequest
        from sqlalchemy import select

        admin = UserORM(
            id=uuid.uuid4(),
            email="admin@clinic.org",
            full_name="Clinic Admin",
            name="Clinic Admin",
            hashed_password=hash_password("Pass123!"),
            role="admin",
            status="active",
            is_active=True,
        )
        pat1 = UserORM(
            id=uuid.uuid4(),
            email="alice@clinic.org",
            full_name="Alice Patient",
            name="Alice Patient",
            hashed_password=hash_password("Pass123!"),
            role="patient",
            status="active",
            is_active=True,
        )
        async with env.session_factory() as db:
            db.add_all([admin, pat1])
            await db.flush()
            db.add(
                PatientORM(
                    id=uuid.uuid4(),
                    user_id=pat1.id,
                    injury_condition="Rotator Cuff",
                    affected_side="right",
                )
            )
            await db.commit()

        admin_dict = {"_id": str(admin.id), "role": "admin", "full_name": "Clinic Admin"}
        inv = await billing_service.create_invoice(
            admin_dict,
            InvoiceCreateRequest(
                patient_id=str(pat1.id),
                description="Concurrency Rehab",
                quantity=1,
                unit_price=100.0,
            ),
        )

        req1 = PaymentCreateRequest(amount=80.0, payment_method="cash", idempotency_key="c1")
        req2 = PaymentCreateRequest(amount=80.0, payment_method="upi", idempotency_key="c2")

        r1, r2 = await asyncio.gather(
            billing_service.record_payment(admin_dict, inv.id, req1),
            billing_service.record_payment(admin_dict, inv.id, req2),
            return_exceptions=True,
        )

        successes = [r for r in (r1, r2) if not isinstance(r, Exception)]
        errors = [r for r in (r1, r2) if isinstance(r, HTTPException)]
        assert len(successes) == 1
        assert len(errors) == 1
        assert errors[0].status_code in {400, 409}

        async with env.session_factory() as db:
            inv_row = (await db.execute(select(InvoiceORM))).scalar_one()
            assert inv_row.amount_paid_cents == 8000
            assert inv_row.balance_due_cents == 2000


def test_patient_isolation_physiotherapist_readonly_and_pdf_generation():
    with use_pg_test_db() as db:
        actors = _seed_billing_actors(db)

        inv_pat1 = client.post(
            "/api/v1/billing/invoices",
            headers=make_auth_headers(actors["admin"]),
            json={
                "patient_id": str(actors["pat1"].id),
                "description": "Rotator Cuff Assessment",
                "quantity": 1,
                "unit_price": 120.0,
            },
        ).json()
        inv_pat2 = client.post(
            "/api/v1/billing/invoices",
            headers=make_auth_headers(actors["admin"]),
            json={
                "patient_id": str(actors["pat2"].id),
                "description": "Other Patient Billing",
                "quantity": 1,
                "unit_price": 90.0,
            },
        ).json()

        my_res = client.get("/api/v1/billing/my", headers=make_auth_headers(actors["pat1"]))
        assert my_res.status_code == 200
        assert my_res.json()["total_billed"] == 120.0
        assert my_res.json()["outstanding_balance"] == 120.0
        assert len(my_res.json()["invoices"]) == 1

        pdf_pat1 = client.get(
            f"/api/v1/billing/invoices/{inv_pat1['id']}/pdf",
            headers=make_auth_headers(actors["pat1"]),
        )
        assert pdf_pat1.status_code == 200
        assert pdf_pat1.headers["content-type"] == "application/pdf"
        assert pdf_pat1.content.startswith(b"%PDF-1.4")

        assert client.get(
            f"/api/v1/billing/invoices/{inv_pat2['id']}",
            headers=make_auth_headers(actors["pat1"]),
        ).status_code == 403
        assert client.get(
            f"/api/v1/billing/invoices/{inv_pat2['id']}/pdf",
            headers=make_auth_headers(actors["pat1"]),
        ).status_code == 403
        assert client.post(
            "/api/v1/billing/invoices",
            headers=make_auth_headers(actors["pat1"]),
            json={
                "patient_id": str(actors["pat1"].id),
                "description": "Self invoice",
                "quantity": 1,
                "unit_price": 10.0,
            },
        ).status_code == 403
        assert client.post(
            f"/api/v1/billing/invoices/{inv_pat1['id']}/payments",
            headers=make_auth_headers(actors["pat1"]),
            json={"amount": 10.0, "payment_method": "cash"},
        ).status_code == 403

        pt_ok = client.get(
            f"/api/v1/billing/patients/{actors['pat1'].id}/summary",
            headers=make_auth_headers(actors["pt1"]),
        )
        assert pt_ok.status_code == 200
        assert pt_ok.json()["total_billed"] == 120.0

        pt_unassigned = client.get(
            f"/api/v1/billing/patients/{actors['pat2'].id}/summary",
            headers=make_auth_headers(actors["pt1"]),
        )
        assert pt_unassigned.status_code == 403

        assert client.get("/api/v1/billing/dashboard", headers=make_auth_headers(actors["pt1"])).status_code == 403
        assert client.post(
            f"/api/v1/billing/invoices/{inv_pat1['id']}/payments",
            headers=make_auth_headers(actors["pt1"]),
            json={"amount": 10.0, "payment_method": "cash"},
        ).status_code == 403
        assert client.get(
            f"/api/v1/billing/invoices/{inv_pat1['id']}/pdf",
            headers=make_auth_headers(actors["pt1"]),
        ).status_code == 403

        void_res = client.post(
            f"/api/v1/billing/invoices/{inv_pat2['id']}/void",
            headers=make_auth_headers(actors["admin"]),
            json={"void_reason": "Entered in error"},
        )
        assert void_res.status_code == 200
        assert void_res.json()["status"] == "void"
        assert void_res.json()["balance_due"] == 0.0
        assert len(db.all_rows(InvoiceORM)) == 2
