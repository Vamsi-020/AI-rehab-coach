"""FastAPI application factory module."""

from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator, Optional
from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from backend.app.core.config import settings
from backend.app.core.exceptions import register_exception_handlers
from backend.app.core.logging import logger
from backend.app.core.middleware import (
    RateLimiterMiddleware,
    SecurityHeadersMiddleware,
    UnhandledExceptionMiddleware,
)
from backend.app.database.pg_connection import (
    pg_manager,
    reset_db_request_context,
    set_db_request_context,
)
from backend.app.routes.api_v1 import api_v1_router


class _RequestRLSContextResetMiddleware:
    """Pure ASGI middleware guaranteeing per-request RLS ContextVars are cleanly reset."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        tokens = set_db_request_context(user_id=None, user_role=None, auth_stage=None)
        try:
            await self.app(scope, receive, send)
        finally:
            reset_db_request_context(tokens)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan manager for startup and shutdown events."""
    logger.info(
        f"Starting {settings.PROJECT_NAME} v{settings.VERSION} [{settings.ENVIRONMENT}]..."
    )
    logger.info(f"CORS origins configured: {settings.BACKEND_CORS_ORIGINS}")

    # Audit JWT Secret key strength
    if "CHANGE_ME" in settings.JWT_SECRET_KEY or len(settings.JWT_SECRET_KEY) < 32:
        logger.warning(
            "SECURITY NOTICE: Default or low-entropy JWT_SECRET_KEY detected. "
            "Ensure a high-entropy secret is configured in backend/.env for production."
        )

    # Initialize primary async PostgreSQL / Supabase connection
    await pg_manager.connect()

    yield

    # Cleanly close active PostgreSQL connection pool
    await pg_manager.disconnect()
    logger.info(f"Shutting down {settings.PROJECT_NAME}...")


_DEFAULT_FRONTEND_DIST_DIR = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def _mount_frontend_spa(app: FastAPI, dist_dir: Path) -> None:
    """Serve built Vite assets and SPA index.html from FastAPI without intercepting /api/* routes."""
    resolved_dist = dist_dir.resolve()
    index_file = resolved_dist / "index.html"
    assets_dir = resolved_dist / "assets"

    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    if not index_file.is_file():
        return

    no_cache_headers = {"Cache-Control": "no-store, no-cache, must-revalidate"}

    @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    def serve_frontend_root():
        return FileResponse(index_file, headers=no_cache_headers)

    @app.api_route("/{full_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    def serve_frontend_spa(full_path: str):
        normalized = full_path.lstrip("/")
        if normalized == "api" or normalized.startswith("api/"):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="API endpoint not found",
            )

        if normalized:
            try:
                candidate = (resolved_dist / normalized).resolve()
                if candidate.is_relative_to(resolved_dist) and candidate.is_file():
                    return FileResponse(candidate)
            except (OSError, ValueError):
                pass

        return FileResponse(index_file, headers=no_cache_headers)


def create_application(frontend_dist_dir: Optional[Path] = None) -> FastAPI:
    """Create, configure, and return the FastAPI application instance."""
    app = FastAPI(
        title=settings.PROJECT_NAME,
        version=settings.VERSION,
        description="AI Rehabilitation Coach - Physical therapy movement analysis and recovery guidance backend API.",
        openapi_url=f"{settings.API_V1_STR}/openapi.json" if settings.DEBUG else None,
        docs_url=f"{settings.API_V1_STR}/docs" if settings.DEBUG else None,
        redoc_url=f"{settings.API_V1_STR}/redoc" if settings.DEBUG else None,
        lifespan=lifespan,
    )

    # Register inner 500 handler inside SecurityHeaders/CORS so error responses keep CORS headers
    app.add_middleware(UnhandledExceptionMiddleware)

    # Register Security Middlewares (OWASP response headers + in-memory rate limiting)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RateLimiterMiddleware, bypass_in_tests=True)

    # Configure hardened CORS Middleware (registered last so it wraps all responses as outermost layer)
    explicit_origins = [
        str(origin).strip().rstrip("/")
        for origin in (settings.BACKEND_CORS_ORIGINS or [])
        if str(origin).strip() and str(origin).strip() != "*"
    ]
    is_dev_env = settings.ENVIRONMENT.strip().lower() == "development"
    dev_loopback_regex = r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$" if is_dev_env else None
    if explicit_origins or dev_loopback_regex:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=explicit_origins,
            allow_origin_regex=dev_loopback_regex,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "Accept", "Origin", "X-Requested-With"],
            expose_headers=["Content-Length", "X-Request-ID"],
        )

    # Outermost ASGI middleware guarantees clean per-request RLS ContextVar isolation & reset
    app.add_middleware(_RequestRLSContextResetMiddleware)

    # Register custom and global exception handlers
    register_exception_handlers(app)

    # Legacy & Direct root health check (preserves exact Phase 1 behavior: GET /api/health)
    @app.get(
        "/api/health",
        tags=["Health"],
        summary="Root Health Check",
    )
    def root_health_check():
        return {
            "status": "ok",
            "message": "AI Rehabilitation Coach backend is running",
        }

    # Register API v1 modular router (includes /api/v1/health, /api/v1/..., etc.)
    app.include_router(api_v1_router, prefix=settings.API_V1_STR)

    # Serve single-domain built React/Vite frontend when dist/ exists (never shadows /api/* routes)
    dist_dir = frontend_dist_dir if frontend_dist_dir is not None else _DEFAULT_FRONTEND_DIST_DIR
    _mount_frontend_spa(app, dist_dir)

    return app
