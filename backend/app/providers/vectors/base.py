"""Protocol for Qdrant vector index operations with mandatory tenant filters (M4+)."""

import uuid
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class VectorPointRecord:
    """Vector point with mandatory ownership and provenance metadata."""

    point_id: uuid.UUID
    vector: list[float]
    user_id: uuid.UUID
    document_id: uuid.UUID
    page_number: int
    chunk_index: int


@dataclass(frozen=True, slots=True)
class VectorSearchHit:
    """Scored candidate returned from filtered vector search."""

    point_id: uuid.UUID
    document_id: uuid.UUID
    page_number: int
    chunk_index: int
    score: float


class VectorStoreProvider(Protocol):
    """Replaceable vector store contract enforcing tenant/document isolation."""

    async def ensure_collection(self, collection_name: str, vector_size: int) -> None:
        """Ensure target collection and payload indexes exist."""
        ...

    async def upsert_points(
        self, collection_name: str, points: list[VectorPointRecord]
    ) -> None:
        """Upsert deterministic vector points."""
        ...

    async def scroll_document_points(
        self,
        collection_name: str,
        *,
        user_id: uuid.UUID,
        document_id: uuid.UUID,
    ) -> list[VectorPointRecord]:
        """Return all indexed points for exact ID-set and metadata verification."""
        ...

    async def search(
        self,
        collection_name: str,
        *,
        query_vector: list[float],
        user_id: uuid.UUID,
        document_ids: list[uuid.UUID],
        limit: int,
    ) -> list[VectorSearchHit]:
        """Search vectors strictly filtered by user_id and selected document_ids."""
        ...

    async def delete_document_points(
        self,
        collection_name: str,
        *,
        user_id: uuid.UUID,
        document_id: uuid.UUID,
    ) -> None:
        """Delete all vectors belonging to the user's document idempotently."""
        ...
