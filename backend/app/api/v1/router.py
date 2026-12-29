"""Version 1 API router aggregation.

Active routers: health, system, and auth (M2).
Future milestone routers (documents in M3/M7, conversations in M6/M7,
quizzes in M8) will be mounted here when implemented.
"""

from fastapi import APIRouter

from app.api.v1.auth import router as auth_router
from app.api.v1.health import router as health_router
from app.api.v1.system import router as system_router

api_v1_router = APIRouter()
api_v1_router.include_router(health_router)
api_v1_router.include_router(system_router)
api_v1_router.include_router(auth_router)
