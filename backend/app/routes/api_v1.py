"""Centralized API v1 router consolidating all modular endpoint routers."""

from fastapi import APIRouter
from backend.app.routes import health
from backend.app.routes import auth
from backend.app.routes import exercises
from backend.app.routes import sessions
from backend.app.routes import progress
from backend.app.routes import therapists
from backend.app.routes import assignments
from backend.app.routes import notifications
from backend.app.routes import admin
from backend.app.routes import appointments
from backend.app.routes import billing
from backend.app.routes import clinic
from backend.app.routes import reports

api_v1_router = APIRouter()

# Register modular sub-routers under API v1
api_v1_router.include_router(health.router)
api_v1_router.include_router(auth.router)
api_v1_router.include_router(exercises.router)
api_v1_router.include_router(sessions.router)
api_v1_router.include_router(progress.router)
api_v1_router.include_router(therapists.router)
api_v1_router.include_router(assignments.router)
api_v1_router.include_router(notifications.router)
api_v1_router.include_router(admin.router)
api_v1_router.include_router(appointments.router)
api_v1_router.include_router(billing.router)
api_v1_router.include_router(clinic.router)
api_v1_router.include_router(reports.router)

