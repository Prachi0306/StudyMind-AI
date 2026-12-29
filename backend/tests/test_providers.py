"""Isolated adapter tests for Qdrant REST, OpenAI-compatible embeddings, and S3 storage."""

import asyncio
import json
import uuid
from unittest.mock import MagicMock

import httpx
import pytest

from app.providers.embeddings.openai_compatible import OpenAICompatibleEmbeddingProvider
from app.providers.errors import ProviderPermanentError, ProviderTransientError
from app.providers.storage.s3 import S3StorageProvider
from app.providers.vectors.base import VectorPointRecord
from app.providers.vectors.qdrant import QdrantVectorStoreProvider


def test_qdrant_provider_collection_scroll_search_and_rate_limit() -> None:
    user_id = uuid.uuid4()
    doc_id = uuid.uuid4()
    point_id = uuid.uuid4()
    seen_requests: list[tuple[str, str, dict[str, object] | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode()) if request.content else None
        seen_requests.append((request.method, request.url.path, body))

        if request.method == "GET" and request.url.path == "/collections/test_col":
            return httpx.Response(404)
        if request.method == "PUT" and request.url.path == "/collections/test_col":
            return httpx.Response(200, json={"result": True})
        if request.method == "PUT" and request.url.path == "/collections/test_col/index":
            return httpx.Response(200, json={"result": True})
        if request.method == "PUT" and request.url.path == "/collections/test_col/points":
            return httpx.Response(200, json={"status": "ok"})
        if request.method == "POST" and request.url.path == "/collections/test_col/points/scroll":
            return httpx.Response(
                200,
                json={
                    "result": {
                        "points": [
                            {
                                "id": str(point_id),
                                "payload": {
                                    "user_id": str(user_id),
                                    "document_id": str(doc_id),
                                    "page_number": 3,
                                    "chunk_index": 0,
                                },
                            }
                        ],
                        "next_page_offset": None,
                    }
                },
            )
        if request.method == "POST" and request.url.path == "/collections/test_col/points/search":
            return httpx.Response(429, headers={"Retry-After": "12"})
        return httpx.Response(200, json={"result": True})

    async def _run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            qdrant = QdrantVectorStoreProvider(
                url="https://qdrant.example.local",
                api_key="test-key",
                client=client,
            )
            await qdrant.ensure_collection("test_col", 4)
            await qdrant.upsert_points(
                "test_col",
                [
                    VectorPointRecord(
                        point_id=point_id,
                        vector=[0.1, 0.2, 0.3, 0.4],
                        user_id=user_id,
                        document_id=doc_id,
                        page_number=3,
                        chunk_index=0,
                    )
                ],
            )
            scrolled = await qdrant.scroll_document_points(
                "test_col", user_id=user_id, document_id=doc_id
            )
            assert len(scrolled) == 1
            assert scrolled[0].point_id == point_id

            with pytest.raises(ProviderTransientError) as exc_info:
                await qdrant.search(
                    "test_col",
                    query_vector=[0.1, 0.2, 0.3, 0.4],
                    user_id=user_id,
                    document_ids=[doc_id],
                    limit=5,
                )
            assert exc_info.value.retry_after == 12

    asyncio.run(_run())
    scroll_req = next(req for req in seen_requests if req[1].endswith("/points/scroll"))
    assert scroll_req[2] is not None
    must_filters = scroll_req[2]["filter"]["must"]  # type: ignore[index]
    assert {"key": "user_id", "match": {"value": str(user_id)}} in must_filters
    assert {"key": "document_id", "match": {"value": str(doc_id)}} in must_filters


def test_openai_compatible_embedding_provider_dimension_check_and_429() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode())
        if payload["input"] == ["bad-dim"]:
            return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1, 0.2]}]})
        if payload["input"] == ["rate-limit"]:
            return httpx.Response(429, headers={"Retry-After": "7"})
        return httpx.Response(
            200,
            json={"data": [{"index": 0, "embedding": [0.1, 0.2, 0.3, 0.4]}]},
        )

    async def _run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleEmbeddingProvider(
                base_url="https://api.example.local/v1",
                api_key="test-key",
                model_name="text-embedding-test",
                dimension=4,
                client=client,
            )
            vectors = await provider.embed_documents(["hello"])
            assert vectors == [[0.1, 0.2, 0.3, 0.4]]

            with pytest.raises(ProviderPermanentError):
                await provider.embed_documents(["bad-dim"])

            with pytest.raises(ProviderTransientError) as exc_info:
                await provider.embed_documents(["rate-limit"])
            assert exc_info.value.retry_after == 7

    asyncio.run(_run())


def test_s3_storage_provider_delegates_to_boto_client() -> None:
    provider = S3StorageProvider(
        bucket_name="studymind-private",
        access_key_id="ak",
        secret_access_key="sk",
        endpoint_url="https://r2.example.local",
    )
    fake_client = MagicMock()
    fake_client.head_object.return_value = {
        "ContentLength": 123,
        "ContentType": "application/pdf",
    }
    provider._client = fake_client

    async def _run() -> None:
        await provider.put_bytes("users/1/documents/2.pdf", b"%PDF-1.4", "application/pdf")
        info = await provider.head("users/1/documents/2.pdf")
        assert info is not None
        assert info.size_bytes == 123
        await provider.delete("users/1/documents/2.pdf")

    asyncio.run(_run())
    fake_client.put_object.assert_called_once()
    fake_client.delete_object.assert_called_once()
