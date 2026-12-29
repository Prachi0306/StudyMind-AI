"""Product limits and rate-limiting enforcement services."""

import hashlib
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import RateLimitError
from app.repositories.rate_limit import RateLimitRepository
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


def enforce_auth_rate_limit(
    db: Session,
    *,
    scope: str,
    client_ip: str,
    settings: Settings,
    max_attempts: int | None = None,
    window_seconds: int | None = None,
) -> None:
    """Apply fixed-window rate limiting to authentication and upload endpoints."""
    resolved_window = window_seconds or settings.auth_rate_limit_window_seconds
    resolved_max = max_attempts or settings.auth_rate_limit_max_attempts
    now_ts = int(datetime.now(UTC).timestamp())
    bucket_start_ts = now_ts - (now_ts % resolved_window)
    window_start = datetime.fromtimestamp(bucket_start_ts, tz=UTC)
    hashed_key = hashlib.sha256(f"{scope}:{client_ip}".encode()).hexdigest()

    repo = RateLimitRepository(db)
    count = repo.increment_window(hashed_key=hashed_key, window_start=window_start)
    db.commit()

    if count > resolved_max:
        retry_after = max(1, (bucket_start_ts + resolved_window) - now_ts)
        raise RateLimitError(
            message="Too many requests. Please wait before trying again.",
            retry_after=retry_after,
        )
