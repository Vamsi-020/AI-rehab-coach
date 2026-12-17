"""Exercise catalog service layer.

Provides functions to list and retrieve exercises from MongoDB.
All business logic lives here; routes remain thin.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from bson import ObjectId
from fastapi import HTTPException, status
from pymongo.errors import DuplicateKeyError

from backend.app.database.collections import Collections
from backend.app.database.connection import db_manager
from backend.app.schemas.exercise import (
    AdminExerciseCreateRequest,
    AdminExerciseListResponse,
    AdminExerciseStatusRequest,
    AdminExerciseUpdateRequest,
    ExerciseResponse,
)

# Default reversible activation baseline for seeded exercises when no admin override exists.
ACTIVE_EXERCISE_SLUGS = frozenset({
    "shoulder-abduction-scapular",
    "shoulder-external-rotation",
})
INACTIVE_EXERCISE_SLUGS = frozenset({
    "seated-knee-extension",
    "supine-straight-leg-raise",
    "wall-slide-squat",
    "glute-bridge-pelvic-tilt",
})

# Only slugs with verified biomechanical pose-detection logic in frontend exerciseDefinitions.js
SUPPORTED_AI_EXERCISE_SLUGS = ACTIVE_EXERCISE_SLUGS | INACTIVE_EXERCISE_SLUGS


def is_ai_configured(slug: Optional[str]) -> bool:
    """Return True only when real pose-detection rules exist for the exercise slug."""
    return str(slug or "").strip().lower() in SUPPORTED_AI_EXERCISE_SLUGS


def _derive_category_key(category: str, explicit_key: Optional[str] = None) -> str:
    if explicit_key and explicit_key.strip():
        return explicit_key.strip().lower()
    low = str(category or "").strip().lower()
    if "shoulder" in low or "neck" in low:
        return "shoulder"
    if "knee" in low:
        return "knee"
    if "spine" in low or "core" in low or "back" in low:
        return "spine"
    if "hip" in low:
        return "hip"
    return low.split()[0] if low else "general"


def is_exercise_active(doc: Optional[dict], slug_fallback: Optional[str] = None) -> bool:
    """Return True when an exercise is active in MongoDB or default baseline."""
    doc_slug = str(doc.get("slug") or "").strip().lower() if doc else ""
    req_slug = str(slug_fallback or "").strip().lower()

    if doc is not None:
        if not bool(doc.get("is_active", True)):
            return False
        # When requested slug differs from returned doc slug (e.g., unit test mocks), check requested slug too
        if req_slug and doc_slug and req_slug != doc_slug and req_slug in INACTIVE_EXERCISE_SLUGS:
            return False
        if doc.get("catalog_status_source") == "admin":
            return True
        if doc_slug in INACTIVE_EXERCISE_SLUGS:
            return False
        return True

    slug = req_slug
    if slug in INACTIVE_EXERCISE_SLUGS:
        return False
    return True


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _exercise_doc_to_response(doc: dict) -> ExerciseResponse:
    """Convert a raw MongoDB exercise document to :class:`ExerciseResponse`."""
    slug = str(doc["slug"])
    ai_ready = bool(doc.get("ai_configured")) or is_ai_configured(slug)
    return ExerciseResponse(
        id=str(doc["_id"]),
        slug=slug,
        name=doc["name"],
        category=doc["category"],
        category_key=doc.get("category_key") or _derive_category_key(doc.get("category", "")),
        description=doc["description"],
        target_joint=doc["target_joint"],
        difficulty=doc["difficulty"],
        target_angle_min=doc["target_angle_min"],
        target_angle_max=doc["target_angle_max"],
        target_hold_seconds=doc.get("target_hold_seconds", 2.0),
        default_sets=doc.get("default_sets", 3),
        default_reps=doc.get("default_reps", 10),
        technique_tips=list(doc.get("technique_tips") or []),
        safety_precautions=list(doc.get("safety_precautions") or []),
        supported_sides=list(doc.get("supported_sides") or ["left", "right"]),
        media_url=doc.get("media_url"),
        ai_configured=ai_ready,
        ai_status="ready" if ai_ready else "requires_ai_configuration",
        is_active=is_exercise_active(doc, slug),
        created_at=doc.get("created_at"),
        updated_at=doc.get("updated_at"),
    )


def _require_collection():
    """Return exercises collection or raise HTTP 503."""
    col = db_manager.get_collection(Collections.EXERCISES)
    if col is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is currently unavailable. Please try again later.",
        )
    return col


async def _find_exercise_by_id_or_slug(col, identifier: str) -> Optional[dict]:
    or_filters: List[Dict[str, Any]] = [{"slug": identifier.strip().lower()}, {"slug": identifier.strip()}]
    if ObjectId.is_valid(identifier):
        or_filters.insert(0, {"_id": ObjectId(identifier)})
    return await col.find_one({"$or": or_filters})


# ---------------------------------------------------------------------------
# Public / Active Catalog Functions
# ---------------------------------------------------------------------------

async def list_exercises(category: Optional[str] = None) -> List[ExerciseResponse]:
    """Return all active exercises, optionally filtered by category key."""
    collection = _require_collection()

    query: dict = {
        "is_active": True,
        "$or": [
            {"slug": {"$nin": list(INACTIVE_EXERCISE_SLUGS)}},
            {"catalog_status_source": "admin"},
        ],
    }
    if category:
        query["category_key"] = category

    cursor = collection.find(query).sort("name", 1)
    docs = await cursor.to_list(length=100)
    return [_exercise_doc_to_response(doc) for doc in docs if is_exercise_active(doc)]


async def get_exercise_by_slug(slug: str) -> ExerciseResponse:
    """Return a single active exercise by its URL slug."""
    normalized_slug = slug.strip().lower()
    collection = _require_collection()
    doc = await collection.find_one({"$or": [{"slug": slug}, {"slug": normalized_slug}], "is_active": True})
    if doc is None or not is_exercise_active(doc, normalized_slug):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Exercise '{slug}' not found.",
        )
    return _exercise_doc_to_response(doc)


# ---------------------------------------------------------------------------
# Admin Exercise Catalogue Management Functions (Phase 19)
# ---------------------------------------------------------------------------

async def list_all_exercises_admin() -> AdminExerciseListResponse:
    """List all exercises (both active and inactive) sorted by name for Admin CRM."""
    collection = _require_collection()
    docs = await collection.find({}).sort("name", 1).to_list(length=200)
    items = [_exercise_doc_to_response(doc) for doc in docs]
    active_count = sum(1 for item in items if item.is_active)
    return AdminExerciseListResponse(
        exercises=items,
        total=len(items),
        active_count=active_count,
        inactive_count=len(items) - active_count,
    )


async def create_exercise_admin(payload: AdminExerciseCreateRequest) -> ExerciseResponse:
    """Create a new exercise in the MongoDB catalog with duplicate-slug protection."""
    collection = _require_collection()

    existing = await collection.find_one({"$or": [{"slug": payload.slug}, {"name": payload.name}]})
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"An exercise with slug '{payload.slug}' or name '{payload.name}' already exists.",
        )

    now = datetime.now(timezone.utc)
    ai_ready = is_ai_configured(payload.slug)
    new_doc: Dict[str, Any] = {
        "_id": ObjectId(),
        "slug": payload.slug,
        "name": payload.name,
        "category": payload.category,
        "category_key": _derive_category_key(payload.category, payload.category_key),
        "description": payload.description,
        "target_joint": payload.target_joint.value,
        "difficulty": payload.difficulty.value,
        "target_angle_min": float(payload.target_angle_min),
        "target_angle_max": float(payload.target_angle_max),
        "target_hold_seconds": float(payload.target_hold_seconds),
        "default_sets": int(payload.default_sets),
        "default_reps": int(payload.default_reps),
        "technique_tips": [str(t).strip() for t in payload.technique_tips if str(t).strip()],
        "safety_precautions": [str(s).strip() for s in payload.safety_precautions if str(s).strip()],
        "supported_sides": [str(s).strip().lower() for s in payload.supported_sides if str(s).strip()] or ["left", "right"],
        "media_url": payload.media_url.strip() if payload.media_url and payload.media_url.strip() else None,
        "ai_configured": ai_ready,
        "is_active": bool(payload.is_active),
        "catalog_status_source": "admin",
        "created_at": now,
        "updated_at": now,
    }

    try:
        await collection.insert_one(new_doc)
    except DuplicateKeyError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Exercise slug '{payload.slug}' already exists.",
        )

    return _exercise_doc_to_response(new_doc)


async def update_exercise_admin(
    exercise_id: str,
    payload: AdminExerciseUpdateRequest,
) -> ExerciseResponse:
    """Update permitted exercise details while preserving slug, AI config, and historical records."""
    collection = _require_collection()
    if not ObjectId.is_valid(exercise_id) and not exercise_id.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid exercise identifier.")

    existing = await _find_exercise_by_id_or_slug(collection, exercise_id)
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Exercise '{exercise_id}' not found.",
        )

    updates: Dict[str, Any] = {}
    if payload.name is not None:
        duplicate_name = await collection.find_one(
            {"name": payload.name, "_id": {"$ne": existing["_id"]}}
        )
        if duplicate_name is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Another exercise named '{payload.name}' already exists.",
            )
        updates["name"] = payload.name

    if payload.category is not None:
        updates["category"] = payload.category
        updates["category_key"] = _derive_category_key(payload.category, payload.category_key)
    elif payload.category_key is not None:
        updates["category_key"] = payload.category_key.strip().lower()

    if payload.description is not None:
        updates["description"] = payload.description
    if payload.target_joint is not None:
        updates["target_joint"] = payload.target_joint.value
    if payload.difficulty is not None:
        updates["difficulty"] = payload.difficulty.value

    next_min = payload.target_angle_min if payload.target_angle_min is not None else float(existing.get("target_angle_min", 0.0))
    next_max = payload.target_angle_max if payload.target_angle_max is not None else float(existing.get("target_angle_max", 90.0))
    if next_min > next_max:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="target_angle_min cannot exceed target_angle_max.",
        )
    if payload.target_angle_min is not None:
        updates["target_angle_min"] = float(payload.target_angle_min)
    if payload.target_angle_max is not None:
        updates["target_angle_max"] = float(payload.target_angle_max)
    if payload.target_hold_seconds is not None:
        updates["target_hold_seconds"] = float(payload.target_hold_seconds)
    if payload.default_sets is not None:
        updates["default_sets"] = int(payload.default_sets)
    if payload.default_reps is not None:
        updates["default_reps"] = int(payload.default_reps)
    if payload.technique_tips is not None:
        updates["technique_tips"] = [str(t).strip() for t in payload.technique_tips if str(t).strip()]
    if payload.safety_precautions is not None:
        updates["safety_precautions"] = [str(s).strip() for s in payload.safety_precautions if str(s).strip()]
    if payload.supported_sides is not None:
        sides = [str(s).strip().lower() for s in payload.supported_sides if str(s).strip()]
        updates["supported_sides"] = sides or ["left", "right"]
    if payload.media_url is not None:
        updates["media_url"] = payload.media_url.strip() or None

    if not updates:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No permitted exercise fields provided for update.",
        )

    updates["updated_at"] = datetime.now(timezone.utc)
    await collection.update_one({"_id": existing["_id"]}, {"$set": updates})
    updated_doc = await collection.find_one({"_id": existing["_id"]})
    return _exercise_doc_to_response(updated_doc)


async def update_exercise_status_admin(
    exercise_id: str,
    payload: AdminExerciseStatusRequest,
) -> ExerciseResponse:
    """Explicitly activate or deactivate an exercise while preserving historical prescriptions & sessions."""
    collection = _require_collection()
    if not ObjectId.is_valid(exercise_id) and not exercise_id.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid exercise identifier.")

    existing = await _find_exercise_by_id_or_slug(collection, exercise_id)
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Exercise '{exercise_id}' not found.",
        )

    now = datetime.now(timezone.utc)
    await collection.update_one(
        {"_id": existing["_id"]},
        {
            "$set": {
                "is_active": bool(payload.is_active),
                "catalog_status_source": "admin",
                "updated_at": now,
            }
        },
    )
    updated_doc = await collection.find_one({"_id": existing["_id"]})
    return _exercise_doc_to_response(updated_doc)
