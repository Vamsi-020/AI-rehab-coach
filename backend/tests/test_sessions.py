"""Tests for the rehabilitation session endpoints (PostgreSQL)."""

import uuid

from backend.tests.pg_test_utils import make_auth_headers, use_pg_test_db


def test_create_session_requires_auth(client):
    payload = {
        "exercise_id": str(uuid.uuid4()),
        "exercise_name": "Shoulder Abduction (Scapular Plane)",
        "sets_completed": 3,
        "reps_completed": 12,
        "average_form_accuracy_pct": 94.5,
        "peak_angle_degrees": 125.0,
    }
    res = client.post("/api/v1/sessions", json=payload)
    assert res.status_code == 401


def test_create_session_invalid_body(client):
    res = client.post(
        "/api/v1/sessions",
        json={"exercise_id": "only-this-field"},
        headers={"Authorization": "Bearer invalid.token.here"},
    )
    assert res.status_code in (401, 422)


def test_list_my_sessions_requires_auth(client):
    assert client.get("/api/v1/sessions/me").status_code == 401


def test_list_my_sessions_with_bad_token(client):
    res = client.get("/api/v1/sessions/me", headers={"Authorization": "Bearer this.is.not.valid"})
    assert res.status_code == 401


def test_progress_me_requires_auth(client):
    assert client.get("/api/v1/progress/me").status_code == 401


def test_progress_me_with_bad_token(client):
    res = client.get("/api/v1/progress/me", headers={"Authorization": "Bearer bad.jwt.token"})
    assert res.status_code == 401


def test_create_session_rejects_non_patient_role(client):
    with use_pg_test_db() as db:
        physio = db.seed_user(email="physio@clinic.org", role="physiotherapist")
        res = client.post(
            "/api/v1/sessions",
            headers=make_auth_headers(physio),
            json={
                "exercise_id": "shoulder-abduction-scapular",
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "sets_completed": 1,
                "reps_completed": 10,
                "average_form_accuracy_pct": 85.0,
            },
        )
    assert res.status_code == 403


def test_create_session_rejects_empty_zero_movement_payload(client):
    with use_pg_test_db() as db:
        patient = db.seed_user(email="patient@clinic.org", role="patient")
        res = client.post(
            "/api/v1/sessions",
            headers=make_auth_headers(patient),
            json={
                "exercise_id": "shoulder-abduction-scapular",
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "sets_completed": 0,
                "reps_completed": 0,
                "average_form_accuracy_pct": None,
                "peak_angle_degrees": None,
            },
        )
    assert res.status_code == 422


def test_create_session_saves_actual_exercise_and_nullable_metrics(client):
    with use_pg_test_db() as db:
        patient = db.seed_user(email="p@clinic.org", role="patient")
        exercises = db.seed_default_exercises()
        ex = next(e for e in exercises if e.slug == "shoulder-abduction-scapular")

        res = client.post(
            "/api/v1/sessions",
            headers=make_auth_headers(patient),
            json={
                "exercise_id": str(ex.id),
                "exercise_slug": "shoulder-abduction-scapular",
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "sets_completed": 2,
                "reps_completed": 16,
                "duration_seconds": 95,
                "average_form_accuracy_pct": None,
                "peak_angle_degrees": None,
                "client_session_id": "unique-client-id-123",
            },
        )

    assert res.status_code == 201
    body = res.json()
    assert body["exercise_id"] == str(ex.id)
    assert body["exercise_slug"] == "shoulder-abduction-scapular"
    assert body["sets_completed"] == 2
    assert body["reps_completed"] == 16
    assert body["duration_seconds"] == 95
    assert body["average_form_accuracy_pct"] is None
    assert body["peak_angle_degrees"] is None


def test_create_session_rejects_unknown_exercise_when_catalog_seeded(client):
    with use_pg_test_db() as db:
        patient = db.seed_user(email="p@clinic.org", role="patient")
        db.seed_default_exercises()

        res = client.post(
            "/api/v1/sessions",
            headers=make_auth_headers(patient),
            json={
                "exercise_id": "nonexistent-exercise",
                "exercise_name": "Unknown Exercise",
                "sets_completed": 1,
                "reps_completed": 5,
            },
        )
    assert res.status_code == 404


def test_create_session_blocks_other_patients_assignment_id(client):
    with use_pg_test_db() as db:
        patient = db.seed_user(email="p1@clinic.org", role="patient")
        other_patient = db.seed_user(email="p2@clinic.org", role="patient")
        pt = db.seed_user(email="pt@clinic.org", role="physiotherapist")
        ex = db.seed_exercise(slug="shoulder-abduction-scapular", name="Shoulder Abduction (Scapular Plane)")
        other_asgn = db.seed_assignment(
            patient_user_id=other_patient.id,
            therapist_user_id=pt.id,
            exercise_id=ex.id,
        )

        res = client.post(
            "/api/v1/sessions",
            headers=make_auth_headers(patient),
            json={
                "exercise_id": str(ex.id),
                "exercise_name": ex.name,
                "assignment_id": str(other_asgn.id),
                "sets_completed": 1,
                "reps_completed": 8,
            },
        )
    assert res.status_code == 403


def test_create_session_prevents_duplicate_client_session_id(client):
    with use_pg_test_db() as db:
        patient = db.seed_user(email="p@clinic.org", role="patient")
        ex = db.seed_exercise(slug="shoulder-abduction-scapular", name="Shoulder Abduction (Scapular Plane)")
        existing = db.seed_session(
            patient_user_id=patient.id,
            exercise_id=ex.id,
            exercise_slug=ex.slug,
            exercise_name=ex.name,
            sets_completed=3,
            reps_completed=30,
            client_session_id="dedup-key-999",
        )

        res = client.post(
            "/api/v1/sessions",
            headers=make_auth_headers(patient),
            json={
                "exercise_id": str(ex.id),
                "exercise_slug": ex.slug,
                "exercise_name": ex.name,
                "sets_completed": 3,
                "reps_completed": 30,
                "client_session_id": "dedup-key-999",
            },
        )

    assert res.status_code == 201
    assert res.json()["id"] == str(existing.id)
    assert res.json()["client_session_id"] == "dedup-key-999"


def test_create_session_persists_and_returns_compensation_flags_and_client_id(client):
    with use_pg_test_db() as db:
        patient = db.seed_user(email="p@clinic.org", role="patient")
        pt = db.seed_user(email="pt@clinic.org", role="physiotherapist")
        ex = db.seed_exercise(slug="shoulder-abduction-scapular", name="Shoulder Abduction (Scapular Plane)")
        asgn = db.seed_assignment(
            patient_user_id=patient.id,
            therapist_user_id=pt.id,
            exercise_id=ex.id,
        )

        res = client.post(
            "/api/v1/sessions",
            headers=make_auth_headers(patient),
            json={
                "exercise_id": str(ex.id),
                "exercise_slug": "shoulder-abduction-scapular",
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "assignment_id": str(asgn.id),
                "sets_completed": 3,
                "reps_completed": 36,
                "duration_seconds": 185,
                "average_form_accuracy_pct": None,
                "peak_angle_degrees": 94.2,
                "compensation_flags": ["Shoulder shrugging detected"],
                "client_session_id": "offline-sync-001",
            },
        )

    assert res.status_code == 201
    data = res.json()
    assert data["exercise_id"] == str(ex.id)
    assert data["exercise_slug"] == "shoulder-abduction-scapular"
    assert data["assignment_id"] == str(asgn.id)
    assert data["average_form_accuracy_pct"] is None
    assert data["peak_angle_degrees"] == 94.2
    assert data["compensation_flags"] == ["Shoulder shrugging detected"]
    assert data["client_session_id"] == "offline-sync-001"


def test_create_session_rejects_temporarily_inactive_exercises(client):
    with use_pg_test_db() as db:
        patient = db.seed_user(email="p@clinic.org", role="patient")
        db.seed_default_exercises()
        headers = make_auth_headers(patient)

        for inactive_slug in (
            "seated-knee-extension",
            "supine-straight-leg-raise",
            "wall-slide-squat",
            "glute-bridge-pelvic-tilt",
        ):
            res = client.post(
                "/api/v1/sessions",
                headers=headers,
                json={
                    "exercise_id": inactive_slug,
                    "exercise_slug": inactive_slug,
                    "exercise_name": inactive_slug,
                    "sets_completed": 1,
                    "reps_completed": 5,
                },
            )
            assert res.status_code == 400


def test_create_session_accepts_shoulder_external_rotation(client):
    with use_pg_test_db() as db:
        patient = db.seed_user(email="p@clinic.org", role="patient")
        exercises = db.seed_default_exercises()
        ext_rot = next(e for e in exercises if e.slug == "shoulder-external-rotation")

        res = client.post(
            "/api/v1/sessions",
            headers=make_auth_headers(patient),
            json={
                "exercise_id": str(ext_rot.id),
                "exercise_slug": "shoulder-external-rotation",
                "exercise_name": "Shoulder External Rotation",
                "sets_completed": 2,
                "reps_completed": 12,
                "duration_seconds": 80,
                "average_form_accuracy_pct": 93.0,
                "peak_angle_degrees": 131.5,
                "client_session_id": "active-ext-rot-001",
            },
        )
    assert res.status_code == 201
    assert res.json()["exercise_slug"] == "shoulder-external-rotation"
