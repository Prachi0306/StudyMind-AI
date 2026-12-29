"""Page-bounded text chunking with deterministic point UUID generation."""

import re
import uuid
from dataclasses import dataclass

from app.services.pdf_subprocess import ExtractedPage

# Fixed namespace UUID for deterministic document chunk / Qdrant point IDs.
CHUNK_ID_NAMESPACE = uuid.UUID("7f9d3a10-4a8e-4c4b-9e6a-8c2f4b1d5a90")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True, slots=True)
class ChunkDraft:
    """Deterministic page-bounded text chunk ready for PostgreSQL and Qdrant."""

    id: uuid.UUID
    chunk_index: int
    page_number: int
    content: str


def deterministic_chunk_id(
    *,
    document_id: uuid.UUID,
    index_version: str,
    chunk_index: int,
) -> uuid.UUID:
    """Compute a deterministic UUIDv5 point ID so retries overwrite cleanly."""
    return uuid.uuid5(CHUNK_ID_NAMESPACE, f"{document_id}:{index_version}:{chunk_index}")


def _split_long_block(text: str, *, target_chars: int) -> list[str]:
    if len(text) <= target_chars:
        return [text]

    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(text) if s.strip()]
    if len(sentences) <= 1:
        # Fallback word-aware slice for unbroken text blocks
        words = text.split()
        pieces: list[str] = []
        current: list[str] = []
        current_len = 0
        for word in words:
            if len(word) > target_chars:
                if current:
                    pieces.append(" ".join(current))
                    current = []
                    current_len = 0
                for i in range(0, len(word), target_chars):
                    pieces.append(word[i : i + target_chars])
                continue
            added = len(word) + (1 if current else 0)
            if current_len + added > target_chars and current:
                pieces.append(" ".join(current))
                current = [word]
                current_len = len(word)
            else:
                current.append(word)
                current_len += added
        if current:
            pieces.append(" ".join(current))
        return pieces

    pieces = []
    buf = ""
    for sentence in sentences:
        if len(sentence) > target_chars:
            if buf:
                pieces.append(buf)
                buf = ""
            pieces.extend(_split_long_block(sentence, target_chars=target_chars))
            continue
        candidate = f"{buf} {sentence}".strip() if buf else sentence
        if len(candidate) <= target_chars:
            buf = candidate
        else:
            if buf:
                pieces.append(buf)
            buf = sentence
    if buf:
        pieces.append(buf)
    return pieces


def _chunk_single_page(
    text: str,
    *,
    target_chars: int,
    overlap_chars: int,
) -> list[str]:
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    units: list[str] = []
    for paragraph in paragraphs:
        units.extend(_split_long_block(paragraph, target_chars=target_chars))

    if not units:
        return []

    chunks: list[str] = []
    current = ""
    for unit in units:
        candidate = f"{current}\n\n{unit}".strip() if current else unit
        if len(candidate) <= target_chars:
            current = candidate
            continue

        if current:
            chunks.append(current)
            if overlap_chars > 0:
                tail = current[-overlap_chars:].lstrip()
                # Avoid splitting inside a leading partial word when space exists
                first_space = tail.find(" ")
                if 0 < first_space < len(tail) // 2:
                    tail = tail[first_space + 1 :]
                overlapped = f"{tail}\n\n{unit}".strip()
                current = overlapped if len(overlapped) <= target_chars else unit
            else:
                current = unit
        else:
            current = unit

    if current:
        chunks.append(current)
    return chunks


def build_page_bounded_chunks(
    pages: list[ExtractedPage],
    *,
    document_id: uuid.UUID,
    index_version: str,
    target_chars: int = 1600,
    overlap_chars: int = 240,
    max_chunks: int = 1500,
) -> list[ChunkDraft]:
    """Chunk extracted PDF text strictly page-by-page with deterministic point IDs."""
    drafts: list[ChunkDraft] = []
    chunk_index = 0

    for page in pages:
        page_chunks = _chunk_single_page(
            page.text,
            target_chars=target_chars,
            overlap_chars=overlap_chars,
        )
        for content in page_chunks:
            if chunk_index >= max_chunks:
                raise ValueError("chunk_limit_exceeded")
            drafts.append(
                ChunkDraft(
                    id=deterministic_chunk_id(
                        document_id=document_id,
                        index_version=index_version,
                        chunk_index=chunk_index,
                    ),
                    chunk_index=chunk_index,
                    page_number=page.page_number,
                    content=content,
                )
            )
            chunk_index += 1

    return drafts
