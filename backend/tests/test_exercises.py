"""Tests for the exercise catalog endpoints (PostgreSQL)."""

import pytest

from backend.tests.pg_test_utils import use_pg_test_db


def test_list_exercises_returns_200_or_503(client):
    """Endpoint must return 200 (with DB) or 503 (no DB) — never crash."""
    res = client.get("/api/v1/exercises")
    assert res.status_code in (200, 503), f"Unexpected status {res.status_code}: {res.text}"


def test_list_exercises_200_response_shape(client):
    """When DB is initialized, response body must include exercises list and total."""
    with use_pg_test_db() as db:
        db.seed_default_exercises()
        res = client.get("/api/v1/exercises")
    assert res.status_code == 200
    data = res.json()
    assert "exercises" in data
    assert "total" in data
    assert isinstance(data["exercises"], list)
    assert isinstance(data["total"], int)
    assert data["total"] == 2


def test_list_exercises_category_filter(client):
    """Category query param must filter without errors."""
    with use_pg_test_db() as db:
        db.seed_default_exercises()
        res = client.get("/api/v1/exercises?category=shoulder")
    assert res.status_code == 200
    assert res.json()["total"] == 2


def test_get_exercise_by_slug_404_for_unknown(client):
    """Unknown slug must return 404 when DB is available."""
    with use_pg_test_db():
        res = client.get("/api/v1/exercises/does-not-exist-xyz")
    assert res.status_code == 404


def test_get_exercise_by_slug_200_for_active_shoulder_when_seeded(client):
    """Seeded active shoulder slugs return 200."""
    with use_pg_test_db() as db:
        db.seed_default_exercises()
        res = client.get("/api/v1/exercises/shoulder-abduction-scapular")
    assert res.status_code == 200
    data = res.json()
    assert data["slug"] == "shoulder-abduction-scapular"
    assert data["target_joint"] == "shoulder"


def test_inactive_exercises_excluded_from_catalog_and_slug_lookup(client):
    """Temporarily deactivated exercises must not be returned by catalog APIs."""
    with use_pg_test_db() as db:
        db.seed_default_exercises()
        list_res = client.get("/api/v1/exercises")
        assert list_res.status_code == 200
        slugs = sorted(ex["slug"] for ex in list_res.json()["exercises"])
        assert slugs == ["shoulder-abduction-scapular", "shoulder-external-rotation"]

        for inactive_slug in (
            "seated-knee-extension",
            "supine-straight-leg-raise",
            "wall-slide-squat",
            "glute-bridge-pelvic-tilt",
        ):
            detail_res = client.get(f"/api/v1/exercises/{inactive_slug}")
            assert detail_res.status_code == 404
