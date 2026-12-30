"""Pydantic request and response schemas for flashcard decks, cards, and SM-2 reviews."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

GenerationStatus = Literal["idle", "generating", "ready", "failed"]
FlashcardSourceType = Literal["manual", "ai"]
ReviewRating = Literal["again", "hard", "good", "easy"]

FLASHCARD_FAILURE_MESSAGES: dict[str, str] = {
    "insufficient_evidence": (
        "The selected PDFs do not contain enough readable facts for that flashcard count."
    ),
    "invalid_model_output": (
        "The flashcard generator returned malformed or unverifiable cards. Please try again."
    ),
    "provider_not_configured": "Flashcard AI providers are not configured on the server.",
    "flashcard_generation_timeout": (
        "Flashcard generation timed out. Try fewer cards or retry shortly."
    ),
    "flashcard_generation_failed": (
        "Flashcard generation failed after retries due to an upstream provider error."
    ),
    "documents_unavailable": (
        "One or more source documents were deleted or changed before generation completed."
    ),
}


def resolve_flashcard_failure_message(failure_code: str | None) -> str | None:
    """Map internal generation error codes to safe user-facing messages."""
    if not failure_code:
        return None
    return FLASHCARD_FAILURE_MESSAGES.get(
        failure_code,
        "Flashcard generation failed. Check your source documents and try again.",
    )


class DeckCreateRequest(BaseModel):
    """Create a manual flashcard deck OR an AI-generated deck from Ready PDFs."""

    title: str | None = Field(default=None, max_length=255)
    document_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10)
    card_count: int = Field(default=0, ge=0, le=30)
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


class DeckUpdateRequest(BaseModel):
    """Rename a deck or update its linked source PDFs."""

    title: str | None = Field(default=None, max_length=255)
    document_ids: list[uuid.UUID] | None = Field(default=None, max_length=10)

    @field_validator("title", mode="before")
    @classmethod
    def clean_title(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("Title must be a string.")
        cleaned = " ".join(value.split()).strip()
        if not cleaned:
            raise ValueError("Deck title cannot be blank.")
        return cleaned[:255]


class GenerateDeckCardsRequest(BaseModel):
    """Generate AI flashcards into an existing deck from selected Ready PDFs."""

    document_ids: list[uuid.UUID] = Field(min_length=1, max_length=10)
    card_count: int = Field(ge=1, le=30)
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


class FlashcardCreateRequest(BaseModel):
    """Manually create a flashcard inside an owned deck."""

    front_text: str = Field(min_length=1, max_length=1000)
    back_text: str = Field(min_length=1, max_length=2000)

    @field_validator("front_text", "back_text", mode="before")
    @classmethod
    def clean_text(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("Card text must be a string.")
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Card text cannot be blank.")
        return cleaned


class FlashcardUpdateRequest(BaseModel):
    """Edit card front/back or move to another owned deck without resetting progress."""

    front_text: str | None = Field(default=None, min_length=1, max_length=1000)
    back_text: str | None = Field(default=None, min_length=1, max_length=2000)
    deck_id: uuid.UUID | None = None

    @field_validator("front_text", "back_text", mode="before")
    @classmethod
    def clean_text(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("Card text must be a string.")
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Card text cannot be blank.")
        return cleaned


class FlashcardReviewRequest(BaseModel):
    """Submit a spaced repetition rating for an owned flashcard."""

    rating: ReviewRating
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


class DeckDocumentSummary(BaseModel):
    """Source document summary attached to a flashcard deck."""

    id: uuid.UUID
    title: str
    status: str
    page_count: int | None
    is_deleted: bool = False


class FlashcardResponse(BaseModel):
    """Flashcard representation with verified citation metadata and SM-2 schedule."""

    id: uuid.UUID
    deck_id: uuid.UUID
    front_text: str
    back_text: str
    source_type: FlashcardSourceType
    document_id: uuid.UUID | None
    document_title: str | None
    source_chunk_id: uuid.UUID | None
    page_number: int | None
    snippet: str | None
    source_unavailable: bool
    ease_factor: float
    interval_days: int
    repetitions: int
    lapses: int
    due_at: datetime
    last_reviewed_at: datetime | None
    is_due: bool
    created_at: datetime
    updated_at: datetime


class DeckSummaryResponse(BaseModel):
    """Deck list item with card, due, and review statistics."""

    id: uuid.UUID
    title: str
    generation_status: GenerationStatus
    generation_failure_code: str | None
    generation_failure_message: str | None = None
    requested_card_count: int
    card_count: int
    due_count: int
    reviewed_count: int
    documents: list[DeckDocumentSummary]
    created_at: datetime
    updated_at: datetime


class DeckListResponse(BaseModel):
    """Paginated list of user-owned flashcard decks."""

    items: list[DeckSummaryResponse]
    total: int
    limit: int
    offset: int


class DeckDetailResponse(BaseModel):
    """Deck metadata, attached documents, and full list of owned flashcards."""

    id: uuid.UUID
    title: str
    generation_status: GenerationStatus
    generation_failure_code: str | None
    generation_failure_message: str | None = None
    requested_card_count: int
    card_count: int
    due_count: int
    reviewed_count: int
    documents: list[DeckDocumentSummary]
    cards: list[FlashcardResponse]
    created_at: datetime
    updated_at: datetime


class DeleteResponse(BaseModel):
    """Deletion confirmation response."""

    id: uuid.UUID
    status: Literal["deleted"] = "deleted"


class StudyQueueResponse(BaseModel):
    """Study session card queue ordered by due priority."""

    deck_id: uuid.UUID | None
    deck_title: str | None
    due_only: bool
    total_due: int
    total_cards: int
    cards: list[FlashcardResponse]


class FlashcardReviewRecordResponse(BaseModel):
    """Persisted review event showing SM-2 transition values."""

    id: uuid.UUID
    card_id: uuid.UUID
    deck_id: uuid.UUID
    rating: ReviewRating
    previous_interval_days: int
    new_interval_days: int
    previous_ease_factor: float
    new_ease_factor: float
    previous_repetitions: int
    new_repetitions: int
    next_due_at: datetime
    reviewed_at: datetime


class FlashcardReviewSubmitResponse(BaseModel):
    """Updated card and review record after server-side SM-2 calculation."""

    card: FlashcardResponse
    review: FlashcardReviewRecordResponse
    deduplicated: bool = False


class DailyReviewActivityPoint(BaseModel):
    """Daily review count summary computed from persisted reviews."""

    date: str
    reviews: int


class FlashcardProgressResponse(BaseModel):
    """Aggregated flashcard and SM-2 progress metrics from real persisted rows."""

    total_decks: int
    total_cards: int
    due_today: int
    reviewed_today: int
    total_reviews: int
    upcoming_7_days: int
    review_activity: list[DailyReviewActivityPoint]
