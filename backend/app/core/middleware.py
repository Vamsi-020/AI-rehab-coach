"""Application security middlewares for FastAPI.

Includes:
- SecurityHeadersMiddleware: Injects OWASP recommended HTTP security headers.
- RateLimiterMiddleware: Lightweight sliding-window in-memory rate limiting to protect
  against brute-force and credential stuffing attacks on authentication endpoints.
"""

import os
import time
from collections import defaultdict
from typing import Dict, List, Tuple
from fastapi import Request, Response, status
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
from backend.app.core.config import settings
from backend.app.core.logging import logger
from backend.app.database.connection import sanitize_connection_error


_NO_STORE_PREFIXES = (
    "/api/v1/auth",
    "/api/v1/admin",
    "/api/v1/therapist",
    "/api/v1/assignments",
    "/api/v1/sessions",
    "/api/v1/progress",
    "/api/v1/notifications",
)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Injects OWASP-recommended HTTP security headers into every outgoing response."""

    async def dispatch(self, request: Request, call_next):
        response: Response = await call_next(request)

        # Prevent MIME-type sniffing
        response.headers["X-Content-Type-Options"] = "nosniff"

        # Prevent clickjacking by disallowing framing
        response.headers["X-Frame-Options"] = "DENY"

        # Legacy XSS protection for older browsers
        response.headers["X-XSS-Protection"] = "1; mode=block"

        # Referrer policy: send full URL for same-origin, origin only for cross-origin HTTPS
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

        # Permissions policy: camera and microphone restricted strictly to same origin (pose + two-way voice coaching)
        response.headers["Permissions-Policy"] = "camera=(self), microphone=(self), geolocation=()"

        # Enforce HSTS when served behind HTTPS / trusted proxy termination
        forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
        is_https = request.url.scheme == "https" or (settings.TRUST_PROXY_HEADERS and forwarded_proto == "https")
        if is_https:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"

        # Disable caching for authentication & private clinical API responses
        if any(request.url.path.startswith(prefix) for prefix in _NO_STORE_PREFIXES):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
            response.headers["Pragma"] = "no-cache"

        return response


class RateLimiterMiddleware(BaseHTTPMiddleware):
    """In-memory sliding window rate limiter for brute-force protection.

    Differentiates between sensitive authentication endpoints and general API endpoints.
    Bypassed in automated test environments.
    """

    def __init__(
        self,
        app,
        auth_limit: int = 30,
        auth_window_seconds: int = 60,
        general_limit: int = 200,
        general_window_seconds: int = 60,
        bypass_in_tests: bool = False,
    ):
        super().__init__(app)
        self.auth_limit = auth_limit
        self.auth_window = auth_window_seconds
        self.general_limit = general_limit
        self.general_window = general_window_seconds
        self.bypass_in_tests = bypass_in_tests
        # In-memory buckets: ip -> list of timestamps
        self._auth_buckets: Dict[str, List[float]] = defaultdict(list)
        self._general_buckets: Dict[str, List[float]] = defaultdict(list)
        self._last_evict_ts: float = time.time()

    def _evict_stale_buckets(self, now: float) -> None:
        """Bound memory growth by pruning IPs whose timestamps have completely expired."""
        if now - self._last_evict_ts < 60:
            return
        self._last_evict_ts = now
        auth_cutoff = now - self.auth_window
        gen_cutoff = now - self.general_window
        for key in [k for k, vals in self._auth_buckets.items() if not vals or vals[-1] <= auth_cutoff]:
            self._auth_buckets.pop(key, None)
        for key in [k for k, vals in self._general_buckets.items() if not vals or vals[-1] <= gen_cutoff]:
            self._general_buckets.pop(key, None)

    def _get_client_ip(self, request: Request) -> str:
        """Safely extract the client IP address without trusting spoofable headers by default."""
        if settings.TRUST_PROXY_HEADERS:
            forwarded = request.headers.get("X-Forwarded-For")
            if forwarded:
                candidate = forwarded.split(",")[0].strip()
                if candidate:
                    return candidate
        if request.client and request.client.host:
            return request.client.host
        return "127.0.0.1"

    def _is_rate_limited(self, ip: str, bucket: Dict[str, List[float]], limit: int, window: int) -> Tuple[bool, int]:
        """Check if request exceeds rate limit; purge old timestamps."""
        now = time.time()
        self._evict_stale_buckets(now)
        cutoff = now - window
        # Purge entries older than window
        timestamps = [ts for ts in bucket[ip] if ts > cutoff]
        bucket[ip] = timestamps

        if len(timestamps) >= limit:
            retry_after = int(window - (now - timestamps[0])) + 1
            return True, max(retry_after, 1)

        timestamps.append(now)
        return False, 0

    async def dispatch(self, request: Request, call_next):
        # Skip rate limiting ONLY in verified local/pytest test mode or health/OPTIONS checks
        # (never skip based on spoofable client HTTP headers like User-Agent).
        is_test_runtime = (
            self.bypass_in_tests
            and (
                settings.ENVIRONMENT.lower() == "testing"
                or bool(os.environ.get("PYTEST_CURRENT_TEST"))
            )
        )
        if (
            is_test_runtime
            or request.method == "OPTIONS"
            or request.url.path in ("/api/health", "/api/v1/health")
            or (
                request.method in ("GET", "HEAD")
                and (
                    request.url.path.startswith("/assets/")
                    or request.url.path in ("/favicon.svg", "/icons.svg")
                )
            )
        ):
            return await call_next(request)

        client_ip = self._get_client_ip(request)
        path = request.url.path

        # Sensitive endpoints (login & registration)
        is_auth_endpoint = path.startswith("/api/v1/auth/login") or path.startswith("/api/v1/auth/register")

        if is_auth_endpoint:
            limited, retry_after = self._is_rate_limited(
                client_ip, self._auth_buckets, self.auth_limit, self.auth_window
            )
            if limited:
                logger.warning(
                    f"Rate limit exceeded for client {client_ip} on auth endpoint {path}. "
                    f"Throttled for {retry_after}s."
                )
                return JSONResponse(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    content={
                        "status_code": 429,
                        "message": "Too many authentication attempts. Please wait a minute and try again.",
                        "error_type": "rate_limit_exceeded",
                        "retry_after_seconds": retry_after,
                    },
                    headers={"Retry-After": str(retry_after)},
                )
        else:
            limited, retry_after = self._is_rate_limited(
                client_ip, self._general_buckets, self.general_limit, self.general_window
            )
            if limited:
                return JSONResponse(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    content={
                        "status_code": 429,
                        "message": "Rate limit exceeded. Please wait a moment and try again.",
                        "error_type": "rate_limit_exceeded",
                        "retry_after_seconds": retry_after,
                    },
                    headers={"Retry-After": str(retry_after)},
                )

        return await call_next(request)


class UnhandledExceptionMiddleware:
    """Pure-ASGI inner exception guard that catches unexpected route errors inside CORSMiddleware.

    Without this inner guard, unhandled exceptions propagate past CORSMiddleware to
    Starlette's outer ServerErrorMiddleware, stripping Access-Control-Allow-Origin
    headers and causing browser fetch() calls to fail with 'Failed to fetch'.
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False

        async def _tracking_send(message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, _tracking_send)
        except Exception as exc:
            method = scope.get("method", "UNKNOWN")
            path = scope.get("path", "")
            logger.error(
                f"Unhandled server exception on {method} {path}: {sanitize_connection_error(exc)}",
            )
            if response_started:
                raise
            response = JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content={
                    "status": "error",
                    "message": "An unexpected internal error occurred",
                    "status_code": status.HTTP_500_INTERNAL_SERVER_ERROR,
                    "details": None,
                },
            )
            await response(scope, receive, send)
