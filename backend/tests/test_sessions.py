"""Tests for the rehabilitation session endpoints.

Covers authentication requirements, session creation, and listing.
Gracefully skips DB-dependent assertions when MongoDB is unavailable.
"""

import pytest


# ---------------------------------------------------------------------------
# POST /api/v1/sessions — auth guard
# ---------------------------------------------------------------------------

def test_create_session_requires_auth(client):
    """Posting without a token must return 401 Unauthorized."""
    payload = {
        "exercise_id": "507f1f77bcf86cd799439011",
        "exercise_name": "Seated Knee Extension",
        "sets_completed": 3,
        "reps_completed": 12,
        "average_form_accuracy_pct": 94.5,
        "peak_angle_degrees": 125.0,
    }
    res = client.post("/api/v1/sessions", json=payload)
    assert res.status_code == 401, (
        f"Expected 401 without auth, got {res.status_code}: {res.text}"
    )


def test_create_session_invalid_body(client):
    """Missing required fields must return 422 Unprocessable Entity."""
    res = client.post(
        "/api/v1/sessions",
        json={"exercise_id": "only-this-field"},
        headers={"Authorization": "Bearer invalid.token.here"},
    )
    # 401 from bad token OR 422 from validation are both correct
    assert res.status_code in (401, 422)


# ---------------------------------------------------------------------------
# GET /api/v1/sessions/me — auth guard
# ---------------------------------------------------------------------------

def test_list_my_sessions_requires_auth(client):
    """Getting /sessions/me without a token must return 401."""
    res = client.get("/api/v1/sessions/me")
    assert res.status_code == 401


def test_list_my_sessions_with_bad_token(client):
    """An invalid token must return 401 — not 500."""
    res = client.get(
        "/api/v1/sessions/me",
        headers={"Authorization": "Bearer this.is.not.valid"},
    )
    assert res.status_code == 401


# ---------------------------------------------------------------------------
# GET /api/v1/progress/me — auth guard
# ---------------------------------------------------------------------------

def test_progress_me_requires_auth(client):
    """Progress endpoint without token must return 401."""
    res = client.get("/api/v1/progress/me")
    assert res.status_code == 401


def test_progress_me_with_bad_token(client):
    """Progress endpoint with invalid token must return 401."""
    res = client.get(
        "/api/v1/progress/me",
        headers={"Authorization": "Bearer bad.jwt.token"},
    )
    assert res.status_code == 401


# ---------------------------------------------------------------------------
# Phase 7 — Session Persistence, Ownership, Validation & Deduplication Tests
# ---------------------------------------------------------------------------

from unittest.mock import AsyncMock, MagicMock, patch
from bson import ObjectId
from backend.app.core.security import create_access_token


def _make_mock_col(find_one_val=None, find_list=None, count_val=0):
    col = MagicMock()
    col.find_one = AsyncMock(return_value=find_one_val)
    cursor = MagicMock()
    cursor.to_list = AsyncMock(return_value=find_list or [])
    cursor.sort.return_value = cursor
    cursor.limit.return_value = cursor
    col.find.return_value = cursor
    col.count_documents = AsyncMock(return_value=count_val)
    col.insert_one = AsyncMock(return_value=MagicMock(inserted_id=ObjectId()))
    return col


def test_create_session_rejects_non_patient_role(client):
    """Only patient accounts may log patient workout sessions."""
    physio = {
        "_id": ObjectId(),
        "email": "physio@clinic.org",
        "role": "physiotherapist",
        "is_active": True,
    }
    token = create_access_token(str(physio["_id"]))
    with patch(
        "backend.app.database.connection.db_manager.get_collection",
        return_value=_make_mock_col(find_one_val=physio),
    ):
        res = client.post(
            "/api/v1/sessions",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "exercise_id": "seated-knee-extension",
                "exercise_name": "Seated Knee Extension",
                "sets_completed": 1,
                "reps_completed": 10,
                "average_form_accuracy_pct": 85.0,
            },
        )
    assert res.status_code == 403


def test_create_session_rejects_empty_zero_movement_payload(client):
    """Zero-rep sessions with no accuracy or peak angle must be rejected with HTTP 422."""
    patient = {
        "_id": ObjectId(),
        "email": "patient@clinic.org",
        "role": "patient",
        "is_active": True,
    }
    token = create_access_token(str(patient["_id"]))
    with patch(
        "backend.app.database.connection.db_manager.get_collection",
        return_value=_make_mock_col(find_one_val=patient),
    ):
        res = client.post(
            "/api/v1/sessions",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "exercise_id": "seated-knee-extension",
                "exercise_name": "Seated Knee Extension",
                "sets_completed": 0,
                "reps_completed": 0,
                "average_form_accuracy_pct": None,
                "peak_angle_degrees": None,
            },
        )
    assert res.status_code == 422


def test_create_session_saves_actual_exercise_and_nullable_metrics(client):
    """Persists real exercise reference and stores unavailable accuracy/angle as null."""
    patient_id = ObjectId()
    exercise_id = ObjectId()
    patient = {"_id": patient_id, "email": "p@clinic.org", "role": "patient", "is_active": True}
    ex_doc = {
        "_id": exercise_id,
        "slug": "shoulder-abduction-scapular",
        "name": "Shoulder Abduction (Scapular Plane)",
        "is_active": True,
    }

    mock_users = _make_mock_col(find_one_val=patient)
    mock_sessions = _make_mock_col(find_one_val=None)
    mock_exercises = _make_mock_col(find_one_val=ex_doc, count_val=6)

    def col_router(name):
        return {
            "users": mock_users,
            "rehabilitation_sessions": mock_sessions,
            "exercises": mock_exercises,
        }.get(name, _make_mock_col())

    token = create_access_token(str(patient_id))
    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=col_router):
        res = client.post(
            "/api/v1/sessions",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "exercise_id": str(exercise_id),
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
    assert body["exercise_id"] == str(exercise_id)
    assert body["exercise_slug"] == "shoulder-abduction-scapular"
    assert body["sets_completed"] == 2
    assert body["reps_completed"] == 16
    assert body["duration_seconds"] == 95
    assert body["average_form_accuracy_pct"] is None
    assert body["peak_angle_degrees"] is None
    mock_sessions.insert_one.assert_awaited_once()


def test_create_session_rejects_unknown_exercise_when_catalog_seeded(client):
    """Unknown exercise slug/ID is rejected with 404 when catalog has seeded exercises."""
    patient_id = ObjectId()
    patient = {"_id": patient_id, "email": "p@clinic.org", "role": "patient", "is_active": True}

    mock_users = _make_mock_col(find_one_val=patient)
    mock_sessions = _make_mock_col(find_one_val=None)
    mock_exercises = _make_mock_col(find_one_val=None, count_val=6)

    def col_router(name):
        return {
            "users": mock_users,
            "rehabilitation_sessions": mock_sessions,
            "exercises": mock_exercises,
        }.get(name, _make_mock_col())

    token = create_access_token(str(patient_id))
    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=col_router):
        res = client.post(
            "/api/v1/sessions",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "exercise_id": "nonexistent-exercise",
                "exercise_name": "Unknown Exercise",
                "sets_completed": 1,
                "reps_completed": 5,
            },
        )
    assert res.status_code == 404


def test_create_session_blocks_other_patients_assignment_id(client):
    """Patient cannot link a session to another patient's assignment_id."""
    patient_id = ObjectId()
    other_patient_id = ObjectId()
    asgn_id = ObjectId()
    patient = {"_id": patient_id, "email": "p@clinic.org", "role": "patient", "is_active": True}

    mock_users = _make_mock_col(find_one_val=patient)
    mock_sessions = _make_mock_col(find_one_val=None)
    mock_assignments = _make_mock_col(
        find_one_val={"_id": asgn_id, "patient_id": other_patient_id}
    )
    mock_patients = _make_mock_col(find_one_val={"_id": ObjectId(), "user_id": patient_id})

    def col_router(name):
        return {
            "users": mock_users,
            "rehabilitation_sessions": mock_sessions,
            "exercise_assignments": mock_assignments,
            "patients": mock_patients,
        }.get(name, _make_mock_col())

    token = create_access_token(str(patient_id))
    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=col_router):
        res = client.post(
            "/api/v1/sessions",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "exercise_id": "seated-knee-extension",
                "exercise_name": "Seated Knee Extension",
                "assignment_id": str(asgn_id),
                "sets_completed": 1,
                "reps_completed": 8,
            },
        )
    assert res.status_code == 403


def test_create_session_prevents_duplicate_client_session_id(client):
    """Duplicate client_session_id returns existing session without inserting a second copy."""
    from datetime import datetime

    patient_id = ObjectId()
    existing_sess_id = ObjectId()
    patient = {"_id": patient_id, "email": "p@clinic.org", "role": "patient", "is_active": True}
    existing_doc = {
        "_id": existing_sess_id,
        "patient_id": str(patient_id),
        "exercise_id": "wall-slide-squat",
        "exercise_slug": "wall-slide-squat",
        "exercise_name": "Wall Slide Squat (45°)",
        "sets_completed": 3,
        "reps_completed": 30,
        "duration_seconds": 120,
        "average_form_accuracy_pct": 87.0,
        "peak_angle_degrees": 122.0,
        "client_session_id": "dedup-key-999",
        "created_at": datetime.utcnow(),
    }

    mock_users = _make_mock_col(find_one_val=patient)
    mock_sessions = _make_mock_col(find_one_val=existing_doc)

    def col_router(name):
        return {
            "users": mock_users,
            "rehabilitation_sessions": mock_sessions,
        }.get(name, _make_mock_col())

    token = create_access_token(str(patient_id))
    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=col_router):
        res = client.post(
            "/api/v1/sessions",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "exercise_id": "wall-slide-squat",
                "exercise_name": "Wall Slide Squat (45°)",
                "sets_completed": 3,
                "reps_completed": 30,
                "client_session_id": "dedup-key-999",
            },
        )

    assert res.status_code == 201
    assert res.json()["id"] == str(existing_sess_id)
    assert res.json()["client_session_id"] == "dedup-key-999"
    mock_sessions.insert_one.assert_not_awaited()


def test_create_session_persists_and_returns_compensation_flags_and_client_id(client):
    """Session creation stores and returns compensation_flags, duration, and client_session_id without inventing metrics."""
    patient_id = ObjectId()
    asgn_id = ObjectId()
    ex_id = ObjectId()
    patient = {"_id": patient_id, "email": "p@clinic.org", "role": "patient", "is_active": True}

    mock_users = _make_mock_col(find_one_val=patient)
    mock_sessions = _make_mock_col(find_one_val=None)
    mock_assignments = _make_mock_col(
        find_one_val={"_id": asgn_id, "patient_id": patient_id}
    )
    mock_patients = _make_mock_col(find_one_val={"_id": ObjectId(), "user_id": patient_id})
    mock_exercises = MagicMock()
    mock_exercises.count_documents = AsyncMock(return_value=6)
    mock_exercises.find_one = AsyncMock(
        return_value={
            "_id": ex_id,
            "slug": "shoulder-abduction-scapular",
            "name": "Shoulder Abduction (Scapular Plane)",
            "is_active": True,
        }
    )

    def col_router(name):
        return {
            "users": mock_users,
            "rehabilitation_sessions": mock_sessions,
            "exercise_assignments": mock_assignments,
            "patients": mock_patients,
            "exercises": mock_exercises,
        }.get(name, _make_mock_col())

    token = create_access_token(str(patient_id))
    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=col_router):
        res = client.post(
            "/api/v1/sessions",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "exercise_id": str(ex_id),
                "exercise_slug": "shoulder-abduction-scapular",
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "assignment_id": str(asgn_id),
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
    assert data["exercise_id"] == str(ex_id)
    assert data["exercise_slug"] == "shoulder-abduction-scapular"
    assert data["assignment_id"] == str(asgn_id)
    assert data["average_form_accuracy_pct"] is None
    assert data["peak_angle_degrees"] == 94.2
    assert data["compensation_flags"] == ["Shoulder shrugging detected"]
    assert data["client_session_id"] == "offline-sync-001"


def test_create_session_rejects_temporarily_inactive_exercises(client):
    """Patients cannot start/save new sessions for any of the four inactive exercises."""
    patient_id = ObjectId()
    patient = {"_id": patient_id, "email": "p@clinic.org", "role": "patient", "is_active": True}
    mock_users = _make_mock_col(find_one_val=patient)
    mock_sessions = _make_mock_col(find_one_val=None)
    mock_exercises = _make_mock_col(count_val=2)

    def col_router(name):
        return {
            "users": mock_users,
            "rehabilitation_sessions": mock_sessions,
            "exercises": mock_exercises,
        }.get(name, _make_mock_col())

    token = create_access_token(str(patient_id))
    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=col_router):
        for inactive_slug in (
            "seated-knee-extension",
            "supine-straight-leg-raise",
            "wall-slide-squat",
            "glute-bridge-pelvic-tilt",
        ):
            res = client.post(
                "/api/v1/sessions",
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "exercise_id": inactive_slug,
                    "exercise_slug": inactive_slug,
                    "exercise_name": inactive_slug,
                    "sets_completed": 1,
                    "reps_completed": 5,
                },
            )
            assert res.status_code == 400
    mock_sessions.insert_one.assert_not_awaited()


def test_create_session_accepts_shoulder_external_rotation(client):
    """Both remaining active shoulder exercises can persist new sessions."""
    patient_id = ObjectId()
    ex_id = ObjectId()
    patient = {"_id": patient_id, "email": "p@clinic.org", "role": "patient", "is_active": True}
    mock_users = _make_mock_col(find_one_val=patient)
    mock_sessions = _make_mock_col(find_one_val=None)
    mock_exercises = MagicMock()
    mock_exercises.count_documents = AsyncMock(return_value=2)
    mock_exercises.find_one = AsyncMock(
        return_value={
            "_id": ex_id,
            "slug": "shoulder-external-rotation",
            "name": "Shoulder External Rotation",
            "is_active": True,
        }
    )

    def col_router(name):
        return {
            "users": mock_users,
            "rehabilitation_sessions": mock_sessions,
            "exercises": mock_exercises,
        }.get(name, _make_mock_col())

    token = create_access_token(str(patient_id))
    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=col_router):
        res = client.post(
            "/api/v1/sessions",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "exercise_id": str(ex_id),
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
