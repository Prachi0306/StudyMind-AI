"""No-op and development/test in-memory vector store adapters."""

import math
import uuid

from app.core.config import Settings
from app.providers.errors import ProviderConfigurationError, ProviderPermanentError
from app.providers.vectors.base import (
    VectorPointRecord,
    VectorSearchHit,
    VectorStoreProvider,
)
from app.providers.vectors.qdrant import QdrantVectorStoreProvider


class NoopVectorStoreProvider:
    """Explicitly fails vector operations until Qdrant is configured."""

    async def ensure_collection(self, collection_name: str, vector_size: int) -> None:
        raise ProviderConfigurationError("Vector store provider is not configured.")

    async def upsert_points(
        self, collection_name: str, points: list[VectorPointRecord]
    ) -> None:
        raise ProviderConfigurationError("Vector store provider is not configured.")

    async def scroll_document_points(
        self,
        collection_name: str,
        *,
        user_id: uuid.UUID,
        document_id: uuid.UUID,
    ) -> list[VectorPointRecord]:
        raise ProviderConfigurationError("Vector store provider is not configured.")

    async def search(
        self,
        collection_name: str,
        *,
        query_vector: list[float],
        user_id: uuid.UUID,
        document_ids: list[uuid.UUID],
        limit: int,
    ) -> list[VectorSearchHit]:
        raise ProviderConfigurationError("Vector store provider is not configured.")

    async def delete_document_points(
        self,
        collection_name: str,
        *,
        user_id: uuid.UUID,
        document_id: uuid.UUID,
    ) -> None:
        raise ProviderConfigurationError("Vector store provider is not configured.")


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


class DevMemoryVectorStoreProvider:
    """In-memory vector store for development/test only (forbidden in staging/production)."""

    def __init__(self) -> None:
        self._collections: dict[str, int] = {}
        self._points: dict[str, dict[uuid.UUID, VectorPointRecord]] = {}

    async def ensure_collection(self, collection_name: str, vector_size: int) -> None:
        existing = self._collections.get(collection_name)
        if existing is not None and existing != vector_size:
            raise ProviderPermanentError("Vector dimension mismatch.")
        self._collections[collection_name] = vector_size
        self._points.setdefault(collection_name, {})

    async def upsert_points(
        self, collection_name: str, points: list[VectorPointRecord]
    ) -> None:
        store = self._points.setdefault(collection_name, {})
        for point in points:
            store[point.point_id] = point

    async def scroll_document_points(
        self,
        collection_name: str,
        *,
        user_id: uuid.UUID,
        document_id: uuid.UUID,
    ) -> list[VectorPointRecord]:
        store = self._points.get(collection_name, {})
        return [
            p
            for p in store.values()
            if p.user_id == user_id and p.document_id == document_id
        ]

    async def search(
        self,
        collection_name: str,
        *,
        query_vector: list[float],
        user_id: uuid.UUID,
        document_ids: list[uuid.UUID],
        limit: int,
    ) -> list[VectorSearchHit]:
        if not document_ids:
            return []
        allowed = set(document_ids)
        store = self._points.get(collection_name, {})
        scored = [
            VectorSearchHit(
                point_id=p.point_id,
                document_id=p.document_id,
                page_number=p.page_number,
                chunk_index=p.chunk_index,
                score=_cosine_similarity(query_vector, p.vector),
            )
            for p in store.values()
            if p.user_id == user_id and p.document_id in allowed
        ]
        scored.sort(key=lambda h: h.score, reverse=True)
        return scored[:limit]

    async def delete_document_points(
        self,
        collection_name: str,
        *,
        user_id: uuid.UUID,
        document_id: uuid.UUID,
    ) -> None:
        store = self._points.get(collection_name, {})
        to_remove = [
            pid
            for pid, p in store.items()
            if p.user_id == user_id and p.document_id == document_id
        ]
        for pid in to_remove:
            del store[pid]


_DEV_MEMORY_SINGLETON: DevMemoryVectorStoreProvider | None = None


def build_vector_provider(settings: Settings) -> VectorStoreProvider:
    """Instantiate configured vector store provider."""
    global _DEV_MEMORY_SINGLETON
    if settings.vector_provider == "qdrant":
        return QdrantVectorStoreProvider(
            url=settings.qdrant_url,
            api_key=settings.qdrant_api_key,
            timeout_seconds=settings.qdrant_timeout_seconds,
        )
    if settings.vector_provider == "dev_memory":
        if settings.environment in {"staging", "production"}:
            raise ProviderConfigurationError(
                "dev_memory vector store is forbidden outside dev/test."
            )
        if _DEV_MEMORY_SINGLETON is None:
            _DEV_MEMORY_SINGLETON = DevMemoryVectorStoreProvider()
        return _DEV_MEMORY_SINGLETON
    return NoopVectorStoreProvider()
