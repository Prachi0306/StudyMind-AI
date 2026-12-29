"""No-op and development/test deterministic embedding adapters."""

import hashlib
import math

from app.core.config import Settings
from app.providers.embeddings.base import EmbeddingProvider
from app.providers.embeddings.openai_compatible import OpenAICompatibleEmbeddingProvider
from app.providers.errors import ProviderConfigurationError


class NoopEmbeddingProvider:
    """Explicitly fails embedding calls until an approved embedding provider is configured."""

    @property
    def model_version(self) -> str:
        return "noop"

    @property
    def dimension(self) -> int:
        return 0

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        raise ProviderConfigurationError("Embedding provider is not configured.")

    async def embed_query(self, query: str) -> list[float]:
        raise ProviderConfigurationError("Embedding provider is not configured.")


class DevDeterministicEmbeddingProvider:
    """Deterministic unit-norm vectors for local development/testing only."""

    def __init__(self, dimension: int = 64) -> None:
        self._dimension = dimension

    @property
    def model_version(self) -> str:
        return "dev-deterministic-v1"

    @property
    def dimension(self) -> int:
        return self._dimension

    def _encode(self, text: str) -> list[float]:
        values: list[float] = []
        counter = 0
        while len(values) < self._dimension:
            digest = hashlib.sha256(f"{counter}:{text}".encode()).digest()
            for idx in range(0, len(digest), 2):
                if len(values) >= self._dimension:
                    break
                raw = int.from_bytes(digest[idx : idx + 2], "big", signed=False)
                values.append((raw / 32767.5) - 1.0)
            counter += 1
        norm = math.sqrt(sum(v * v for v in values)) or 1.0
        return [v / norm for v in values]

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._encode(text) for text in texts]

    async def embed_query(self, query: str) -> list[float]:
        return self._encode(query)


def build_embedding_provider(settings: Settings) -> EmbeddingProvider:
    """Instantiate configured embedding provider."""
    if settings.embedding_provider == "openai_compatible":
        return OpenAICompatibleEmbeddingProvider(
            base_url=settings.embedding_api_base_url,
            api_key=settings.embedding_api_key,
            model_name=settings.embedding_model_name,
            dimension=settings.embedding_dimension,
            timeout_seconds=settings.embedding_timeout_seconds,
        )
    if settings.embedding_provider == "dev_deterministic":
        if settings.environment in {"staging", "production"}:
            raise ProviderConfigurationError(
                "dev_deterministic embeddings are forbidden outside dev/test."
            )
        return DevDeterministicEmbeddingProvider(dimension=settings.embedding_dimension)
    return NoopEmbeddingProvider()
