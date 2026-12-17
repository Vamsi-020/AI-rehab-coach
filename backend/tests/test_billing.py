"""Backend unit and integration tests for Clinic Billing & Payments (Phase 21)."""

import asyncio
from datetime import datetime
from typing import Any, Dict, List, Optional
from unittest.mock import patch

import pytest
from bson import ObjectId
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend.app.core.security import create_access_token
from backend.app.database.collections import Collections
from backend.app.factory import create_application
from backend.app.models.notification import NotificationType
from backend.app.schemas.billing import PaymentCreateRequest, cents_to_float, compute_invoice_totals
from backend.app.services import billing_service

app = create_application()
client = TestClient(app)


# ---------------------------------------------------------------------------
# Lightweight In-Memory Async Store (supports conditional balance_due_cents)
# ---------------------------------------------------------------------------


def _matches_condition(value: Any, cond: Any) -> bool:
    if isinstance(cond, dict):
        for op, expected in cond.items():
            if op == "$in":
                if value not in expected and str(value) not in [str(x) for x in expected]:
                    return False
            elif op == "$ne":
                if value == expected or str(value) == str(expected):
                    return False
            elif op == "$gte":
                if value is None or not (value >= expected):
                    return False
        return True
    return value == cond


def _matches_query(doc: Dict[str, Any], query: Optional[Dict[str, Any]]) -> bool:
    if not query:
        return True
    for key, val in query.items():
        if key == "$or":
            if not any(_matches_query(doc, branch) for branch in val):
                return False
        else:
            if not _matches_condition(doc.get(key), val):
                return False
    return True


class _InMemoryCursor:
    def __init__(self, docs: List[Dict[str, Any]]):
        self._docs = list(docs)

    def sort(self, field: str, direction: int = 1):
        self._docs.sort(key=lambda d: str(d.get(field) or ""), reverse=(direction < 0))
        return self

    async def to_list(self, length: int = 100) -> List[Dict[str, Any]]:
        return self._docs[:length]


class _InMemoryCollection:
    def __init__(self, initial_docs: Optional[List[Dict[str, Any]]] = None):
        self.docs: List[Dict[str, Any]] = list(initial_docs or [])

    async def find_one(self, query: Dict[str, Any], *args, **kwargs) -> Optional[Dict[str, Any]]:
        for doc in self.docs:
            if _matches_query(doc, query):
                return doc
        return None

    def find(self, query: Optional[Dict[str, Any]] = None, *args, **kwargs) -> _InMemoryCursor:
        return _InMemoryCursor([d for d in self.docs if _matches_query(d, query)])

    async def insert_one(self, doc: Dict[str, Any], *args, **kwargs):
        await asyncio.sleep(0)
        stored = dict(doc)
        if "_id" not in stored:
            stored["_id"] = ObjectId()
        self.docs.append(stored)
        return stored

    async def update_one(self, query: Dict[str, Any], update: Dict[str, Any], *args, **kwargs):
        for doc in self.docs:
            if _matches_query(doc, query):
                if "$set" in update:
                    doc.update(update["$set"])
                return type("Res", (), {"matched_count": 1, "modified_count": 1})()
        return type("Res", (), {"matched_count": 0, "modified_count": 0})()


def _auth_headers(user_doc: Dict[str, Any]) -> Dict[str, str]:
    token = create_access_token(
        subject=str(user_doc["_id"]),
        extra_claims={"role": user_doc["role"]},
    )
    return {"Authorization": f"Bearer {token}"}


def _build_billing_store():
    admin_oid = ObjectId()
    pt1_oid = ObjectId()
    pt2_oid = ObjectId()
    pat1_oid = ObjectId()
    pat2_oid = ObjectId()
    inactive_oid = ObjectId()

    users_col = _InMemoryCollection(
        [
            {"_id": admin_oid, "full_name": "Clinic Admin", "email": "admin@clinic.org", "role": "admin", "is_active": True, "status": "active"},
            {"_id": pt1_oid, "full_name": "Dr. Sarah PT", "email": "pt1@clinic.org", "role": "physiotherapist", "is_active": True, "status": "active"},
            {"_id": pt2_oid, "full_name": "Dr. Mike Therapist", "email": "pt2@clinic.org", "role": "therapist", "is_active": True, "status": "active"},
            {"_id": pat1_oid, "full_name": "Alice Patient", "email": "alice@clinic.org", "role": "patient", "is_active": True, "status": "active"},
            {"_id": pat2_oid, "full_name": "Bob Patient", "email": "bob@clinic.org", "role": "patient", "is_active": True, "status": "active"},
            {"_id": inactive_oid, "full_name": "Inactive Patient", "email": "inactive@clinic.org", "role": "patient", "is_active": False, "status": "inactive"},
        ]
    )
    patients_col = _InMemoryCollection(
        [
            {"_id": ObjectId(), "user_id": pat1_oid, "assigned_therapist_id": pt1_oid, "injury_condition": "Rotator Cuff"},
            {"_id": ObjectId(), "user_id": pat2_oid, "assigned_therapist_id": pt2_oid, "injury_condition": "Shoulder Pain"},
            {"_id": ObjectId(), "user_id": inactive_oid, "assigned_therapist_id": pt1_oid},
        ]
    )
    therapists_col = _InMemoryCollection(
        [
            {"_id": ObjectId(), "user_id": pt1_oid},
            {"_id": ObjectId(), "user_id": pt2_oid},
        ]
    )
    invoices_col = _InMemoryCollection([])
    payments_col = _InMemoryCollection([])
    notifications_col = _InMemoryCollection([])

    cols = {
        Collections.USERS: users_col,
        Collections.PATIENTS: patients_col,
        Collections.THERAPISTS: therapists_col,
        Collections.INVOICES: invoices_col,
        Collections.PAYMENTS: payments_col,
        Collections.NOTIFICATIONS: notifications_col,
    }
    return {
        "cols": cols,
        "admin": users_col.docs[0],
        "pt1": users_col.docs[1],
        "pt2": users_col.docs[2],
        "pat1": users_col.docs[3],
        "pat2": users_col.docs[4],
        "inactive_pat": users_col.docs[5],
        "invoices_col": invoices_col,
        "payments_col": payments_col,
        "notifications_col": notifications_col,
    }


# ---------------------------------------------------------------------------
# 1. Decimal Financial Calculation & Validation Tests
# ---------------------------------------------------------------------------


def test_decimal_safe_invoice_totals_and_validation():
    """Authoritative server calculation avoids binary float drift and rejects invalid values."""
    sub_c, disc_c, tax_rate, tax_c, tot_c = compute_invoice_totals(
        quantity=3,
        unit_price=33.33,
        discount_amount=10.00,
        tax_rate_pct=18.0,
    )
    assert sub_c == 9999  # $99.99
    assert disc_c == 1000  # $10.00
    assert tax_rate == 18.0
    assert tax_c == 1620  # 18% of 89.99 = 16.1982 -> $16.20
    assert tot_c == 10619  # $106.19
    assert cents_to_float(tot_c) == 106.19

    # Reject discount > subtotal and negative prices
    with pytest.raises(ValueError):
        compute_invoice_totals(quantity=1, unit_price=50.0, discount_amount=60.0)
    with pytest.raises(ValueError):
        compute_invoice_totals(quantity=1, unit_price=-10.0)


# ---------------------------------------------------------------------------
# 2. Admin Invoice CRUD, Editing Unpaid, Voiding & Payments
# ---------------------------------------------------------------------------


def test_admin_invoice_lifecycle_partial_and_full_payments():
    """Admin creates invoice, edits unpaid invoice, records partial & full payments, and checks analytics."""
    store = _build_billing_store()
    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=lambda n: store["cols"].get(n)):
        # Frontend cannot pass spoofed total_amount (extra='forbid' -> 422)
        spoofed = client.post(
            "/api/v1/billing/invoices",
            headers=_auth_headers(store["admin"]),
            json={
                "patient_id": str(store["pat1"]["_id"]),
                "description": "PT Evaluation",
                "quantity": 2,
                "unit_price": 75.0,
                "total_amount": 1.0,
            },
        )
        assert spoofed.status_code == 422

        # Reject inactive patient invoice creation
        inactive_res = client.post(
            "/api/v1/billing/invoices",
            headers=_auth_headers(store["admin"]),
            json={
                "patient_id": str(store["inactive_pat"]["_id"]),
                "description": "Inactive check",
                "quantity": 1,
                "unit_price": 50.0,
            },
        )
        assert inactive_res.status_code == 400

        # Valid create: 2 x $100 - $20 discount + 10% tax = $198.00
        create_res = client.post(
            "/api/v1/billing/invoices",
            headers=_auth_headers(store["admin"]),
            json={
                "patient_id": str(store["pat1"]["_id"]),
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

        # Notification sent to Pat1 for new invoice
        assert any(
            str(n["recipient_user_id"]) == str(store["pat1"]["_id"])
            and n["type"] == NotificationType.BILLING_INVOICE.value
            for n in store["notifications_col"].docs
        )

        # Edit eligible unpaid invoice (adjust unit price to 110 -> subtotal 220, -20 = 200, +10% tax = 220)
        edit_res = client.patch(
            f"/api/v1/billing/invoices/{inv_id}",
            headers=_auth_headers(store["admin"]),
            json={"unit_price": 110.0},
        )
        assert edit_res.status_code == 200
        assert edit_res.json()["total_amount"] == 220.0
        assert edit_res.json()["balance_due"] == 220.0

        # Record partial payment #1: $100 via UPI
        pay1 = client.post(
            f"/api/v1/billing/invoices/{inv_id}/payments",
            headers=_auth_headers(store["admin"]),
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

        # Editing after payment recorded is forbidden -> 400
        edit_after_pay = client.patch(
            f"/api/v1/billing/invoices/{inv_id}",
            headers=_auth_headers(store["admin"]),
            json={"unit_price": 50.0},
        )
        assert edit_after_pay.status_code == 400

        # Voiding after payment recorded is forbidden -> 400 (audit trail preserved)
        void_after_pay = client.post(
            f"/api/v1/billing/invoices/{inv_id}/void",
            headers=_auth_headers(store["admin"]),
            json={"void_reason": "Cannot delete paid records"},
        )
        assert void_after_pay.status_code == 400

        # Record final payment #2: $120 via Card (with safe auth code) -> Paid in full!
        pay2 = client.post(
            f"/api/v1/billing/invoices/{inv_id}/payments",
            headers=_auth_headers(store["admin"]),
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

        # Check Admin Dashboard aggregates match real stored records
        dash = client.get("/api/v1/billing/dashboard", headers=_auth_headers(store["admin"]))
        assert dash.status_code == 200
        d = dash.json()
        assert d["total_revenue"] == 220.0
        assert d["total_paid"] == 220.0
        assert d["outstanding_balance"] == 0.0
        assert d["paid_invoices_count"] == 1
        assert len(d["monthly_revenue"]) == 1
        assert d["patient_directory"][0]["patient_name"] == "Alice Patient"


# ---------------------------------------------------------------------------
# 3. Duplicate Prevention, Overpayment, Card-PAN Rejection & Voiding
# ---------------------------------------------------------------------------


def test_duplicate_payment_overpayment_and_card_pan_protection():
    """Block duplicate references/idempotency keys, overpayments, and raw PAN card numbers."""
    store = _build_billing_store()
    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=lambda n: store["cols"].get(n)):
        inv = client.post(
            "/api/v1/billing/invoices",
            headers=_auth_headers(store["admin"]),
            json={
                "patient_id": str(store["pat1"]["_id"]),
                "description": "Balance Therapy",
                "quantity": 1,
                "unit_price": 150.0,
            },
        ).json()
        inv_id = inv["id"]

        # Reject card-number-like string in transaction_reference -> 422
        raw_pan = client.post(
            f"/api/v1/billing/invoices/{inv_id}/payments",
            headers=_auth_headers(store["admin"]),
            json={
                "amount": 50.0,
                "payment_method": "card",
                "transaction_reference": "4111222233334444",
            },
        )
        assert raw_pan.status_code == 422

        # Reject overpayment ($160 > $150) -> 400
        over = client.post(
            f"/api/v1/billing/invoices/{inv_id}/payments",
            headers=_auth_headers(store["admin"]),
            json={"amount": 160.0, "payment_method": "cash"},
        )
        assert over.status_code == 400
        assert "Overpayment is not allowed" in over.json()["message"]

        # First valid partial payment ($50) with ref + idempotency key
        ok = client.post(
            f"/api/v1/billing/invoices/{inv_id}/payments",
            headers=_auth_headers(store["admin"]),
            json={
                "amount": 50.0,
                "payment_method": "bank_transfer",
                "transaction_reference": "NEFT-1001",
                "idempotency_key": "idem-neft-1001",
            },
        )
        assert ok.status_code == 201

        # Replaying identical idempotency key -> 409 Conflict
        dup_idem = client.post(
            f"/api/v1/billing/invoices/{inv_id}/payments",
            headers=_auth_headers(store["admin"]),
            json={
                "amount": 50.0,
                "payment_method": "bank_transfer",
                "transaction_reference": "NEFT-DIFFERENT",
                "idempotency_key": "idem-neft-1001",
            },
        )
        assert dup_idem.status_code == 409

        # Replaying identical transaction reference -> 409 Conflict
        dup_ref = client.post(
            f"/api/v1/billing/invoices/{inv_id}/payments",
            headers=_auth_headers(store["admin"]),
            json={
                "amount": 50.0,
                "payment_method": "bank_transfer",
                "transaction_reference": "NEFT-1001",
            },
        )
        assert dup_ref.status_code == 409


@pytest.mark.anyio
async def test_concurrent_payments_never_overpay_invoice():
    """Simultaneous $80 payments against a $100 invoice permit strictly 1 payment and reject the second."""
    store = _build_billing_store()
    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=lambda n: store["cols"].get(n)):
        inv = client.post(
            "/api/v1/billing/invoices",
            headers=_auth_headers(store["admin"]),
            json={
                "patient_id": str(store["pat1"]["_id"]),
                "description": "Concurrency Rehab",
                "quantity": 1,
                "unit_price": 100.0,
            },
        ).json()
        inv_id = inv["id"]

        req1 = PaymentCreateRequest(amount=80.0, payment_method="cash", idempotency_key="c1")
        req2 = PaymentCreateRequest(amount=80.0, payment_method="upi", idempotency_key="c2")

        r1, r2 = await asyncio.gather(
            billing_service.record_payment(store["admin"], inv_id, req1),
            billing_service.record_payment(store["admin"], inv_id, req2),
            return_exceptions=True,
        )

    successes = [r for r in (r1, r2) if not isinstance(r, Exception)]
    errors = [r for r in (r1, r2) if isinstance(r, HTTPException)]
    assert len(successes) == 1
    assert len(errors) == 1
    assert errors[0].status_code in {400, 409}
    assert store["invoices_col"].docs[0]["amount_paid_cents"] == 8000
    assert store["invoices_col"].docs[0]["balance_due_cents"] == 2000


# ---------------------------------------------------------------------------
# 4. Role Permissions, Patient Isolation & PDF Generation
# ---------------------------------------------------------------------------


def test_patient_isolation_physiotherapist_readonly_and_pdf_generation():
    """Verify Patient read-only ownership, Physiotherapist assigned-only summary, and PDF output."""
    store = _build_billing_store()
    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=lambda n: store["cols"].get(n)):
        inv_pat1 = client.post(
            "/api/v1/billing/invoices",
            headers=_auth_headers(store["admin"]),
            json={
                "patient_id": str(store["pat1"]["_id"]),
                "description": "Rotator Cuff Assessment",
                "quantity": 1,
                "unit_price": 120.0,
            },
        ).json()
        inv_pat2 = client.post(
            "/api/v1/billing/invoices",
            headers=_auth_headers(store["admin"]),
            json={
                "patient_id": str(store["pat2"]["_id"]),
                "description": "Other Patient Billing",
                "quantity": 1,
                "unit_price": 90.0,
            },
        ).json()

        # Patient 1 reads own billing & downloads own PDF
        my_res = client.get("/api/v1/billing/my", headers=_auth_headers(store["pat1"]))
        assert my_res.status_code == 200
        assert my_res.json()["total_billed"] == 120.0
        assert my_res.json()["outstanding_balance"] == 120.0
        assert len(my_res.json()["invoices"]) == 1

        pdf_pat1 = client.get(
            f"/api/v1/billing/invoices/{inv_pat1['id']}/pdf",
            headers=_auth_headers(store["pat1"]),
        )
        assert pdf_pat1.status_code == 200
        assert pdf_pat1.headers["content-type"] == "application/pdf"
        assert pdf_pat1.content.startswith(b"%PDF-1.4")

        # Patient 1 blocked from Patient 2's invoice & PDF & Admin endpoints -> 403
        assert client.get(
            f"/api/v1/billing/invoices/{inv_pat2['id']}",
            headers=_auth_headers(store["pat1"]),
        ).status_code == 403
        assert client.get(
            f"/api/v1/billing/invoices/{inv_pat2['id']}/pdf",
            headers=_auth_headers(store["pat1"]),
        ).status_code == 403
        assert client.post(
            "/api/v1/billing/invoices",
            headers=_auth_headers(store["pat1"]),
            json={
                "patient_id": str(store["pat1"]["_id"]),
                "description": "Self invoice",
                "quantity": 1,
                "unit_price": 10.0,
            },
        ).status_code == 403
        assert client.post(
            f"/api/v1/billing/invoices/{inv_pat1['id']}/payments",
            headers=_auth_headers(store["pat1"]),
            json={"amount": 10.0, "payment_method": "cash"},
        ).status_code == 403

        # Physiotherapist PT1 gets read-only summary for assigned Pat1, blocked for unassigned Pat2
        pt_ok = client.get(
            f"/api/v1/billing/patients/{store['pat1']['_id']}/summary",
            headers=_auth_headers(store["pt1"]),
        )
        assert pt_ok.status_code == 200
        assert pt_ok.json()["total_billed"] == 120.0

        pt_unassigned = client.get(
            f"/api/v1/billing/patients/{store['pat2']['_id']}/summary",
            headers=_auth_headers(store["pt1"]),
        )
        assert pt_unassigned.status_code == 403

        # Physiotherapist blocked from Admin dashboard, invoice creation, payment recording, PDF
        assert client.get("/api/v1/billing/dashboard", headers=_auth_headers(store["pt1"])).status_code == 403
        assert client.post(
            f"/api/v1/billing/invoices/{inv_pat1['id']}/payments",
            headers=_auth_headers(store["pt1"]),
            json={"amount": 10.0, "payment_method": "cash"},
        ).status_code == 403
        assert client.get(
            f"/api/v1/billing/invoices/{inv_pat1['id']}/pdf",
            headers=_auth_headers(store["pt1"]),
        ).status_code == 403

        # Unpaid void test preserves record without deleting
        void_res = client.post(
            f"/api/v1/billing/invoices/{inv_pat2['id']}/void",
            headers=_auth_headers(store["admin"]),
            json={"void_reason": "Entered in error"},
        )
        assert void_res.status_code == 200
        assert void_res.json()["status"] == "void"
        assert void_res.json()["balance_due"] == 0.0
        assert len(store["invoices_col"].docs) == 2
