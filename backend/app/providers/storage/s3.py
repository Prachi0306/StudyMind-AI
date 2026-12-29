"""S3 / Cloudflare R2 private object storage provider adapter."""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import boto3  # type: ignore[import-untyped]
from botocore.config import Config  # type: ignore[import-untyped]
from botocore.exceptions import BotoCoreError, ClientError  # type: ignore[import-untyped]

from app.providers.errors import (
    ProviderConfigurationError,
    ProviderPermanentError,
    ProviderTransientError,
)
from app.providers.storage.base import StoredObjectInfo


class S3StorageProvider:
    """Private S3-compatible object storage adapter (AWS S3 / Cloudflare R2)."""

    def __init__(
        self,
        *,
        bucket_name: str,
        access_key_id: str,
        secret_access_key: str,
        region: str = "auto",
        endpoint_url: str | None = None,
    ) -> None:
        if not bucket_name or not access_key_id or not secret_access_key:
            raise ProviderConfigurationError("S3/R2 object storage credentials are incomplete.")
        self._bucket = bucket_name
        self._client: Any = boto3.client(
            "s3",
            endpoint_url=endpoint_url or None,
            region_name=region,
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key,
            config=Config(signature_version="s3v4", retries={"max_attempts": 2}),
        )

    async def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        def _put() -> None:
            self._client.put_object(
                Bucket=self._bucket,
                Key=key,
                Body=data,
                ContentType=content_type,
            )

        try:
            await asyncio.to_thread(_put)
        except (ClientError, BotoCoreError) as exc:
            raise ProviderTransientError("Object storage upload failed.") from exc

    async def stream_get(self, key: str) -> AsyncIterator[bytes]:
        def _get() -> Any:
            return self._client.get_object(Bucket=self._bucket, Key=key)

        try:
            obj = await asyncio.to_thread(_get)
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code in {"NoSuchKey", "404"}:
                raise ProviderPermanentError("Stored object was not found.") from exc
            raise ProviderTransientError("Object storage read failed.") from exc
        except BotoCoreError as exc:
            raise ProviderTransientError("Object storage read failed.") from exc

        body = obj["Body"]
        try:
            while True:
                chunk = await asyncio.to_thread(body.read, 65536)
                if not chunk:
                    break
                yield bytes(chunk)
        finally:
            await asyncio.to_thread(body.close)

    async def head(self, key: str) -> StoredObjectInfo | None:
        def _head() -> Any:
            return self._client.head_object(Bucket=self._bucket, Key=key)

        try:
            resp = await asyncio.to_thread(_head)
            return StoredObjectInfo(
                key=key,
                size_bytes=int(resp.get("ContentLength", 0)),
                content_type=resp.get("ContentType"),
            )
        except ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code", ""))
            if code in {"404", "NoSuchKey", "NotFound"}:
                return None
            raise ProviderTransientError("Object storage head check failed.") from exc
        except BotoCoreError as exc:
            raise ProviderTransientError("Object storage head check failed.") from exc

    async def delete(self, key: str) -> None:
        def _delete() -> None:
            self._client.delete_object(Bucket=self._bucket, Key=key)

        try:
            await asyncio.to_thread(_delete)
        except ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code", ""))
            if code in {"404", "NoSuchKey"}:
                return
            raise ProviderTransientError("Object storage delete failed.") from exc
        except BotoCoreError as exc:
            raise ProviderTransientError("Object storage delete failed.") from exc
