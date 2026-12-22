"""Health check endpoint routes (PostgreSQL primary)."""

from fastapi import APIRouter
from backend.app.core.config import settings
from backend.app.database.pg_connection import pg_manager
from backend.app.schemas.health import DatabaseHealth, HealthResponse

router = APIRouter(tags=["Health"])


def _sanitize_health_details(db_health_info: dict) -> str:
    """Redact internal host/exception diagnostics from unauthenticated production health checks."""
    if settings.ENVIRONMENT.strip().lower() == "production":
        return (
            "PostgreSQL database connected"
            if db_health_info.get("status") == "connected"
            else "Database connectivity check failed"
        )
    return db_health_info.get("details", "")


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Application & Database Health Check",
    description="Returns the operational status, environment, version, and primary PostgreSQL connection status.",
)
async def get_health_status() -> HealthResponse:
    """Return backend operational and primary PostgreSQL database health status."""
    db_health_info = await pg_manager.check_health()
    db_health = DatabaseHealth(
        status=db_health_info["status"],
        database=db_health_info["database"],
        details=_sanitize_health_details(db_health_info),
    )

    return HealthResponse(
        status="ok",
        message="AI Rehabilitation Coach backend is running",
        environment=settings.ENVIRONMENT,
        version=settings.VERSION,
        database=db_health,
    )


@router.get(
    "/health/db",
    response_model=DatabaseHealth,
    summary="Database Connection Health Check",
    description="Returns primary PostgreSQL / Supabase connection status without exposing credentials.",
)
async def get_db_health_status() -> DatabaseHealth:
    """Return live primary database health check."""
    db_health_info = await pg_manager.check_health()
    return DatabaseHealth(
        status=db_health_info["status"],
        database=db_health_info["database"],
        details=_sanitize_health_details(db_health_info),
    )


@router.get(
    "/health/db/postgres",
    response_model=DatabaseHealth,
    summary="PostgreSQL / Supabase Connection Health Check",
    description="Returns PostgreSQL / Supabase connectivity status without exposing credentials.",
)
async def get_postgres_health_status() -> DatabaseHealth:
    """Return live PostgreSQL / Supabase database health check."""
    pg_health = await pg_manager.check_health()
    return DatabaseHealth(
        status=pg_health["status"],
        database=pg_health["database"],
        details=_sanitize_health_details(pg_health),
    )
