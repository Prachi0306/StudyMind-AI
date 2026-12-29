"""Product limits and quota policy service (quota reservation enforced in M3+)."""

from app.core.config import Settings
from app.schemas.system import ProductLimitsSchema


def read_configured_limits(settings: Settings) -> ProductLimitsSchema:
    """Return centralized V1 product limits from validated settings."""
    return ProductLimitsSchema(
        max_upload_bytes=settings.max_upload_bytes,
        max_pdf_pages=settings.max_pdf_pages,
        max_documents_per_user=settings.max_documents_per_user,
        max_selected_docs=settings.max_selected_docs,
        max_question_chars=settings.max_question_chars,
        daily_question_limit=settings.daily_question_limit,
        daily_quiz_limit=settings.daily_quiz_limit,
        max_quiz_questions=settings.max_quiz_questions,
    )
