"""Pydantic request and response schemas for grounded MCQ quizzes and attempts."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

QuizDifficulty = Literal["easy", "medium", "hard"]
QuizStatus = Literal["generating", "ready", "failed"]
AttemptStatus = Literal["in_progress", "submitted"]

QUIZ_FAILURE_MESSAGES: dict[str, str] = {
    "insufficient_evidence": (
        "The selected PDFs do not contain enough readable facts for that question count."
    ),
    "invalid_model_output": (
        "The quiz generator returned malformed or unverifiable questions. Please try again."
    ),
    "provider_not_configured": "Quiz AI providers are not configured on the server.",
    "quiz_generation_timeout": "Quiz generation timed out. Try fewer questions or retry shortly.",
    "quiz_generation_failed": (
        "Quiz generation failed after retries due to an upstream provider error."
    ),
    "documents_unavailable": (
        "One or more source documents were deleted or changed before quiz generation completed."
    ),
}


def resolve_quiz_failure_message(failure_code: str | None) -> str | None:
    """Map internal failure codes to safe user-facing messages."""
    if not failure_code:
        return None
    return QUIZ_FAILURE_MESSAGES.get(
        failure_code,
        "Quiz generation failed. Please check your source documents and try again.",
    )


class QuizCreateRequest(BaseModel):
    """Create a grounded MCQ quiz generation job over 1..N Ready PDFs."""

    title: str | None = Field(default=None, max_length=255)
    document_ids: list[uuid.UUID] = Field(min_length=1, max_length=10)
    difficulty: QuizDifficulty
    question_count: int = Field(ge=1, le=30)
    client_request_id: str | None = Field(default=None, max_length=64)

    @field_validator("title", mode="before")
    @classmethod
    def clean_title(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("Title must be a string.")
        cleaned = " ".join(value.split()).strip()
        return cleaned[:255] if cleaned else None

    @field_validator("client_request_id", mode="before")
    @classmethod
    def clean_client_req(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("client_request_id must be a string.")
        cleaned = value.strip()
        return cleaned[:64] if cleaned else None


class QuizDocumentSummary(BaseModel):
    """Source PDF linked to a quiz."""

    id: uuid.UUID
    title: str
    status: str
    page_count: int | None
    is_deleted: bool = False


class QuizQuestionPublicResponse(BaseModel):
    """Question view strictly WITHOUT correct_index or explanation before submission."""

    id: uuid.UUID
    ordinal: int
    prompt: str
    options: list[str]


class QuizAttemptSummaryResponse(BaseModel):
    """Summary metrics for an attempt in quiz history."""

    id: uuid.UUID
    quiz_id: uuid.UUID
    status: AttemptStatus
    score: int
    total: int
    score_percentage: float
    started_at: datetime
    submitted_at: datetime | None


class QuizSummaryResponse(BaseModel):
    """Paginated quiz list item with attempt statistics."""

    id: uuid.UUID
    title: str
    difficulty: QuizDifficulty
    question_count: int
    status: QuizStatus
    failure_code: str | None
    failure_message: str | None = None
    documents: list[QuizDocumentSummary]
    attempt_count: int
    latest_score_percentage: float | None = None
    best_score_percentage: float | None = None
    created_at: datetime
    updated_at: datetime


class QuizListResponse(BaseModel):
    """Paginated list of user-owned quizzes."""

    items: list[QuizSummaryResponse]
    total: int
    limit: int
    offset: int


class QuizDetailResponse(BaseModel):
    """Quiz details & questions without exposing answer keys."""

    id: uuid.UUID
    title: str
    difficulty: QuizDifficulty
    question_count: int
    status: QuizStatus
    failure_code: str | None
    failure_message: str | None = None
    documents: list[QuizDocumentSummary]
    questions: list[QuizQuestionPublicResponse]
    attempts: list[QuizAttemptSummaryResponse]
    created_at: datetime
    updated_at: datetime


class QuizDeleteResponse(BaseModel):
    """Confirmation when a quiz is deleted."""

    id: uuid.UUID
    status: Literal["deleted"] = "deleted"


class QuizQuestionSourceResponse(BaseModel):
    """Server-verified source page reference revealed only after attempt submission."""

    id: uuid.UUID
    document_id: uuid.UUID | None
    document_title: str | None
    source_chunk_id: uuid.UUID | None
    page_number: int
    snippet: str | None
    source_unavailable: bool


class SubmittedAnswerInput(BaseModel):
    """User answer for a single question inside an attempt submission."""

    question_id: uuid.UUID
    selected_index: int | None = Field(default=None, ge=0, le=3)

    @field_validator("selected_index")
    @classmethod
    def check_option_bounds(cls, value: int | None) -> int | None:
        if value is not None and not (0 <= value <= 3):
            raise ValueError("selected_index must be between 0 and 3.")
        return value


class SubmitQuizAttemptRequest(BaseModel):
    """Submit answers for server-side deterministic scoring."""

    answers: list[SubmittedAnswerInput] = Field(default_factory=list)
    client_request_id: str | None = Field(default=None, max_length=64)

    @field_validator("client_request_id", mode="before")
    @classmethod
    def clean_client_req(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("client_request_id must be a string.")
        cleaned = value.strip()
        return cleaned[:64] if cleaned else None

    @model_validator(mode="after")
    def reject_duplicate_question_ids(self) -> "SubmitQuizAttemptRequest":
        seen: set[uuid.UUID] = set()
        for item in self.answers:
            if item.question_id in seen:
                raise ValueError("Duplicate question_id entries are not permitted.")
            seen.add(item.question_id)
        return self


class QuizQuestionResultResponse(BaseModel):
    """Full question review with answer key, explanation, and citations (post-submit only)."""

    question_id: uuid.UUID
    ordinal: int
    prompt: str
    options: list[str]
    selected_index: int | None
    correct_index: int
    is_correct: bool
    explanation: str
    sources: list[QuizQuestionSourceResponse]


class QuizAttemptDetailResponse(BaseModel):
    """Attempt state: active questions (no keys) if in_progress, or scored review if submitted."""

    id: uuid.UUID
    quiz_id: uuid.UUID
    quiz_title: str
    difficulty: QuizDifficulty
    status: AttemptStatus
    score: int
    total: int
    correct_count: int
    incorrect_count: int
    unanswered_count: int
    score_percentage: float
    started_at: datetime
    submitted_at: datetime | None
    questions: list[QuizQuestionPublicResponse]
    results: list[QuizQuestionResultResponse] | None = None
    deduplicated: bool = False
