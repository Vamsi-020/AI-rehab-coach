"""Phase 14 — Production Deployment Preparation Tests (Backend)."""

from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

import backend.main as backend_main
from backend.app.core.config import Settings

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_backend_main_exports_fastapi_app():
    assert backend_main.app is not None
    assert backend_main.app.title == "AI Rehabilitation Coach"


def test_production_openapi_docs_disabled():
    from backend.app.factory import create_application

    with patch("backend.app.factory.settings.DEBUG", False):
        prod_app = create_application()
        assert prod_app.openapi_url is None
        assert prod_app.docs_url is None
        assert prod_app.redoc_url is None


def test_production_health_db_redacts_internal_details():
    client = TestClient(backend_main.app, raise_server_exceptions=False)
    fake_disconnected = {
        "status": "disconnected",
        "database": "ai_rehab_coach",
        "details": "ServerSelectionTimeoutError: cluster0.secret.mongodb.net:27017 timed out",
    }
    with (
        patch("backend.app.routes.health.db_manager.check_health", AsyncMock(return_value=fake_disconnected)),
        patch("backend.app.routes.health.settings.ENVIRONMENT", "production"),
    ):
        res = client.get("/api/v1/health/db")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "disconnected"
    assert "mongodb.net" not in body["details"]
    assert body["details"] == "Database connectivity check failed"


def test_valid_production_settings_accepted(tmp_path, monkeypatch):
    monkeypatch.delenv("MONGODB_URI", raising=False)
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    prod_env = tmp_path / ".env.prod"
    prod_env.write_text(
        'ENVIRONMENT="production"\n'
        'DEBUG=False\n'
        'MONGODB_URI="mongodb+srv://rehab:secret@cluster0.example.mongodb.net/ai_rehab_coach?retryWrites=true"\n'
        'MONGODB_DB_NAME="ai_rehab_coach"\n'
        'JWT_SECRET_KEY="a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4"\n'
        'BACKEND_CORS_ORIGINS=["https://app.rehabcoach.example"]\n',
        encoding="utf-8",
    )
    s = Settings(_env_file=str(prod_env))
    assert s.ENVIRONMENT == "production"
    assert s.DEBUG is False
    assert "https://app.rehabcoach.example" in s.BACKEND_CORS_ORIGINS


def test_deployment_artifacts_and_dependencies_present():
    reqs = (REPO_ROOT / "backend" / "requirements.txt").read_text(encoding="utf-8")
    assert "bcrypt" in reqs and "certifi" in reqs and "motor" in reqs
    dockerfile = (REPO_ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert "backend.main:app" in dockerfile and "USER appuser" in dockerfile
    assert (REPO_ROOT / "docs" / "DEPLOYMENT.md").is_file()
