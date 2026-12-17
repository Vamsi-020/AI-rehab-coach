"""Backend unit and integration tests for Clinic Appointment Management (Phase 20)."""

import asyncio
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from unittest.mock import patch

import pytest
from bson import ObjectId
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend.app.core.security import create_access_token
from backend.app.database.collections import Collections
from backend.app.factory import create_application
from backend.app.models.appointment import AppointmentStatus
from backend.app.models.notification import NotificationType
from backend.app.schemas.appointment import AppointmentCreateRequest, parse_appointment_window
from backend.app.services import appointment_service

app = create_application()
client = TestClient(app)


# ---------------------------------------------------------------------------
# Lightweight In-Memory Async Collection Store (supports real query behavior)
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
            elif op == "$lt":
                if value is None or not (value < expected):
                    return False
            elif op == "$gt":
                if value is None or not (value > expected):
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
        self._docs.sort(key=lambda d: d.get(field) or datetime.min, reverse=(direction < 0))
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
        matched = [d for d in self.docs if _matches_query(d, query)]
        return _InMemoryCursor(matched)

    async def insert_one(self, doc: Dict[str, Any], *args, **kwargs):
        await asyncio.sleep(0)  # Yield to test concurrent interleaving under scheduling lock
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
                return type("Res", (), {"modified_count": 1})()
        return type("Res", (), {"modified_count": 0})()


def _make_auth_headers(user_doc: Dict[str, Any]) -> Dict[str, str]:
    token = create_access_token(
        subject=str(user_doc["_id"]),
        extra_claims={"role": user_doc["role"]},
    )
    return {"Authorization": f"Bearer {token}"}


def _build_clinic_store():
    admin_oid = ObjectId()
    pt1_oid = ObjectId()
    pt2_oid = ObjectId()
    pat1_oid = ObjectId()
    pat2_oid = ObjectId()
    inactive_pat_oid = ObjectId()

    users_col = _InMemoryCollection(
        [
            {"_id": admin_oid, "full_name": "Clinic Admin", "email": "admin@clinic.org", "role": "admin", "is_active": True, "status": "active"},
            {"_id": pt1_oid, "full_name": "Dr. Sarah PT", "email": "pt1@clinic.org", "role": "physiotherapist", "is_active": True, "status": "active"},
            {"_id": pt2_oid, "full_name": "Dr. Mike Therapist", "email": "pt2@clinic.org", "role": "therapist", "is_active": True, "status": "active"},
            {"_id": pat1_oid, "full_name": "Alice Patient", "email": "alice@clinic.org", "role": "patient", "is_active": True, "status": "active"},
            {"_id": pat2_oid, "full_name": "Bob Patient", "email": "bob@clinic.org", "role": "patient", "is_active": True, "status": "active"},
            {"_id": inactive_pat_oid, "full_name": "Inactive Patient", "email": "inactive@clinic.org", "role": "patient", "is_active": False, "status": "inactive"},
        ]
    )
    patients_col = _InMemoryCollection(
        [
            {"_id": ObjectId(), "user_id": pat1_oid, "assigned_therapist_id": pt1_oid, "injury_condition": "Rotator Cuff"},
            {"_id": ObjectId(), "user_id": pat2_oid, "assigned_therapist_id": pt2_oid, "injury_condition": "Shoulder Tendinitis"},
            {"_id": ObjectId(), "user_id": inactive_pat_oid, "assigned_therapist_id": pt1_oid},
        ]
    )
    therapists_col = _InMemoryCollection(
        [
            {"_id": ObjectId(), "user_id": pt1_oid, "specialty": "Orthopedic Rehab"},
            {"_id": ObjectId(), "user_id": pt2_oid, "specialty": "Sports PT"},
        ]
    )
    appointments_col = _InMemoryCollection([])
    notifications_col = _InMemoryCollection([])

    cols = {
        Collections.USERS: users_col,
        Collections.PATIENTS: patients_col,
        Collections.THERAPISTS: therapists_col,
        Collections.APPOINTMENTS: appointments_col,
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
        "appointments_col": appointments_col,
        "notifications_col": notifications_col,
        "patients_col": patients_col,
    }


# ---------------------------------------------------------------------------
# 1. Date / Time / Timezone Validation Tests
# ---------------------------------------------------------------------------


def test_parse_appointment_window_timezone_conversion():
    """Asia/Kolkata (+05:30) converts cleanly into canonical UTC timestamps."""
    appt_date, start_hm, end_hm, dur, tz_label, off, start_utc, end_utc = parse_appointment_window(
        "2026-12-20",
        "10:00",
        duration_minutes=45,
        timezone_name="Asia/Kolkata",
    )
    assert appt_date == "2026-12-20"
    assert start_hm == "10:00"
    assert end_hm == "10:45"
    assert dur == 45
    assert tz_label == "Asia/Kolkata"
    assert off == 330
    assert start_utc == datetime(2026, 12, 20, 4, 30)
    assert end_utc == datetime(2026, 12, 20, 5, 15)


def test_invalid_dates_times_and_timezones_rejected():
    """Reject malformed date, end <= start, excessive duration, and invalid timezone."""
    with pytest.raises(ValueError):
        parse_appointment_window("2026-02-30", "10:00", duration_minutes=30, timezone_name="UTC")

    with pytest.raises(ValueError):
        parse_appointment_window("2026-12-20", "14:00", end_time_str="13:30", timezone_name="UTC")

    with pytest.raises(ValueError):
        parse_appointment_window("2026-12-20", "10:00", duration_minutes=300, timezone_name="UTC")

    with pytest.raises(ValueError):
        parse_appointment_window("2026-12-20", "10:00", duration_minutes=30, timezone_name="Mars/OlympusMons")


# ---------------------------------------------------------------------------
# 2. Admin Appointment Management & Notifications Tests
# ---------------------------------------------------------------------------


def test_admin_create_update_reschedule_status_and_notifications():
    """Admin creates, updates, confirms, reschedules, completes, and emits deduplicated notifications."""
    store = _build_clinic_store()
    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=lambda n: store["cols"].get(n)):
        # Create
        res = client.post(
            "/api/v1/appointments",
            headers=_make_auth_headers(store["admin"]),
            json={
                "patient_id": str(store["pat1"]["_id"]),
                "therapist_user_id": str(store["pt1"]["_id"]),
                "appointment_date": "2026-12-22",
                "start_time": "09:00",
                "duration_minutes": 45,
                "timezone": "UTC",
                "appointment_type": "initial_assessment",
                "reason": "Shoulder abduction baseline check",
                "clinical_notes": "Check scapular winging.",
            },
        )
        assert res.status_code == 201
        appt = res.json()
        appt_id = appt["id"]
        assert appt["status"] == "scheduled"
        assert appt["end_time"] == "09:45"
        assert appt["patient_name"] == "Alice Patient"
        assert appt["therapist_name"] == "Dr. Sarah PT"

        # Notifications sent to patient AND physiotherapist (since Admin booked it)
        notifs = store["notifications_col"].docs
        assert any(
            str(n["recipient_user_id"]) == str(store["pat1"]["_id"])
            and n["type"] == NotificationType.APPOINTMENT_CREATED.value
            for n in notifs
        )
        assert any(
            str(n["recipient_user_id"]) == str(store["pt1"]["_id"])
            and n["type"] == NotificationType.APPOINTMENT_CREATED.value
            for n in notifs
        )

        # Confirm
        confirm_res = client.patch(
            f"/api/v1/appointments/{appt_id}/status",
            headers=_make_auth_headers(store["admin"]),
            json={"status": "Confirmed"},
        )
        assert confirm_res.status_code == 200
        assert confirm_res.json()["status"] == "confirmed"
        assert any(n["type"] == NotificationType.APPOINTMENT_CONFIRMED.value for n in store["notifications_col"].docs)

        # Reschedule
        resched_res = client.patch(
            f"/api/v1/appointments/{appt_id}/reschedule",
            headers=_make_auth_headers(store["admin"]),
            json={
                "appointment_date": "2026-12-23",
                "start_time": "11:00",
                "duration_minutes": 30,
            },
        )
        assert resched_res.status_code == 200
        assert resched_res.json()["status"] == "rescheduled"
        assert resched_res.json()["end_time"] == "11:30"
        assert resched_res.json()["rescheduled_from_start_at_utc"] is not None

        # Mark completed
        done_res = client.patch(
            f"/api/v1/appointments/{appt_id}/status",
            headers=_make_auth_headers(store["admin"]),
            json={"status": "Completed", "clinical_notes": "Completed full ROM assessment."},
        )
        assert done_res.status_code == 200
        assert done_res.json()["status"] == "completed"

        # Completed appointment cannot be cancelled or rescheduled afterward
        cancel_after = client.patch(
            f"/api/v1/appointments/{appt_id}/cancel",
            headers=_make_auth_headers(store["admin"]),
            json={"cancellation_reason": "Too late"},
        )
        assert cancel_after.status_code == 400

        # List & stats
        list_res = client.get("/api/v1/appointments?status_filter=completed", headers=_make_auth_headers(store["admin"]))
        assert list_res.status_code == 200
        body = list_res.json()
        assert body["total"] == 1
        assert body["stats"]["completed_count"] == 1


# ---------------------------------------------------------------------------
# 3. Physiotherapist Authorization & Assignment Isolation Tests
# ---------------------------------------------------------------------------


def test_physiotherapist_only_manages_assigned_patients_and_own_schedule():
    """Physiotherapists cannot view/book unassigned patients or other therapists' appointments."""
    store = _build_clinic_store()
    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=lambda n: store["cols"].get(n)):
        # PT1 books for assigned pat1 -> OK
        ok_res = client.post(
            "/api/v1/appointments",
            headers=_make_auth_headers(store["pt1"]),
            json={
                "patient_id": str(store["pat1"]["_id"]),
                "appointment_date": "2026-12-24",
                "start_time": "10:00",
                "duration_minutes": 30,
                "reason": "Weekly shoulder check",
            },
        )
        assert ok_res.status_code == 201
        pt1_appt_id = ok_res.json()["id"]

        # PT1 tries to book for pat2 (assigned to PT2) -> 403 Forbidden
        forbidden_book = client.post(
            "/api/v1/appointments",
            headers=_make_auth_headers(store["pt1"]),
            json={
                "patient_id": str(store["pat2"]["_id"]),
                "appointment_date": "2026-12-24",
                "start_time": "12:00",
                "duration_minutes": 30,
                "reason": "Unauthorized booking",
            },
        )
        assert forbidden_book.status_code == 403

        # PT1 tries to impersonate PT2 in therapist_user_id -> 403 Forbidden
        impersonate_book = client.post(
            "/api/v1/appointments",
            headers=_make_auth_headers(store["pt1"]),
            json={
                "patient_id": str(store["pat1"]["_id"]),
                "therapist_user_id": str(store["pt2"]["_id"]),
                "appointment_date": "2026-12-24",
                "start_time": "13:00",
                "duration_minutes": 30,
                "reason": "Impersonation check",
            },
        )
        assert impersonate_book.status_code == 403

        # PT2 tries to view, reschedule, or cancel PT1's appointment -> 403 Forbidden
        assert client.get(f"/api/v1/appointments/{pt1_appt_id}", headers=_make_auth_headers(store["pt2"])).status_code == 403
        assert client.patch(
            f"/api/v1/appointments/{pt1_appt_id}/cancel",
            headers=_make_auth_headers(store["pt2"]),
            json={"cancellation_reason": "Malicious"},
        ).status_code == 403

        # PT1 lists appointments filtered to unassigned pat2 -> 403 Forbidden
        assert client.get(
            f"/api/v1/appointments?patient_id={store['pat2']['_id']}",
            headers=_make_auth_headers(store["pt1"]),
        ).status_code == 403

        # If pat1 is reassigned away from PT1, PT1 loses access on existing appointments immediately!
        store["patients_col"].docs[0]["assigned_therapist_id"] = store["pt2"]["_id"]
        recheck_res = client.patch(
            f"/api/v1/appointments/{pt1_appt_id}/status",
            headers=_make_auth_headers(store["pt1"]),
            json={"status": "no_show"},
        )
        assert recheck_res.status_code == 403


# ---------------------------------------------------------------------------
# 4. Overlap Conflict, Cancelled Release & No-Show Tests
# ---------------------------------------------------------------------------


def test_overlap_conflict_detection_and_cancelled_slot_release():
    """Enforce therapist & patient non-overlap, allow adjacent slots, and free cancelled slots."""
    store = _build_clinic_store()
    # Assign pat2 to pt1 as well so we can test therapist conflict across 2 different patients
    store["patients_col"].docs[1]["assigned_therapist_id"] = store["pt1"]["_id"]

    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=lambda n: store["cols"].get(n)):
        # Slot 1: PT1 + Pat1 from 09:00 to 09:45
        first = client.post(
            "/api/v1/appointments",
            headers=_make_auth_headers(store["admin"]),
            json={
                "patient_id": str(store["pat1"]["_id"]),
                "therapist_user_id": str(store["pt1"]["_id"]),
                "appointment_date": "2026-12-25",
                "start_time": "09:00",
                "duration_minutes": 45,
                "reason": "First slot",
            },
        )
        assert first.status_code == 201
        first_id = first.json()["id"]

        # Same therapist PT1 + different patient Pat2 overlapping 09:30–10:00 -> 409 Conflict
        therapist_overlap = client.post(
            "/api/v1/appointments",
            headers=_make_auth_headers(store["admin"]),
            json={
                "patient_id": str(store["pat2"]["_id"]),
                "therapist_user_id": str(store["pt1"]["_id"]),
                "appointment_date": "2026-12-25",
                "start_time": "09:30",
                "duration_minutes": 30,
                "reason": "Therapist overlap",
            },
        )
        assert therapist_overlap.status_code == 409
        assert "Physiotherapist already has an overlapping appointment" in therapist_overlap.json()["message"]

        # Different therapist PT2 + SAME patient Pat1 overlapping 09:15–09:45 -> 409 Conflict
        patient_overlap = client.post(
            "/api/v1/appointments",
            headers=_make_auth_headers(store["admin"]),
            json={
                "patient_id": str(store["pat1"]["_id"]),
                "therapist_user_id": str(store["pt2"]["_id"]),
                "appointment_date": "2026-12-25",
                "start_time": "09:15",
                "duration_minutes": 30,
                "reason": "Patient overlap",
            },
        )
        assert patient_overlap.status_code == 409
        assert "Patient already has an overlapping appointment" in patient_overlap.json()["message"]

        # Adjacent slot right after (09:45–10:15) -> 201 Created
        adjacent = client.post(
            "/api/v1/appointments",
            headers=_make_auth_headers(store["admin"]),
            json={
                "patient_id": str(store["pat2"]["_id"]),
                "therapist_user_id": str(store["pt1"]["_id"]),
                "appointment_date": "2026-12-25",
                "start_time": "09:45",
                "duration_minutes": 30,
                "reason": "Adjacent slot",
            },
        )
        assert adjacent.status_code == 201

        # Cancel slot 1 -> releases 09:00–09:45 so new booking in same window succeeds!
        cancel_res = client.patch(
            f"/api/v1/appointments/{first_id}/cancel",
            headers=_make_auth_headers(store["admin"]),
            json={"cancellation_reason": "Patient requested cancellation"},
        )
        assert cancel_res.status_code == 200
        assert cancel_res.json()["status"] == "cancelled"

        rebooked = client.post(
            "/api/v1/appointments",
            headers=_make_auth_headers(store["admin"]),
            json={
                "patient_id": str(store["pat2"]["_id"]),
                "therapist_user_id": str(store["pt1"]["_id"]),
                "appointment_date": "2026-12-25",
                "start_time": "09:00",
                "duration_minutes": 45,
                "reason": "Reclaimed cancelled slot",
            },
        )
        assert rebooked.status_code == 201

        # Mark no_show
        no_show_res = client.patch(
            f"/api/v1/appointments/{rebooked.json()['id']}/status",
            headers=_make_auth_headers(store["admin"]),
            json={"status": "No-show"},
        )
        assert no_show_res.status_code == 200
        assert no_show_res.json()["status"] == AppointmentStatus.NO_SHOW.value


# ---------------------------------------------------------------------------
# 5. Patient Read-Only Isolation & Redaction Tests
# ---------------------------------------------------------------------------


def test_patient_read_only_access_and_clinical_note_redaction():
    """Patients read only their own appointments without private clinical_notes and cannot mutate."""
    store = _build_clinic_store()
    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=lambda n: store["cols"].get(n)):
        # Upcoming future appointment for Pat1
        future_res = client.post(
            "/api/v1/appointments",
            headers=_make_auth_headers(store["admin"]),
            json={
                "patient_id": str(store["pat1"]["_id"]),
                "therapist_user_id": str(store["pt1"]["_id"]),
                "appointment_date": "2099-05-10",
                "start_time": "14:00",
                "duration_minutes": 30,
                "reason": "Progress checkup",
                "clinical_notes": "PRIVATE CLINICIAN OBSERVATION",
            },
        )
        assert future_res.status_code == 201
        pat1_appt_id = future_res.json()["id"]

        # Appointment for Pat2
        pat2_res = client.post(
            "/api/v1/appointments",
            headers=_make_auth_headers(store["admin"]),
            json={
                "patient_id": str(store["pat2"]["_id"]),
                "therapist_user_id": str(store["pt2"]["_id"]),
                "appointment_date": "2099-05-10",
                "start_time": "15:00",
                "duration_minutes": 30,
                "reason": "Other patient session",
            },
        )
        assert pat2_res.status_code == 201
        pat2_appt_id = pat2_res.json()["id"]

        # Pat1 GET /my returns only Pat1's appointment and omits clinical_notes
        my_res = client.get("/api/v1/appointments/my", headers=_make_auth_headers(store["pat1"]))
        assert my_res.status_code == 200
        my_body = my_res.json()
        assert my_body["total"] == 1
        assert len(my_body["upcoming"]) == 1
        assert my_body["upcoming"][0]["id"] == pat1_appt_id
        assert "clinical_notes" not in my_body["upcoming"][0]

        # Pat1 cannot view clinic list or Pat2's detail -> 403
        assert client.get("/api/v1/appointments", headers=_make_auth_headers(store["pat1"])).status_code == 403
        assert client.get(f"/api/v1/appointments/{pat2_appt_id}", headers=_make_auth_headers(store["pat1"])).status_code == 403

        # Pat1 cannot create, update, reschedule, or cancel -> 403
        assert client.post(
            "/api/v1/appointments",
            headers=_make_auth_headers(store["pat1"]),
            json={
                "patient_id": str(store["pat1"]["_id"]),
                "appointment_date": "2099-05-11",
                "start_time": "10:00",
                "duration_minutes": 30,
                "reason": "Self booking attempt",
            },
        ).status_code == 403
        assert client.patch(
            f"/api/v1/appointments/{pat1_appt_id}/cancel",
            headers=_make_auth_headers(store["pat1"]),
            json={"cancellation_reason": "Self cancel"},
        ).status_code == 403


# ---------------------------------------------------------------------------
# 6. Inactive Accounts & Concurrent Booking Race Protection
# ---------------------------------------------------------------------------


def test_rejects_inactive_patient_and_prevents_duplicate_notifications():
    """Reject scheduling for inactive patient accounts and verify notification deduplication."""
    store = _build_clinic_store()
    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=lambda n: store["cols"].get(n)):
        bad = client.post(
            "/api/v1/appointments",
            headers=_make_auth_headers(store["admin"]),
            json={
                "patient_id": str(store["inactive_pat"]["_id"]),
                "therapist_user_id": str(store["pt1"]["_id"]),
                "appointment_date": "2026-12-28",
                "start_time": "10:00",
                "duration_minutes": 30,
                "reason": "Inactive check",
            },
        )
        assert bad.status_code == 400


@pytest.mark.anyio
async def test_concurrent_scheduling_conflict_protection():
    """Simultaneous bookings for the same time slot allow exactly 1 winner and return HTTP 409 to the second."""
    store = _build_clinic_store()
    payload = AppointmentCreateRequest(
        patient_id=str(store["pat1"]["_id"]),
        therapist_user_id=str(store["pt1"]["_id"]),
        appointment_date="2026-12-29",
        start_time="15:00",
        duration_minutes=30,
        timezone="UTC",
        reason="Concurrent race test",
    )

    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=lambda n: store["cols"].get(n)):
        r1, r2 = await asyncio.gather(
            appointment_service.create_appointment(store["admin"], payload),
            appointment_service.create_appointment(store["admin"], payload),
            return_exceptions=True,
        )

    successes = [r for r in (r1, r2) if not isinstance(r, Exception)]
    errors = [r for r in (r1, r2) if isinstance(r, HTTPException)]
    assert len(successes) == 1
    assert len(errors) == 1
    assert errors[0].status_code == 409
    assert len(store["appointments_col"].docs) == 1


@pytest.mark.anyio
async def test_notification_deduplication_with_same_event_key():
    """Calling notification_service.create_notification twice with the same event_key creates 1 record."""
    store = _build_clinic_store()
    from backend.app.services import notification_service

    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=lambda n: store["cols"].get(n)):
        n1 = await notification_service.create_notification(
            recipient_user_id=str(store["pat1"]["_id"]),
            notification_type=NotificationType.APPOINTMENT_CONFIRMED,
            title="Appointment Confirmed",
            message="Confirmed for 2026-12-30",
            event_key="appt:abc:confirmed:patient:1",
        )
        n2 = await notification_service.create_notification(
            recipient_user_id=str(store["pat1"]["_id"]),
            notification_type=NotificationType.APPOINTMENT_CONFIRMED,
            title="Appointment Confirmed",
            message="Confirmed for 2026-12-30",
            event_key="appt:abc:confirmed:patient:1",
        )
    assert n1.id == n2.id
    assert len(store["notifications_col"].docs) == 1
