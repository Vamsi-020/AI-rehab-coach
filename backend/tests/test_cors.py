"""Tests for CORS middleware preflight, login headers, and production origin security."""

from unittest.mock import AsyncMock, MagicMock, patch

from bson import ObjectId
from fastapi.testclient import TestClient

from backend.app.core.config import Settings
from backend.app.core.security import hash_password


def test_cors_headers_on_frontend_origin(client):
    """Test that requests with Origin: http://localhost:5173 receive proper CORS headers."""
    headers = {
        "Origin": "http://localhost:5173",
        "Access-Control-Request-Method": "GET",
    }
    response = client.options("/api/health", headers=headers)
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert response.headers.get("access-control-allow-credentials") == "true"


def test_cors_on_actual_request(client):
    """Test actual GET request from frontend origin."""
    headers = {"Origin": "http://localhost:5173"}
    response = client.get("/api/health", headers=headers)
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_cors_preflight_login_for_local_frontend_origins(client):
    """OPTIONS /api/v1/auth/login must return 200 with Authorization & Content-Type allowed for local dev origins."""
    allowed_dev_origins = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
        "http://localhost:5174",
        "http://127.0.0.1:3000",
    ]
    for origin in allowed_dev_origins:
        res = client.options(
            "/api/v1/auth/login",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Authorization, Content-Type",
            },
        )
        assert res.status_code == 200, f"Preflight failed for {origin}: {res.status_code} {res.text}"
        assert res.headers.get("access-control-allow-origin") == origin
        assert res.headers.get("access-control-allow-origin") != "*"
        assert res.headers.get("access-control-allow-credentials") == "true"
        allow_headers = (res.headers.get("access-control-allow-headers") or "").lower()
        assert "authorization" in allow_headers
        assert "content-type" in allow_headers
        assert "POST" in (res.headers.get("access-control-allow-methods") or "")


def test_login_post_includes_cors_headers_for_allowed_origin(client):
    """POST /api/v1/auth/login returns 200 with exact Origin CORS headers on valid login."""
    user_doc = {
        "_id": ObjectId(),
        "email": "cors-patient@clinic.org",
        "full_name": "CORS Patient",
        "hashed_password": hash_password("PatientPass123!"),
        "role": "patient",
        "status": "active",
        "is_active": True,
    }
    users_col = MagicMock()
    users_col.find_one = AsyncMock(return_value=user_doc)

    with patch("backend.app.database.connection.db_manager.get_collection", return_value=users_col):
        res = client.post(
            "/api/v1/auth/login",
            headers={"Origin": "http://localhost:4173"},
            json={"email": "cors-patient@clinic.org", "password": "PatientPass123!"},
        )
    assert res.status_code == 200
    assert res.json().get("access_token")
    assert res.headers.get("access-control-allow-origin") == "http://localhost:4173"
    assert res.headers.get("access-control-allow-credentials") == "true"


def test_cors_blocks_untrusted_origin_and_preserves_production_lockdown(client):
    """External untrusted origins and non-listed origins in production must be rejected (400)."""
    disallowed = client.options(
        "/api/v1/auth/login",
        headers={
            "Origin": "https://evil.example.com",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Content-Type",
        },
    )
    assert disallowed.status_code == 400

    # Production environment rejects wildcard origins when credentials are enabled
    import pytest

    with pytest.raises(ValueError, match="wildcard"):
        Settings(
            ENVIRONMENT="production",
            DEBUG=False,
            MONGODB_URI="mongodb+srv://rehab:secret@cluster0.example.mongodb.net/ai_rehab_coach?retryWrites=true",
            JWT_SECRET_KEY="a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4",
            BACKEND_CORS_ORIGINS=["*"],
        )

    # Production environment must not enable dev loopback regex and normalizes trailing slashes
    prod_settings = Settings(
        ENVIRONMENT="production",
        DEBUG=False,
        MONGODB_URI="mongodb+srv://rehab:secret@cluster0.example.mongodb.net/ai_rehab_coach?retryWrites=true",
        JWT_SECRET_KEY="a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4",
        BACKEND_CORS_ORIGINS=["https://app.rehabcoach.example/"],
    )
    from backend.app.factory import create_application

    with patch("backend.app.factory.settings", prod_settings):
        prod_app = create_application()
    prod_client = TestClient(prod_app)

    prod_ok = prod_client.options(
        "/api/v1/auth/login",
        headers={
            "Origin": "https://app.rehabcoach.example",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Authorization, Content-Type",
        },
    )
    assert prod_ok.status_code == 200
    assert prod_ok.headers.get("access-control-allow-origin") == "https://app.rehabcoach.example"

    prod_local_rejected = prod_client.options(
        "/api/v1/auth/login",
        headers={
            "Origin": "http://localhost:4173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Content-Type",
        },
    )
    assert prod_local_rejected.status_code == 400
