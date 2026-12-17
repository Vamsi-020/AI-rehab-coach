"""Backend tests for Clinic Profile & Settings and cross-module integration (Phase 22)."""

from typing import Any, Dict, List, Optional
from unittest.mock import patch

from bson import ObjectId
from fastapi.testclient import TestClient

from backend.app.core.security import create_access_token
from backend.app.database.collections import Collections
from backend.app.factory import create_application

app = create_application()
client = TestClient(app)


class _SimpleCollection:
    def __init__(self, initial_docs: Optional[List[Dict[str, Any]]] = None):
        self.docs: List[Dict[str, Any]] = list(initial_docs or [])

    async def find_one(self, query: Dict[str, Any], *args, **kwargs):
        for doc in self.docs:
            match = True
            for k, v in query.items():
                if k == "$or":
                    if not any(any(doc.get(bk) == bv for bk, bv in branch.items()) for branch in v):
                        match = False
                        break
                elif isinstance(v, dict) and "$in" in v:
                    if doc.get(k) not in v["$in"] and str(doc.get(k)) not in [str(x) for x in v["$in"]]:
                        match = False
                        break
                elif doc.get(k) != v and str(doc.get(k)) != str(v):
                    match = False
                    break
            if match:
                return doc
        return None

    async def insert_one(self, doc: Dict[str, Any], *args, **kwargs):
        stored = dict(doc)
        if "_id" not in stored:
            stored["_id"] = ObjectId()
        self.docs.append(stored)
        return stored

    async def update_one(self, query: Dict[str, Any], update: Dict[str, Any], *args, **kwargs):
        target = await self.find_one(query)
        if not target:
            return type("Res", (), {"matched_count": 0, "modified_count": 0})()
        if "$set" in update:
            target.update(update["$set"])
        return type("Res", (), {"matched_count": 1, "modified_count": 1})()

    def find(self, query: Optional[Dict[str, Any]] = None, *args, **kwargs):
        docs = list(self.docs)

        class _Cursor:
            def sort(self, *a, **kw):
                return self

            async def to_list(self, length=100):
                return docs[:length]

        return _Cursor()


def _auth_headers(user_doc: Dict[str, Any]) -> Dict[str, str]:
    token = create_access_token(
        subject=str(user_doc["_id"]),
        extra_claims={"role": user_doc["role"]},
    )
    return {"Authorization": f"Bearer {token}"}


def _make_store():
    admin_oid = ObjectId()
    pt_oid = ObjectId()
    pat_oid = ObjectId()

    users_col = _SimpleCollection(
        [
            {"_id": admin_oid, "full_name": "Clinic Admin", "email": "admin@clinic.org", "role": "admin", "is_active": True, "status": "active"},
            {"_id": pt_oid, "full_name": "Dr. Sarah PT", "email": "pt@clinic.org", "role": "physiotherapist", "is_active": True, "status": "active"},
            {"_id": pat_oid, "full_name": "Alice Patient", "email": "alice@clinic.org", "role": "patient", "is_active": True, "status": "active"},
        ]
    )
    patients_col = _SimpleCollection(
        [{"_id": ObjectId(), "user_id": pat_oid, "assigned_therapist_id": pt_oid}]
    )
    clinic_col = _SimpleCollection([])
    invoices_col = _SimpleCollection([])
    payments_col = _SimpleCollection([])
    notifications_col = _SimpleCollection([])

    cols = {
        Collections.USERS: users_col,
        Collections.PATIENTS: patients_col,
        Collections.CLINIC_SETTINGS: clinic_col,
        Collections.INVOICES: invoices_col,
        Collections.PAYMENTS: payments_col,
        Collections.NOTIFICATIONS: notifications_col,
    }
    return {
        "cols": cols,
        "admin": users_col.docs[0],
        "pt": users_col.docs[1],
        "pat": users_col.docs[2],
        "clinic_col": clinic_col,
        "invoices_col": invoices_col,
        "notifications_col": notifications_col,
    }


def test_clinic_settings_rbac_and_validation():
    """Only Admin can view/modify full clinic settings; Patient & PT get read-only /profile."""
    store = _make_store()
    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=lambda n: store["cols"].get(n)):
        # Unauthenticated rejected -> 401
        assert client.get("/api/v1/clinic/settings").status_code == 401
        assert client.get("/api/v1/clinic/profile").status_code == 401

        # Patient and Physiotherapist blocked from admin settings -> 403
        assert client.get("/api/v1/clinic/settings", headers=_auth_headers(store["pat"])).status_code == 403
        assert client.get("/api/v1/clinic/settings", headers=_auth_headers(store["pt"])).status_code == 403
        assert client.patch(
            "/api/v1/clinic/settings",
            headers=_auth_headers(store["pt"]),
            json={"clinic_name": "Unauthorized Change"},
        ).status_code == 403

        # Patient & PT receive read-only clinic profile cleanly without admin-internal fields
        prof_pat = client.get("/api/v1/clinic/profile", headers=_auth_headers(store["pat"]))
        assert prof_pat.status_code == 200
        assert "clinic_name" in prof_pat.json()
        assert "updated_by_name" not in prof_pat.json()

        # Validation rejects closing <= opening, unsafe URL, invalid working day
        bad_hours = client.patch(
            "/api/v1/clinic/settings",
            headers=_auth_headers(store["admin"]),
            json={"opening_time": "17:00", "closing_time": "09:00"},
        )
        assert bad_hours.status_code == 422

        bad_url = client.patch(
            "/api/v1/clinic/settings",
            headers=_auth_headers(store["admin"]),
            json={"website": "javascript:alert(1)"},
        )
        assert bad_url.status_code == 422

        bad_day = client.patch(
            "/api/v1/clinic/settings",
            headers=_auth_headers(store["admin"]),
            json={"working_days": ["funday"]},
        )
        assert bad_day.status_code == 422


def test_clinic_settings_persist_and_apply_to_future_invoices_and_pdfs():
    """Updating clinic settings persists in MongoDB and flows into future invoices & PDFs without changing historical ones."""
    store = _make_store()
    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=lambda n: store["cols"].get(n)):
        # 1. Create an existing invoice under initial defaults (INV, USD, 0% tax)
        first_inv = client.post(
            "/api/v1/billing/invoices",
            headers=_auth_headers(store["admin"]),
            json={
                "patient_id": str(store["pat"]["_id"]),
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

        # 2. Admin updates Clinic Profile & Settings
        upd = client.patch(
            "/api/v1/clinic/settings",
            headers=_auth_headers(store["admin"]),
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
        assert len(store["clinic_col"].docs) == 1

        # 3. Create a NEW invoice omitting currency/tax/due_date -> inherits new Clinic Settings!
        notif_count_before = len(store["notifications_col"].docs)
        second_inv = client.post(
            "/api/v1/billing/invoices",
            headers=_auth_headers(store["admin"]),
            json={
                "patient_id": str(store["pat"]["_id"]),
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
        # Notification preference notify_patient_on_invoice=False prevented duplicate/unwanted alert
        assert len(store["notifications_col"].docs) == notif_count_before

        # 4. Existing historical invoice stayed untouched!
        assert store["invoices_col"].docs[0]["currency"] == "USD"
        assert store["invoices_col"].docs[0]["total_amount"] == 100.0

        # 5. Generated PDF invoice renders updated clinic header & branding
        pdf_res = client.get(
            f"/api/v1/billing/invoices/{second_data['id']}/pdf",
            headers=_auth_headers(store["pat"]),
        )
        assert pdf_res.status_code == 200
        assert b"SUNRIDGE PHYSIOTHERAPY & REHAB" in pdf_res.content
        assert b"care@sunridgerehab.org" in pdf_res.content
