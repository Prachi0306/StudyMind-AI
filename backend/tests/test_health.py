"""Tests for liveness, readiness, and system status endpoints."""

from collections.abc import Generator

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.session import get_db
from app.main import create_app


def test_health_live_returns_ok(app_client: tuple[object, TestClient]) -> None:
    _, client = app_client
    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "StudyMind AI",
        "version": "0.6.0",
    }
    assert "X-Request-ID" in response.headers
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_health_ready_returns_ready_with_working_db(
    app_client: tuple[object, TestClient],
) -> None:
    _, client = app_client
    response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "checks": {"database": "ok"},
    }


def test_health_ready_returns_503_without_leaking_db_details(
    test_settings: Settings,
) -> None:
    class FailingSession:
        def execute(self, *_args: object, **_kwargs: object) -> None:
            raise OperationalError("SELECT 1", {}, Exception("secret-host-password-123"))

    app = create_app(test_settings)

    def _broken_db() -> Generator[Session, None, None]:
        yield FailingSession()  # type: ignore[misc]

    app.dependency_overrides[get_db] = _broken_db
    with TestClient(app) as client:
        response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "checks": {"database": "unavailable"},
    }
    assert "secret-host-password-123" not in response.text


def test_system_status_exposes_limits_and_honest_m1_flags(
    app_client: tuple[object, TestClient],
) -> None:
    _, client = app_client
    response = client.get("/api/v1/system/status")

    assert response.status_code == 200
    body = response.json()
    assert body["service"] == "StudyMind AI"
    assert body["milestone"] == "M6 Flashcards & Spaced Repetition"
    assert body["database"] == "ok"
    assert body["limits"]["max_upload_bytes"] == 10 * 1024 * 1024
    assert body["limits"]["max_pdf_pages"] == 100
    assert body["limits"]["max_selected_docs"] == 5
    assert body["limits"]["max_question_chars"] == 2000
    assert body["capabilities"] == {
        "auth_enabled": True,
        "documents_enabled": True,
        "chat_enabled": True,
        "quizzes_enabled": True,
        "ai_enabled": False,
    }
    assert response.headers["Cache-Control"] == "no-store"
