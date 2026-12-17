"""Tests for Settings and configuration loading."""

import pytest
from backend.app.core.config import Settings, get_settings, normalize_mongodb_uri


def test_settings_defaults():
    """Test default settings initialization."""
    settings = get_settings()
    assert settings.PROJECT_NAME == "AI Rehabilitation Coach"
    assert settings.API_V1_STR == "/api/v1"
    assert settings.MONGODB_DB_NAME == "ai_rehab_coach"
    assert "http://localhost:5173" in settings.BACKEND_CORS_ORIGINS


def test_cors_origin_parser():
    """Test CORS origin parsing from list and strings."""
    s = Settings(BACKEND_CORS_ORIGINS='["http://localhost:5173", "http://example.com"]')
    assert "http://localhost:5173" in s.BACKEND_CORS_ORIGINS
    assert "http://example.com" in s.BACKEND_CORS_ORIGINS


def test_normalize_mongodb_uri_encodes_special_password_chars():
    """Special characters in DB passwords should be percent-encoded while preserving Atlas options."""
    raw = "mongodb+srv://rehab_user:p@ss:w#rd!%1?@cluster0.example.mongodb.net/?retryWrites=true&w=majority"
    normalized = normalize_mongodb_uri(raw)
    assert normalized == (
        "mongodb+srv://rehab_user:p%40ss%3Aw%23rd%21%251%3F"
        "@cluster0.example.mongodb.net/?retryWrites=true&w=majority"
    )


def test_normalize_mongodb_uri_preserves_already_encoded_credentials():
    """Already RFC-3986-encoded credentials must not be double-encoded."""
    encoded = "mongodb+srv://rehab_user:p%40ss%23word@cluster0.example.mongodb.net/ai_rehab_coach"
    assert normalize_mongodb_uri(encoded) == encoded


def test_normalize_mongodb_uri_rejects_empty_or_invalid_scheme():
    """Empty or non-MongoDB URIs must raise a validation error."""
    with pytest.raises(ValueError):
        normalize_mongodb_uri("")
    with pytest.raises(ValueError):
        normalize_mongodb_uri("https://cluster0.example.mongodb.net")


def test_malformed_env_mongodb_uri_does_not_fallback_to_localhost(tmp_path, monkeypatch):
    """Unparseable MONGODB_URI in .env must raise rather than silently using localhost:27017."""
    monkeypatch.delenv("MONGODB_URI", raising=False)
    bad_env = tmp_path / ".env"
    bad_env.write_text(
        'MONGODB_URI="mongodb+srv://user:pass@cluster0.example.mongodb.net/""\n'
        'MONGODB_DB_NAME="ai_rehab_coach"\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="could not be parsed"):
        Settings(_env_file=str(bad_env))


def test_production_rejects_localhost_fallback(tmp_path, monkeypatch):
    """Production environment must reject localhost MongoDB URIs."""
    monkeypatch.delenv("MONGODB_URI", raising=False)
    prod_env = tmp_path / ".env"
    prod_env.write_text(
        'ENVIRONMENT="production"\nMONGODB_URI="mongodb://localhost:27017"\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="localhost"):
        Settings(_env_file=str(prod_env))
