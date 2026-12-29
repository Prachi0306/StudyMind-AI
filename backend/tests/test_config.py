"""Tests for environment configuration validation and security guards."""

import pytest
from pydantic import ValidationError

from app.core.config import DEFAULT_DEV_JWT_SECRET, Settings


def test_parses_comma_separated_cors_origins() -> None:
    settings = Settings(
        environment="development",
        cors_origins="http://localhost:5173, https://studymind.vercel.app",  # type: ignore[arg-type]
    )
    assert settings.cors_origins == [
        "http://localhost:5173",
        "https://studymind.vercel.app",
    ]


def test_production_rejects_default_jwt_secret() -> None:
    with pytest.raises(ValidationError, match="JWT_SECRET_KEY"):
        Settings(
            environment="production",
            jwt_secret_key=DEFAULT_DEV_JWT_SECRET,
            cors_origins=["https://studymind.vercel.app"],
        )


def test_production_rejects_wildcard_cors_and_debug_mode() -> None:
    strong_secret = "prod-secret-key-that-is-over-32-characters-long"
    with pytest.raises(ValidationError, match="Wildcard CORS"):
        Settings(
            environment="production",
            jwt_secret_key=strong_secret,
            cors_origins=["*"],
        )

    with pytest.raises(ValidationError, match="DEBUG must be false"):
        Settings(
            environment="production",
            jwt_secret_key=strong_secret,
            debug=True,
            cors_origins=["https://studymind.vercel.app"],
        )

    with pytest.raises(ValidationError, match="COOKIE_SECURE cannot be false"):
        Settings(
            environment="production",
            jwt_secret_key=strong_secret,
            cookie_secure=False,
            cors_origins=["https://studymind.vercel.app"],
        )

    with pytest.raises(ValidationError, match="dev_grounded LLM provider"):
        Settings(
            environment="production",
            jwt_secret_key=strong_secret,
            llm_provider="dev_grounded",
            cors_origins=["https://studymind.vercel.app"],
        )
