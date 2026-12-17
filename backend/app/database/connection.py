"""Asynchronous MongoDB connection manager using Motor."""

import re
from typing import Any, Dict, Optional
import motor.motor_asyncio
from pymongo.errors import ConnectionFailure, ServerSelectionTimeoutError
from backend.app.core.config import settings
from backend.app.core.logging import logger

_URI_CREDS_RE = re.compile(r"(mongodb(?:\+srv)?://)([^\s/:]+):([^\s/]+)@", re.IGNORECASE)


def _extract_safe_host(uri: str) -> str:
    """Extract only the host[:port] portion of a MongoDB URI without exposing credentials."""
    if not uri or "://" not in uri:
        return "unknown"
    rest = uri.split("://", 1)[1]
    host_part = rest.rsplit("@", 1)[1] if "@" in rest else rest
    host = host_part.split("/", 1)[0].split("?", 1)[0]
    return host or "unknown"


def sanitize_connection_error(exc: Exception) -> str:
    """Return a safe, credential-free error description for database exceptions."""
    raw = str(exc) if exc else type(exc).__name__
    if settings.MONGODB_URI and settings.MONGODB_URI in raw:
        raw = raw.replace(settings.MONGODB_URI, "<redacted-mongodb-uri>")
    raw = _URI_CREDS_RE.sub(r"\1***:***@", raw)
    if "TLSV1_ALERT_INTERNAL_ERROR" in raw:
        return (
            f"{type(exc).__name__}: {raw} "
            "[Hint: Atlas rejected the TLS handshake — check MongoDB Atlas Network Access IP whitelist or network firewall]"
        )
    return f"{type(exc).__name__}: {raw}" if raw else type(exc).__name__


class MongoDBManager:
    """Manages asynchronous MongoDB connection lifecycle and collection access."""

    def __init__(self) -> None:
        self.client: Optional[motor.motor_asyncio.AsyncIOMotorClient] = None
        self.db: Optional[motor.motor_asyncio.AsyncIOMotorDatabase] = None
        self.is_connected: bool = False

    async def connect(self) -> None:
        """Initialize Motor client and attempt connection ping."""
        safe_host = _extract_safe_host(settings.MONGODB_URI)
        logger.info(
            f"Initializing MongoDB client for database '{settings.MONGODB_DB_NAME}' "
            f"(target host: '{safe_host}')..."
        )
        client_kwargs = {
            "maxPoolSize": settings.MONGODB_MAX_POOL_SIZE,
            "minPoolSize": settings.MONGODB_MIN_POOL_SIZE,
            "serverSelectionTimeoutMS": settings.MONGODB_TIMEOUT_MS,
        }
        try:
            import certifi
            client_kwargs["tlsCAFile"] = certifi.where()
        except ImportError:
            pass

        try:
            self.client = motor.motor_asyncio.AsyncIOMotorClient(
                settings.MONGODB_URI,
                **client_kwargs,
            )
            self.db = self.client[settings.MONGODB_DB_NAME]

            # Fast ping to verify connectivity
            await self.client.admin.command("ping")
            self.is_connected = True
            logger.info(f"Successfully connected to MongoDB database: '{settings.MONGODB_DB_NAME}'.")

            # Initialize performance and unique indexes across core collections
            try:
                from backend.app.database.indexes import init_indexes
                await init_indexes(self.db)
            except Exception as index_exc:
                logger.warning(f"Index initialization encountered an error: {sanitize_connection_error(index_exc)}")
        except (ConnectionFailure, ServerSelectionTimeoutError, Exception) as exc:
            self.is_connected = False
            safe_reason = sanitize_connection_error(exc)
            logger.warning(
                f"MongoDB connection check failed or server unreachable for database '{settings.MONGODB_DB_NAME}'. "
                f"Reason: {safe_reason}. The application will continue running in offline/degraded database mode."
            )


    async def disconnect(self) -> None:
        """Close Motor client connection pool."""
        if self.client:
            logger.info("Closing MongoDB connection pool...")
            self.client.close()
            self.client = None
            self.db = None
            self.is_connected = False
            logger.info("MongoDB connection pool closed.")

    def get_database(self) -> Optional[motor.motor_asyncio.AsyncIOMotorDatabase]:
        """Return the active MongoDB database instance, or None if disconnected."""
        if self.is_connected:
            return self.db
        return None

    def get_collection(self, collection_name: str) -> Optional[motor.motor_asyncio.AsyncIOMotorCollection]:
        """Return a typed collection from the active database."""
        if self.is_connected and self.db is not None:
            return self.db[collection_name]
        return None



    async def check_health(self) -> Dict[str, Any]:
        """Check live database connectivity status."""
        if not self.client:
            return {
                "status": "disconnected",
                "database": settings.MONGODB_DB_NAME,
                "details": "Client not initialized",
            }
        try:
            await self.client.admin.command("ping")
            self.is_connected = True
            return {
                "status": "connected",
                "database": settings.MONGODB_DB_NAME,
                "details": "MongoDB cluster ping successful",
            }
        except Exception as exc:
            self.is_connected = False
            return {
                "status": "disconnected",
                "database": settings.MONGODB_DB_NAME,
                "details": f"Ping failed ({sanitize_connection_error(exc)})",
            }


# Singleton database manager instance
db_manager = MongoDBManager()
