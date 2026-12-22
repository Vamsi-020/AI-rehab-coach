"""Alembic migration environment supporting Supabase PostgreSQL and local test DBs."""

from logging.config import fileConfig
import os
import sys
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool

# Ensure repository root is importable regardless of working directory
_BACKEND_DIR = Path(__file__).resolve().parents[1]
_REPO_ROOT = _BACKEND_DIR.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from backend.app.core.config import normalize_database_url, settings  # noqa: E402
from backend.app.database.pg_base import Base  # noqa: E402
import backend.app.models.sql_models  # noqa: F401, E402  # Register all ORM models on Base.metadata

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _resolve_sqlalchemy_url() -> str:
    """Resolve database URL securely from Alembic config override, migration env var, or app settings."""
    configured = config.get_main_option("sqlalchemy.url")
    raw_url = (
        configured
        or os.environ.get("DATABASE_MIGRATION_URL")
        or settings.DATABASE_MIGRATION_URL
        or os.environ.get("DATABASE_URL")
        or settings.DATABASE_URL
    )
    if not raw_url:
        raise RuntimeError(
            "DATABASE_URL must be configured before running Alembic migrations."
        )
    normalized = normalize_database_url(raw_url)
    if not normalized:
        raise RuntimeError("Invalid empty DATABASE_URL for Alembic migration.")
    return normalized


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode without opening a live DB connection."""
    url = _resolve_sqlalchemy_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode using normalized URL."""
    url = _resolve_sqlalchemy_url()
    section = config.get_section(config.config_ini_section, {})
    # Escape '%' for configparser before passing to engine_from_config
    section["sqlalchemy.url"] = url

    connectable = engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            compare_server_default=True,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
