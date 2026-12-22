"""Asynchronous PostgreSQL / Supabase connection and session management using SQLAlchemy 2.x."""

import asyncio
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar, Token
import re
import sys

def configure_windows_selector_event_loop() -> None:
    """Ensure Windows asyncio + Uvicorn use SelectorEventLoop for psycopg async."""
    if sys.platform != "win32":
        return

    if hasattr(asyncio, "WindowsSelectorEventLoopPolicy"):
        try:
            if not isinstance(asyncio.get_event_loop_policy(), asyncio.WindowsSelectorEventLoopPolicy):
                asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        except Exception:
            pass

    # Uvicorn >= 0.36 ignores WindowsSelectorEventLoopPolicy when use_subprocess=False
    # and hardcodes ProactorEventLoop in uvicorn.loops.asyncio.asyncio_loop_factory.
    # Because uvicorn.run() calls config.load_app() before Server.run(), configuring
    # the factory here ensures `uvicorn backend.main:app` uses SelectorEventLoop.
    try:
        import uvicorn.loops.asyncio as uvicorn_asyncio_loops

        def _windows_selector_loop_factory(use_subprocess: bool = False):
            return asyncio.SelectorEventLoop

        uvicorn_asyncio_loops.asyncio_loop_factory = _windows_selector_loop_factory
    except Exception:
        pass


configure_windows_selector_event_loop()
from typing import Any, AsyncGenerator, Dict, Optional, Tuple
from urllib.parse import urlparse

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from backend.app.core.config import settings
from backend.app.core.logging import logger

_PG_URI_CREDS_RE = re.compile(r"(postgres(?:ql)?(?:\+\w+)?://)([^:\s/@]+):([^@\s/]+)@", re.IGNORECASE)

# Per-request database security context (populated only from verified JWT or internal auth stage)
_db_user_id_ctx: ContextVar[Optional[str]] = ContextVar("db_user_id", default=None)
_db_user_role_ctx: ContextVar[Optional[str]] = ContextVar("db_user_role", default=None)
_db_auth_stage_ctx: ContextVar[Optional[str]] = ContextVar("db_auth_stage", default=None)


def get_db_request_context() -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """Return (user_id, user_role, auth_stage) for the current async execution context."""
    return _db_user_id_ctx.get(), _db_user_role_ctx.get(), _db_auth_stage_ctx.get()


def set_db_request_context(
    *,
    user_id: Optional[str] = None,
    user_role: Optional[str] = None,
    auth_stage: Optional[str] = None,
) -> Tuple[Token, Token, Token]:
    """Set request-scoped DB RLS identity contextvars and return reset tokens."""
    t_uid = _db_user_id_ctx.set(str(user_id).strip() if user_id else None)
    t_role = _db_user_role_ctx.set(str(user_role).strip().lower() if user_role else None)
    t_stage = _db_auth_stage_ctx.set(str(auth_stage).strip().lower() if auth_stage else None)
    return t_uid, t_role, t_stage


def reset_db_request_context(tokens: Tuple[Token, Token, Token]) -> None:
    """Restore previous DB RLS identity contextvars safely."""
    t_uid, t_role, t_stage = tokens
    _db_user_id_ctx.reset(t_uid)
    _db_user_role_ctx.reset(t_role)
    _db_auth_stage_ctx.reset(t_stage)


@contextmanager
def db_request_context(
    *,
    user_id: Optional[str] = None,
    user_role: Optional[str] = None,
    auth_stage: Optional[str] = None,
):
    """Context manager scoping DB RLS identity safely within a single async call/block."""
    tokens = set_db_request_context(
        user_id=user_id,
        user_role=user_role,
        auth_stage=auth_stage,
    )
    try:
        yield
    finally:
        reset_db_request_context(tokens)


async def apply_pg_rls_session_context(db_session: AsyncSession) -> None:
    """Apply transaction-local (SET LOCAL) RLS identity settings on PostgreSQL connections.

    Uses ``set_config(..., is_local => true)`` so pooled connections (including PgBouncer
    Transaction Pooler) reset identity automatically at commit or rollback and never leak
    identity across requests.
    """
    bind = db_session.get_bind()
    dialect_name = getattr(getattr(bind, "dialect", None), "name", None)
    if dialect_name != "postgresql":
        return

    uid, role, auth_stage = get_db_request_context()
    await db_session.execute(
        text(
            "SELECT "
            "set_config('app.user_id', :uid, true), "
            "set_config('app.user_role', :role, true), "
            "set_config('app.auth_stage', :stage, true)"
        ),
        {
            "uid": uid or "",
            "role": role or "",
            "stage": auth_stage or "",
        },
    )


def extract_safe_pg_target(url: Optional[str]) -> str:
    """Return 'host:port/dbname' without ever including username or password."""
    if not url:
        return "not-configured"
    if url.startswith("sqlite"):
        return "sqlite"
    try:
        parsed = urlparse(url)
        host = parsed.hostname or "unknown"
        port = f":{parsed.port}" if parsed.port else ""
        dbname = parsed.path.lstrip("/") or "postgres"
        return f"{host}{port}/{dbname}"
    except Exception:
        return "unknown"


def sanitize_postgres_error(exc: Exception) -> str:
    """Redact credentials and connection strings from PostgreSQL exception messages."""
    raw = str(exc) if exc else type(exc).__name__
    for secret_url in (settings.DATABASE_URL, getattr(settings, "DATABASE_MIGRATION_URL", None)):
        if secret_url and secret_url in raw:
            raw = raw.replace(secret_url, "<redacted-database-url>")
    raw = _PG_URI_CREDS_RE.sub(r"\1***:***@", raw)
    return f"{type(exc).__name__}: {raw}" if raw else type(exc).__name__


class PostgresDatabaseManager:
    """Manages async SQLAlchemy 2.x engine and AsyncSession lifecycle."""

    def __init__(self) -> None:
        self.engine: Optional[AsyncEngine] = None
        self.session_factory: Optional[async_sessionmaker[AsyncSession]] = None
        self.is_connected: bool = False

    def init_engine(self, database_url: Optional[str] = None) -> Optional[AsyncEngine]:
        """Configure the AsyncEngine and session factory without exposing credentials."""
        target_url = database_url if database_url is not None else settings.DATABASE_URL
        if not target_url:
            self.engine = None
            self.session_factory = None
            self.is_connected = False
            return None

        safe_target = extract_safe_pg_target(target_url)
        logger.info(f"Configuring PostgreSQL async engine (target: '{safe_target}')...")

        engine_kwargs: Dict[str, Any] = {
            "echo": settings.DATABASE_ECHO,
            "pool_pre_ping": True,
        }

        if target_url.startswith("sqlite"):
            engine_kwargs["future"] = True
            if ":memory:" in target_url:
                engine_kwargs["poolclass"] = StaticPool
                engine_kwargs["connect_args"] = {"check_same_thread": False}
        else:
            parsed = urlparse(target_url)
            host = (parsed.hostname or "").lower()
            connect_args: Dict[str, Any] = {
                "connect_timeout": settings.DATABASE_TIMEOUT_SECONDS,
            }
            # Supabase Transaction Pooler (PgBouncer on port 6543) disables server-side prepared statements
            if parsed.port == 6543 or "pooler.supabase.com" in host:
                connect_args["prepare_threshold"] = None

            engine_kwargs.update(
                {
                    "pool_size": settings.DATABASE_POOL_SIZE,
                    "max_overflow": settings.DATABASE_MAX_OVERFLOW,
                    "pool_recycle": settings.DATABASE_POOL_RECYCLE,
                    "connect_args": connect_args,
                }
            )

        self.engine = create_async_engine(target_url, **engine_kwargs)
        if target_url.startswith("sqlite"):
            @event.listens_for(self.engine.sync_engine, "connect")
            def _set_sqlite_pragma(dbapi_connection, _connection_record):
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.close()
        self.session_factory = async_sessionmaker(
            bind=self.engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
        return self.engine

    async def connect(self, database_url: Optional[str] = None) -> bool:
        """Verify live PostgreSQL connectivity via SELECT 1."""
        if self.engine is None or database_url is not None:
            self.init_engine(database_url=database_url)
        if self.engine is None:
            self.is_connected = False
            return False

        try:
            async with self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            self.is_connected = True
            logger.info(
                f"Successfully connected to PostgreSQL database (target: '{extract_safe_pg_target(database_url or settings.DATABASE_URL)}')."
            )
            return True
        except Exception as exc:
            self.is_connected = False
            logger.warning(
                f"PostgreSQL connection check failed: {sanitize_postgres_error(exc)}"
            )
            return False

    async def disconnect(self) -> None:
        """Dispose async connection pool cleanly."""
        if self.engine is not None:
            logger.info("Disposing PostgreSQL async engine pool...")
            await self.engine.dispose()
            self.engine = None
            self.session_factory = None
            self.is_connected = False
            logger.info("PostgreSQL engine pool disposed.")

    async def check_health(self) -> Dict[str, Any]:
        """Return credential-free live health status for PostgreSQL."""
        safe_target = extract_safe_pg_target(settings.DATABASE_URL)
        if not settings.DATABASE_URL:
            return {
                "status": "not_configured",
                "database": safe_target,
                "details": "DATABASE_URL is not configured",
            }
        if self.engine is None:
            self.init_engine()
        if self.engine is None:
            return {
                "status": "disconnected",
                "database": safe_target,
                "details": "PostgreSQL engine not initialized",
            }
        try:
            async with self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            self.is_connected = True
            return {
                "status": "connected",
                "database": safe_target,
                "details": "PostgreSQL connection healthy",
            }
        except Exception as exc:
            self.is_connected = False
            return {
                "status": "disconnected",
                "database": safe_target,
                "details": (
                    "PostgreSQL connectivity check failed"
                    if settings.ENVIRONMENT.strip().lower() == "production"
                    else sanitize_postgres_error(exc)
                ),
            }

    @asynccontextmanager
    async def session(self) -> AsyncGenerator[AsyncSession, None]:
        """Provide a transactional AsyncSession context manager with automatic rollback."""
        if self.session_factory is None:
            self.init_engine()
        if self.session_factory is None:
            raise RuntimeError("PostgreSQL session factory is unavailable (DATABASE_URL not configured).")

        async with self.session_factory() as db_session:
            try:
                await apply_pg_rls_session_context(db_session)
                yield db_session
                await db_session.commit()
            except Exception:
                await db_session.rollback()
                raise


pg_manager = PostgresDatabaseManager()


async def get_async_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an async SQLAlchemy session per request."""
    if pg_manager.session_factory is None:
        pg_manager.init_engine()
    if pg_manager.session_factory is None:
        raise RuntimeError("PostgreSQL session factory is unavailable (DATABASE_URL not configured).")

    async with pg_manager.session_factory() as session:
        try:
            await apply_pg_rls_session_context(session)
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
