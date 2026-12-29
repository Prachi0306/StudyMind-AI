"""Protocol for private object storage (S3 / Cloudflare R2 in M3+)."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class StoredObjectInfo:
    """Metadata returned by object storage head checks."""

    key: str
    size_bytes: int
    content_type: str | None = None


class StorageProvider(Protocol):
    """Replaceable private object storage contract."""

    async def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        """Persist raw bytes under an opaque server-generated key."""
        ...

    async def stream_get(self, key: str) -> AsyncIterator[bytes]:
        """Stream stored bytes for ownership-checked delivery."""
        ...

    async def head(self, key: str) -> StoredObjectInfo | None:
        """Return metadata if the object exists, otherwise None."""
        ...

    async def delete(self, key: str) -> None:
        """Delete an object idempotently."""
        ...
