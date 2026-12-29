"""Tests for standardized error envelopes and safe unhandled exception masking."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.exceptions import NotFoundError, RateLimitError
from app.main import create_app


def _build_error_test_app() -> FastAPI:
    settings = Settings(environment="test")
    app = create_app(settings)

    @app.get("/test/not-found")
    def trigger_not_found() -> None:
        raise NotFoundError("Document not found.")

    @app.get("/test/rate-limit")
    def trigger_rate_limit() -> None:
        raise RateLimitError(retry_after=45)

    @app.get("/test/crash")
    def trigger_crash() -> None:
        raise RuntimeError("internal-secret-connection-string")

    @app.get("/test/validate/{item_id}")
    def trigger_validation(item_id: int) -> dict[str, int]:
        return {"item_id": item_id}

    return app


def test_app_error_returns_uniform_envelope() -> None:
    with TestClient(_build_error_test_app(), raise_server_exceptions=False) as client:
        response = client.get("/test/not-found")

    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "code": "not_found",
            "message": "Document not found.",
            "details": {},
        }
    }


def test_rate_limit_error_sets_retry_after_header() -> None:
    with TestClient(_build_error_test_app(), raise_server_exceptions=False) as client:
        response = client.get("/test/rate-limit")

    assert response.status_code == 429
    assert response.headers["Retry-After"] == "45"
    assert response.json()["error"]["code"] == "rate_limited"


def test_validation_error_returns_422_envelope() -> None:
    with TestClient(_build_error_test_app(), raise_server_exceptions=False) as client:
        response = client.get("/test/validate/not-an-int")

    assert response.status_code == 422
    payload = response.json()
    assert payload["error"]["code"] == "validation_error"
    assert payload["error"]["details"]["fields"]


def test_unhandled_exception_does_not_leak_internals() -> None:
    with TestClient(_build_error_test_app(), raise_server_exceptions=False) as client:
        response = client.get("/test/crash")

    assert response.status_code == 500
    assert response.json() == {
        "error": {
            "code": "internal_error",
            "message": "An unexpected internal error occurred.",
            "details": {},
        }
    }
    assert "internal-secret-connection-string" not in response.text
