"""Protocol for hosted embedding providers (M4+ after terms approval)."""

from typing import Protocol


class EmbeddingProvider(Protocol):
    """Replaceable text embedding contract."""

    @property
    def model_version(self) -> str:
        """Return explicit embedding model identifier stored on indexed documents."""
        ...

    @property
    def dimension(self) -> int:
        """Return vector dimension expected by the vector store collection."""
        ...

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Generate embedding vectors for a bounded batch of document chunks."""
        ...

    async def embed_query(self, query: str) -> list[float]:
        """Generate an embedding vector for a user search query."""
        ...
