"""Phase 24 — Notifications & Communication Enhancements Backend Tests.

Covers:
- Multi-role notification center access (Admin, Physiotherapist, Patient)
- Strict recipient isolation & 403 ownership enforcement
- Category filtering (appointments, billing, rehabilitation, progress), unread_only, and 422 validation
- Unread count polling endpoint & mark-all-as-read (preserving history)
- User notification preferences (GET / PUT / PATCH) & delivery suppression without deleting history
- Duplicate notification prevention via event_key idempotency
- Service emitters: prescriptions, invoice updates/voiding, care-team assignment, session completion
"""

import asyncio
from datetime import datetime
from typing import Any, Dict, List, Optional
from unittest.mock import patch

from bson import ObjectId
from fastapi.testclient import TestClient

from backend.app.core.security import create_access_token
from backend.app.database.collections import Collections
from backend.app.factory import create_application
from backend.app.models.notification import NotificationType
from backend.app.schemas.admin import AdminAssignPatientRequest
from backend.app.schemas.assignment import AssignmentCreateRequest, AssignmentUpdateRequest
from backend.app.schemas.billing import InvoiceUpdateRequest, InvoiceVoidRequest
from backend.app.schemas.session import SessionCreateRequest
from backend.app.services import (
    admin_service,
    assignment_service,
    billing_service,
    notification_service,
    session_service,
)

app = create_application()
client = TestClient(app, raise_server_exceptions=False)


# ---------------------------------------------------------------------------
# In-Memory Async Store for Isolated End-to-End API & Service Testing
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

    async def update_many(self, query: Dict[str, Any], update: Dict[str, Any], *args, **kwargs):
        modified = 0
        for doc in self.docs:
            if _matches_query(doc, query):
                if "$set" in update:
                    doc.update(update["$set"])
                modified += 1
        return type("UpdateManyRes", (), {"matched_count": modified, "modified_count": modified})()


def _make_store():
    admin_id = ObjectId()
    physio_id = ObjectId()
    patient_id = ObjectId()
    other_patient_id = ObjectId()
    exercise_id = ObjectId()

    admin_user = {
        "_id": admin_id,
        "full_name": "Clinic Admin",
        "email": "admin@clinic.org",
        "role": "admin",
        "is_active": True,
        "hashed_password": "x",
    }
    physio_user = {
        "_id": physio_id,
        "full_name": "Dr. Physio",
        "email": "physio@clinic.org",
        "role": "physiotherapist",
        "is_active": True,
        "hashed_password": "x",
    }
    patient_user = {
        "_id": patient_id,
        "full_name": "Jane Patient",
        "email": "patient@clinic.org",
        "role": "patient",
        "is_active": True,
        "hashed_password": "x",
    }
    other_patient_user = {
        "_id": other_patient_id,
        "full_name": "Other Patient",
        "email": "other@clinic.org",
        "role": "patient",
        "is_active": True,
        "hashed_password": "x",
    }
    patient_profile = {
        "_id": ObjectId(),
        "user_id": patient_id,
        "assigned_therapist_id": physio_id,
        "injury_condition": "Rotator Cuff",
        "affected_side": "right",
        "protocol_stage": "Phase 1",
    }
    exercise_doc = {
        "_id": exercise_id,
        "name": "Shoulder Abduction (Scapular Plane)",
        "slug": "shoulder-abduction-scapular",
        "target_joint": "shoulder",
        "is_active": True,
    }

    cols = {
        Collections.USERS: _InMemoryCollection([admin_user, physio_user, patient_user, other_patient_user]),
        Collections.PATIENTS: _InMemoryCollection([patient_profile]),
        Collections.THERAPISTS: _InMemoryCollection([{"_id": ObjectId(), "user_id": physio_id}]),
        Collections.EXERCISES: _InMemoryCollection([exercise_doc]),
        Collections.EXERCISE_ASSIGNMENTS: _InMemoryCollection([]),
        Collections.REHABILITATION_SESSIONS: _InMemoryCollection([]),
        Collections.NOTIFICATIONS: _InMemoryCollection([]),
        Collections.NOTIFICATION_PREFERENCES: _InMemoryCollection([]),
        Collections.INVOICES: _InMemoryCollection([]),
        Collections.PAYMENTS: _InMemoryCollection([]),
        Collections.CLINIC_SETTINGS: _InMemoryCollection([]),
    }
    return {
        "cols": cols,
        "admin": admin_user,
        "physio": physio_user,
        "patient": patient_user,
        "other_patient": other_patient_user,
        "patient_profile": patient_profile,
        "exercise": exercise_doc,
    }


def _headers(user: Dict[str, Any]) -> Dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(str(user['_id']))}"}


def _run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_unified_multi_role_notifications_filtering_and_isolation():
    """Admin, Physio, and Patient have isolated notifications, categories, unread counts, and mark-all-read."""
    store = _make_store()
    cols = store["cols"]

    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=lambda name: cols.get(name)):
        # Create notifications across roles & categories
        n_pat_appt = _run(notification_service.create_notification(
            str(store["patient"]["_id"]),
            NotificationType.APPOINTMENT_CREATED,
            "Appt Scheduled",
            "Session booked for tomorrow.",
            action_url="#patient-dashboard",
            event_key="appt:1",
        ))
        n_pat_bill = _run(notification_service.create_notification(
            str(store["patient"]["_id"]),
            NotificationType.BILLING_INVOICE,
            "Invoice Issued",
            "INV-001 ready.",
            action_url="#patient-billing",
            event_key="bill:1",
        ))
        _run(notification_service.create_notification(
            str(store["physio"]["_id"]),
            NotificationType.PATIENT_ASSIGNED,
            "Patient Assigned",
            "Jane Patient added to caseload.",
            action_url="#physio-dashboard",
            event_key="pt:1",
        ))
        _run(notification_service.create_notification(
            str(store["admin"]["_id"]),
            NotificationType.APPOINTMENT_CANCELLED,
            "Appointment Cancelled",
            "Check clinic schedule.",
            action_url="#admin-appointments",
            event_key="adm:1",
        ))

        # Unauthenticated rejected across new endpoints
        assert client.get("/api/v1/notifications/unread-count").status_code == 401
        assert client.patch("/api/v1/notifications/read-all").status_code == 401
        assert client.get("/api/v1/notifications/preferences").status_code == 401

        # Patient sees strictly own notifications + accurate unread count
        pat_res = client.get("/api/v1/notifications", headers=_headers(store["patient"]))
        assert pat_res.status_code == 200
        pat_body = pat_res.json()
        assert pat_body["total"] == 2
        assert pat_body["unread_count"] == 2
        assert pat_body["category_unread_counts"]["appointments"] == 1
        assert pat_body["category_unread_counts"]["billing"] == 1

        # Filter by category
        bill_only = client.get("/api/v1/notifications?category=billing", headers=_headers(store["patient"]))
        assert bill_only.status_code == 200
        assert bill_only.json()["total"] == 1
        assert bill_only.json()["notifications"][0]["category"] == "billing"

        # Invalid category rejected
        bad_cat = client.get("/api/v1/notifications?category=unknown_cat", headers=_headers(store["patient"]))
        assert bad_cat.status_code == 422

        # Other patient cannot read or mark patient's notification
        other_list = client.get("/api/v1/notifications", headers=_headers(store["other_patient"]))
        assert other_list.status_code == 200
        assert other_list.json()["total"] == 0
        forbidden_mark = client.patch(
            f"/api/v1/notifications/{n_pat_appt.id}/read",
            headers=_headers(store["other_patient"]),
        )
        assert forbidden_mark.status_code == 403

        # Physio and Admin each access their own unified feed
        pt_count = client.get("/api/v1/notifications/unread-count", headers=_headers(store["physio"]))
        assert pt_count.status_code == 200 and pt_count.json()["unread_count"] == 1
        adm_count = client.get("/api/v1/notifications/unread-count", headers=_headers(store["admin"]))
        assert adm_count.status_code == 200 and adm_count.json()["unread_count"] == 1

        # Mark only billing category as read for patient; appointment stays unread
        mark_cat = client.patch("/api/v1/notifications/read-all?category=billing", headers=_headers(store["patient"]))
        assert mark_cat.status_code == 200
        assert mark_cat.json()["updated_count"] == 1
        assert mark_cat.json()["unread_count"] == 1

        # History is preserved (not deleted), unread_only returns remaining 1
        unread_only_res = client.get("/api/v1/notifications?unread_only=true", headers=_headers(store["patient"]))
        assert unread_only_res.status_code == 200
        assert unread_only_res.json()["total"] == 1
        assert unread_only_res.json()["notifications"][0]["id"] == n_pat_appt.id

        all_history = client.get("/api/v1/notifications", headers=_headers(store["patient"]))
        assert all_history.json()["total"] == 2
        assert any(n["id"] == n_pat_bill.id and n["is_read"] is True and n["read_at"] is not None for n in all_history.json()["notifications"])


def test_preferences_deduplication_and_history_preservation():
    """Toggling preferences suppresses future category notifications while preserving history and enforcing event_key deduplication."""
    store = _make_store()
    cols = store["cols"]
    pat_uid = str(store["patient"]["_id"])

    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=lambda name: cols.get(name)):
        # Default preferences are all True
        pref_get = client.get("/api/v1/notifications/preferences", headers=_headers(store["patient"]))
        assert pref_get.status_code == 200
        assert pref_get.json()["appointments"] is True
        assert pref_get.json()["billing"] is True
        assert pref_get.json()["rehabilitation"] is True
        assert pref_get.json()["progress"] is True

        # Existing billing notification stored before opt-out
        _run(notification_service.create_notification(
            pat_uid,
            NotificationType.BILLING_INVOICE,
            "Initial Invoice",
            "Existing invoice alert.",
            event_key="inv:initial",
        ))

        # Disable billing alerts
        pref_put = client.put(
            "/api/v1/notifications/preferences",
            headers=_headers(store["patient"]),
            json={"billing": False},
        )
        assert pref_put.status_code == 200
        assert pref_put.json()["billing"] is False
        assert pref_put.json()["appointments"] is True

        # Attempting new billing notification is suppressed
        suppressed = _run(notification_service.create_notification(
            pat_uid,
            NotificationType.BILLING_PAYMENT,
            "Suppressed Payment",
            "Should not be inserted while billing=False.",
            event_key="pay:suppressed",
        ))
        assert suppressed is None

        # Existing billing notification history remains intact + progress alerts still deliver
        prog = _run(notification_service.create_notification(
            pat_uid,
            NotificationType.SESSION_COMPLETED,
            "Workout Done",
            "Progress alert still works.",
            event_key="sess:dedup",
        ))
        assert prog is not None

        # Duplicate event_key does not create a second notification
        prog_dup = _run(notification_service.create_notification(
            pat_uid,
            NotificationType.SESSION_COMPLETED,
            "Workout Done",
            "Duplicate attempt.",
            event_key="sess:dedup",
        ))
        assert prog_dup.id == prog.id
        assert len(cols[Collections.NOTIFICATIONS].docs) == 2


def test_event_emitters_for_rehab_billing_and_progress():
    """Verify notifications are generated cleanly across prescription, assignment, invoice, and session events."""
    store = _make_store()
    cols = store["cols"]
    pat_uid = str(store["patient"]["_id"])
    physio_uid = str(store["physio"]["_id"])

    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=lambda name: cols.get(name)):
        # 1. Prescription create & update notifications
        created_rx = _run(assignment_service.create_prescription(
            physio_uid,
            AssignmentCreateRequest(
                patient_id=str(store["patient_profile"]["_id"]),
                exercise_id=str(store["exercise"]["_id"]),
                prescribed_sets=3,
                prescribed_reps=12,
                frequency_per_week=5,
            ),
        ))
        _run(assignment_service.update_prescription(
            physio_uid,
            created_rx.id,
            AssignmentUpdateRequest(prescribed_reps=15),
        ))

        # 2. Admin patient-therapist assignment notification (patient + therapist)
        _run(admin_service.assign_patient_to_therapist(
            str(store["patient_profile"]["_id"]),
            AdminAssignPatientRequest(therapist_user_id=physio_uid),
        ))

        # 3. Invoice update & void notification
        inv_id = ObjectId()
        cols[Collections.INVOICES].docs.append({
            "_id": inv_id,
            "invoice_number": "INV-2401",
            "patient_id": store["patient_profile"]["_id"],
            "patient_user_id": store["patient"]["_id"],
            "patient_name": "Jane Patient",
            "invoice_date": "2026-12-17",
            "due_date": "2026-12-31",
            "description": "Physio Session",
            "quantity": 1,
            "unit_price": 100.0,
            "subtotal": 100.0,
            "discount_amount": 0.0,
            "tax_rate_pct": 0.0,
            "tax_amount": 0.0,
            "total_amount": 100.0,
            "amount_paid": 0.0,
            "balance_due": 100.0,
            "unit_price_cents": 10000,
            "subtotal_cents": 10000,
            "discount_cents": 0,
            "tax_cents": 0,
            "total_cents": 10000,
            "amount_paid_cents": 0,
            "balance_due_cents": 10000,
            "currency": "USD",
            "status": "unpaid",
            "created_at": datetime.utcnow(),
            "updated_at": datetime.utcnow(),
        })
        _run(billing_service.update_invoice(store["admin"], str(inv_id), InvoiceUpdateRequest(unit_price=120.0)))
        _run(billing_service.void_invoice(store["admin"], str(inv_id), InvoiceVoidRequest(void_reason="Entered in error")))

        # 4. Session completion emits patient + assigned physiotherapist progress notifications
        sess_doc = {
            "_id": ObjectId(),
            "patient_id": pat_uid,
            "exercise_slug": "shoulder-abduction-scapular",
            "exercise_name": "Shoulder Abduction (Scapular Plane)",
            "sets_completed": 3,
            "reps_completed": 12,
            "average_form_accuracy_pct": 85.0,
            "peak_angle_degrees": 110.0,
        }
        _run(session_service._emit_session_notifications(pat_uid, sess_doc))

        types_by_recipient = [
            (str(d["recipient_user_id"]), d["type"], d.get("category"))
            for d in cols[Collections.NOTIFICATIONS].docs
        ]
        assert (pat_uid, NotificationType.PRESCRIPTION_ASSIGNED.value, "rehabilitation") in types_by_recipient
        assert (pat_uid, NotificationType.PRESCRIPTION_UPDATED.value, "rehabilitation") in types_by_recipient
        assert (pat_uid, NotificationType.PATIENT_ASSIGNED.value, "rehabilitation") in types_by_recipient
        assert (physio_uid, NotificationType.PATIENT_ASSIGNED.value, "rehabilitation") in types_by_recipient
        assert (pat_uid, NotificationType.BILLING_INVOICE.value, "billing") in types_by_recipient
        assert (pat_uid, NotificationType.SESSION_COMPLETED.value, "progress") in types_by_recipient
        assert (physio_uid, NotificationType.SESSION_COMPLETED.value, "progress") in types_by_recipient
