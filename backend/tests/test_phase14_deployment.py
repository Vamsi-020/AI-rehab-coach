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
    assert "frontend-builder" in dockerfile and "VITE_API_BASE_URL=/api/v1" in dockerfile
    render_yaml = (REPO_ROOT / "render.yaml").read_text(encoding="utf-8")
    assert "/api/health" in render_yaml and "backend/Dockerfile" in render_yaml
    assert render_yaml.count("- type: web") == 1
    assert not (REPO_ROOT / "frontend" / "vercel.json").exists()
    assert (REPO_ROOT / "docs" / "DEPLOYMENT.md").is_file()


def test_single_service_spa_serving_and_api_isolation(tmp_path):
    """FastAPI serves frontend dist SPA routes safely without shadowing /api/* or exposing parent files."""
    from backend.app.factory import _DEFAULT_FRONTEND_DIST_DIR, create_application

    assert _DEFAULT_FRONTEND_DIST_DIR == REPO_ROOT / "frontend" / "dist"

    dist_dir = tmp_path / "dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text("<!doctype html><html><body><div id='root'>SPA</div></body></html>", encoding="utf-8")
    (dist_dir / "favicon.svg").write_text("<svg></svg>", encoding="utf-8")
    (assets_dir / "app.js").write_text("console.log('ok');", encoding="utf-8")
    secret_outside = tmp_path / "secret.txt"
    secret_outside.write_text("TOP_SECRET", encoding="utf-8")

    spa_app = create_application(frontend_dist_dir=dist_dir)
    tc = TestClient(spa_app)

    root_res = tc.get("/")
    assert root_res.status_code == 200
    assert "SPA" in root_res.text
    assert root_res.headers.get("cache-control") == "no-store, no-cache, must-revalidate"

    asset_res = tc.get("/assets/app.js")
    assert asset_res.status_code == 200
    assert "console.log" in asset_res.text

    favicon_res = tc.get("/favicon.svg")
    assert favicon_res.status_code == 200

    spa_route_res = tc.get("/patient/dashboard")
    assert spa_route_res.status_code == 200
    assert "SPA" in spa_route_res.text

    health_res = tc.get("/api/health")
    assert health_res.status_code == 200
    assert health_res.json()["status"] == "ok"

    missing_api = tc.get("/api/v1/does-not-exist-xyz")
    assert missing_api.status_code == 404
    assert missing_api.headers.get("content-type", "").startswith("application/json")

    traversal_res = tc.get("/..%2Fsecret.txt")
    assert traversal_res.status_code == 200
    assert "TOP_SECRET" not in traversal_res.text


def test_production_defaults_to_empty_cors_for_same_origin(tmp_path, monkeypatch):
    monkeypatch.delenv("MONGODB_URI", raising=False)
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    monkeypatch.delenv("BACKEND_CORS_ORIGINS", raising=False)
    prod_env = tmp_path / ".env.prod"
    prod_env.write_text(
        'ENVIRONMENT="production"\n'
        'DEBUG=False\n'
        'MONGODB_URI="mongodb+srv://rehab:secret@cluster0.example.mongodb.net/ai_rehab_coach?retryWrites=true"\n'
        'MONGODB_DB_NAME="ai_rehab_coach"\n'
        'JWT_SECRET_KEY="a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4"\n',
        encoding="utf-8",
    )
    s = Settings(_env_file=str(prod_env))
    assert s.BACKEND_CORS_ORIGINS == []
