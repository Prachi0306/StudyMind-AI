"""No-op and local-development-only storage provider adapters."""

from collections.abc import AsyncIterator
from pathlib import Path

from app.core.config import Settings
from app.providers.errors import ProviderConfigurationError, ProviderPermanentError
from app.providers.storage.base import StorageProvider, StoredObjectInfo
from app.providers.storage.s3 import S3StorageProvider


class NoopStorageProvider:
    """Explicitly fails storage operations until an object-storage provider is configured."""

    async def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        raise ProviderConfigurationError("Object storage provider is not configured.")

    async def stream_get(self, key: str) -> AsyncIterator[bytes]:
        raise ProviderConfigurationError("Object storage provider is not configured.")
        yield b""  # pragma: no cover

    async def head(self, key: str) -> StoredObjectInfo | None:
        raise ProviderConfigurationError("Object storage provider is not configured.")

    async def delete(self, key: str) -> None:
        raise ProviderConfigurationError("Object storage provider is not configured.")


class DevLocalStorageProvider:
    """Development/test-only local filesystem storage (forbidden in staging/production)."""

    def __init__(self, root_dir: Path) -> None:
        self._root = root_dir.resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    def _resolve_safe(self, key: str) -> Path:
        clean_key = key.lstrip("/\\")
        target = (self._root / clean_key).resolve()
        if self._root not in target.parents and target != self._root:
            raise ProviderPermanentError("Unsafe storage key rejected.")
        return target

    async def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        del content_type
        target = self._resolve_safe(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    async def stream_get(self, key: str) -> AsyncIterator[bytes]:
        target = self._resolve_safe(key)
        if not target.is_file():
            raise ProviderPermanentError("Stored object was not found.")
        with target.open("rb") as fh:
            while True:
                chunk = fh.read(65536)
                if not chunk:
                    break
                yield chunk

    async def head(self, key: str) -> StoredObjectInfo | None:
        target = self._resolve_safe(key)
        if not target.is_file():
            return None
        return StoredObjectInfo(
            key=key,
            size_bytes=target.stat().st_size,
            content_type="application/pdf",
        )

    async def delete(self, key: str) -> None:
        target = self._resolve_safe(key)
        if target.is_file():
            target.unlink()


def build_storage_provider(settings: Settings) -> StorageProvider:
    """Instantiate configured object storage provider without leaking SDK details."""
    if settings.storage_provider == "s3":
        return S3StorageProvider(
            bucket_name=settings.s3_bucket_name,
            access_key_id=settings.s3_access_key_id,
            secret_access_key=settings.s3_secret_access_key,
            region=settings.s3_region,
            endpoint_url=settings.s3_endpoint_url,
        )
    if settings.storage_provider == "dev_local":
        if settings.environment in {"staging", "production"}:
            raise ProviderConfigurationError("dev_local storage is forbidden outside dev/test.")
        root = Path(settings.dev_local_storage_dir or ".dev_storage")
        return DevLocalStorageProvider(root)
    return NoopStorageProvider()
