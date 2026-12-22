"""Phase 26 — Security, Performance & Reliability Audit Regression Tests (PostgreSQL)."""

import time

from fastapi.testclient import TestClient

from backend.app.core.middleware import RateLimiterMiddleware
from backend.app.database.collections import Collections
from backend.app.database.indexes import INDEX_DEFINITIONS
from backend.app.factory import create_application
from backend.app.models.sql_models import (
    InvoiceORM,
    NotificationORM,
    RehabilitationSessionORM,
)
from backend.tests.pg_test_utils import make_auth_headers, use_pg_test_db

app = create_application()
client = TestClient(app, raise_server_exceptions=False)


def test_rate_limiter_evicts_stale_buckets_and_enforces_429():
    mw = RateLimiterMiddleware(app, auth_limit=2, auth_window_seconds=1, general_limit=5, general_window_seconds=1)
    stale_ip = "203.0.113.10"
    mw._auth_buckets[stale_ip] = [time.time() - 120]
    mw._general_buckets[stale_ip] = [time.time() - 120]
    mw._last_evict_ts = time.time() - 120

    limited, _ = mw._is_rate_limited("198.51.100.5", mw._auth_buckets, mw.auth_limit, mw.auth_window)
    assert limited is False
    assert stale_ip not in mw._auth_buckets
    assert stale_ip not in mw._general_buckets

    assert mw._is_rate_limited("198.51.100.5", mw._auth_buckets, mw.auth_limit, mw.auth_window)[0] is False
    blocked, retry_after = mw._is_rate_limited("198.51.100.5", mw._auth_buckets, mw.auth_limit, mw.auth_window)
    assert blocked is True and retry_after >= 1


def test_performance_indexes_cover_session_dedup_and_patient_queries():
    session_idx_names = {idx.name for idx in RehabilitationSessionORM.__table__.indexes}
    assert "uq_sessions_patient_client_session_id" in session_idx_names

    invoice_idx_names = {idx.name for idx in InvoiceORM.__table__.indexes}
    assert "ix_invoices_patient_profile_date" in invoice_idx_names

    notif_idx_names = {idx.name for idx in NotificationORM.__table__.indexes}
    assert "uq_notifications_recipient_event_key" in notif_idx_names

    # Preserve legacy MongoDB rollback index definitions as well
    mongo_sess_idx = {idx.document["name"] for idx in INDEX_DEFINITIONS[Collections.REHABILITATION_SESSIONS]}
    assert "idx_sessions_patient_client_session_id" in mongo_sess_idx


def test_clinician_and_admin_responses_never_expose_hashed_passwords():
    with use_pg_test_db() as db:
        admin = db.seed_user(email="admin@clinic.org", role="admin")
        pt = db.seed_user(email="pt@clinic.org", role="physiotherapist")
        pat = db.seed_user(email="pat@clinic.org", role="patient")
        prof = db.seed_patient(user_id=pat.id, assigned_therapist_user_id=pt.id)

        rev = client.get(f"/api/v1/therapist/patients/{prof.id}/progress", headers=make_auth_headers(pt))
        assert rev.status_code == 200
        assert "hashed_password" not in rev.text
        assert "$2b$" not in rev.text

        roster = client.get("/api/v1/admin/users", headers=make_auth_headers(admin))
        assert roster.status_code == 200
        assert "hashed_password" not in roster.text
        assert "$2b$" not in roster.text


def test_clinic_settings_and_reports_block_unauthorized_roles():
    with use_pg_test_db() as db:
        pat = db.seed_user(email="p@clinic.org", role="patient")
        pt = db.seed_user(email="pt@clinic.org", role="physiotherapist")
        for actor in (pat, pt):
            headers = make_auth_headers(actor)
            assert client.get("/api/v1/clinic/settings", headers=headers).status_code == 403
            assert client.patch("/api/v1/clinic/settings", json={"clinic_name": "Hacked"}, headers=headers).status_code == 403
            assert client.get("/api/v1/reports/admin", headers=headers).status_code == 403
