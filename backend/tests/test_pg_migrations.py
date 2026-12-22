"""Tests for Supabase PostgreSQL config, ORM schema, Alembic lifecycle, and Docker deployment config."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from backend.app.core.config import Settings, normalize_database_url
from backend.app.database.pg_base import Base
from backend.app.database.pg_connection import (
    PostgresDatabaseManager,
    extract_safe_pg_target,
    sanitize_postgres_error,
)
from backend.app.models.sql_models import SQL_MODELS
from backend.main import app

EXPECTED_TABLES = {
    "users",
    "patients",
    "therapists",
    "exercises",
    "exercise_assignments",
    "rehabilitation_sessions",
    "progress_records",
    "notifications",
    "notification_preferences",
    "appointments",
    "invoices",
    "invoice_line_items",
    "payments",
    "clinic_settings",
}

_REPO_ROOT = Path(__file__).resolve().parents[2]
_ALEMBIC_INI = _REPO_ROOT / "backend" / "alembic.ini"


def _make_alembic_config(sqlite_path: Path) -> Config:
    cfg = Config(str(_ALEMBIC_INI))
    # Escape '%' just in case tmp_path contains '%' for configparser interpolation
    db_url = f"sqlite:///{sqlite_path.as_posix()}"
    cfg.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))
    return cfg


def test_normalize_database_url_rewrites_and_enforces_supabase_ssl():
    raw_postgres = "postgres://postgres.proj:secret@db.proj.supabase.co:5432/postgres"
    normalized = normalize_database_url(raw_postgres)
    assert normalized == "postgresql+psycopg://postgres.proj:secret@db.proj.supabase.co:5432/postgres?sslmode=require"

    raw_pooler = "postgresql://postgres.proj:p@ss/w?rd#1@aws-0-ap-south-1.pooler.supabase.com:6543/postgres"
    normalized_pooler = normalize_database_url(raw_pooler)
    assert normalized_pooler is not None
    assert normalized_pooler.startswith("postgresql+psycopg://postgres.proj:")
    assert "p%40ss%2Fw%3Frd%231@" in normalized_pooler
    assert "sslmode=require" in normalized_pooler

    explicit_ssl = "postgresql://postgres:secret@db.proj.supabase.co:5432/postgres?sslmode=verify-full"
    assert normalize_database_url(explicit_ssl).endswith("sslmode=verify-full")

    assert normalize_database_url("sqlite:///./local.db") == "sqlite:///./local.db"

    with pytest.raises(ValueError, match="DATABASE_URL must start with"):
        normalize_database_url("mysql://user:pass@localhost:3306/db")


def test_production_rejects_local_or_sqlite_database_url(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("MONGODB_URI", raising=False)

    for bad_db_url in (
        "postgresql://user:pass@localhost:5432/rehab",
        "postgresql://user:pass@127.0.0.1:5432/rehab",
        "sqlite:///./test.db",
    ):
        env_file = tmp_path / ".env.bad"
        env_file.write_text(
            'ENVIRONMENT="production"\n'
            'MONGODB_URI="mongodb+srv://user:pass@cluster0.example.mongodb.net/ai_rehab_coach"\n'
            f'DATABASE_URL="{bad_db_url}"\n'
            'JWT_SECRET_KEY="0123456789abcdef0123456789abcdef0123456789abcdef"\n',
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="managed PostgreSQL/Supabase"):
            Settings(_env_file=str(env_file))

    good_env = tmp_path / ".env.good"
    good_env.write_text(
        'ENVIRONMENT="production"\n'
        'MONGODB_URI="mongodb+srv://user:pass@cluster0.example.mongodb.net/ai_rehab_coach"\n'
        'DATABASE_URL="postgresql://postgres.proj:StrongPass@aws-0-ap-south-1.pooler.supabase.com:6543/postgres"\n'
        'JWT_SECRET_KEY="0123456789abcdef0123456789abcdef0123456789abcdef"\n',
        encoding="utf-8",
    )
    loaded = Settings(_env_file=str(good_env))
    assert loaded.DATABASE_URL is not None
    assert loaded.DATABASE_URL.startswith("postgresql+psycopg://")
    assert "sslmode=require" in loaded.DATABASE_URL


def test_credential_redaction_helpers():
    secret_pw = "UltraSecretPgPassword123!"
    uri = f"postgresql+psycopg://postgres.proj:{secret_pw}@aws-0-ap-south-1.pooler.supabase.com:6543/postgres?sslmode=require"
    target = extract_safe_pg_target(uri)
    assert target == "aws-0-ap-south-1.pooler.supabase.com:6543/postgres"
    assert secret_pw not in target
    assert "postgres.proj" not in target

    exc = RuntimeError(f"failed connecting to {uri}")
    sanitized = sanitize_postgres_error(exc)
    assert secret_pw not in sanitized
    assert "***:***@" in sanitized


def test_pg_manager_pooler_sets_prepare_threshold_none(monkeypatch):
    captured = {}

    def fake_create_async_engine(url, **kwargs):
        captured["url"] = url
        captured["kwargs"] = kwargs
        return MagicMock()

    monkeypatch.setattr(
        "backend.app.database.pg_connection.create_async_engine",
        fake_create_async_engine,
    )
    manager = PostgresDatabaseManager()
    pooler_url = "postgresql+psycopg://postgres.proj:secret@aws-0-ap-south-1.pooler.supabase.com:6543/postgres?sslmode=require"
    manager.init_engine(pooler_url)

    assert captured["url"] == pooler_url
    assert captured["kwargs"]["pool_pre_ping"] is True
    assert captured["kwargs"]["connect_args"]["prepare_threshold"] is None


def test_pg_manager_health_and_session_lifecycle(monkeypatch):
    async def _run():
        manager = PostgresDatabaseManager()

        # Unconfigured DATABASE_URL
        monkeypatch.setattr("backend.app.database.pg_connection.settings.DATABASE_URL", None)
        unconfigured = await manager.check_health()
        assert unconfigured["status"] == "not_configured"
        assert unconfigured["database"] == "not-configured"

        # Mocked healthy Postgres engine
        secret_uri = "postgresql+psycopg://postgres:VerySecretPw@db.example.supabase.co:5432/postgres?sslmode=require"
        monkeypatch.setattr("backend.app.database.pg_connection.settings.DATABASE_URL", secret_uri)

        mock_conn = AsyncMock()
        mock_engine = MagicMock()

        @asynccontextmanager
        async def ok_connect():
            yield mock_conn

        mock_engine.connect = ok_connect
        manager.engine = mock_engine
        healthy = await manager.check_health()
        assert healthy["status"] == "connected"
        assert healthy["database"] == "db.example.supabase.co:5432/postgres"
        assert "VerySecretPw" not in healthy["details"]

        # Mocked failing Postgres engine redacts password
        @asynccontextmanager
        async def bad_connect():
            raise RuntimeError(f"auth failed for {secret_uri}")
            yield  # pragma: no cover

        mock_engine.connect = bad_connect
        disconnected = await manager.check_health()
        assert disconnected["status"] == "disconnected"
        assert "VerySecretPw" not in disconnected["details"]
        assert "<redacted-database-url>" in disconnected["details"]

        # Transactional session commit & rollback
        mock_session = AsyncMock()
        mock_session.get_bind = MagicMock(return_value=None)

        @asynccontextmanager
        async def fake_session_cm():
            yield mock_session

        manager.session_factory = fake_session_cm
        async with manager.session() as db:
            assert db is mock_session
        mock_session.commit.assert_awaited_once()

        mock_session.reset_mock()
        with pytest.raises(ValueError):
            async with manager.session():
                raise ValueError("force rollback")
        mock_session.rollback.assert_awaited_once()
        mock_session.commit.assert_not_awaited()

    asyncio.run(_run())


def test_postgres_health_endpoint_does_not_leak_secrets(monkeypatch):
    monkeypatch.setattr("backend.app.database.pg_connection.settings.DATABASE_URL", None)
    client = TestClient(app)
    resp = client.get("/api/v1/health/db/postgres")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["status"] == "not_configured"
    assert payload["database"] == "not-configured"


def test_sql_models_count_and_alembic_upgrade_downgrade_and_constraints(tmp_path):
    assert len(SQL_MODELS) == 14
    assert set(Base.metadata.tables.keys()) == EXPECTED_TABLES

    db_file = tmp_path / "phase_c_migration_test.db"
    cfg = _make_alembic_config(db_file)

    # Upgrade to head and confirm zero drift against Base.metadata
    command.upgrade(cfg, "head")
    command.check(cfg)

    sync_engine = create_engine(f"sqlite:///{db_file.as_posix()}")
    inspector = inspect(sync_engine)
    created_tables = set(inspector.get_table_names())
    assert EXPECTED_TABLES.issubset(created_tables)
    assert "alembic_version" in created_tables

    # Verify foreign keys on key dependent tables
    patient_fks = {fk["referred_table"] for fk in inspector.get_foreign_keys("patients")}
    assert patient_fks == {"users"}

    invoice_fks = {fk["referred_table"] for fk in inspector.get_foreign_keys("invoices")}
    assert {"users", "patients"}.issubset(invoice_fks)

    payment_fks = {fk["referred_table"] for fk in inspector.get_foreign_keys("payments")}
    assert {"invoices", "users"}.issubset(payment_fks)

    u_patient = "11111111111111111111111111111111"
    u_therapist = "22222222222222222222222222222222"
    p_profile = "33333333333333333333333333333333"
    inv_id = "44444444444444444444444444444444"

    # Verify CHECK constraints & UNIQUE constraints enforce integrity
    with sync_engine.begin() as conn:
        conn.execute(text("PRAGMA foreign_keys=ON"))
        conn.execute(
            text(
                "INSERT INTO users (id, email, full_name, hashed_password, role, status, is_active, created_at, updated_at) "
                f"VALUES ('{u_patient}', 'p@clinic.org', 'Pat One', 'hash', 'patient', 'active', 1, '2026-01-01', '2026-01-01'), "
                f"('{u_therapist}', 't@clinic.org', 'Dr. T', 'hash', 'physiotherapist', 'active', 1, '2026-01-01', '2026-01-01')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO patients (id, user_id, assigned_therapist_user_id, injury_condition, affected_side, protocol_stage, baseline_rom_degrees, target_rom_degrees, created_at, updated_at) "
                f"VALUES ('{p_profile}', '{u_patient}', '{u_therapist}', 'Rotator Cuff Tear', 'right', 'Week 1 Protocol', 90.0, 135.0, '2026-01-01', '2026-01-01')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO invoices ("
                "id, invoice_number, patient_user_id, patient_profile_id, patient_name, invoice_date, due_date, currency, "
                "description, quantity, unit_price, subtotal, discount_amount, tax_rate_pct, tax_amount, total_amount, amount_paid, balance_due, "
                "subtotal_cents, discount_cents, tax_cents, total_cents, amount_paid_cents, balance_due_cents, "
                "status, created_by_user_id, created_by_role, created_at, updated_at"
                ") VALUES ("
                f"'{inv_id}', 'INV-001', '{u_patient}', '{p_profile}', 'Pat One', '2026-01-01', '2026-01-15', 'USD', "
                "'Physio Session', 1, 10.0, 10.0, 0.0, 0.0, 0.0, 10.0, 0.0, 10.0, "
                "1000, 0, 0, 1000, 0, 1000, "
                f"'unpaid', '{u_therapist}', 'physiotherapist', '2026-01-01', '2026-01-01'"
                ")"
            )
        )

    # Invalid role blocked by CHECK constraint
    with pytest.raises(IntegrityError):
        with sync_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (id, email, full_name, hashed_password, role, status, is_active, created_at, updated_at) "
                    "VALUES ('55555555555555555555555555555555', 'bad@clinic.org', 'Bad', 'hash', 'superuser', 'active', 1, '2026-01-01', '2026-01-01')"
                )
            )

    # Non-positive payment rejected by CHECK constraint
    with pytest.raises(IntegrityError):
        with sync_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO payments ("
                    "id, payment_number, invoice_id, invoice_number, patient_user_id, patient_name, amount, amount_cents, currency, payment_method, "
                    "payment_date, status, recorded_by_user_id, recorded_by_name, created_at, updated_at"
                    ") VALUES ("
                    f"'66666666666666666666666666666666', 'PAY-001', '{inv_id}', 'INV-001', '{u_patient}', 'Pat One', 0.0, 0, 'USD', 'cash', "
                    f"'2026-01-01', 'completed', '{u_therapist}', 'Dr. T', '2026-01-01', '2026-01-01'"
                    ")"
                )
            )

    # Duplicate email rejected by unique constraint
    with pytest.raises(IntegrityError):
        with sync_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (id, email, full_name, hashed_password, role, status, is_active, created_at, updated_at) "
                    "VALUES ('77777777777777777777777777777777', 'p@clinic.org', 'Dup', 'hash', 'patient', 'active', 1, '2026-01-01', '2026-01-01')"
                )
            )

    sync_engine.dispose()

    # Downgrade to base cleanly drops all 14 application tables, then re-upgrade restores them
    command.downgrade(cfg, "base")
    sync_engine_after_down = create_engine(f"sqlite:///{db_file.as_posix()}")
    remaining_tables = set(inspect(sync_engine_after_down).get_table_names())
    assert EXPECTED_TABLES.isdisjoint(remaining_tables)
    sync_engine_after_down.dispose()

    command.upgrade(cfg, "head")
    sync_engine_after_up = create_engine(f"sqlite:///{db_file.as_posix()}")
    restored_tables = set(inspect(sync_engine_after_up).get_table_names())
    assert EXPECTED_TABLES.issubset(restored_tables)
    sync_engine_after_up.dispose()


def test_legacy_platform_manifests_removed_and_dockerfile_preserved():
    railway_toml = _REPO_ROOT / "railway.toml"
    render_yaml = _REPO_ROOT / "render.yaml"
    dockerfile = _REPO_ROOT / "backend" / "Dockerfile"
    assert not railway_toml.exists()
    assert not render_yaml.exists()
    assert dockerfile.is_file()

    content = dockerfile.read_text(encoding="utf-8")
    assert "backend.main:app" in content
    assert "--proxy-headers" in content
    assert "USER appuser" in content
    assert "VITE_API_BASE_URL=/api/v1" in content


def test_production_settings_accepts_supabase_without_mongodb_uri(monkeypatch):
    """Production boots with DATABASE_URL configured even without MONGODB_URI."""
    monkeypatch.delenv("MONGODB_URI", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    prod = Settings(
        _env_file=None,
        ENVIRONMENT="production",
        DEBUG=False,
        DATABASE_URL="postgresql://postgres.projref:StrongPass123@aws-0-eu-west-2.pooler.supabase.com:6543/postgres",
        JWT_SECRET_KEY="0123456789abcdef0123456789abcdef_prod_secret",
    )
    assert prod.DATABASE_URL.startswith("postgresql+psycopg://")
    assert prod.BACKEND_CORS_ORIGINS == []


def test_windows_uvicorn_uses_selector_event_loop_for_psycopg(monkeypatch):
    """Verify Windows Uvicorn startup resolves SelectorEventLoop (not ProactorEventLoop)."""
    import asyncio
    import sys
    import uvicorn.config
    import uvicorn.loops.asyncio as ula
    from backend.app.database.pg_connection import configure_windows_selector_event_loop

    if sys.platform == "win32":
        configure_windows_selector_event_loop()
        assert isinstance(asyncio.get_event_loop_policy(), asyncio.WindowsSelectorEventLoopPolicy)
        assert ula.asyncio_loop_factory(use_subprocess=False) is asyncio.SelectorEventLoop

        cfg = uvicorn.config.Config("backend.main:app", loop="auto", reload=False)
        cfg.load_app()
        loop_factory = cfg.get_loop_factory()
        assert loop_factory is asyncio.SelectorEventLoop
    else:
        # On non-Windows platforms, configure_windows_selector_event_loop must be a no-op
        orig_factory = ula.asyncio_loop_factory
        configure_windows_selector_event_loop()
        assert ula.asyncio_loop_factory is orig_factory

    # Also verify non-win32 guard returns immediately without altering Uvicorn on Linux
    monkeypatch.setattr(sys, "platform", "linux")
    sentinel = object()
    monkeypatch.setattr(ula, "asyncio_loop_factory", sentinel)
    configure_windows_selector_event_loop()
    assert ula.asyncio_loop_factory is sentinel


def test_stage1_patient_approval_schema_constraints_and_rollback(tmp_path):
    """Stage 1: verify 0005 status check constraint, audit/scope/referral columns, and downgrade safety."""
    import uuid
    from backend.app.models.user import UserStatus

    assert {s.value for s in UserStatus} == {"pending", "active", "inactive", "rejected"}

    sqlite_db = tmp_path / "stage1_approval.db"
    cfg = _make_alembic_config(sqlite_db)
    command.upgrade(cfg, "head")
    command.check(cfg)

    engine = create_engine(f"sqlite:///{sqlite_db.as_posix()}")
    try:
        insp = inspect(engine)
        user_cols = {col["name"] for col in insp.get_columns("users")}
        patient_cols = {col["name"] for col in insp.get_columns("patients")}
        therapist_cols = {col["name"] for col in insp.get_columns("therapists")}
        assert {
            "approval_reviewed_by_user_id",
            "approval_reviewed_at",
            "approval_rejection_reason",
        }.issubset(user_cols)
        assert {"requested_therapist_user_id", "clinic_organization"}.issubset(patient_cols)
        assert "referral_code" in therapist_cols

        # Accept pending, active, inactive, rejected; reject unknown statuses
        with engine.begin() as conn:
            for st, is_act in [("pending", False), ("active", True), ("inactive", False), ("rejected", False)]:
                uid = str(uuid.uuid4())
                conn.execute(
                    text(
                        "INSERT INTO users (id, email, full_name, hashed_password, role, status, is_active, created_at, updated_at) "
                        "VALUES (:id, :email, 'Test User', '$2b$12$abcdefghijklmnopqrstuuABCDEFGHIJKLMNOPQRSTUVWXYZ01234', 'patient', :st, :act, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                    ),
                    {"id": uid, "email": f"{st}@example.com", "st": st, "act": is_act},
                )

        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO users (id, email, full_name, hashed_password, role, status, is_active, created_at, updated_at) "
                        "VALUES (:id, 'badstatus@example.com', 'Bad User', '$2b$12$abcdefghijklmnopqrstuuABCDEFGHIJKLMNOPQRSTUVWXYZ01234', 'patient', 'approved', 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                    ),
                    {"id": str(uuid.uuid4())},
                )
    finally:
        engine.dispose()

    # Reversible downgrade to 0004 safely converts 'rejected' -> 'inactive' (still disabled), drops Stage 1 columns cleanly,
    # and re-upgrade restores them with zero drift
    command.downgrade(cfg, "0004_notif_scoped_auth")
    engine_0004 = create_engine(f"sqlite:///{sqlite_db.as_posix()}")
    try:
        insp_0004 = inspect(engine_0004)
        assert "approval_reviewed_by_user_id" not in {c["name"] for c in insp_0004.get_columns("users")}
        assert "requested_therapist_user_id" not in {c["name"] for c in insp_0004.get_columns("patients")}
        assert "referral_code" not in {c["name"] for c in insp_0004.get_columns("therapists")}
        with engine_0004.connect() as conn:
            row = conn.execute(
                text("SELECT status, is_active FROM users WHERE email = 'rejected@example.com'")
            ).fetchone()
            assert row == ("inactive", 0)
    finally:
        engine_0004.dispose()

    command.upgrade(cfg, "head")
    command.check(cfg)


def test_exception_handler_and_middleware_redact_postgres_secrets_without_motor(monkeypatch):
    """Verify global exception handling uses sanitize_postgres_error without importing motor."""
    from fastapi import FastAPI
    from backend.app.core import exceptions as exc_mod
    from backend.app.core import middleware as mw_mod

    assert not hasattr(exc_mod, "sanitize_connection_error")
    assert not hasattr(mw_mod, "sanitize_connection_error")

    logged_errors = []
    monkeypatch.setattr(mw_mod.logger, "error", lambda msg, *a, **kw: logged_errors.append(str(msg)))

    test_app = FastAPI()
    test_app.add_middleware(mw_mod.UnhandledExceptionMiddleware)
    exc_mod.register_exception_handlers(test_app)

    @test_app.get("/api/v1/test-boom-redaction")
    async def _boom():
        raise RuntimeError("psycopg failed for postgresql+psycopg://rehab_app_user:TopSecret99@db.example:5432/postgres")

    test_client = TestClient(test_app, raise_server_exceptions=False)
    resp = test_client.get("/api/v1/test-boom-redaction")
    assert resp.status_code == 500
    assert "TopSecret99" not in resp.text
    assert logged_errors and "***:***@" in logged_errors[0]
    assert "TopSecret99" not in logged_errors[0]
    assert resp.json()["message"] == "An unexpected internal error occurred"
