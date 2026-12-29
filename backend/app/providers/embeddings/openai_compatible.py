"""Hosted OpenAI-compatible HTTP embedding provider adapter."""

import httpx

from app.providers.errors import (
    ProviderConfigurationError,
    ProviderPermanentError,
    ProviderTransientError,
)


def _parse_retry_after(response: httpx.Response) -> int | None:
    raw = response.headers.get("Retry-After")
    if not raw:
        return None
    try:
        return max(1, int(raw))
    except ValueError:
        return None


class OpenAICompatibleEmbeddingProvider:
    """Hosted embedding adapter communicating over HTTPS /embeddings endpoint."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model_name: str,
        dimension: int,
        timeout_seconds: float = 30.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not api_key or not model_name:
            raise ProviderConfigurationError("Embedding API key and model name are required.")
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model_name = model_name
        self._dimension = dimension
        self._timeout = timeout_seconds
        self._injected_client = client

    @property
    def model_version(self) -> str:
        return self._model_name

    @property
    def dimension(self) -> int:
        return self._dimension

    async def _call_embeddings(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        url = f"{self._base_url}/embeddings"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        body = {"model": self._model_name, "input": texts}

        try:
            if self._injected_client is not None:
                response = await self._injected_client.post(
                    url, headers=headers, json=body, timeout=self._timeout
                )
            else:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.post(url, headers=headers, json=body)
        except httpx.HTTPError as exc:
            raise ProviderTransientError("Embedding request failed.") from exc

        if response.status_code == 429:
            raise ProviderTransientError(
                "Embedding provider rate limited.",
                retry_after=_parse_retry_after(response),
            )
        if response.status_code >= 500:
            raise ProviderTransientError(f"Embedding provider error ({response.status_code}).")
        if response.status_code >= 400:
            raise ProviderPermanentError(
                f"Embedding provider rejected request ({response.status_code})."
            )

        payload = response.json()
        items = sorted(payload.get("data", []), key=lambda item: int(item.get("index", 0)))
        if len(items) != len(texts):
            raise ProviderTransientError("Embedding provider returned mismatched vector count.")

        vectors: list[list[float]] = []
        for item in items:
            vec = [float(v) for v in item.get("embedding", [])]
            if len(vec) != self._dimension:
                raise ProviderPermanentError(
                    f"Embedding dimension mismatch: expected {self._dimension}, got {len(vec)}."
                )
            vectors.append(vec)
        return vectors

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return await self._call_embeddings(texts)

    async def embed_query(self, query: str) -> list[float]:
        vectors = await self._call_embeddings([query])
        return vectors[0]
