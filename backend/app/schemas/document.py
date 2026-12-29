"""Pydantic schemas and safe failure message mappings for document endpoints."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.services.pdf_validation import sanitize_document_title

DocumentStatus = Literal["processing", "ready", "failed"]

FAILURE_MESSAGES: dict[str, str] = {
    "corrupt_pdf": "This file could not be opened as a valid PDF. It may be corrupted.",
    "encrypted_pdf": "Password-protected or encrypted PDFs are not supported.",
    "empty_pdf": "This PDF contains zero pages.",
    "page_limit_exceeded": "This PDF exceeds the maximum allowed page limit (100 pages).",
    "scanned_or_empty_pdf": (
        "No readable text was found in this PDF. Scanned image-only PDFs are not supported."
    ),
    "extracted_text_too_large": "Extracted text exceeds the permitted processing limit.",
    "chunk_limit_exceeded": "Document produced too many text chunks to index safely.",
    "provider_not_configured": "Document indexing providers are not configured on the server.",
    "ingestion_failed_retry_exhausted": (
        "Processing failed after multiple retries. Try again shortly."
    ),
    "extraction_timeout": "PDF text extraction timed out. Try a smaller or simpler PDF.",
}


def resolve_failure_message(failure_code: str | None) -> str | None:
    """Map stable internal failure codes to safe user-facing explanations."""
    if not failure_code:
        return None
    return FAILURE_MESSAGES.get(
        failure_code,
        "Document processing failed. Please retry or upload a different PDF.",
    )


class DocumentResponse(BaseModel):
    """Public document metadata representation (never exposes internal storage keys)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    original_filename: str
    size_bytes: int
    page_count: int | None
    status: str
    failure_code: str | None
    failure_message: str | None = None
    warning: str | None
    chunk_count: int
    index_version: str | None
    created_at: datetime
    updated_at: datetime


class DocumentStatusResponse(BaseModel):
    """Lightweight processing status response for polling."""

    id: uuid.UUID
    status: str
    failure_code: str | None
    failure_message: str | None = None
    warning: str | None
    page_count: int | None
    chunk_count: int
    updated_at: datetime


class DocumentListResponse(BaseModel):
    """Bounded paginated list of owned documents."""

    items: list[DocumentResponse]
    total: int
    limit: int
    offset: int


class DocumentRenameRequest(BaseModel):
    """Rename payload with title sanitization."""

    title: str = Field(min_length=1, max_length=255)

    @field_validator("title", mode="before")
    @classmethod
    def clean_title(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("Title must be a string.")
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Title cannot be blank.")
        return sanitize_document_title(cleaned, "Untitled Document")


class DocumentDeleteResponse(BaseModel):
    """Confirmation returned when durable deletion begins."""

    id: uuid.UUID
    status: Literal["deleted"] = "deleted"
