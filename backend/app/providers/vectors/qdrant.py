"""Qdrant Cloud HTTP REST vector store adapter with mandatory tenant/document filters."""

import uuid
from typing import Any

import httpx

from app.providers.errors import (
    ProviderConfigurationError,
    ProviderPermanentError,
    ProviderTransientError,
)
from app.providers.vectors.base import VectorPointRecord, VectorSearchHit


def _parse_retry_after(response: httpx.Response) -> int | None:
    raw = response.headers.get("Retry-After")
    if not raw:
        return None
    try:
        return max(1, int(raw))
    except ValueError:
        return None


class QdrantVectorStoreProvider:
    """Qdrant vector store client using REST API with strict ownership filtering."""

    def __init__(
        self,
        *,
        url: str,
        api_key: str,
        timeout_seconds: float = 15.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not url:
            raise ProviderConfigurationError("Qdrant URL is not configured.")
        self._base_url = url.rstrip("/")
        self._headers: dict[str, str] = {"Content-Type": "application/json"}
        if api_key:
            self._headers["api-key"] = api_key
        self._timeout = timeout_seconds
        self._injected_client = client

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        allow_404: bool = False,
    ) -> httpx.Response:
        url = f"{self._base_url}{path}"
        try:
            if self._injected_client is not None:
                response = await self._injected_client.request(
                    method,
                    url,
                    headers=self._headers,
                    json=json_body,
                    timeout=self._timeout,
                )
            else:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.request(
                        method,
                        url,
                        headers=self._headers,
                        json=json_body,
                    )
        except httpx.HTTPError as exc:
            raise ProviderTransientError("Qdrant request failed.") from exc

        if allow_404 and response.status_code == 404:
            return response
        if response.status_code == 429:
            raise ProviderTransientError(
                "Qdrant rate limited.",
                retry_after=_parse_retry_after(response),
            )
        if response.status_code >= 500:
            raise ProviderTransientError(f"Qdrant server error ({response.status_code}).")
        if response.status_code >= 400:
            raise ProviderPermanentError(f"Qdrant rejected request ({response.status_code}).")
        return response

    async def ensure_collection(self, collection_name: str, vector_size: int) -> None:
        existing = await self._request("GET", f"/collections/{collection_name}", allow_404=True)
        if existing.status_code == 200:
            result = existing.json().get("result", {})
            vectors_cfg = result.get("config", {}).get("params", {}).get("vectors", {})
            actual_size = vectors_cfg.get("size")
            if actual_size is not None and int(actual_size) != vector_size:
                raise ProviderPermanentError(
                    f"Qdrant collection dimension mismatch: expected {vector_size}, "
                    f"got {actual_size}."
                )
        else:
            await self._request(
                "PUT",
                f"/collections/{collection_name}",
                json_body={
                    "vectors": {
                        "size": vector_size,
                        "distance": "Cosine",
                    }
                },
            )

        for field_name in ("user_id", "document_id"):
            await self._request(
                "PUT",
                f"/collections/{collection_name}/index",
                json_body={"field_name": field_name, "field_schema": "keyword"},
            )

    async def upsert_points(
        self, collection_name: str, points: list[VectorPointRecord]
    ) -> None:
        if not points:
            return
        payload = {
            "points": [
                {
                    "id": str(point.point_id),
                    "vector": point.vector,
                    "payload": {
                        "user_id": str(point.user_id),
                        "document_id": str(point.document_id),
                        "page_number": point.page_number,
                        "chunk_index": point.chunk_index,
                    },
                }
                for point in points
            ]
        }
        await self._request(
            "PUT",
            f"/collections/{collection_name}/points?wait=true",
            json_body=payload,
        )

    async def scroll_document_points(
        self,
        collection_name: str,
        *,
        user_id: uuid.UUID,
        document_id: uuid.UUID,
    ) -> list[VectorPointRecord]:
        records: list[VectorPointRecord] = []
        offset: Any = None
        doc_filter = {
            "must": [
                {"key": "user_id", "match": {"value": str(user_id)}},
                {"key": "document_id", "match": {"value": str(document_id)}},
            ]
        }

        while True:
            body: dict[str, Any] = {
                "filter": doc_filter,
                "limit": 250,
                "with_payload": True,
                "with_vector": False,
            }
            if offset is not None:
                body["offset"] = offset

            resp = await self._request(
                "POST",
                f"/collections/{collection_name}/points/scroll",
                json_body=body,
            )
            result = resp.json().get("result", {})
            for item in result.get("points", []):
                payload = item.get("payload") or {}
                records.append(
                    VectorPointRecord(
                        point_id=uuid.UUID(str(item["id"])),
                        vector=[],
                        user_id=uuid.UUID(str(payload["user_id"])),
                        document_id=uuid.UUID(str(payload["document_id"])),
                        page_number=int(payload["page_number"]),
                        chunk_index=int(payload["chunk_index"]),
                    )
                )
            offset = result.get("next_page_offset")
            if offset is None:
                break

        return records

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
        resp = await self._request(
            "POST",
            f"/collections/{collection_name}/points/search",
            json_body={
                "vector": query_vector,
                "limit": limit,
                "with_payload": True,
                "filter": {
                    "must": [
                        {"key": "user_id", "match": {"value": str(user_id)}},
                        {
                            "key": "document_id",
                            "match": {"any": [str(doc_id) for doc_id in document_ids]},
                        },
                    ]
                },
            },
        )
        allowed_doc_ids = {str(doc_id) for doc_id in document_ids}
        hits: list[VectorSearchHit] = []
        for item in resp.json().get("result", []):
            payload = item.get("payload") or {}
            payload_user_id = str(payload.get("user_id", ""))
            payload_doc_id = str(payload.get("document_id", ""))
            if payload_user_id != str(user_id) or payload_doc_id not in allowed_doc_ids:
                continue
            hits.append(
                VectorSearchHit(
                    point_id=uuid.UUID(str(item["id"])),
                    document_id=uuid.UUID(payload_doc_id),
                    page_number=int(payload["page_number"]),
                    chunk_index=int(payload["chunk_index"]),
                    score=float(item.get("score", 0.0)),
                )
            )
        return hits

    async def delete_document_points(
        self,
        collection_name: str,
        *,
        user_id: uuid.UUID,
        document_id: uuid.UUID,
    ) -> None:
        resp = await self._request(
            "GET",
            f"/collections/{collection_name}",
            allow_404=True,
        )
        if resp.status_code == 404:
            return
        await self._request(
            "POST",
            f"/collections/{collection_name}/points/delete?wait=true",
            json_body={
                "filter": {
                    "must": [
                        {"key": "user_id", "match": {"value": str(user_id)}},
                        {"key": "document_id", "match": {"value": str(document_id)}},
                    ]
                }
            },
        )
