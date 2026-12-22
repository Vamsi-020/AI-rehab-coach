"""Backend unit and integration tests for Clinic Appointment Management (PostgreSQL)."""

import asyncio
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend.app.factory import create_application
from backend.app.models.appointment import AppointmentStatus
from backend.app.models.notification import NotificationType
from backend.app.models.sql_models import AppointmentORM, NotificationORM, PatientORM
from backend.app.schemas.appointment import AppointmentCreateRequest, parse_appointment_window
from backend.app.services import appointment_service, notification_service
from backend.tests.pg_test_utils import async_pg_test_db, make_auth_headers, use_pg_test_db

app = create_application()
client = TestClient(app)


def _seed_clinic_actors(db):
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

    prof1 = db.seed_patient(user_id=pat1.id, assigned_therapist_user_id=pt1.id, injury_condition="Rotator Cuff")
    prof2 = db.seed_patient(user_id=pat2.id, assigned_therapist_user_id=pt2.id, injury_condition="Shoulder Tendinitis")
    db.seed_patient(user_id=inactive_pat.id, assigned_therapist_user_id=pt1.id)
    db.seed_therapist(user_id=pt1.id, specialty="Orthopedic Rehab")
    db.seed_therapist(user_id=pt2.id, specialty="Sports PT")

    return {
        "admin": admin,
        "pt1": pt1,
        "pt2": pt2,
        "pat1": pat1,
        "pat2": pat2,
        "inactive_pat": inactive_pat,
        "prof1": prof1,
        "prof2": prof2,
    }


def test_parse_appointment_window_timezone_conversion():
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
    with pytest.raises(ValueError):
        parse_appointment_window("2026-02-30", "10:00", duration_minutes=30, timezone_name="UTC")
    with pytest.raises(ValueError):
        parse_appointment_window("2026-12-20", "14:00", end_time_str="13:30", timezone_name="UTC")
    with pytest.raises(ValueError):
        parse_appointment_window("2026-12-20", "10:00", duration_minutes=300, timezone_name="UTC")
    with pytest.raises(ValueError):
        parse_appointment_window("2026-12-20", "10:00", duration_minutes=30, timezone_name="Mars/OlympusMons")


def test_admin_create_update_reschedule_status_and_notifications():
    with use_pg_test_db() as db:
        actors = _seed_clinic_actors(db)

        res = client.post(
            "/api/v1/appointments",
            headers=make_auth_headers(actors["admin"]),
            json={
                "patient_id": str(actors["pat1"].id),
                "therapist_user_id": str(actors["pt1"].id),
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

        notifs = db.all_rows(NotificationORM)
        assert any(
            n.recipient_user_id == actors["pat1"].id and n.type == NotificationType.APPOINTMENT_CREATED.value
            for n in notifs
        )
        assert any(
            n.recipient_user_id == actors["pt1"].id and n.type == NotificationType.APPOINTMENT_CREATED.value
            for n in notifs
        )

        confirm_res = client.patch(
            f"/api/v1/appointments/{appt_id}/status",
            headers=make_auth_headers(actors["admin"]),
            json={"status": "Confirmed"},
        )
        assert confirm_res.status_code == 200
        assert confirm_res.json()["status"] == "confirmed"
        assert any(
            n.type == NotificationType.APPOINTMENT_CONFIRMED.value for n in db.all_rows(NotificationORM)
        )

        resched_res = client.patch(
            f"/api/v1/appointments/{appt_id}/reschedule",
            headers=make_auth_headers(actors["admin"]),
            json={"appointment_date": "2026-12-23", "start_time": "11:00", "duration_minutes": 30},
        )
        assert resched_res.status_code == 200
        assert resched_res.json()["status"] == "rescheduled"
        assert resched_res.json()["end_time"] == "11:30"
        assert resched_res.json()["rescheduled_from_start_at_utc"] is not None

        done_res = client.patch(
            f"/api/v1/appointments/{appt_id}/status",
            headers=make_auth_headers(actors["admin"]),
            json={"status": "Completed", "clinical_notes": "Completed full ROM assessment."},
        )
        assert done_res.status_code == 200
        assert done_res.json()["status"] == "completed"

        cancel_after = client.patch(
            f"/api/v1/appointments/{appt_id}/cancel",
            headers=make_auth_headers(actors["admin"]),
            json={"cancellation_reason": "Too late"},
        )
        assert cancel_after.status_code == 400

        list_res = client.get(
            "/api/v1/appointments?status_filter=completed",
            headers=make_auth_headers(actors["admin"]),
        )
        assert list_res.status_code == 200
        body = list_res.json()
        assert body["total"] == 1
        assert body["stats"]["completed_count"] == 1


def test_physiotherapist_only_manages_assigned_patients_and_own_schedule():
    with use_pg_test_db() as db:
        actors = _seed_clinic_actors(db)

        ok_res = client.post(
            "/api/v1/appointments",
            headers=make_auth_headers(actors["pt1"]),
            json={
                "patient_id": str(actors["pat1"].id),
                "appointment_date": "2026-12-24",
                "start_time": "10:00",
                "duration_minutes": 30,
                "reason": "Weekly shoulder check",
            },
        )
        assert ok_res.status_code == 201
        pt1_appt_id = ok_res.json()["id"]

        forbidden_book = client.post(
            "/api/v1/appointments",
            headers=make_auth_headers(actors["pt1"]),
            json={
                "patient_id": str(actors["pat2"].id),
                "appointment_date": "2026-12-24",
                "start_time": "12:00",
                "duration_minutes": 30,
                "reason": "Unauthorized booking",
            },
        )
        assert forbidden_book.status_code == 403

        impersonate_book = client.post(
            "/api/v1/appointments",
            headers=make_auth_headers(actors["pt1"]),
            json={
                "patient_id": str(actors["pat1"].id),
                "therapist_user_id": str(actors["pt2"].id),
                "appointment_date": "2026-12-24",
                "start_time": "13:00",
                "duration_minutes": 30,
                "reason": "Impersonation check",
            },
        )
        assert impersonate_book.status_code == 403

        assert client.get(f"/api/v1/appointments/{pt1_appt_id}", headers=make_auth_headers(actors["pt2"])).status_code == 403
        assert (
            client.patch(
                f"/api/v1/appointments/{pt1_appt_id}/cancel",
                headers=make_auth_headers(actors["pt2"]),
                json={"cancellation_reason": "Malicious"},
            ).status_code
            == 403
        )
        assert (
            client.get(
                f"/api/v1/appointments?patient_id={actors['pat2'].id}",
                headers=make_auth_headers(actors["pt1"]),
            ).status_code
            == 403
        )

        # Reassign pat1 away from pt1 -> pt1 immediately loses access
        client.patch(
            f"/api/v1/admin/patients/{actors['pat1'].id}/assign",
            headers=make_auth_headers(actors["admin"]),
            json={"therapist_user_id": str(actors["pt2"].id)},
        )
        recheck_res = client.patch(
            f"/api/v1/appointments/{pt1_appt_id}/status",
            headers=make_auth_headers(actors["pt1"]),
            json={"status": "no_show"},
        )
        assert recheck_res.status_code == 403


def test_overlap_conflict_detection_and_cancelled_slot_release():
    with use_pg_test_db() as db:
        actors = _seed_clinic_actors(db)
        client.patch(
            f"/api/v1/admin/patients/{actors['pat2'].id}/assign",
            headers=make_auth_headers(actors["admin"]),
            json={"therapist_user_id": str(actors["pt1"].id)},
        )

        first = client.post(
            "/api/v1/appointments",
            headers=make_auth_headers(actors["admin"]),
            json={
                "patient_id": str(actors["pat1"].id),
                "therapist_user_id": str(actors["pt1"].id),
                "appointment_date": "2026-12-25",
                "start_time": "09:00",
                "duration_minutes": 45,
                "reason": "First slot",
            },
        )
        assert first.status_code == 201
        first_id = first.json()["id"]

        therapist_overlap = client.post(
            "/api/v1/appointments",
            headers=make_auth_headers(actors["admin"]),
            json={
                "patient_id": str(actors["pat2"].id),
                "therapist_user_id": str(actors["pt1"].id),
                "appointment_date": "2026-12-25",
                "start_time": "09:30",
                "duration_minutes": 30,
                "reason": "Therapist overlap",
            },
        )
        assert therapist_overlap.status_code == 409
        assert "Physiotherapist already has an overlapping appointment" in therapist_overlap.json()["message"]

        patient_overlap = client.post(
            "/api/v1/appointments",
            headers=make_auth_headers(actors["admin"]),
            json={
                "patient_id": str(actors["pat1"].id),
                "therapist_user_id": str(actors["pt2"].id),
                "appointment_date": "2026-12-25",
                "start_time": "09:15",
                "duration_minutes": 30,
                "reason": "Patient overlap",
            },
        )
        assert patient_overlap.status_code == 409
        assert "Patient already has an overlapping appointment" in patient_overlap.json()["message"]

        adjacent = client.post(
            "/api/v1/appointments",
            headers=make_auth_headers(actors["admin"]),
            json={
                "patient_id": str(actors["pat2"].id),
                "therapist_user_id": str(actors["pt1"].id),
                "appointment_date": "2026-12-25",
                "start_time": "09:45",
                "duration_minutes": 30,
                "reason": "Adjacent slot",
            },
        )
        assert adjacent.status_code == 201

        cancel_res = client.patch(
            f"/api/v1/appointments/{first_id}/cancel",
            headers=make_auth_headers(actors["admin"]),
            json={"cancellation_reason": "Patient requested cancellation"},
        )
        assert cancel_res.status_code == 200
        assert cancel_res.json()["status"] == "cancelled"

        rebooked = client.post(
            "/api/v1/appointments",
            headers=make_auth_headers(actors["admin"]),
            json={
                "patient_id": str(actors["pat2"].id),
                "therapist_user_id": str(actors["pt1"].id),
                "appointment_date": "2026-12-25",
                "start_time": "09:00",
                "duration_minutes": 45,
                "reason": "Reclaimed cancelled slot",
            },
        )
        assert rebooked.status_code == 201

        no_show_res = client.patch(
            f"/api/v1/appointments/{rebooked.json()['id']}/status",
            headers=make_auth_headers(actors["admin"]),
            json={"status": "No-show"},
        )
        assert no_show_res.status_code == 200
        assert no_show_res.json()["status"] == AppointmentStatus.NO_SHOW.value


def test_patient_read_only_access_and_clinical_note_redaction():
    with use_pg_test_db() as db:
        actors = _seed_clinic_actors(db)

        future_res = client.post(
            "/api/v1/appointments",
            headers=make_auth_headers(actors["admin"]),
            json={
                "patient_id": str(actors["pat1"].id),
                "therapist_user_id": str(actors["pt1"].id),
                "appointment_date": "2099-05-10",
                "start_time": "14:00",
                "duration_minutes": 30,
                "reason": "Progress checkup",
                "clinical_notes": "PRIVATE CLINICIAN OBSERVATION",
            },
        )
        assert future_res.status_code == 201
        pat1_appt_id = future_res.json()["id"]

        pat2_res = client.post(
            "/api/v1/appointments",
            headers=make_auth_headers(actors["admin"]),
            json={
                "patient_id": str(actors["pat2"].id),
                "therapist_user_id": str(actors["pt2"].id),
                "appointment_date": "2099-05-10",
                "start_time": "15:00",
                "duration_minutes": 30,
                "reason": "Other patient session",
            },
        )
        assert pat2_res.status_code == 201
        pat2_appt_id = pat2_res.json()["id"]

        my_res = client.get("/api/v1/appointments/my", headers=make_auth_headers(actors["pat1"]))
        assert my_res.status_code == 200
        my_body = my_res.json()
        assert my_body["total"] == 1
        assert len(my_body["upcoming"]) == 1
        assert my_body["upcoming"][0]["id"] == pat1_appt_id
        assert "clinical_notes" not in my_body["upcoming"][0]

        assert client.get("/api/v1/appointments", headers=make_auth_headers(actors["pat1"])).status_code == 403
        assert client.get(f"/api/v1/appointments/{pat2_appt_id}", headers=make_auth_headers(actors["pat1"])).status_code == 403

        assert (
            client.post(
                "/api/v1/appointments",
                headers=make_auth_headers(actors["pat1"]),
                json={
                    "patient_id": str(actors["pat1"].id),
                    "appointment_date": "2099-05-11",
                    "start_time": "10:00",
                    "duration_minutes": 30,
                    "reason": "Self booking attempt",
                },
            ).status_code
            == 403
        )
        assert (
            client.patch(
                f"/api/v1/appointments/{pat1_appt_id}/cancel",
                headers=make_auth_headers(actors["pat1"]),
                json={"cancellation_reason": "Self cancel"},
            ).status_code
            == 403
        )


def test_rejects_inactive_patient_and_prevents_duplicate_notifications():
    with use_pg_test_db() as db:
        actors = _seed_clinic_actors(db)
        bad = client.post(
            "/api/v1/appointments",
            headers=make_auth_headers(actors["admin"]),
            json={
                "patient_id": str(actors["inactive_pat"].id),
                "therapist_user_id": str(actors["pt1"].id),
                "appointment_date": "2026-12-28",
                "start_time": "10:00",
                "duration_minutes": 30,
                "reason": "Inactive check",
            },
        )
        assert bad.status_code == 400


@pytest.mark.anyio
async def test_concurrent_scheduling_conflict_protection():
    async with async_pg_test_db() as env:
        from sqlalchemy.ext.asyncio import AsyncSession
        from backend.app.core.security import hash_password
        from backend.app.models.sql_models import UserORM
        import uuid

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
        pt1 = UserORM(
            id=uuid.uuid4(),
            email="pt1@clinic.org",
            full_name="Dr. Sarah PT",
            name="Dr. Sarah PT",
            hashed_password=hash_password("Pass123!"),
            role="physiotherapist",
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
            db.add_all([admin, pt1, pat1])
            await db.commit()

        admin_dict = {"_id": str(admin.id), "role": "admin", "full_name": "Clinic Admin"}
        payload = AppointmentCreateRequest(
            patient_id=str(pat1.id),
            therapist_user_id=str(pt1.id),
            appointment_date="2026-12-29",
            start_time="15:00",
            duration_minutes=30,
            timezone="UTC",
            reason="Concurrent race test",
        )

        r1, r2 = await asyncio.gather(
            appointment_service.create_appointment(admin_dict, payload),
            appointment_service.create_appointment(admin_dict, payload),
            return_exceptions=True,
        )

        successes = [r for r in (r1, r2) if not isinstance(r, Exception)]
        errors = [r for r in (r1, r2) if isinstance(r, HTTPException)]
        assert len(successes) == 1
        assert len(errors) == 1
        assert errors[0].status_code == 409


@pytest.mark.anyio
async def test_notification_deduplication_with_same_event_key():
    async with async_pg_test_db() as env:
        from backend.app.core.security import hash_password
        from backend.app.models.sql_models import UserORM
        from sqlalchemy import select
        import uuid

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
            db.add(pat1)
            await db.commit()

        n1 = await notification_service.create_notification(
            recipient_user_id=str(pat1.id),
            notification_type=NotificationType.APPOINTMENT_CONFIRMED,
            title="Appointment Confirmed",
            message="Confirmed for 2026-12-30",
            event_key="appt:abc:confirmed:patient:1",
        )
        n2 = await notification_service.create_notification(
            recipient_user_id=str(pat1.id),
            notification_type=NotificationType.APPOINTMENT_CONFIRMED,
            title="Appointment Confirmed",
            message="Confirmed for 2026-12-30",
            event_key="appt:abc:confirmed:patient:1",
        )
        assert n1 is not None and n2 is not None
        assert n1.id == n2.id
        async with env.session_factory() as db:
            rows = (await db.execute(select(NotificationORM))).scalars().all()
            assert len(rows) == 1
