"""Phase 26 — Security, Performance & Reliability Audit Regression Tests."""

import asyncio
import time
from unittest.mock import AsyncMock, MagicMock, patch

from bson import ObjectId
from fastapi.testclient import TestClient

from backend.app.core.middleware import RateLimiterMiddleware
from backend.app.core.security import create_access_token
from backend.app.database.collections import Collections
from backend.app.database.indexes import INDEX_DEFINITIONS
from backend.app.factory import create_application
from backend.app.services import assignment_service

app = create_application()
client = TestClient(app, raise_server_exceptions=False)


def test_rate_limiter_evicts_stale_buckets_and_enforces_429():
    """Verify RateLimiterMiddleware bounds memory by evicting expired IP buckets."""
    mw = RateLimiterMiddleware(app, auth_limit=2, auth_window_seconds=1, general_limit=5, general_window_seconds=1)
    stale_ip = "203.0.113.10"
    mw._auth_buckets[stale_ip] = [time.time() - 120]
    mw._general_buckets[stale_ip] = [time.time() - 120]
    mw._last_evict_ts = time.time() - 120

    limited, _ = mw._is_rate_limited("198.51.100.5", mw._auth_buckets, mw.auth_limit, mw.auth_window)
    assert limited is False
    assert stale_ip not in mw._auth_buckets
    assert stale_ip not in mw._general_buckets

    # Second hit allowed, third hit triggers 429
    assert mw._is_rate_limited("198.51.100.5", mw._auth_buckets, mw.auth_limit, mw.auth_window)[0] is False
    blocked, retry_after = mw._is_rate_limited("198.51.100.5", mw._auth_buckets, mw.auth_limit, mw.auth_window)
    assert blocked is True and retry_after >= 1


def test_performance_indexes_cover_session_dedup_and_patient_queries():
    """Verify MongoDB index definitions include Phase 24–26 query optimization indexes."""
    session_idx_names = {idx.document["name"] for idx in INDEX_DEFINITIONS[Collections.REHABILITATION_SESSIONS]}
    assert "idx_sessions_patient_client_session_id" in session_idx_names

    invoice_idx_names = {idx.document["name"] for idx in INDEX_DEFINITIONS[Collections.INVOICES]}
    assert "idx_invoices_patient_profile_date" in invoice_idx_names

    notif_idx_names = {idx.document["name"] for idx in INDEX_DEFINITIONS[Collections.NOTIFICATIONS]}
    assert "idx_notifications_recipient_event_key" in notif_idx_names


def test_assignment_service_projects_out_hashed_password():
    """Verify clinician user lookups exclude hashed_password in MongoDB projections."""
    pt_id = ObjectId()
    pat_uid = ObjectId()

    users_col = MagicMock()
    users_col.find_one = AsyncMock(return_value=None)
    patients_col = MagicMock()
    patients_col.find_one = AsyncMock(return_value=None)
    therapists_col = MagicMock()
    therapists_col.find_one = AsyncMock(return_value=None)

    def _get_col(name):
        if name == Collections.USERS:
            return users_col
        if name == Collections.PATIENTS:
            return patients_col
        if name == Collections.THERAPISTS:
            return therapists_col
        return MagicMock()

    async def _run():
        with patch("backend.app.database.connection.db_manager.get_collection", side_effect=_get_col):
            try:
                await assignment_service._verify_patient_belongs_to_therapist(str(pt_id), str(pat_uid))
            except Exception:
                pass

    asyncio.run(_run())
    users_col.find_one.assert_awaited()
    _, kwargs = users_col.find_one.call_args
    args = users_col.find_one.call_args[0]
    projection = args[1] if len(args) > 1 else kwargs.get("projection")
    assert projection == {"hashed_password": 0}


def test_clinic_settings_and_reports_block_unauthorized_roles():
    """Patients and physiotherapists are blocked from admin clinic/report writes and clinic settings."""
    patient_user = {"_id": ObjectId(), "role": "patient", "is_active": True, "email": "p@clinic.org"}
    physio_user = {"_id": ObjectId(), "role": "physiotherapist", "is_active": True, "email": "pt@clinic.org"}

    for actor in (patient_user, physio_user):
        users_col = MagicMock()
        users_col.find_one = AsyncMock(return_value=actor)
        with patch("backend.app.database.connection.db_manager.get_collection", return_value=users_col):
            headers = {"Authorization": f"Bearer {create_access_token(str(actor['_id']))}"}
            assert client.get("/api/v1/clinic/settings", headers=headers).status_code == 403
            assert client.patch("/api/v1/clinic/settings", json={"clinic_name": "Hacked"}, headers=headers).status_code == 403
            assert client.get("/api/v1/reports/admin", headers=headers).status_code == 403
