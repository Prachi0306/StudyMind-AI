"""Version 1 API router aggregation.

Active routers: health, system, auth (M2), documents (M3), conversations (M4), quizzes (M5),
and flashcards (M6).
"""

from fastapi import APIRouter

from app.api.v1.auth import router as auth_router
from app.api.v1.conversations import router as conversations_router
from app.api.v1.documents import router as documents_router
from app.api.v1.flashcards import router as flashcards_router
from app.api.v1.health import router as health_router
from app.api.v1.quizzes import attempts_router as quiz_attempts_router
from app.api.v1.quizzes import router as quizzes_router
from app.api.v1.system import router as system_router

api_v1_router = APIRouter()
api_v1_router.include_router(health_router)
api_v1_router.include_router(system_router)
api_v1_router.include_router(auth_router)
api_v1_router.include_router(documents_router)
api_v1_router.include_router(conversations_router)
api_v1_router.include_router(quizzes_router)
api_v1_router.include_router(quiz_attempts_router)
api_v1_router.include_router(flashcards_router)
