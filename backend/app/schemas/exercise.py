"""Pydantic request/response schemas for exercise catalog endpoints."""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.app.models.exercise import DifficultyLevel, TargetJoint


class ExerciseResponse(BaseModel):
    """Safe representation of a single exercise."""

    id: str = Field(..., description="MongoDB document ID as string")
    slug: str
    name: str
    category: str
    category_key: Optional[str] = None
    description: str
    target_joint: TargetJoint
    difficulty: DifficultyLevel
    target_angle_min: float
    target_angle_max: float
    target_hold_seconds: float
    default_sets: int
    default_reps: int
    technique_tips: List[str]
    safety_precautions: List[str] = Field(default_factory=list)
    supported_sides: List[str] = Field(default_factory=lambda: ["left", "right"])
    media_url: Optional[str] = None
    ai_configured: bool = False
    ai_status: str = "requires_ai_configuration"
    is_active: bool
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class ExerciseListResponse(BaseModel):
    """Exercise catalog response."""

    exercises: List[ExerciseResponse]
    total: int
    category: Optional[str] = None


class AdminExerciseListResponse(BaseModel):
    """Complete Admin exercise catalog including active and inactive records."""

    exercises: List[ExerciseResponse]
    total: int
    active_count: int = 0
    inactive_count: int = 0


class AdminExerciseCreateRequest(BaseModel):
    """Schema for Admin creating a catalog exercise."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=2, max_length=120)
    slug: str = Field(..., min_length=2, max_length=100, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    category: str = Field(..., min_length=2, max_length=80)
    category_key: Optional[str] = Field(default=None, max_length=40)
    description: str = Field(..., min_length=5, max_length=1000)
    target_joint: TargetJoint
    difficulty: DifficultyLevel = DifficultyLevel.GENTLE
    target_angle_min: float = Field(default=0.0, ge=0.0, le=180.0)
    target_angle_max: float = Field(default=90.0, ge=0.0, le=180.0)
    target_hold_seconds: float = Field(default=2.0, ge=0.0, le=30.0)
    default_sets: int = Field(default=3, ge=1, le=20)
    default_reps: int = Field(default=10, ge=1, le=100)
    technique_tips: List[str] = Field(default_factory=list)
    safety_precautions: List[str] = Field(default_factory=list)
    supported_sides: List[str] = Field(default_factory=lambda: ["left", "right"])
    media_url: Optional[str] = Field(default=None, max_length=500)
    is_active: bool = True

    @field_validator("slug", mode="before")
    @classmethod
    def normalize_slug(cls, v: str) -> str:
        return str(v or "").strip().lower()

    @field_validator("name", "category", "description", mode="before")
    @classmethod
    def strip_required_text(cls, v: str) -> str:
        return str(v or "").strip()

    @model_validator(mode="after")
    def validate_angles(self):
        if self.target_angle_min > self.target_angle_max:
            raise ValueError("target_angle_min cannot exceed target_angle_max.")
        return self


class AdminExerciseUpdateRequest(BaseModel):
    """Permitted fields when Admin edits catalog information without overwriting slug or historical records."""

    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    category: Optional[str] = Field(default=None, min_length=2, max_length=80)
    category_key: Optional[str] = Field(default=None, max_length=40)
    description: Optional[str] = Field(default=None, min_length=5, max_length=1000)
    target_joint: Optional[TargetJoint] = None
    difficulty: Optional[DifficultyLevel] = None
    target_angle_min: Optional[float] = Field(default=None, ge=0.0, le=180.0)
    target_angle_max: Optional[float] = Field(default=None, ge=0.0, le=180.0)
    target_hold_seconds: Optional[float] = Field(default=None, ge=0.0, le=30.0)
    default_sets: Optional[int] = Field(default=None, ge=1, le=20)
    default_reps: Optional[int] = Field(default=None, ge=1, le=100)
    technique_tips: Optional[List[str]] = None
    safety_precautions: Optional[List[str]] = None
    supported_sides: Optional[List[str]] = None
    media_url: Optional[str] = Field(default=None, max_length=500)

    @field_validator("name", "category", "description", mode="before")
    @classmethod
    def strip_optional_text(cls, v: Optional[str]) -> Optional[str]:
        if isinstance(v, str):
            return v.strip()
        return v


class AdminExerciseStatusRequest(BaseModel):
    """Explicit activation toggle payload."""

    model_config = ConfigDict(extra="forbid")

    is_active: bool
