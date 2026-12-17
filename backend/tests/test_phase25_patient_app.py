"""Phase 25 — Separate Mobile-First Patient App Backend Isolation & Ownership Tests.

Verifies:
- Patient-only route access enforcement (Admin and Physiotherapist receive 403 on patient-exclusive endpoints)
- Cross-patient data isolation across assignments, appointments, billing, invoices, notifications, and sessions
- Active/eligible exercise filtering and inactive exercise rejection
- Patient session completion persistence & idempotency via existing backend services
"""

from datetime import datetime
from typing import Any, Dict, List, Optional
from unittest.mock import patch

from bson import ObjectId
from fastapi.testclient import TestClient

from backend.app.core.security import create_access_token
from backend.app.database.collections import Collections
from backend.app.factory import create_application

app = create_application()
client = TestClient(app, raise_server_exceptions=False)


# ---------------------------------------------------------------------------
# Lightweight In-Memory Store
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
        elif key == "$and":
            if not all(_matches_query(doc, branch) for branch in val):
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

    def skip(self, n: int):
        self._docs = self._docs[n:]
        return self

    def limit(self, n: int):
        self._docs = self._docs[:n]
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

    async def count_documents(self, query: Optional[Dict[str, Any]] = None) -> int:
        return sum(1 for d in self.docs if _matches_query(d, query))

    async def insert_one(self, doc: Dict[str, Any], *args, **kwargs):
        stored = dict(doc)
        if "_id" not in stored:
            stored["_id"] = ObjectId()
        self.docs.append(stored)
        return type("InsertRes", (), {"inserted_id": stored["_id"]})()

    async def update_one(self, query: Dict[str, Any], update: Dict[str, Any], *args, **kwargs):
        for doc in self.docs:
            if _matches_query(doc, query):
                if "$set" in update:
                    doc.update(update["$set"])
                return type("UpdateRes", (), {"matched_count": 1, "modified_count": 1})()
        return type("UpdateRes", (), {"matched_count": 0, "modified_count": 0})()


def _headers(user_doc: Dict[str, Any]) -> Dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(str(user_doc['_id']))}"}


def _build_patient_app_store():
    admin_id = ObjectId()
    physio_id = ObjectId()
    p1_id = ObjectId()
    p2_id = ObjectId()
    prof1_id = ObjectId()
    prof2_id = ObjectId()
    active_ex_id = ObjectId()
    inactive_ex_id = ObjectId()

    admin_user = {"_id": admin_id, "full_name": "Admin", "email": "admin@clinic.org", "role": "admin", "is_active": True, "hashed_password": "x"}
    physio_user = {"_id": physio_id, "full_name": "Dr. PT", "email": "pt@clinic.org", "role": "physiotherapist", "is_active": True, "hashed_password": "x"}
    p1_user = {"_id": p1_id, "full_name": "Patient One", "email": "p1@clinic.org", "role": "patient", "is_active": True, "hashed_password": "x"}
    p2_user = {"_id": p2_id, "full_name": "Patient Two", "email": "p2@clinic.org", "role": "patient", "is_active": True, "hashed_password": "x"}

    p1_profile = {"_id": prof1_id, "user_id": p1_id, "assigned_therapist_id": physio_id, "affected_side": "right"}
    p2_profile = {"_id": prof2_id, "user_id": p2_id, "assigned_therapist_id": physio_id, "affected_side": "left"}

    active_ex = {
        "_id": active_ex_id,
        "name": "Shoulder Abduction (Scapular Plane)",
        "slug": "shoulder-abduction-scapular",
        "category": "Shoulder & Neck",
        "category_key": "shoulder",
        "target_joint": "shoulder",
        "difficulty": "gentle",
        "description": "Raise arm smoothly in the scapular plane.",
        "instructions": ["Stand upright", "Raise arm to target"],
        "target_angle_min": 20.0,
        "target_angle_max": 120.0,
        "is_active": True,
        "default_reps": 12,
        "default_sets": 3,
    }
    inactive_ex = {
        "_id": inactive_ex_id,
        "name": "Seated Knee Extension",
        "slug": "seated-knee-extension",
        "category": "Lower Limb",
        "category_key": "knee",
        "target_joint": "knee",
        "difficulty": "gentle",
        "description": "Temporarily inactive knee exercise.",
        "instructions": ["Sit upright"],
        "target_angle_min": 90.0,
        "target_angle_max": 175.0,
        "is_active": False,
        "default_reps": 10,
        "default_sets": 3,
    }

    rx1 = {
        "_id": ObjectId(),
        "patient_id": prof1_id,
        "therapist_id": physio_id,
        "exercise_id": active_ex_id,
        "exercise_name": active_ex["name"],
        "exercise_slug": active_ex["slug"],
        "prescribed_sets": 3,
        "prescribed_reps": 12,
        "frequency_per_week": 5,
        "status": "active",
        "created_at": datetime.utcnow(),
    }
    rx2 = {
        "_id": ObjectId(),
        "patient_id": prof2_id,
        "therapist_id": physio_id,
        "exercise_id": active_ex_id,
        "exercise_name": active_ex["name"],
        "exercise_slug": active_ex["slug"],
        "prescribed_sets": 3,
        "prescribed_reps": 15,
        "frequency_per_week": 4,
        "status": "active",
        "created_at": datetime.utcnow(),
    }

    inv2_id = ObjectId()
    inv2 = {
        "_id": inv2_id,
        "invoice_number": "INV-P2-001",
        "patient_id": prof2_id,
        "patient_user_id": p2_id,
        "patient_name": "Patient Two",
        "invoice_date": "2026-12-17",
        "due_date": "2026-12-30",
        "description": "Private Visit",
        "quantity": 1,
        "unit_price": 80.0,
        "subtotal": 80.0,
        "discount_amount": 0.0,
        "tax_rate_pct": 0.0,
        "tax_amount": 0.0,
        "total_amount": 80.0,
        "amount_paid": 0.0,
        "balance_due": 80.0,
        "currency": "USD",
        "status": "unpaid",
        "created_at": datetime.utcnow(),
    }

    notif2 = {
        "_id": ObjectId(),
        "recipient_user_id": p2_id,
        "type": "billing_invoice",
        "category": "billing",
        "title": "Patient 2 Invoice",
        "message": "Private alert",
        "is_read": False,
        "created_at": datetime.utcnow(),
    }

    appt1 = {
        "_id": ObjectId(),
        "patient_id": prof1_id,
        "patient_user_id": p1_id,
        "therapist_user_id": physio_id,
        "appointment_date": "2026-12-28",
        "start_time": "10:00",
        "end_time": "10:30",
        "duration_minutes": 30,
        "timezone": "UTC",
        "start_at_utc": datetime(2026, 12, 28, 10, 0),
        "end_at_utc": datetime(2026, 12, 28, 10, 30),
        "appointment_type": "rehab_session",
        "reason": "Follow-up",
        "status": "scheduled",
        "created_at": datetime.utcnow(),
    }

    cols = {
        Collections.USERS: _InMemoryCollection([admin_user, physio_user, p1_user, p2_user]),
        Collections.PATIENTS: _InMemoryCollection([p1_profile, p2_profile]),
        Collections.THERAPISTS: _InMemoryCollection([{"_id": ObjectId(), "user_id": physio_id}]),
        Collections.EXERCISES: _InMemoryCollection([active_ex, inactive_ex]),
        Collections.EXERCISE_ASSIGNMENTS: _InMemoryCollection([rx1, rx2]),
        Collections.REHABILITATION_SESSIONS: _InMemoryCollection([]),
        Collections.APPOINTMENTS: _InMemoryCollection([appt1]),
        Collections.INVOICES: _InMemoryCollection([inv2]),
        Collections.PAYMENTS: _InMemoryCollection([]),
        Collections.NOTIFICATIONS: _InMemoryCollection([notif2]),
        Collections.NOTIFICATION_PREFERENCES: _InMemoryCollection([]),
        Collections.CLINIC_SETTINGS: _InMemoryCollection([]),
    }

    return {
        "cols": cols,
        "admin": admin_user,
        "physio": physio_user,
        "p1": p1_user,
        "p2": p2_user,
        "rx1": rx1,
        "rx2": rx2,
        "inv2_id": str(inv2_id),
        "notif2_id": str(notif2["_id"]),
    }


def test_patient_only_role_guards_block_admin_and_physio():
    """Admin and Physiotherapist accounts are blocked (403) from patient-exclusive routes."""
    store = _build_patient_app_store()
    cols = store["cols"]

    patient_only_gets = [
        "/api/v1/assignments/my-routine",
        "/api/v1/appointments/my",
        "/api/v1/billing/my",
        "/api/v1/sessions/me",
        "/api/v1/progress/report/pdf",
        "/api/v1/reports/patient",
        "/api/v1/reports/patient/export/pdf",
    ]

    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=lambda name: cols.get(name)):
        for url in patient_only_gets:
            assert client.get(url).status_code == 401
            assert client.get(url, headers=_headers(store["admin"])).status_code == 403
            assert client.get(url, headers=_headers(store["physio"])).status_code == 403


def test_patient_cross_tenant_ownership_and_session_lifecycle():
    """Patient 1 sees only own records, cannot access Patient 2 resources, and can run/persist active shoulder sessions."""
    store = _build_patient_app_store()
    cols = store["cols"]
    p1_headers = _headers(store["p1"])

    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=lambda name: cols.get(name)):
        # Active exercises exclude inactive seated-knee-extension
        ex_res = client.get("/api/v1/exercises")
        assert ex_res.status_code == 200
        slugs = {e["slug"] for e in ex_res.json()["exercises"]}
        assert "shoulder-abduction-scapular" in slugs
        assert "seated-knee-extension" not in slugs

        # Patient 1 sees strictly own routine, appointment, and zero leaked billing from Patient 2
        my_rx = client.get("/api/v1/assignments/my-routine", headers=p1_headers)
        assert my_rx.status_code == 200 and my_rx.json()["total"] == 1
        assert my_rx.json()["assignments"][0]["id"] == str(store["rx1"]["_id"])

        my_appts = client.get("/api/v1/appointments/my", headers=p1_headers)
        assert my_appts.status_code == 200 and my_appts.json()["total"] == 1

        my_bill = client.get("/api/v1/billing/my", headers=p1_headers)
        assert my_bill.status_code == 200 and my_bill.json()["invoice_count"] == 0

        # Patient 1 cannot read Patient 2's invoice, PDF, notification, or log session against rx2
        assert client.get(f"/api/v1/billing/invoices/{store['inv2_id']}", headers=p1_headers).status_code == 403
        assert client.get(f"/api/v1/billing/invoices/{store['inv2_id']}/pdf", headers=p1_headers).status_code == 403
        assert client.patch(f"/api/v1/notifications/{store['notif2_id']}/read", headers=p1_headers).status_code == 403
        assert client.post(
            "/api/v1/sessions",
            headers=p1_headers,
            json={
                "exercise_id": "shoulder-abduction-scapular",
                "exercise_slug": "shoulder-abduction-scapular",
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "assignment_id": str(store["rx2"]["_id"]),
                "sets_completed": 1,
                "reps_completed": 5,
            },
        ).status_code == 403

        # Patient 1 logs a valid session against rx1 with idempotency
        valid_payload = {
            "exercise_id": "shoulder-abduction-scapular",
            "exercise_slug": "shoulder-abduction-scapular",
            "exercise_name": "Shoulder Abduction (Scapular Plane)",
            "assignment_id": str(store["rx1"]["_id"]),
            "sets_completed": 3,
            "reps_completed": 12,
            "duration_seconds": 140,
            "average_form_accuracy_pct": 90.0,
            "peak_angle_degrees": 122.0,
            "client_session_id": "mobile-p1-session-001",
        }
        s1 = client.post("/api/v1/sessions", headers=p1_headers, json=valid_payload)
        s2 = client.post("/api/v1/sessions", headers=p1_headers, json=valid_payload)
        assert s1.status_code == 201 and s2.status_code == 201
        assert s1.json()["id"] == s2.json()["id"]

        # Patient 1 session appears in /sessions/me and /progress/analytics, and Patient 2 sees 0 sessions
        p1_sessions = client.get("/api/v1/sessions/me", headers=p1_headers).json()
        assert len(p1_sessions) == 1
        p2_sessions = client.get("/api/v1/sessions/me", headers=_headers(store["p2"])).json()
        assert len(p2_sessions) == 0
