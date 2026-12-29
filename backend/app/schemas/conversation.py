"""Pydantic request and response schemas for multi-PDF conversations and RAG chat."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

SAFE_REFUSAL_MESSAGE = (
    "I could not find enough supporting information in the selected documents to answer "
    "that question reliably."
)


class ConversationCreateRequest(BaseModel):
    """Create a conversation bound to one or more owned Ready documents."""

    title: str | None = Field(default=None, max_length=255)
    document_ids: list[uuid.UUID] = Field(min_length=1, max_length=10)

    @field_validator("title", mode="before")
    @classmethod
    def clean_title(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("Title must be a string.")
        cleaned = " ".join(value.split()).strip()
        return cleaned[:255] if cleaned else None


class ConversationUpdateRequest(BaseModel):
    """Rename a conversation and/or replace its selected documents."""

    title: str | None = Field(default=None, max_length=255)
    document_ids: list[uuid.UUID] | None = Field(default=None, min_length=1, max_length=10)

    @field_validator("title", mode="before")
    @classmethod
    def clean_title(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("Title must be a string.")
        cleaned = " ".join(value.split()).strip()
        if not cleaned:
            raise ValueError("Title cannot be blank.")
        return cleaned[:255]


class AskQuestionRequest(BaseModel):
    """Submit a grounded question against the conversation's selected documents."""

    question: str = Field(min_length=1, max_length=2000)
    client_request_id: str | None = Field(default=None, max_length=64)

    @field_validator("question", mode="before")
    @classmethod
    def clean_question(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("Question must be a string.")
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Question cannot be blank.")
        return cleaned

    @field_validator("client_request_id", mode="before")
    @classmethod
    def clean_client_request_id(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("client_request_id must be a string.")
        cleaned = value.strip()
        return cleaned[:64] if cleaned else None


class ConversationDocumentSummary(BaseModel):
    """Summary of a document attached to a conversation."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    status: str
    page_count: int | None
    is_deleted: bool = False


class CitationResponse(BaseModel):
    """Server-verified source citation attached to an assistant message."""

    id: uuid.UUID
    ordinal: int
    document_id: uuid.UUID | None
    document_title: str | None
    source_chunk_id: uuid.UUID | None
    page_number: int
    snippet: str | None
    source_unavailable: bool


class MessageResponse(BaseModel):
    """Persisted user or assistant message with validated citations."""

    id: uuid.UUID
    conversation_id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    status: str
    reply_to_id: uuid.UUID | None
    client_request_id: str | None
    created_at: datetime
    citations: list[CitationResponse] = Field(default_factory=list)


class ConversationSummaryResponse(BaseModel):
    """Conversation list item for sidebar and history views."""

    id: uuid.UUID
    title: str
    documents: list[ConversationDocumentSummary]
    message_count: int
    last_message_preview: str | None
    created_at: datetime
    updated_at: datetime


class ConversationListResponse(BaseModel):
    """Paginated list of user-owned conversations."""

    items: list[ConversationSummaryResponse]
    total: int
    limit: int
    offset: int


class ConversationDetailResponse(BaseModel):
    """Conversation metadata, selected documents, and chronological messages."""

    id: uuid.UUID
    title: str
    documents: list[ConversationDocumentSummary]
    messages: list[MessageResponse]
    created_at: datetime
    updated_at: datetime


class ConversationDeleteResponse(BaseModel):
    """Confirmation returned when a conversation is deleted."""

    id: uuid.UUID
    status: Literal["deleted"] = "deleted"


class AskQuestionResponse(BaseModel):
    """Persisted question and grounded assistant response pair."""

    conversation_id: uuid.UUID
    conversation_title: str
    user_message: MessageResponse
    assistant_message: MessageResponse
    deduplicated: bool = False
