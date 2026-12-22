"""Exercise catalog service layer (SQLAlchemy 2.x Async PostgreSQL).

Provides functions to list, inspect, create, update, and toggle exercises.
"""

from datetime import datetime, timezone
from typing import Optional, Union
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database.pg_helpers import (
    ensure_aware_utc,
    is_legacy_mongo_id,
    open_pg_session,
    parse_uuid,
)
from backend.app.models.sql_models import ExerciseORM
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


def is_exercise_active(
    ex: Optional[Union[ExerciseORM, dict]],
    slug_fallback: Optional[str] = None,
) -> bool:
    """Return True when an exercise is active in PostgreSQL or default baseline."""
    if ex is None:
        return str(slug_fallback or "").strip().lower() not in INACTIVE_EXERCISE_SLUGS

    if isinstance(ex, ExerciseORM):
        doc_slug = str(ex.slug or "").strip().lower()
        ex_active = bool(ex.is_active)
        source = ex.catalog_status_source
    else:
        doc_slug = str(ex.get("slug") or "").strip().lower()
        ex_active = bool(ex.get("is_active", True))
        source = ex.get("catalog_status_source")

    req_slug = str(slug_fallback or "").strip().lower()
    if not ex_active:
        return False
    if req_slug and doc_slug and req_slug != doc_slug and req_slug in INACTIVE_EXERCISE_SLUGS:
        return False
    if source == "admin":
        return True
    if doc_slug in INACTIVE_EXERCISE_SLUGS:
        return False
    return True


def _exercise_orm_to_response(ex: ExerciseORM) -> ExerciseResponse:
    """Convert an ExerciseORM instance to :class:`ExerciseResponse`."""
    slug = str(ex.slug)
    ai_ready = bool(ex.ai_configured) or is_ai_configured(slug)
    return ExerciseResponse(
        id=str(ex.id),
        slug=slug,
        name=ex.name,
        category=ex.category,
        category_key=ex.category_key or _derive_category_key(ex.category),
        description=ex.description,
        target_joint=ex.target_joint,
        difficulty=ex.difficulty,
        target_angle_min=ex.target_angle_min,
        target_angle_max=ex.target_angle_max,
        target_hold_seconds=ex.target_hold_seconds,
        default_sets=ex.default_sets,
        default_reps=ex.default_reps,
        technique_tips=list(ex.technique_tips or []),
        safety_precautions=list(ex.safety_precautions or []),
        supported_sides=list(ex.supported_sides or ["left", "right"]),
        media_url=ex.media_url,
        ai_configured=ai_ready,
        ai_status="ready" if ai_ready else "requires_ai_configuration",
        is_active=is_exercise_active(ex, slug),
        created_at=ensure_aware_utc(ex.created_at),
        updated_at=ensure_aware_utc(ex.updated_at),
    )


async def find_exercise_orm(
    db: AsyncSession,
    identifier: str,
) -> Optional[ExerciseORM]:
    """Resolve ExerciseORM by UUID, legacy Mongo ObjectId, or slug."""
    clean = str(identifier or "").strip()
    if not clean:
        return None
    norm_slug = clean.lower()

    conditions = [func.lower(ExerciseORM.slug) == norm_slug, ExerciseORM.slug == clean]
    uid = parse_uuid(clean)
    if uid is not None:
        conditions.insert(0, ExerciseORM.id == uid)
    elif is_legacy_mongo_id(clean):
        conditions.insert(0, ExerciseORM.legacy_mongo_id == norm_slug)

    res = await db.execute(select(ExerciseORM).where(or_(*conditions)))
    return res.scalar_one_or_none()


async def list_exercises(category: Optional[str] = None) -> list[ExerciseResponse]:
    """Return all active exercises, optionally filtered by category key."""
    async with open_pg_session() as db:
        stmt = (
            select(ExerciseORM)
            .where(
                ExerciseORM.is_active.is_(True),
                or_(
                    ExerciseORM.slug.notin_(list(INACTIVE_EXERCISE_SLUGS)),
                    ExerciseORM.catalog_status_source == "admin",
                ),
            )
            .order_by(ExerciseORM.name.asc())
        )
        if category:
            stmt = stmt.where(ExerciseORM.category_key == category)

        res = await db.execute(stmt.limit(100))
        rows = res.scalars().all()
        return [_exercise_orm_to_response(row) for row in rows if is_exercise_active(row)]


async def get_exercise_by_slug(slug: str) -> ExerciseResponse:
    """Return a single active exercise by its URL slug."""
    normalized_slug = slug.strip().lower()
    async with open_pg_session() as db:
        res = await db.execute(
            select(ExerciseORM).where(
                or_(ExerciseORM.slug == slug, func.lower(ExerciseORM.slug) == normalized_slug),
                ExerciseORM.is_active.is_(True),
            )
        )
        row = res.scalar_one_or_none()
        if row is None or not is_exercise_active(row, normalized_slug):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Exercise '{slug}' not found.",
            )
        return _exercise_orm_to_response(row)


async def list_all_exercises_admin() -> AdminExerciseListResponse:
    """List all exercises (both active and inactive) sorted by name for Admin CRM."""
    async with open_pg_session() as db:
        res = await db.execute(select(ExerciseORM).order_by(ExerciseORM.name.asc()).limit(200))
        rows = res.scalars().all()
        items = [_exercise_orm_to_response(row) for row in rows]
        active_count = sum(1 for item in items if item.is_active)
        return AdminExerciseListResponse(
            exercises=items,
            total=len(items),
            active_count=active_count,
            inactive_count=len(items) - active_count,
        )


async def create_exercise_admin(payload: AdminExerciseCreateRequest) -> ExerciseResponse:
    """Create a new exercise in PostgreSQL with duplicate slug/name protection."""
    async with open_pg_session() as db:
        existing = await db.execute(
            select(ExerciseORM).where(
                or_(
                    func.lower(ExerciseORM.slug) == payload.slug.lower(),
                    ExerciseORM.name == payload.name,
                )
            )
        )
        if existing.scalar_one_or_none() is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"An exercise with slug '{payload.slug}' or name '{payload.name}' already exists.",
            )

        now = datetime.now(timezone.utc)
        ai_ready = is_ai_configured(payload.slug)
        ex = ExerciseORM(
            id=uuid.uuid4(),
            slug=payload.slug,
            name=payload.name,
            category=payload.category,
            category_key=_derive_category_key(payload.category, payload.category_key),
            description=payload.description,
            target_joint=payload.target_joint.value,
            difficulty=payload.difficulty.value,
            target_angle_min=float(payload.target_angle_min),
            target_angle_max=float(payload.target_angle_max),
            target_hold_seconds=float(payload.target_hold_seconds),
            default_sets=int(payload.default_sets),
            default_reps=int(payload.default_reps),
            technique_tips=[str(t).strip() for t in payload.technique_tips if str(t).strip()],
            safety_precautions=[str(s).strip() for s in payload.safety_precautions if str(s).strip()],
            supported_sides=[str(s).strip().lower() for s in payload.supported_sides if str(s).strip()] or ["left", "right"],
            media_url=payload.media_url.strip() if payload.media_url and payload.media_url.strip() else None,
            ai_configured=ai_ready,
            is_active=bool(payload.is_active),
            catalog_status_source="admin",
            created_at=now,
            updated_at=now,
        )
        db.add(ex)
        try:
            await db.flush()
            await db.refresh(ex)
        except IntegrityError:
            await db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Exercise slug '{payload.slug}' already exists.",
            )
        return _exercise_orm_to_response(ex)


async def update_exercise_admin(
    exercise_id: str,
    payload: AdminExerciseUpdateRequest,
) -> ExerciseResponse:
    """Update permitted exercise details while preserving slug, AI config, and historical records."""
    if not str(exercise_id or "").strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid exercise identifier.")

    async with open_pg_session() as db:
        existing = await find_exercise_orm(db, exercise_id)
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Exercise '{exercise_id}' not found.",
            )

        changed = False
        if payload.name is not None:
            dup_res = await db.execute(
                select(ExerciseORM).where(
                    ExerciseORM.name == payload.name,
                    ExerciseORM.id != existing.id,
                )
            )
            if dup_res.scalar_one_or_none() is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Another exercise named '{payload.name}' already exists.",
                )
            existing.name = payload.name
            changed = True

        if payload.category is not None:
            existing.category = payload.category
            existing.category_key = _derive_category_key(payload.category, payload.category_key)
            changed = True
        elif payload.category_key is not None:
            existing.category_key = payload.category_key.strip().lower()
            changed = True

        if payload.description is not None:
            existing.description = payload.description
            changed = True
        if payload.target_joint is not None:
            existing.target_joint = payload.target_joint.value
            changed = True
        if payload.difficulty is not None:
            existing.difficulty = payload.difficulty.value
            changed = True

        next_min = payload.target_angle_min if payload.target_angle_min is not None else float(existing.target_angle_min)
        next_max = payload.target_angle_max if payload.target_angle_max is not None else float(existing.target_angle_max)
        if next_min > next_max:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="target_angle_min cannot exceed target_angle_max.",
            )

        if payload.target_angle_min is not None:
            existing.target_angle_min = float(payload.target_angle_min)
            changed = True
        if payload.target_angle_max is not None:
            existing.target_angle_max = float(payload.target_angle_max)
            changed = True
        if payload.target_hold_seconds is not None:
            existing.target_hold_seconds = float(payload.target_hold_seconds)
            changed = True
        if payload.default_sets is not None:
            existing.default_sets = int(payload.default_sets)
            changed = True
        if payload.default_reps is not None:
            existing.default_reps = int(payload.default_reps)
            changed = True
        if payload.technique_tips is not None:
            existing.technique_tips = [str(t).strip() for t in payload.technique_tips if str(t).strip()]
            changed = True
        if payload.safety_precautions is not None:
            existing.safety_precautions = [str(s).strip() for s in payload.safety_precautions if str(s).strip()]
            changed = True
        if payload.supported_sides is not None:
            sides = [str(s).strip().lower() for s in payload.supported_sides if str(s).strip()]
            existing.supported_sides = sides or ["left", "right"]
            changed = True
        if payload.media_url is not None:
            existing.media_url = payload.media_url.strip() or None
            changed = True

        if not changed:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No permitted exercise fields provided for update.",
            )

        existing.updated_at = datetime.now(timezone.utc)
        await db.flush()
        await db.refresh(existing)
        return _exercise_orm_to_response(existing)


async def update_exercise_status_admin(
    exercise_id: str,
    payload: AdminExerciseStatusRequest,
) -> ExerciseResponse:
    """Explicitly activate or deactivate an exercise while preserving historical records."""
    if not str(exercise_id or "").strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid exercise identifier.")

    async with open_pg_session() as db:
        existing = await find_exercise_orm(db, exercise_id)
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Exercise '{exercise_id}' not found.",
            )

        existing.is_active = bool(payload.is_active)
        existing.catalog_status_source = "admin"
        existing.updated_at = datetime.now(timezone.utc)
        await db.flush()
        await db.refresh(existing)
        return _exercise_orm_to_response(existing)
