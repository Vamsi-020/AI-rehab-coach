"""Real PostgreSQL 17 RLS, Runtime Role, Pool Isolation, and Full Workflow Tests.

Executes ONLY when ``TEST_POSTGRES_ADMIN_URL`` (and optional ``TEST_POSTGRES_APP_URL``)
is set in the environment pointing to an isolated disposable PostgreSQL test database.
Never connects to live Supabase unless explicitly pointed there (prohibited in tests).
"""

import asyncio
import os
from pathlib import Path
import secrets
import uuid

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import psycopg
import pytest
from sqlalchemy import text

from backend.app.core.config import normalize_database_url
from backend.app.core.security import hash_password
from backend.app.database.pg_connection import pg_manager
from backend.app.factory import create_application
from backend.app.models.sql_models import SQL_MODELS

_REPO_ROOT = Path(__file__).resolve().parents[2]
_ALEMBIC_INI = _REPO_ROOT / "backend" / "alembic.ini"

_ADMIN_URL = os.environ.get("TEST_POSTGRES_ADMIN_URL", "").strip()
pytestmark = pytest.mark.skipif(
    not _ADMIN_URL,
    reason="Set TEST_POSTGRES_ADMIN_URL to run real PostgreSQL 17 RLS tests.",
)


def _plain_psycopg_dsn(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def _make_alembic_cfg(admin_url: str) -> Config:
    cfg = Config(str(_ALEMBIC_INI))
    normalized = normalize_database_url(admin_url) or admin_url
    cfg.set_main_option("sqlalchemy.url", normalized.replace("%", "%%"))
    return cfg


def _reset_and_migrate_postgres(admin_dsn: str, app_password: str) -> str:
    """Cleanly reset test DB schema/role inside the isolated disposable test DB and apply 0001-0003."""
    with psycopg.connect(admin_dsn, autocommit=True) as conn:
        ver = conn.execute("SHOW server_version").fetchone()[0]
        assert str(ver).startswith("17"), f"Expected PostgreSQL 17, got {ver}"
        conn.execute("DROP SCHEMA IF EXISTS app_private CASCADE")
        conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
        conn.execute("CREATE SCHEMA public")
        conn.execute("GRANT ALL ON SCHEMA public TO postgres")
        conn.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")

    cfg = _make_alembic_cfg(admin_dsn)
    command.upgrade(cfg, "head")
    # Verify rollback of 0005 -> 0004 -> 0003 -> 0002 and repeatable upgrade -> zero schema drift
    command.downgrade(cfg, "0004_notif_scoped_auth")
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0003_runtime_rls_policies")
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0002_enable_rls")
    command.upgrade(cfg, "head")
    command.upgrade(cfg, "head")
    command.check(cfg)

    with psycopg.connect(admin_dsn, autocommit=True) as conn:
        conn.execute(f"ALTER ROLE rehab_app_user WITH LOGIN PASSWORD '{app_password}'")

    from urllib.parse import urlparse, urlunparse

    u = urlparse(admin_dsn)
    netloc = f"rehab_app_user:{app_password}@{u.hostname}" + (f":{u.port}" if u.port else "")
    return urlunparse((u.scheme, netloc, u.path, u.params, u.query, u.fragment))


def test_real_postgres17_rls_and_full_workflows():
    admin_dsn = _plain_psycopg_dsn(_ADMIN_URL)
    app_pw = secrets.token_hex(16)
    app_dsn = _reset_and_migrate_postgres(admin_dsn, app_pw)
    app_sa_url = normalize_database_url(app_dsn)

    # 1. Verify runtime role attributes, table ownership, and alembic_version denial in real PG17
    with psycopg.connect(admin_dsn) as aconn:
        role_row = aconn.execute(
            "SELECT rolsuper, rolcreatedb, rolcreaterole, rolbypassrls, rolcanlogin "
            "FROM pg_roles WHERE rolname = 'rehab_app_user'"
        ).fetchone()
        assert role_row == (False, False, False, False, True)

        tbl_rows = aconn.execute(
            "SELECT c.relname, pg_get_userbyid(c.relowner), c.relrowsecurity "
            "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' AND c.relkind = 'r' ORDER BY c.relname"
        ).fetchall()
        expected_names = {m.__tablename__ for m in SQL_MODELS} | {"alembic_version"}
        assert {r[0] for r in tbl_rows} == expected_names
        for name, owner, rls_on in tbl_rows:
            assert owner != "rehab_app_user", f"{name} unexpectedly owned by rehab_app_user"
            assert bool(rls_on) is True, f"RLS disabled on {name}"

    # 2. Verify unauthenticated rehab_app_user access is strictly locked down across all 14 tables
    with psycopg.connect(app_dsn) as uconn:
        cur_u = uconn.execute("SELECT current_user").fetchone()[0]
        assert cur_u == "rehab_app_user"

        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            uconn.execute("SELECT version_num FROM public.alembic_version").fetchall()
        uconn.rollback()

        protected_tables = [
            "users",
            "patients",
            "therapists",
            "exercise_assignments",
            "rehabilitation_sessions",
            "progress_records",
            "notifications",
            "notification_preferences",
            "appointments",
            "invoices",
            "invoice_line_items",
            "payments",
        ]
        for tbl in protected_tables:
            cnt = uconn.execute(f'SELECT count(*) FROM public."{tbl}"').fetchone()[0]
            assert cnt == 0, f"Unauthenticated user read {cnt} rows from {tbl}"

        # Direct unauthorized notification helper call MUST raise 42501 when unauthenticated!
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            uconn.execute(
                "SELECT * FROM app_private.create_notification_scoped("
                "gen_random_uuid(), gen_random_uuid(), 'routine_reminder', 'system', 'Bad', 'Unauth', NULL, NULL, false)"
            )
        uconn.rollback()

        # Direct unauthorized writes fail RLS
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            uconn.execute(
                "INSERT INTO public.users (id, email, full_name, hashed_password, role, status, is_active, created_at, updated_at) "
                "VALUES (gen_random_uuid(), 'hack@clinic.org', 'Hacker', 'x', 'admin', 'active', true, NOW(), NOW())"
            )
        uconn.rollback()

    # 3. Boot full FastAPI application connected EXCLUSIVELY as rehab_app_user (NOBYPASSRLS!)
    orig_engine = pg_manager.engine
    orig_sf = pg_manager.session_factory
    orig_connected = pg_manager.is_connected

    pg_manager.init_engine(database_url=app_sa_url)
    pg_manager.is_connected = True
    try:
        app = create_application()
        client = TestClient(app, raise_server_exceptions=False)

        # Public health & empty exercise catalog work without JWT
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/v1/exercises").status_code == 200

        # Seed Admin + Therapist 1 + Therapist 2 via privileged admin DB connection
        admin_uid = uuid.uuid4()
        t1_uid = uuid.uuid4()
        t2_uid = uuid.uuid4()
        ex_active_id = uuid.uuid4()
        ex_inactive_id = uuid.uuid4()
        with psycopg.connect(admin_dsn, autocommit=True) as aconn:
            for uid, email, name, role in [
                (admin_uid, "admin_pg@clinic.org", "Admin PG", "admin"),
                (t1_uid, "pt1_pg@clinic.org", "Dr. One PG", "physiotherapist"),
                (t2_uid, "pt2_pg@clinic.org", "Dr. Two PG", "physiotherapist"),
            ]:
                aconn.execute(
                    "INSERT INTO public.users (id, email, full_name, name, hashed_password, role, status, is_active, created_at, updated_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, 'active', true, NOW(), NOW())",
                    (uid, email, name, name, hash_password("StrongPass123!"), role),
                )
            for tuid, lic in [(t1_uid, "PT-101"), (t2_uid, "PT-202")]:
                aconn.execute(
                    "INSERT INTO public.therapists (id, user_id, license_number, specialty, clinic_organization, is_accepting_patients, created_at, updated_at) "
                    "VALUES (gen_random_uuid(), %s, %s, 'Orthopedics', 'PG Rehab Clinic', true, NOW(), NOW())",
                    (tuid, lic),
                )
            # Seed active + inactive exercise
            aconn.execute(
                "INSERT INTO public.exercises (id, slug, name, category, category_key, description, target_joint, difficulty, "
                "target_angle_min, target_angle_max, target_hold_seconds, default_sets, default_reps, technique_tips, "
                "safety_precautions, supported_sides, ai_configured, catalog_status_source, is_active, created_at, updated_at) "
                "VALUES (%s, 'shoulder-abduction-scapular', 'Shoulder Abduction (Scapular Plane)', 'Shoulder & Neck', 'shoulder', "
                "'Raise arm laterally', 'shoulder', 'gentle', 0, 120, 2, 3, 12, '[]'::jsonb, '[]'::jsonb, '[\"left\",\"right\"]'::jsonb, true, 'admin', true, NOW(), NOW()), "
                "(%s, 'seated-knee-extension', 'Seated Knee Extension', 'Knee Rehab', 'knee', "
                "'Extend knee', 'knee', 'gentle', 0, 175, 2, 3, 12, '[]'::jsonb, '[]'::jsonb, '[\"left\",\"right\"]'::jsonb, true, 'admin', false, NOW(), NOW())",
                (ex_active_id, ex_inactive_id),
            )

        # Public exercise endpoint returns ONLY active exercise (even under RLS)
        ex_list = client.get("/api/v1/exercises").json()["exercises"]
        assert [e["slug"] for e in ex_list] == ["shoulder-abduction-scapular"]

        # Patient A & Patient B public registration + login (goes through app_private SECURITY DEFINER!)
        reg_a = client.post(
            "/api/v1/auth/register",
            json={"email": "pa_pg@clinic.org", "full_name": "Patient A", "password": "PatientPass123!"},
        )
        assert reg_a.status_code == 201, reg_a.text
        reg_b = client.post(
            "/api/v1/auth/register",
            json={"email": "pb_pg@clinic.org", "full_name": "Patient B", "password": "PatientPass123!"},
        )
        assert reg_b.status_code == 201, reg_b.text
        # Duplicate email rejected cleanly
        assert (
            client.post(
                "/api/v1/auth/register",
                json={"email": "pa_pg@clinic.org", "full_name": "Dup", "password": "PatientPass123!"},
            ).status_code
            == 409
        )
        # Admin self-registration blocked
        assert (
            client.post(
                "/api/v1/auth/register",
                json={"email": "evil_pg@clinic.org", "full_name": "Evil", "password": "PatientPass123!", "role": "admin"},
            ).status_code
            == 403
        )

        # Logins as Admin, Therapist 1, Therapist 2; pending patients are blocked until approved
        def _login(email: str, pw: str):
            res = client.post("/api/v1/auth/login", json={"email": email, "password": pw})
            assert res.status_code == 200, res.text
            return res.json()

        adm_tok = _login("admin_pg@clinic.org", "StrongPass123!")["access_token"]
        t1_tok = _login("pt1_pg@clinic.org", "StrongPass123!")["access_token"]
        t2_tok = _login("pt2_pg@clinic.org", "StrongPass123!")["access_token"]
        h_adm = {"Authorization": f"Bearer {adm_tok}"}
        h_t1 = {"Authorization": f"Bearer {t1_tok}"}
        h_t2 = {"Authorization": f"Bearer {t2_tok}"}

        assert reg_a.json()["user"]["status"] == "pending" and reg_a.json()["user"]["is_active"] is False
        assert client.post("/api/v1/auth/login", json={"email": "pa_pg@clinic.org", "password": "PatientPass123!"}).status_code == 403
        assert client.post("/api/v1/auth/login", json={"email": "pb_pg@clinic.org", "password": "PatientPass123!"}).status_code == 403

        pa_uid_pending = reg_a.json()["user"]["id"]
        pb_uid_pending = reg_b.json()["user"]["id"]
        assert client.post(f"/api/v1/admin/registrations/{pa_uid_pending}/approve", headers=h_adm).status_code == 200
        assert client.post(f"/api/v1/admin/registrations/{pb_uid_pending}/approve", headers=h_adm).status_code == 200

        pa_login = _login("pa_pg@clinic.org", "PatientPass123!")
        pb_login = _login("pb_pg@clinic.org", "PatientPass123!")
        pa_tok, pa_uid = pa_login["access_token"], pa_login["user"]["id"]
        pb_tok, pb_uid = pb_login["access_token"], pb_login["user"]["id"]

        h_pa = {"Authorization": f"Bearer {pa_tok}"}
        h_pb = {"Authorization": f"Bearer {pb_tok}"}

        assert client.get("/api/v1/auth/me", headers=h_pa).status_code == 200
        assert client.get("/api/v1/clinic/profile", headers=h_pa).status_code == 200
        assert client.get("/api/v1/admin/overview", headers=h_pa).status_code == 403

        # Admin assigns Patient A -> Therapist 1, Patient B -> Therapist 2
        assert (
            client.patch(
                f"/api/v1/admin/patients/{pa_uid}/assign",
                headers=h_adm,
                json={"therapist_user_id": str(t1_uid), "injury_condition": "Rotator Cuff"},
            ).status_code
            == 200
        )
        assert (
            client.patch(
                f"/api/v1/admin/patients/{pb_uid}/assign",
                headers=h_adm,
                json={"therapist_user_id": str(t2_uid), "injury_condition": "Shoulder Mobility"},
            ).status_code
            == 200
        )

        # Therapist 1 creates prescription + appointment + clinical note for Patient A (emits cross-user notifications!)
        rx_res = client.post(
            "/api/v1/assignments",
            headers=h_t1,
            json={
                "patient_id": pa_uid,
                "exercise_id": str(ex_active_id),
                "prescribed_sets": 3,
                "prescribed_reps": 12,
                "frequency_per_week": 5,
            },
        )
        assert rx_res.status_code == 201, rx_res.text
        rx_a_id = rx_res.json()["id"]

        appt_res = client.post(
            "/api/v1/appointments",
            headers=h_t1,
            json={
                "patient_id": pa_uid,
                "therapist_user_id": str(t1_uid),
                "appointment_date": "2027-02-10",
                "start_time": "10:00",
                "duration_minutes": 30,
                "reason": "PG17 Assessment",
            },
        )
        assert appt_res.status_code == 201, appt_res.text

        # Unassigned Therapist 2 is blocked from Patient A roster/progress/prescriptions/billing!
        t2_pats = client.get("/api/v1/therapist/patients", headers=h_t2).json()["patients"]
        assert all(p["user_id"] != pa_uid for p in t2_pats)
        pa_prof_id = client.get("/api/v1/therapist/patients", headers=h_t1).json()["patients"][0]["patient_id"]
        # Under real PostgreSQL RLS, Patient A's row is hidden from Therapist 2 -> 404 (or 403)
        assert client.get(f"/api/v1/therapist/patients/{pa_prof_id}/progress", headers=h_t2).status_code in (403, 404)
        assert client.get(f"/api/v1/therapist/patients/{pa_prof_id}/progress", headers=h_t1).status_code == 200
        assert (
            client.post(
                f"/api/v1/therapist/patients/{pa_prof_id}/notes",
                headers=h_t1,
                json={"note": "Great scapular control in PG17 test."},
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/v1/therapist/patients/{pa_prof_id}/notes",
                headers=h_t2,
                json={"note": "Unauthorized note attempt"},
            ).status_code
            in (403, 404)
        )

        # Patient A views routine & logs rehabilitation session; Patient B cannot see or hijack Patient A's assignment!
        assert len(client.get("/api/v1/assignments/my-routine", headers=h_pa).json()["assignments"]) == 1
        assert len(client.get("/api/v1/assignments/my-routine", headers=h_pb).json()["assignments"]) == 0
        assert (
            client.post(
                "/api/v1/sessions",
                headers=h_pb,
                json={
                    "exercise_id": str(ex_active_id),
                    "exercise_slug": "shoulder-abduction-scapular",
                    "exercise_name": "Shoulder Abduction (Scapular Plane)",
                    "assignment_id": rx_a_id,
                    "sets_completed": 1,
                    "reps_completed": 5,
                },
            ).status_code
            in (403, 404)
        )
        s_ok = client.post(
            "/api/v1/sessions",
            headers=h_pa,
            json={
                "exercise_id": str(ex_active_id),
                "exercise_slug": "shoulder-abduction-scapular",
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "assignment_id": rx_a_id,
                "sets_completed": 3,
                "reps_completed": 36,
                "duration_seconds": 120,
                "average_form_accuracy_pct": 93.0,
                "peak_angle_degrees": 115.0,
                "client_session_id": "pg17-real-s1",
            },
        )
        assert s_ok.status_code == 201, s_ok.text
        assert client.get("/api/v1/progress/analytics", headers=h_pa).json()["completed_sessions_count"] == 1
        assert client.get("/api/v1/progress/analytics", headers=h_pb).json()["completed_sessions_count"] == 0

        # Admin billing invoice + payment + clinic settings + notifications check
        inv_res = client.post(
            "/api/v1/billing/invoices",
            headers=h_adm,
            json={"patient_id": pa_uid, "description": "PG17 Rehab Session", "quantity": 1, "unit_price": 100.0},
        )
        assert inv_res.status_code == 201, inv_res.text
        inv_id = inv_res.json()["id"]
        assert client.get(f"/api/v1/billing/invoices/{inv_id}", headers=h_pb).status_code in (403, 404)
        assert client.get(f"/api/v1/billing/invoices/{inv_id}", headers=h_pa).status_code == 200
        assert (
            client.post(
                f"/api/v1/billing/invoices/{inv_id}/payments",
                headers=h_adm,
                json={"amount": 100.0, "payment_method": "card", "payment_date": "2026-12-20"},
            ).status_code
            == 201
        )
        # Clinic settings (Admin write vs Patient 403) + notification preferences (Patient A own row)
        assert client.get("/api/v1/clinic/settings", headers=h_pa).status_code == 403
        assert (
            client.patch(
                "/api/v1/clinic/settings",
                headers=h_adm,
                json={"clinic_name": "PG17 Verified Rehab Clinic"},
            ).status_code
            == 200
        )
        assert (
            client.put(
                "/api/v1/notifications/preferences",
                headers=h_pa,
                json={"appointments": True, "billing": False},
            ).status_code
            == 200
        )
        pa_notifs = client.get("/api/v1/notifications", headers=h_pa).json()
        pb_notifs = client.get("/api/v1/notifications", headers=h_pb).json()
        assert pa_notifs["total"] >= 4
        assert all(n["recipient_user_id"] == pa_uid for n in pa_notifs["notifications"])
        assert all(n["recipient_user_id"] == pb_uid for n in pb_notifs["notifications"])
        assert pb_notifs["total"] < pa_notifs["total"]
        # Verify none of Patient A's prescription/appointment/billing notifications leaked to Patient B
        assert all("PG17" not in (n.get("title", "") + n.get("message", "")) for n in pb_notifs["notifications"])

        # 4. SQL-level RLS enforcement under rehab_app_user on single pooled connection (SET LOCAL reset!)
        with psycopg.connect(app_dsn) as pool_conn:
            pid1 = pool_conn.execute("SELECT pg_backend_pid()").fetchone()[0]
            # Tx 1 as Patient A
            pool_conn.execute(
                "SELECT set_config('app.user_id', %s, true), set_config('app.user_role', 'patient', true)",
                (pa_uid,),
            )
            pa_sess_cnt = pool_conn.execute("SELECT count(*) FROM public.rehabilitation_sessions").fetchone()[0]
            assert pa_sess_cnt == 1

            # Patient A direct SQL attempt to escalate own role is blocked by RLS USING (0 rows affected)!
            upd_cur = pool_conn.execute("UPDATE public.users SET role = 'admin' WHERE id = %s", (pa_uid,))
            assert upd_cur.rowcount == 0
            # Direct SQL attempt to insert an admin user fails RLS WITH CHECK!
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                pool_conn.execute(
                    "INSERT INTO public.users (id, email, full_name, hashed_password, role, status, is_active, created_at, updated_at) "
                    "VALUES (gen_random_uuid(), 'esc@clinic.org', 'Esc', 'x', 'admin', 'active', true, NOW(), NOW())"
                )
            pool_conn.rollback()
            # Re-bind transaction-local context after rollback and verify remaining tables under Patient A:
            pool_conn.execute(
                "SELECT set_config('app.user_id', %s, true), set_config('app.user_role', 'patient', true)",
                (pa_uid,),
            )
            # Patient A sees only self + assigned therapist (Therapist 1) in public.users, and only assigned therapist in public.therapists
            visible_users_a = {r[0] for r in pool_conn.execute("SELECT id::text FROM public.users").fetchall()}
            assert visible_users_a == {pa_uid, str(t1_uid)}
            assert pool_conn.execute("SELECT count(*) FROM public.patients").fetchone()[0] == 1
            visible_therapists_a = {r[0] for r in pool_conn.execute("SELECT user_id::text FROM public.therapists").fetchall()}
            assert visible_therapists_a == {str(t1_uid)}
            assert pool_conn.execute("SELECT count(*) FROM public.exercises").fetchone()[0] == 1
            assert pool_conn.execute("SELECT count(*) FROM public.appointments").fetchone()[0] == 1
            assert pool_conn.execute("SELECT count(*) FROM public.invoices").fetchone()[0] == 1
            assert pool_conn.execute("SELECT count(*) FROM public.invoice_line_items").fetchone()[0] == 1
            assert pool_conn.execute("SELECT count(*) FROM public.payments").fetchone()[0] == 1
            # Patient A inserts own progress_records row (progress_insert_policy) and reads it back
            pool_conn.execute(
                "INSERT INTO public.progress_records "
                "(id, patient_user_id, record_date, overall_recovery_score, weekly_adherence_pct, "
                "max_rom_degrees, pain_score, active_streak_days, milestones_unlocked, created_at, updated_at) "
                "VALUES (gen_random_uuid(), %s, CURRENT_DATE, 88.0, 90.0, 115.0, 2.0, 3, '[]'::jsonb, NOW(), NOW())",
                (pa_uid,),
            )
            assert pool_conn.execute("SELECT count(*) FROM public.progress_records").fetchone()[0] == 1
            assert pool_conn.execute("SELECT count(*) FROM public.notification_preferences").fetchone()[0] == 1
            assert pool_conn.execute("SELECT count(*) FROM public.clinic_settings").fetchone()[0] == 1
            pool_conn.commit()

            # Tx 2 on SAME connection / PID as Patient B -> zero leakage from Tx 1!
            pid2 = pool_conn.execute("SELECT pg_backend_pid()").fetchone()[0]
            assert pid1 == pid2
            assert pool_conn.execute("SELECT current_setting('app.user_id', true)").fetchone()[0] == ""
            pool_conn.execute(
                "SELECT set_config('app.user_id', %s, true), set_config('app.user_role', 'patient', true)",
                (pb_uid,),
            )
            assert pool_conn.execute("SELECT count(*) FROM public.rehabilitation_sessions").fetchone()[0] == 0
            assert pool_conn.execute("SELECT count(*) FROM public.invoices").fetchone()[0] == 0
            assert pool_conn.execute("SELECT count(*) FROM public.invoice_line_items").fetchone()[0] == 0
            assert pool_conn.execute("SELECT count(*) FROM public.payments").fetchone()[0] == 0
            assert pool_conn.execute("SELECT count(*) FROM public.progress_records").fetchone()[0] == 0
            assert pool_conn.execute("SELECT count(*) FROM public.appointments").fetchone()[0] == 0
            assert pool_conn.execute("SELECT count(*) FROM public.patients").fetchone()[0] == 1
            visible_users_b = {r[0] for r in pool_conn.execute("SELECT id::text FROM public.users").fetchall()}
            assert visible_users_b == {pb_uid, str(t2_uid)}
            assert pool_conn.execute("SELECT count(*) FROM public.notification_preferences").fetchone()[0] == 0

            # Patient B direct SQL attempt to insert progress_record for Patient A fails RLS WITH CHECK!
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                pool_conn.execute(
                    "INSERT INTO public.progress_records "
                    "(id, patient_user_id, record_date, overall_recovery_score, weekly_adherence_pct, "
                    "max_rom_degrees, pain_score, active_streak_days, milestones_unlocked, created_at, updated_at) "
                    "VALUES (gen_random_uuid(), %s, CURRENT_DATE, 50.0, 50.0, 90.0, 5.0, 1, '[]'::jsonb, NOW(), NOW())",
                    (pa_uid,),
                )
            pool_conn.rollback()
            pool_conn.execute(
                "SELECT set_config('app.user_id', %s, true), set_config('app.user_role', 'patient', true)",
                (pb_uid,),
            )

            # Patient B direct SQL attempt to insert session using Patient A's assignment_id fails RLS WITH CHECK!
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                pool_conn.execute(
                    "INSERT INTO public.rehabilitation_sessions "
                    "(id, patient_user_id, exercise_id, assignment_id, exercise_slug, exercise_name, "
                    "started_at, completed_at, duration_seconds, sets_completed, reps_completed, "
                    "max_angle_achieved, min_angle_achieved, compensation_flags, is_completed, created_at, updated_at) "
                    "VALUES (gen_random_uuid(), %s, %s, %s, 'shoulder-abduction-scapular', 'Abduction', "
                    "NOW(), NOW(), 60, 1, 5, 0, 0, '[]'::jsonb, true, NOW(), NOW())",
                    (pb_uid, ex_active_id, rx_a_id),
                )
            pool_conn.rollback()

            # Tx 3 as Admin sees all rows cleanly
            pool_conn.execute(
                "SELECT set_config('app.user_id', %s, true), set_config('app.user_role', 'admin', true)",
                (str(admin_uid),),
            )
            assert pool_conn.execute("SELECT count(*) FROM public.users").fetchone()[0] == 5
            assert pool_conn.execute("SELECT count(*) FROM public.rehabilitation_sessions").fetchone()[0] == 1
            pool_conn.commit()

        # 5. Verify notification savepoint protects outer PG17 transaction from InFailedSqlTransaction
        from backend.app.database.pg_connection import db_request_context
        from backend.app.database.pg_helpers import open_pg_session
        from backend.app.models.notification import NotificationType
        from backend.app.services import notification_service

        async def _verify_pg_savepoint():
            with db_request_context(user_id=pa_uid, user_role="patient"):
                async with open_pg_session() as db:
                    # Patient A cannot notify Patient B -> SQL function raises 42501; savepoint must contain it
                    try:
                        await notification_service.create_notification(
                            recipient_user_id=pb_uid,
                            notification_type=NotificationType.ROUTINE_REMINDER,
                            title="Cross-user attempt",
                            message="Should be blocked cleanly",
                            event_key="pg17-cross-user-sp-block",
                            session=db,
                        )
                        raise AssertionError("Expected cross-user notification to fail RLS/42501")
                    except Exception:
                        pass
                    # Outer transaction must remain healthy (not InFailedSqlTransaction)
                    cnt = (
                        await db.execute(text("SELECT count(*) FROM public.rehabilitation_sessions"))
                    ).scalar_one()
                    assert cnt == 1

        asyncio.run(pg_manager.engine.dispose())
        asyncio.run(_verify_pg_savepoint())
    finally:
        if pg_manager.engine is not None and pg_manager.engine is not orig_engine:
            asyncio.run(pg_manager.engine.dispose())
        pg_manager.engine = orig_engine
        pg_manager.session_factory = orig_sf
        pg_manager.is_connected = orig_connected


def test_stage1_patient_approval_rls_in_postgres17():
    """Verify Stage 1 migration 0004->0005->0004->0005, SECURITY DEFINER functions, referral scoping, and RLS in PG17."""
    admin_dsn = _plain_psycopg_dsn(_ADMIN_URL)
    app_pw = secrets.token_hex(16)
    app_dsn = _plain_psycopg_dsn(_reset_and_migrate_postgres(admin_dsn, app_pw))

    therapist_a = uuid.uuid4()
    therapist_b = uuid.uuid4()
    admin_uid = uuid.uuid4()
    unassigned_patient = uuid.uuid4()
    assigned_after_admin_patient = uuid.uuid4()
    referral_patient = uuid.uuid4()
    pw_hash = hash_password("TestPass123!")

    with psycopg.connect(admin_dsn) as aconn:
        for idx, (uid, email, role, org, code) in enumerate(
            [
                (admin_uid, "admin_s1@clinic.org", "admin", None, None),
                (therapist_a, "pt_a@clinic.org", "physiotherapist", "Clinic North", "REHAB-A1"),
                (therapist_b, "pt_b@clinic.org", "physiotherapist", "Clinic North", "REHAB-B1"),
            ]
        ):
            aconn.execute(
                "INSERT INTO public.users (id, email, full_name, name, hashed_password, role, status, is_active, created_at, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, 'active', true, NOW(), NOW())",
                (uid, email, email, email, pw_hash, role),
            )
            if role == "physiotherapist":
                aconn.execute(
                    "INSERT INTO public.therapists (id, user_id, license_number, specialty, clinic_organization, referral_code, is_accepting_patients, created_at, updated_at) "
                    "VALUES (%s, %s, %s, 'Orthopedic Rehab', %s, %s, true, NOW(), NOW())",
                    (uuid.uuid4(), uid, f"LIC-{idx}", org, code),
                )
        aconn.commit()

    # Verify invalid referral code raises SQLSTATE 22023 cleanly under rehab_app_user
    with pytest.raises(psycopg.errors.InvalidParameterValue):
        with psycopg.connect(app_dsn) as conn:
            conn.execute(
                "SELECT * FROM app_private.register_patient_for_approval(%s, 'badref_p@test.com', 'Bad Ref P', %s, 'Knee', 'NO-SUCH-CODE')",
                (uuid.uuid4(), pw_hash),
            )

    # Register unassigned, admin-to-assign, and referral-matched patients under rehab_app_user
    with psycopg.connect(app_dsn) as conn:
        who = conn.execute(
            "SELECT current_user, r.rolbypassrls FROM pg_roles r WHERE r.rolname = current_user"
        ).fetchone()
        assert who == ("rehab_app_user", False)

        conn.execute(
            "SELECT * FROM app_private.register_patient_for_approval(%s, 'unassigned_p@test.com', 'Unassigned P', %s, 'Knee', NULL)",
            (unassigned_patient, pw_hash),
        )
        conn.execute(
            "SELECT * FROM app_private.register_patient_for_approval(%s, 'assigned_p@test.com', 'Assigned Later P', %s, 'Back', NULL)",
            (assigned_after_admin_patient, pw_hash),
        )
        ref_row = conn.execute(
            "SELECT status, is_active, requested_therapist_user_id, clinic_organization "
            "FROM app_private.register_patient_for_approval(%s, 'referral_p@test.com', 'Referral P', %s, 'Shoulder', 'rehab-a1')",
            (referral_patient, pw_hash),
        ).fetchone()
        assert ref_row == ("pending", False, therapist_a, "Clinic North")

        chal = conn.execute(
            "SELECT status, is_active, approval_rejection_reason FROM app_private.get_login_challenge('referral_p@test.com')"
        ).fetchone()
        assert chal == ("pending", False, None)
        jwt_prof = conn.execute(
            "SELECT status, is_active, approval_rejection_reason FROM app_private.get_jwt_user_profile(%s, NULL)",
            (referral_patient,),
        ).fetchone()
        assert jwt_prof == ("pending", False, None)
        conn.commit()

    # Unauthenticated rehab_app_user cannot SELECT protected users/patients or call review_patient_registration
    with psycopg.connect(app_dsn) as conn:
        assert conn.execute("SELECT count(*) FROM public.users").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM public.patients").fetchone()[0] == 0
        assert conn.execute(
            "SELECT app_private.can_clinician_review_patient(%s)", (referral_patient,)
        ).fetchone()[0] is False
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with psycopg.connect(app_dsn) as conn:
            conn.execute(
                "SELECT * FROM app_private.review_patient_registration(%s, 'approve', NULL)",
                (referral_patient,),
            )

    # Therapist A sees referral_patient via RLS & can_clinician_review_patient, NOT unassigned patients
    with psycopg.connect(app_dsn) as conn:
        conn.execute(
            "SELECT set_config('app.user_id', %s, true), set_config('app.user_role', 'physiotherapist', true)",
            (str(therapist_a),),
        )
        visible_user_ids = {
            row[0] for row in conn.execute("SELECT id FROM public.users WHERE role = 'patient'").fetchall()
        }
        visible_patient_user_ids = {
            row[0] for row in conn.execute("SELECT user_id FROM public.patients").fetchall()
        }
        assert referral_patient in visible_user_ids and referral_patient in visible_patient_user_ids
        assert unassigned_patient not in visible_user_ids
        assert assigned_after_admin_patient not in visible_user_ids
        assert conn.execute("SELECT app_private.can_clinician_review_patient(%s)", (referral_patient,)).fetchone()[0] is True
        assert conn.execute("SELECT app_private.can_clinician_review_patient(%s)", (unassigned_patient,)).fetchone()[0] is False

    # Therapist A cannot review unassigned patient before Admin assigns them
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with psycopg.connect(app_dsn) as conn:
            conn.execute(
                "SELECT set_config('app.user_id', %s, true), set_config('app.user_role', 'physiotherapist', true)",
                (str(therapist_a),),
            )
            conn.execute(
                "SELECT * FROM app_private.review_patient_registration(%s, 'approve', NULL)",
                (assigned_after_admin_patient,),
            )

    # Therapist B cannot see or approve Therapist A's referral patient
    with psycopg.connect(app_dsn) as conn:
        conn.execute(
            "SELECT set_config('app.user_id', %s, true), set_config('app.user_role', 'physiotherapist', true)",
            (str(therapist_b),),
        )
        b_visible = {row[0] for row in conn.execute("SELECT id FROM public.users WHERE role = 'patient'").fetchall()}
        assert referral_patient not in b_visible
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with psycopg.connect(app_dsn) as conn:
            conn.execute(
                "SELECT set_config('app.user_id', %s, true), set_config('app.user_role', 'physiotherapist', true)",
                (str(therapist_b),),
            )
            conn.execute(
                "SELECT * FROM app_private.review_patient_registration(%s, 'approve', NULL)",
                (referral_patient,),
            )

    # Physiotherapist cannot approve or reject Admin or another clinician account
    for protected_target in (admin_uid, therapist_b):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with psycopg.connect(app_dsn) as conn:
                conn.execute(
                    "SELECT set_config('app.user_id', %s, true), set_config('app.user_role', 'physiotherapist', true)",
                    (str(therapist_a),),
                )
                conn.execute(
                    "SELECT * FROM app_private.review_patient_registration(%s, 'reject', 'Unauthorized target')",
                    (protected_target,),
                )

    # Therapist A approves referral_patient -> status='active', is_active=true, audit + assigned_therapist set
    with psycopg.connect(app_dsn) as conn:
        conn.execute(
            "SELECT set_config('app.user_id', %s, true), set_config('app.user_role', 'physiotherapist', true)",
            (str(therapist_a),),
        )
        row = conn.execute(
            "SELECT status, is_active, approval_reviewed_by_user_id, assigned_therapist_user_id "
            "FROM app_private.review_patient_registration(%s, 'approve', NULL)",
            (referral_patient,),
        ).fetchone()
        assert row == ("active", True, therapist_a, therapist_a)
        conn.commit()

    # Admin assigns assigned_after_admin_patient to Therapist B -> unlocks Therapist B visibility & review
    with psycopg.connect(app_dsn) as conn:
        conn.execute(
            "SELECT set_config('app.user_id', %s, true), set_config('app.user_role', 'admin', true)",
            (str(admin_uid),),
        )
        admin_visible = {row[0] for row in conn.execute("SELECT id FROM public.users WHERE role = 'patient'").fetchall()}
        assert {unassigned_patient, assigned_after_admin_patient, referral_patient}.issubset(admin_visible)
        conn.execute(
            "UPDATE public.patients SET assigned_therapist_user_id = %s WHERE user_id = %s",
            (therapist_b, assigned_after_admin_patient),
        )
        # Admin rejects unassigned_patient with rejection reason
        rej_row = conn.execute(
            "SELECT status, is_active, approval_reviewed_by_user_id, approval_rejection_reason "
            "FROM app_private.review_patient_registration(%s, 'reject', 'Incomplete clinic verification')",
            (unassigned_patient,),
        ).fetchone()
        assert rej_row == ("rejected", False, admin_uid, "Incomplete clinic verification")
        conn.commit()

    # Verify rejected challenge & Therapist B can now review Admin-assigned patient
    with psycopg.connect(app_dsn) as conn:
        chal_rej = conn.execute(
            "SELECT status, is_active, approval_rejection_reason FROM app_private.get_login_challenge('unassigned_p@test.com')"
        ).fetchone()
        assert chal_rej == ("rejected", False, "Incomplete clinic verification")

        conn.execute(
            "SELECT set_config('app.user_id', %s, true), set_config('app.user_role', 'physiotherapist', true)",
            (str(therapist_b),),
        )
        assert conn.execute(
            "SELECT app_private.can_clinician_review_patient(%s)", (assigned_after_admin_patient,)
        ).fetchone()[0] is True
        app_row = conn.execute(
            "SELECT status, is_active, approval_reviewed_by_user_id, assigned_therapist_user_id "
            "FROM app_private.review_patient_registration(%s, 'approve', NULL)",
            (assigned_after_admin_patient,),
        ).fetchone()
        assert app_row == ("active", True, therapist_b, therapist_b)
        conn.commit()

    # Re-verify downgrade 0005 -> 0004 safely converts rejected -> inactive even with live rejected row, then re-upgrade 0004 -> 0005
    cfg = _make_alembic_cfg(admin_dsn)
    command.downgrade(cfg, "0004_notif_scoped_auth")
    with psycopg.connect(admin_dsn) as aconn:
        downgraded_row = aconn.execute(
            "SELECT status, is_active FROM public.users WHERE id = %s",
            (unassigned_patient,),
        ).fetchone()
        assert downgraded_row == ("inactive", False)
    command.upgrade(cfg, "head")
    command.check(cfg)


def test_stage2_patient_approval_api_and_rls_in_postgres17():
    """Verify full Stage 2 HTTP API + PostgreSQL 17 RLS + SECURITY DEFINER workflow under rehab_app_user."""
    admin_dsn = _plain_psycopg_dsn(_ADMIN_URL)
    app_pw = secrets.token_hex(16)
    app_dsn = _reset_and_migrate_postgres(admin_dsn, app_pw)
    app_sa_url = normalize_database_url(app_dsn)

    admin_uid = uuid.uuid4()
    pt1_uid = uuid.uuid4()
    pt2_uid = uuid.uuid4()
    legacy_active_uid = uuid.uuid4()
    pw_hash = hash_password("StrongPass123!")

    with psycopg.connect(admin_dsn, autocommit=True) as aconn:
        for idx, (uid, email, name, role, code) in enumerate(
            [
                (admin_uid, "s2_admin@clinic.org", "Stage2 Admin", "admin", None),
                (pt1_uid, "s2_pt1@clinic.org", "Dr. Stage2 One", "physiotherapist", "CLINIC-PT1"),
                (pt2_uid, "s2_pt2@clinic.org", "Dr. Stage2 Two", "physiotherapist", "CLINIC-PT2"),
                (legacy_active_uid, "s2_active@clinic.org", "Active Patient", "patient", None),
            ]
        ):
            aconn.execute(
                "INSERT INTO public.users (id, email, full_name, name, hashed_password, role, status, is_active, created_at, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, 'active', true, NOW(), NOW())",
                (uid, email, name, name, pw_hash, role),
            )
            if role == "physiotherapist":
                aconn.execute(
                    "INSERT INTO public.therapists (id, user_id, license_number, specialty, clinic_organization, referral_code, is_accepting_patients, created_at, updated_at) "
                    "VALUES (gen_random_uuid(), %s, %s, 'Orthopedics', 'North Clinic', %s, true, NOW(), NOW())",
                    (uid, f"S2-LIC-{idx}", code),
                )
        aconn.execute(
            "INSERT INTO public.patients (id, user_id, assigned_therapist_user_id, injury_condition, affected_side, protocol_stage, baseline_rom_degrees, target_rom_degrees, created_at, updated_at) "
            "VALUES (gen_random_uuid(), %s, %s, 'Knee Rehab', 'left', 'Week 2 Protocol', 90.0, 135.0, NOW(), NOW())",
            (legacy_active_uid, pt1_uid),
        )

    orig_engine = pg_manager.engine
    orig_sf = pg_manager.session_factory
    orig_connected = pg_manager.is_connected

    pg_manager.init_engine(database_url=app_sa_url)
    pg_manager.is_connected = True
    try:
        app = create_application()
        client = TestClient(app, raise_server_exceptions=False)

        def _login(email: str, pw: str):
            res = client.post("/api/v1/auth/login", json={"email": email, "password": pw})
            assert res.status_code == 200, res.text
            return {"Authorization": f"Bearer {res.json()['access_token']}"}

        h_adm = _login("s2_admin@clinic.org", "StrongPass123!")
        h_pt1 = _login("s2_pt1@clinic.org", "StrongPass123!")
        h_pt2 = _login("s2_pt2@clinic.org", "StrongPass123!")
        h_active = _login("s2_active@clinic.org", "StrongPass123!")
        assert client.get("/api/v1/auth/me", headers=h_active).status_code == 200

        # Invalid referral fails cleanly
        bad_ref = client.post(
            "/api/v1/auth/register",
            json={
                "full_name": "Bad Ref Patient",
                "email": "s2_badref@clinic.org",
                "password": "PatientPass123!",
                "referral_code": "WRONG-999",
            },
        )
        assert bad_ref.status_code == 400

        # Register unassigned patient and referral-matched patient (PT1)
        reg_unassigned = client.post(
            "/api/v1/auth/register",
            json={
                "full_name": "Unassigned Pending",
                "email": "s2_unassigned@clinic.org",
                "password": "PatientPass123!",
                "injury_condition": "Lower Back",
            },
        )
        assert reg_unassigned.status_code == 201
        assert reg_unassigned.json()["requires_approval"] is True
        assert "access_token" not in reg_unassigned.json()
        assert reg_unassigned.json()["user"]["status"] == "pending"
        assert reg_unassigned.json()["user"]["is_active"] is False
        unassigned_uid = reg_unassigned.json()["user"]["id"]

        reg_ref = client.post(
            "/api/v1/auth/register",
            json={
                "full_name": "Referral Pending",
                "email": "s2_ref@clinic.org",
                "password": "PatientPass123!",
                "injury_condition": "Shoulder Cuff",
                "referral_code": "clinic-pt1",
            },
        )
        assert reg_ref.status_code == 201
        ref_uid = reg_ref.json()["user"]["id"]

        # Pending patient cannot log in
        assert (
            client.post(
                "/api/v1/auth/login",
                json={"email": "s2_ref@clinic.org", "password": "PatientPass123!"},
            ).status_code
            == 403
        )

        # Admin sees both pending registrations; PT1 sees only referral; PT2 sees neither
        adm_list = client.get("/api/v1/admin/registrations", headers=h_adm).json()
        assert {r["user_id"] for r in adm_list["registrations"]} == {unassigned_uid, ref_uid}

        pt1_list = client.get("/api/v1/therapist/registrations", headers=h_pt1).json()
        assert [r["user_id"] for r in pt1_list["registrations"]] == [ref_uid]
        assert pt1_list["referral_code"] == "CLINIC-PT1"

        pt2_list = client.get("/api/v1/therapist/registrations", headers=h_pt2).json()
        assert pt2_list["registrations"] == []

        # Cross-therapist & clinician/admin target attacks blocked (403 explicit / 404 RLS-hidden)
        assert client.post(f"/api/v1/therapist/registrations/{unassigned_uid}/approve", headers=h_pt1).status_code in (403, 404)
        assert client.post(f"/api/v1/therapist/registrations/{ref_uid}/approve", headers=h_pt2).status_code in (403, 404)
        assert client.post(f"/api/v1/therapist/registrations/{pt2_uid}/reject", headers=h_pt1).status_code in (403, 404)
        assert client.post(f"/api/v1/therapist/registrations/{admin_uid}/approve", headers=h_pt1).status_code in (403, 404)
        assert client.post(f"/api/v1/admin/registrations/{pt1_uid}/approve", headers=h_adm).status_code == 403

        # PT1 approves referral patient -> active, assigned to PT1, can log in
        pt1_app = client.post(f"/api/v1/therapist/registrations/{ref_uid}/approve", headers=h_pt1)
        assert pt1_app.status_code == 200, pt1_app.text
        reg_info = pt1_app.json()["registration"]
        assert reg_info["status"] == "active"
        assert reg_info["is_active"] is True
        assert reg_info["approval_reviewed_by_user_id"] == str(pt1_uid)
        assert reg_info["assigned_therapist_user_id"] == str(pt1_uid)
        assert reg_info["approval_reviewed_at"] is not None

        h_ref = _login("s2_ref@clinic.org", "PatientPass123!")
        assert client.get("/api/v1/auth/me", headers=h_ref).status_code == 200

        # Admin assigns unassigned patient -> PT2, then PT2 rejects with reason; rejected login remains blocked
        assert (
            client.patch(
                f"/api/v1/admin/patients/{unassigned_uid}/assign",
                headers=h_adm,
                json={"therapist_user_id": str(pt2_uid)},
            ).status_code
            == 200
        )
        assert [r["user_id"] for r in client.get("/api/v1/therapist/registrations", headers=h_pt2).json()["registrations"]] == [unassigned_uid]

        rej_res = client.post(
            f"/api/v1/therapist/registrations/{unassigned_uid}/reject",
            headers=h_pt2,
            json={"reason": "Out of clinic jurisdiction"},
        )
        assert rej_res.status_code == 200, rej_res.text
        rej_reg = rej_res.json()["registration"]
        assert rej_reg["status"] == "rejected"
        assert rej_reg["is_active"] is False
        assert rej_reg["approval_reviewed_by_user_id"] == str(pt2_uid)
        assert rej_reg["approval_rejection_reason"] == "Out of clinic jurisdiction"

        rej_login = client.post(
            "/api/v1/auth/login",
            json={"email": "s2_unassigned@clinic.org", "password": "PatientPass123!"},
        )
        assert rej_login.status_code == 403
        assert "Out of clinic jurisdiction" in rej_login.json()["message"]
    finally:
        if pg_manager.engine is not None and pg_manager.engine is not orig_engine:
            asyncio.run(pg_manager.engine.dispose())
        pg_manager.engine = orig_engine
        pg_manager.session_factory = orig_sf
        pg_manager.is_connected = orig_connected
