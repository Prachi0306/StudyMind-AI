"""Server-side PDF upload streaming, signature validation, and filename sanitization."""

import hashlib
import os
import re
import uuid
from dataclasses import dataclass

from fastapi import UploadFile

from app.core.exceptions import PayloadTooLargeError, UnprocessableError

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")
_WHITESPACE_RE = re.compile(r"\s+")
_STREAM_CHUNK_SIZE = 65536


@dataclass(frozen=True, slots=True)
class ValidatedUpload:
    """Server-validated PDF payload and metadata."""

    data: bytes
    size_bytes: int
    sha256: str
    sanitized_filename: str
    default_title: str


def sanitize_filename(raw_filename: str | None) -> str:
    """Strip path segments and control characters from client-supplied filenames."""
    if not raw_filename:
        return "document.pdf"
    normalized_slashes = raw_filename.replace("\\", "/")
    basename = os.path.basename(normalized_slashes).strip()
    cleaned = _CONTROL_CHARS_RE.sub("", basename)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip(" .")
    if not cleaned:
        return "document.pdf"
    if not cleaned.lower().endswith(".pdf"):
        cleaned = f"{cleaned[:240]}.pdf"
    return cleaned[:255]


def sanitize_document_title(raw_title: str | None, fallback_filename: str) -> str:
    """Produce a safe, bounded human-readable document title."""
    candidate = raw_title if raw_title and raw_title.strip() else fallback_filename
    cleaned = _CONTROL_CHARS_RE.sub("", candidate)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    if cleaned.lower().endswith(".pdf") and len(cleaned) > 4:
        cleaned = cleaned[:-4].strip()
    if not cleaned:
        return "Untitled Document"
    return cleaned[:255]


def build_storage_key(user_id: uuid.UUID, document_id: uuid.UUID) -> str:
    """Generate an opaque, user-scoped object storage key free of client input."""
    return f"users/{user_id}/documents/{document_id}.pdf"


async def read_and_validate_pdf_upload(
    upload: UploadFile,
    *,
    max_upload_bytes: int,
) -> ValidatedUpload:
    """Stream upload bytes while enforcing size limit, SHA-256 hash, and %PDF- signature."""
    buffer = bytearray()
    hasher = hashlib.sha256()

    while True:
        chunk = await upload.read(_STREAM_CHUNK_SIZE)
        if not chunk:
            break
        if len(buffer) + len(chunk) > max_upload_bytes:
            raise PayloadTooLargeError(
                f"PDF exceeds the maximum allowed size of {max_upload_bytes // (1024 * 1024)} MB."
            )
        buffer.extend(chunk)
        hasher.update(chunk)

    data = bytes(buffer)
    size_bytes = len(data)
    if size_bytes == 0:
        raise UnprocessableError(
            "Uploaded PDF file is empty.",
            code="empty_file",
        )

    header_window = data[:1024]
    if b"%PDF-" not in header_window:
        raise UnprocessableError(
            "Uploaded file is not a valid PDF document.",
            code="invalid_pdf_signature",
        )

    sanitized_name = sanitize_filename(upload.filename)
    return ValidatedUpload(
        data=data,
        size_bytes=size_bytes,
        sha256=hasher.hexdigest(),
        sanitized_filename=sanitized_name,
        default_title=sanitize_document_title(None, sanitized_name),
    )
