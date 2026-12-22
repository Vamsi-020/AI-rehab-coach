"""Tests for Phase I Supabase DB role hardening, 14-table RLS policies, JWT/pool isolation, and Auth flows."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, inspect

from backend.app.core.dependencies import get_current_user
from backend.app.database.pg_connection import (
    apply_pg_rls_session_context,
    db_request_context,
    get_db_request_context,
    sanitize_postgres_error,
)
from backend.app.factory import create_application
from backend.app.models.sql_models import SQL_MODELS
from backend.tests.pg_test_utils import make_auth_headers, use_pg_test_db

_REPO_ROOT = Path(__file__).resolve().parents[2]
_ALEMBIC_INI = _REPO_ROOT / "backend" / "alembic.ini"
_MIGRATION_0003 = _REPO_ROOT / "backend" / "alembic" / "versions" / "0003_runtime_role_and_rls_policies.py"
_MIGRATION_0005 = _REPO_ROOT / "backend" / "alembic" / "versions" / "0005_patient_approval_workflow.py"

app = create_application()
client = TestClient(app, raise_server_exceptions=False)


def _make_alembic_config(sqlite_path: Path) -> Config:
    cfg = Config(str(_ALEMBIC_INI))
    db_url = f"sqlite:///{sqlite_path.as_posix()}"
    cfg.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))
    return cfg


def test_migration_0003_covers_all_14_tables_role_security_and_alembic_lockdown():
    sql_src = _MIGRATION_0003.read_text(encoding="utf-8")

    # 1. Runtime role privileges strictly least-privilege with NOBYPASSRLS and no hardcoded password
    assert "CREATE ROLE rehab_app_user" in sql_src
    assert "NOSUPERUSER" in sql_src
    assert "NOCREATEDB" in sql_src
    assert "NOCREATEROLE" in sql_src
    assert "NOINHERIT" in sql_src
    assert "NOBYPASSRLS" in sql_src
    assert "PASSWORD '" not in sql_src

    # 2. Runtime role cannot access or modify alembic_version; sequences granted safely
    assert 'REVOKE ALL ON TABLE public."alembic_version" FROM PUBLIC, rehab_app_user' in sql_src
    assert "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO rehab_app_user" in sql_src

    # 3. Private schema & narrowed SECURITY DEFINER auth/notification functions
    assert "CREATE SCHEMA IF NOT EXISTS app_private" in sql_src
    assert "GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA app_private TO rehab_app_user" in sql_src
    assert "SET search_path = public, pg_temp" in sql_src
    assert "app_private.is_own_assignment" in sql_src
    assert "app_private.create_notification_scoped" in sql_src
    assert sql_src.count("#variable_conflict use_column") == 2

    # Tight least-privilege checks: no self-update escalation on users/patients or tampering on sessions
    assert "CREATE POLICY users_update_policy ON public.users\n        FOR UPDATE TO rehab_app_user\n        USING (app_private.is_admin())" in sql_src
    assert "CREATE POLICY patients_insert_policy ON public.patients\n        FOR INSERT TO rehab_app_user\n        WITH CHECK (app_private.is_admin());" in sql_src
    assert "CREATE POLICY sessions_update_policy ON public.rehabilitation_sessions\n        FOR UPDATE TO rehab_app_user\n        USING (app_private.is_admin())" in sql_src

    # get_jwt_user_profile and register_patient_account must never return hashed_password
    jwt_fn_block = sql_src.split("app_private.get_jwt_user_profile")[1].split("app_private.register_patient_account")[0]
    reg_fn_block = sql_src.split("app_private.register_patient_account")[1].split("REVOKE ALL ON ALL FUNCTIONS")[0]
    assert "hashed_password" not in jwt_fn_block
    assert "u.hashed_password" not in reg_fn_block
    assert "'patient'" in reg_fn_block

    # 4. Every single one of the 14 ORM tables has SELECT, INSERT, UPDATE, DELETE RLS policies
    table_names = [m.__tablename__ for m in SQL_MODELS]
    assert len(table_names) == 14
    policy_prefixes = {
        "users": "users",
        "patients": "patients",
        "therapists": "therapists",
        "exercises": "exercises",
        "exercise_assignments": "assignments",
        "rehabilitation_sessions": "sessions",
        "progress_records": "progress",
        "notifications": "notifications",
        "notification_preferences": "notif_prefs",
        "appointments": "appointments",
        "invoices": "invoices",
        "invoice_line_items": "invoice_items",
        "payments": "payments",
        "clinic_settings": "clinic_settings",
    }
    for tbl in table_names:
        assert f'"{tbl}"' in sql_src
        pref = policy_prefixes[tbl]
        for op_name in ("select", "insert", "update", "delete"):
            assert f"CREATE POLICY {pref}_{op_name}_policy ON public.{tbl}" in sql_src


def test_alembic_0003_sqlite_upgrade_downgrade_safe(tmp_path):
    db_file = tmp_path / "phase_i_0003.db"
    cfg = _make_alembic_config(db_file)
    command.upgrade(cfg, "head")
    command.check(cfg)

    eng = create_engine(f"sqlite:///{db_file.as_posix()}")
    tables = set(inspect(eng).get_table_names())
    assert {m.__tablename__ for m in SQL_MODELS}.issubset(tables)
    eng.dispose()

    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


@pytest.mark.anyio
async def test_transaction_local_rls_context_and_pool_isolation():
    # Base context starts completely empty
    assert get_db_request_context() == (None, None, None)

    executed = []

    class _FakePgSession:
        def get_bind(self):
            return SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))

        async def execute(self, stmt, params=None):
            executed.append((str(stmt), dict(params or {})))

    async def _worker(uid: str, role: str):
        with db_request_context(user_id=uid, user_role=role):
            await asyncio.sleep(0.01)
            await apply_pg_rls_session_context(_FakePgSession())
            return get_db_request_context()

    results = await asyncio.gather(
        _worker("11111111-1111-1111-1111-111111111111", "patient"),
        _worker("22222222-2222-2222-2222-222222222222", "physiotherapist"),
        _worker("33333333-3333-3333-3333-333333333333", "admin"),
    )

    assert results == [
        ("11111111-1111-1111-1111-111111111111", "patient", None),
        ("22222222-2222-2222-2222-222222222222", "physiotherapist", None),
        ("33333333-3333-3333-3333-333333333333", "admin", None),
    ]
    # Context resets cleanly after workers finish
    assert get_db_request_context() == (None, None, None)

    # Verify PostgreSQL set_config uses is_local=true (third arg true) for pooler safety
    assert len(executed) == 3
    for sql_text, params in executed:
        assert "set_config('app.user_id', :uid, true)" in sql_text
        assert "set_config('app.user_role', :role, true)" in sql_text
        assert "set_config('app.auth_stage', :stage, true)" in sql_text
        assert params["uid"] in {
            "11111111-1111-1111-1111-111111111111",
            "22222222-2222-2222-2222-222222222222",
            "33333333-3333-3333-3333-333333333333",
        }


def test_untrusted_headers_cannot_spoof_rls_context_and_jwt_resets_per_request():
    with use_pg_test_db() as db:
        admin = db.seed_user(email="adm@clinic.org", role="admin")
        pt1 = db.seed_user(email="pt1@clinic.org", role="physiotherapist")
        pt2 = db.seed_user(email="pt2@clinic.org", role="physiotherapist")
        p1 = db.seed_user(email="p1@clinic.org", role="patient")
        p2 = db.seed_user(email="p2@clinic.org", role="patient")

        p1_prof = db.seed_patient(user_id=p1.id, assigned_therapist_user_id=pt1.id)
        db.seed_patient(user_id=p2.id, assigned_therapist_user_id=pt2.id)
        db.seed_exercise(slug="shoulder-abduction-scapular", name="Shoulder Abduction (Scapular Plane)", is_active=True)

        # Public endpoints remain accessible without authentication
        assert client.get("/api/health").status_code == 200
        ex_res = client.get("/api/v1/exercises")
        assert ex_res.status_code == 200
        assert len(ex_res.json()["exercises"]) == 1

        # Protected clinic profile requires authentication, then succeeds for all roles
        assert client.get("/api/v1/clinic/profile").status_code == 401
        assert client.get("/api/v1/clinic/profile", headers=make_auth_headers(p1)).status_code == 200

        # Untrusted client headers never elevate privileges or bypass JWT
        spoof_headers = {
            "Authorization": make_auth_headers(p1)["Authorization"],
            "X-User-Id": str(admin.id),
            "X-User-Role": "admin",
        }
        assert client.get("/api/v1/admin/overview", headers=spoof_headers).status_code == 403
        assert get_db_request_context() == (None, None, None)

        # Cross-patient and unassigned therapist isolation preserved
        assert client.get("/api/v1/therapist/patients", headers=make_auth_headers(p1)).status_code == 403
        assert (
            client.get(
                f"/api/v1/therapist/patients/{p1_prof.id}/progress",
                headers=make_auth_headers(pt2),
            ).status_code
            == 403
        )
        assert (
            client.get(
                f"/api/v1/therapist/patients/{p1_prof.id}/progress",
                headers=make_auth_headers(pt1),
            ).status_code
            == 200
        )
        assert client.get("/api/v1/admin/overview", headers=make_auth_headers(admin)).status_code == 200

        # Middleware guarantees context is empty after every request completes
        assert get_db_request_context() == (None, None, None)


def test_prescribed_session_honors_admin_exercise_activation_override():
    """session_service honors Admin exercise reactivation when starting a linked prescription."""
    with use_pg_test_db() as db:
        admin = db.seed_user(email="adm2@clinic.org", role="admin")
        pt = db.seed_user(email="pt_act@clinic.org", role="physiotherapist")
        p1 = db.seed_user(email="p_act@clinic.org", role="patient")
        db.seed_patient(user_id=p1.id, assigned_therapist_user_id=pt.id)
        ex = db.seed_exercise(
            slug="glute-bridge-pelvic-tilt",
            name="Glute Bridge & Pelvic Tilt",
            is_active=False,
        )
        rx = db.seed_assignment(
            patient_user_id=p1.id,
            therapist_user_id=pt.id,
            exercise_id=ex.id,
            exercise_name=ex.name,
            exercise_slug=ex.slug,
        )

        # Inactive by default -> blocked
        blocked = client.post(
            "/api/v1/sessions",
            headers=make_auth_headers(p1),
            json={
                "exercise_id": str(ex.id),
                "exercise_slug": ex.slug,
                "exercise_name": ex.name,
                "assignment_id": str(rx.id),
                "sets_completed": 1,
                "reps_completed": 5,
            },
        )
        assert blocked.status_code == 400

        # Admin explicitly activates -> prescribed session succeeds consistently
        tog = client.patch(
            f"/api/v1/admin/exercises/{ex.id}/status",
            headers=make_auth_headers(admin),
            json={"is_active": True},
        )
        assert tog.status_code == 200
        ok = client.post(
            "/api/v1/sessions",
            headers=make_auth_headers(p1),
            json={
                "exercise_id": str(ex.id),
                "exercise_slug": ex.slug,
                "exercise_name": ex.name,
                "assignment_id": str(rx.id),
                "sets_completed": 2,
                "reps_completed": 10,
                "average_form_accuracy_pct": 89.0,
                "peak_angle_degrees": 42.0,
            },
        )
        assert ok.status_code == 201
        assert ok.json()["reps_completed"] == 10


def test_sanitize_postgres_error_redacts_migration_and_runtime_urls(monkeypatch):
    from backend.app.core.config import settings

    fake_mig = "postgresql+psycopg://postgres.projref1234567890:SuperSecretMigPw!@aws-0-eu-west-2.pooler.supabase.com:5432/postgres"
    monkeypatch.setattr(settings, "DATABASE_MIGRATION_URL", fake_mig)
    redacted = sanitize_postgres_error(RuntimeError(f"Failed connecting to {fake_mig}"))
    assert "SuperSecretMigPw!" not in redacted
    assert "postgres.projref1234567890" not in redacted
    assert "<redacted-database-url>" in redacted


def test_savepoint_preserves_transaction_and_recovers_on_integrity_error():
    from datetime import datetime, timezone
    import uuid
    from sqlalchemy import select
    from backend.app.models.notification import NotificationType
    from backend.app.models.sql_models import NotificationORM
    from backend.app.schemas.session import SessionCreateRequest
    from backend.app.services import notification_service, session_service

    with use_pg_test_db() as db:
        p1 = db.seed_user(email="notif_sp@clinic.org", role="patient")
        ex = db.seed_exercise(
            slug="shoulder-abduction-scapular",
            name="Shoulder Abduction (Scapular Plane)",
            is_active=True,
        )

        async def _run():
            # Seed concurrent row ahead of time to guarantee a real IntegrityError inside SAVEPOINT
            async with db.session_factory() as pre_sess:
                now_utc = datetime.now(timezone.utc)
                pre_sess.add(
                    NotificationORM(
                        id=uuid.uuid4(),
                        recipient_user_id=p1.id,
                        type=NotificationType.MILESTONE_UNLOCKED.value,
                        category="progress",
                        title="Milestone 2",
                        message="Concurrent insert",
                        event_key="sp-dup-key-2",
                        is_read=False,
                        created_at=now_utc,
                        updated_at=now_utc,
                    )
                )
                await pre_sess.commit()

            async with db.session_factory() as shared_sess:
                # Stage an uncommitted parent-transaction write before the duplicate-notification race
                parent_notif = NotificationORM(
                    id=uuid.uuid4(),
                    recipient_user_id=p1.id,
                    type=NotificationType.MILESTONE_UNLOCKED.value,
                    category="progress",
                    title="Parent Tx Write",
                    message="Must survive savepoint rollback",
                    event_key="sp-parent-key",
                    is_read=False,
                    created_at=datetime.now(timezone.utc),
                    updated_at=datetime.now(timezone.utc),
                )
                shared_sess.add(parent_notif)

                # Simulate TOCTOU race: skip pre-check hit once so begin_nested() flush hits real IntegrityError
                orig_execute = shared_sess.execute
                skipped_precheck = False

                async def _raced_execute(stmt, *args, **kwargs):
                    nonlocal skipped_precheck
                    res = await orig_execute(stmt, *args, **kwargs)
                    if (not skipped_precheck) and "notifications" in str(stmt).lower() and "event_key" in str(stmt).lower():
                        skipped_precheck = True
                        class _EmptyResult:
                            def scalar_one_or_none(self):
                                return None
                        return _EmptyResult()
                    return res

                shared_sess.execute = _raced_execute
                try:
                    recovered = await notification_service.create_notification(
                        recipient_user_id=str(p1.id),
                        notification_type=NotificationType.MILESTONE_UNLOCKED,
                        title="Milestone 2",
                        message="Concurrent insert",
                        event_key="sp-dup-key-2",
                        session=shared_sess,
                    )
                finally:
                    shared_sess.execute = orig_execute

                assert skipped_precheck is True
                assert recovered is not None
                assert recovered.title == "Milestone 2"
                await shared_sess.commit()

            # Confirm outer transaction's write survived savepoint recovery
            async with db.session_factory() as verify_sess:
                parent_row = (
                    await verify_sess.execute(
                        select(NotificationORM).where(NotificationORM.event_key == "sp-parent-key")
                    )
                ).scalar_one_or_none()
                assert parent_row is not None

            # Verify session_service idempotent duplicate client_session_id
            req = SessionCreateRequest(
                exercise_id=str(ex.id),
                exercise_slug=ex.slug,
                exercise_name=ex.name,
                sets_completed=2,
                reps_completed=20,
                client_session_id="sess-sp-dup-1",
            )
            patient_dict = {"_id": str(p1.id), "id": str(p1.id), "role": "patient"}
            s1 = await session_service.create_session(req, patient_dict)
            s2 = await session_service.create_session(req, patient_dict)
            assert s2.id == s1.id

        db.run(_run())


def test_migration_0005_patient_approval_rls_and_security_definer_guards():
    """Stage 1: verify 0005 SECURITY DEFINER functions, scoping guards, search_path, and privilege grants."""
    sql_src = _MIGRATION_0005.read_text(encoding="utf-8")

    # Registration helper forces least-privilege patient/pending/inactive state regardless of input
    assert "CREATE OR REPLACE FUNCTION app_private.register_patient_for_approval(" in sql_src
    assert "'patient', 'pending', false" in sql_src
    assert "v_req_therapist_uid" in sql_src

    # Clinician review scope helper prevents unassigned or cross-clinic registration access
    assert "CREATE OR REPLACE FUNCTION app_private.can_clinician_review_patient(p_patient_user_id uuid)" in sql_src
    assert "p.assigned_therapist_user_id = app_private.current_user_id()" in sql_src
    assert "p.requested_therapist_user_id = app_private.current_user_id()" in sql_src

    # Scoped approval/rejection helper enforces auth, patient-only target, pending-only state, and row lock
    assert "CREATE OR REPLACE FUNCTION app_private.review_patient_registration(" in sql_src
    assert "IF v_caller IS NULL THEN" in sql_src
    assert "IF v_target_role <> 'patient' THEN" in sql_src
    assert "IF v_target_status <> 'pending' THEN" in sql_src
    assert "FOR UPDATE;" in sql_src
    assert "approval_reviewed_by_user_id = v_caller" in sql_src

    # RLS SELECT updates + safe SECURITY DEFINER search_path & execution grants
    assert "CREATE POLICY users_select_policy ON public.users" in sql_src
    assert "CREATE POLICY patients_select_policy ON public.patients" in sql_src
    assert "SET search_path = public, pg_temp" in sql_src
    assert "REVOKE ALL ON ALL FUNCTIONS IN SCHEMA app_private FROM PUBLIC" in sql_src
    assert "GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA app_private TO rehab_app_user" in sql_src
    assert "PASSWORD '" not in sql_src
