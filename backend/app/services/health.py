"""Health and system status services."""

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.session import check_database_ready
from app.schemas.health import LivenessResponse, ReadinessChecks, ReadinessResponse
from app.schemas.system import (
    MilestoneCapabilitiesSchema,
    ProductLimitsSchema,
    SystemStatusResponse,
)


def get_liveness(settings: Settings) -> LivenessResponse:
    """Return process liveness without querying external dependencies."""
    return LivenessResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
    )


def get_readiness(db: Session) -> ReadinessResponse:
    """Check required database connectivity without exposing sensitive details."""
    db_ok = check_database_ready(db)
    return ReadinessResponse(
        status="ready" if db_ok else "not_ready",
        checks=ReadinessChecks(database="ok" if db_ok else "unavailable"),
    )


def get_system_status(settings: Settings, db: Session) -> SystemStatusResponse:
    """Return safe runtime metadata, product limits, and active milestone flags."""
    db_ok = check_database_ready(db)
    return SystemStatusResponse(
        service=settings.app_name,
        version=settings.app_version,
        milestone=settings.milestone,
        environment=settings.environment,
        database="ok" if db_ok else "unavailable",
        limits=ProductLimitsSchema(
            max_upload_bytes=settings.max_upload_bytes,
            max_pdf_pages=settings.max_pdf_pages,
            max_documents_per_user=settings.max_documents_per_user,
            max_selected_docs=settings.max_selected_docs,
            max_question_chars=settings.max_question_chars,
            daily_question_limit=settings.daily_question_limit,
            daily_quiz_limit=settings.daily_quiz_limit,
            max_quiz_questions=settings.max_quiz_questions,
        ),
        capabilities=MilestoneCapabilitiesSchema(
            auth_enabled=False,
            documents_enabled=False,
            chat_enabled=False,
            quizzes_enabled=False,
            ai_enabled=settings.ai_enabled,
        ),
    )
