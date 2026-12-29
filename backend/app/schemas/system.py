"""System status and product-limits metadata schemas."""

from typing import Literal

from pydantic import BaseModel


class ProductLimitsSchema(BaseModel):
    """Server-configured V1 product limits exposed safely to the frontend."""

    max_upload_bytes: int
    max_pdf_pages: int
    max_documents_per_user: int
    max_selected_docs: int
    max_question_chars: int
    daily_question_limit: int
    daily_quiz_limit: int
    max_quiz_questions: int


class MilestoneCapabilitiesSchema(BaseModel):
    """Honest capability flags reflecting what is active in the current milestone."""

    auth_enabled: bool
    documents_enabled: bool
    chat_enabled: bool
    quizzes_enabled: bool
    ai_enabled: bool


class SystemStatusResponse(BaseModel):
    """Safe metadata returned by GET /api/v1/system/status."""

    service: str
    version: str
    milestone: str
    environment: Literal["development", "test", "staging", "production"]
    database: Literal["ok", "unavailable"]
    limits: ProductLimitsSchema
    capabilities: MilestoneCapabilitiesSchema
