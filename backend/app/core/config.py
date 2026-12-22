"""Application configuration module using Pydantic Settings."""

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, List, Optional, Tuple, Union
from urllib.parse import quote_plus, urlparse, urlunparse

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict
from pymongo.errors import InvalidURI
from pymongo.uri_parser import parse_userinfo

# Resolve backend/.env relative to this file (backend/app/core/config.py)
_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
_ACTIVE_MONGODB_URI_LINE_RE = re.compile(r"^\s*(?:export\s+)?MONGODB_URI\s*=", re.MULTILINE)
_PERCENT_ESCAPE_RE = re.compile(r"(%[0-9A-Fa-f]{2})")


def _percent_encode_component(value: str) -> str:
    """Percent-encode unescaped characters for RFC 3986 userinfo without double-encoding %XX."""
    parts = _PERCENT_ESCAPE_RE.split(value)
    return "".join(
        part if i % 2 == 1 else quote_plus(part)
        for i, part in enumerate(parts)
    )


def normalize_mongodb_uri(value: str) -> str:
    """Validate and safely URL-encode special characters in MongoDB URI credentials."""
    uri = str(value).strip()
    if not uri:
        raise ValueError("MONGODB_URI must not be empty.")
    if not uri.startswith(("mongodb://", "mongodb+srv://")):
        raise ValueError("MONGODB_URI must start with 'mongodb://' or 'mongodb+srv://'.")

    scheme, rest = uri.split("://", 1)
    if "@" not in rest:
        return f"{scheme}://{rest}"

    creds, host_and_tail = rest.rsplit("@", 1)
    if not host_and_tail:
        raise ValueError("MONGODB_URI is missing the target cluster hostname.")

    user, sep, password = creds.partition(":")
    if not sep:
        return f"{scheme}://{_percent_encode_component(user)}@{host_and_tail}"

    # Preserve already-valid RFC 3986 userinfo to avoid double-encoding %XX escapes.
    already_valid = not any(ch in creds for ch in "/?#[] ")
    if already_valid:
        try:
            parse_userinfo(creds)
            return f"{scheme}://{creds}@{host_and_tail}"
        except InvalidURI:
            pass

    encoded_user = _percent_encode_component(user)
    encoded_password = _percent_encode_component(password)
    return f"{scheme}://{encoded_user}:{encoded_password}@{host_and_tail}"


def normalize_database_url(value: Optional[str]) -> Optional[str]:
    """Validate and normalize PostgreSQL/Supabase DATABASE_URL for SQLAlchemy + psycopg."""
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None

    lowered = raw.lower()
    if lowered.startswith("postgres://"):
        raw = "postgresql+psycopg://" + raw[len("postgres://") :]
    elif lowered.startswith("postgresql://"):
        raw = "postgresql+psycopg://" + raw[len("postgresql://") :]
    elif not lowered.startswith(("postgresql+psycopg://", "sqlite://", "sqlite+pysqlite://", "sqlite+aiosqlite://")):
        raise ValueError(
            "DATABASE_URL must start with 'postgresql://', 'postgres://', or 'postgresql+psycopg://'."
        )

    if raw.startswith("sqlite"):
        return raw

    scheme, rest = raw.split("://", 1)
    if "@" in rest:
        creds, host_and_tail = rest.rsplit("@", 1)
        if not host_and_tail:
            raise ValueError("DATABASE_URL is missing the target database host.")
        user, sep, password = creds.partition(":")
        if sep:
            # Avoid double-encoding already escaped %XX characters
            if any(ch in password for ch in "/?#[] @"):
                password = _percent_encode_component(password)
            if any(ch in user for ch in "/?#[] @"):
                user = _percent_encode_component(user)
            rest = f"{user}:{password}@{host_and_tail}"
        normalized = f"{scheme}://{rest}"
    else:
        normalized = raw

    parsed = urlparse(normalized)
    host = (parsed.hostname or "").lower()
    query = parsed.query or ""
    if ("supabase.co" in host or "supabase.com" in host) and "sslmode=" not in query.lower():
        sep_q = "&" if query else ""
        query = f"{query}{sep_q}sslmode=require"
        normalized = urlunparse((parsed.scheme, parsed.netloc, parsed.path, parsed.params, query, parsed.fragment))

    return normalized


def _assert_env_file_mongodb_uri_parsed(dotenv_settings: Any) -> None:
    """Fail fast if a .env file defines MONGODB_URI= but python-dotenv could not parse it."""
    env_file = getattr(dotenv_settings, "env_file", None)
    if not env_file:
        return
    if isinstance(env_file, (list, tuple)):
        candidates = [Path(p) for p in env_file if p]
    else:
        candidates = [Path(env_file)]

    env_vars = getattr(dotenv_settings, "env_vars", {}) or {}
    for candidate in candidates:
        if candidate.is_file():
            content = candidate.read_text(encoding="utf-8", errors="replace")
            if _ACTIVE_MONGODB_URI_LINE_RE.search(content) and "MONGODB_URI" not in env_vars:
                if "MONGODB_URI" not in os.environ:
                    raise ValueError(
                        f"MONGODB_URI is defined in '{candidate.name}' but could not be parsed. "
                        "Check for unmatched quotes or malformed syntax."
                    )


class Settings(BaseSettings):
    """Centralized application settings."""

    # Project metadata
    PROJECT_NAME: str = "AI Rehabilitation Coach"
    VERSION: str = "1.0.0"
    API_V1_STR: str = "/api/v1"
    ENVIRONMENT: str = "development"
    DEBUG: bool = True

    # Server binding
    HOST: str = "127.0.0.1"
    PORT: int = 8000
    LOG_LEVEL: str = "INFO"
    TRUST_PROXY_HEADERS: bool = False

    # CORS origins
    BACKEND_CORS_ORIGINS: Union[List[str], str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]

    # JWT Authentication
    JWT_SECRET_KEY: str = "CHANGE_ME_BEFORE_PRODUCTION"  # Override via .env — never commit real secret
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60  # Token lifetime in minutes

    # MongoDB Configuration (kept intact during Phase C rollback/migration window)
    MONGODB_URI: str = "mongodb://localhost:27017"
    MONGODB_DB_NAME: str = "ai_rehab_coach"
    MONGODB_MAX_POOL_SIZE: int = 50
    MONGODB_MIN_POOL_SIZE: int = 10
    MONGODB_TIMEOUT_MS: int = 3000

    # Supabase / PostgreSQL Configuration (SQLAlchemy 2.x + psycopg + Alembic)
    DATABASE_URL: Optional[str] = None
    DATABASE_MIGRATION_URL: Optional[str] = None
    DATABASE_POOL_SIZE: int = 10
    DATABASE_MAX_OVERFLOW: int = 20
    DATABASE_POOL_RECYCLE: int = 1800
    DATABASE_TIMEOUT_SECONDS: int = 10
    DATABASE_ECHO: bool = False

    @field_validator("BACKEND_CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> List[str]:
        items: List[str] = []
        if isinstance(v, str):
            if v.startswith("[") and v.endswith("]"):
                try:
                    parsed = json.loads(v)
                    if isinstance(parsed, list):
                        items = [str(i) for i in parsed]
                except Exception:
                    items = []
            if not items:
                items = [i for i in v.split(",")]
        elif isinstance(v, list):
            items = [str(i) for i in v]
        return [item.strip().rstrip("/") for item in items if item and item.strip()]

    @field_validator("MONGODB_URI", mode="before")
    @classmethod
    def validate_and_encode_mongodb_uri(cls, v: Any) -> str:
        if v is None:
            raise ValueError("MONGODB_URI must not be empty.")
        return normalize_mongodb_uri(str(v))

    @field_validator("DATABASE_URL", "DATABASE_MIGRATION_URL", mode="before")
    @classmethod
    def validate_and_normalize_database_url(cls, v: Any) -> Optional[str]:
        return normalize_database_url(v)

    @model_validator(mode="after")
    def validate_mongodb_environment(self) -> "Settings":
        if not self.MONGODB_DB_NAME or not self.MONGODB_DB_NAME.strip():
            raise ValueError("MONGODB_DB_NAME must not be empty.")
        self.MONGODB_DB_NAME = self.MONGODB_DB_NAME.strip()
        env_name = self.ENVIRONMENT.strip().lower()
        if env_name == "production":
            if "BACKEND_CORS_ORIGINS" not in self.model_fields_set:
                # Single-origin deployment serves frontend & /api/* on the same HTTPS domain.
                self.BACKEND_CORS_ORIGINS = []
            if self.DATABASE_URL:
                lowered_db = self.DATABASE_URL.lower()
                if "localhost" in lowered_db or "127.0.0.1" in lowered_db or lowered_db.startswith("sqlite"):
                    raise ValueError(
                        "Production environment requires a managed PostgreSQL/Supabase DATABASE_URL."
                    )
            elif "localhost" in self.MONGODB_URI or "127.0.0.1" in self.MONGODB_URI:
                raise ValueError(
                    "Production environment requires a managed PostgreSQL/Supabase DATABASE_URL "
                    "(or a non-localhost MONGODB_URI)."
                )
            if "CHANGE_ME" in self.JWT_SECRET_KEY or len(self.JWT_SECRET_KEY.strip()) < 32:
                raise ValueError(
                    "Production environment requires a high-entropy JWT_SECRET_KEY (>= 32 characters)."
                )
            if "*" in (self.BACKEND_CORS_ORIGINS or []):
                raise ValueError(
                    "Production CORS configuration cannot contain wildcard '*' when credentials are enabled."
                )
        return self

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> Tuple[PydanticBaseSettingsSource, ...]:
        _assert_env_file_mongodb_uri_parsed(dotenv_settings)
        return init_settings, env_settings, dotenv_settings, file_secret_settings

    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


@lru_cache()
def get_settings() -> Settings:
    """Retrieve cached application settings instance."""
    return Settings()


settings = get_settings()
