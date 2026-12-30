"""Tests for environment configuration validation and security guards."""

from pathlib import Path
from typing import Literal

import pytest
from pydantic import ValidationError

from app.core.config import DEFAULT_DEV_JWT_SECRET, Settings
from app.providers.embeddings.dev import DevDeterministicEmbeddingProvider, build_embedding_provider
from app.providers.llm.dev import DevGroundedLLMProvider, build_llm_provider
from app.providers.storage.dev import (
    DevLocalStorageProvider,
    NoopStorageProvider,
    build_storage_provider,
)
from app.providers.vectors.dev import DevMemoryVectorStoreProvider, build_vector_provider


def test_parses_comma_separated_cors_origins() -> None:
    settings = Settings(
        _env_file=None,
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
            _env_file=None,
            environment="production",
            jwt_secret_key=DEFAULT_DEV_JWT_SECRET,
            cors_origins=["https://studymind.vercel.app"],
        )


def test_production_rejects_wildcard_cors_and_debug_mode() -> None:
    strong_secret = "prod-secret-key-that-is-over-32-characters-long"
    with pytest.raises(ValidationError, match="Wildcard CORS"):
        Settings(
            _env_file=None,
            environment="production",
            jwt_secret_key=strong_secret,
            cors_origins=["*"],
        )

    with pytest.raises(ValidationError, match="DEBUG must be false"):
        Settings(
            _env_file=None,
            environment="production",
            jwt_secret_key=strong_secret,
            debug=True,
            cors_origins=["https://studymind.vercel.app"],
        )

    with pytest.raises(ValidationError, match="COOKIE_SECURE cannot be false"):
        Settings(
            _env_file=None,
            environment="production",
            jwt_secret_key=strong_secret,
            cookie_secure=False,
            cors_origins=["https://studymind.vercel.app"],
        )

    envs: tuple[Literal["staging", "production"], ...] = ("staging", "production")
    for env_name in envs:
        with pytest.raises(ValidationError, match="dev_local storage"):
            Settings(
                _env_file=None,
                environment=env_name,
                jwt_secret_key=strong_secret,
                cors_origins=["https://studymind.vercel.app"],
                storage_provider="dev_local",
            )
        with pytest.raises(ValidationError, match="dev_memory vector store"):
            Settings(
                _env_file=None,
                environment=env_name,
                jwt_secret_key=strong_secret,
                cors_origins=["https://studymind.vercel.app"],
                vector_provider="dev_memory",
            )
        with pytest.raises(ValidationError, match="dev_deterministic embeddings"):
            Settings(
                _env_file=None,
                environment=env_name,
                jwt_secret_key=strong_secret,
                cors_origins=["https://studymind.vercel.app"],
                embedding_provider="dev_deterministic",
            )
        with pytest.raises(ValidationError, match="dev_grounded LLM provider"):
            Settings(
                _env_file=None,
                environment=env_name,
                jwt_secret_key=strong_secret,
                cors_origins=["https://studymind.vercel.app"],
                llm_provider="dev_grounded",
            )


def test_dev_providers_instantiate_safely_only_outside_staging_or_production(
    tmp_path: Path,
) -> None:
    dev_dir = tmp_path / "dev_storage"
    dev_settings = Settings(
        _env_file=None,
        environment="development",
        ai_enabled=True,
        storage_provider="dev_local",
        dev_local_storage_dir=str(dev_dir),
        vector_provider="dev_memory",
        embedding_provider="dev_deterministic",
        embedding_dimension=64,
        llm_provider="dev_grounded",
        rag_min_similarity_score=-1.0,
    )
    assert isinstance(build_storage_provider(dev_settings), DevLocalStorageProvider)
    assert isinstance(build_vector_provider(dev_settings), DevMemoryVectorStoreProvider)
    assert isinstance(
        build_embedding_provider(dev_settings), DevDeterministicEmbeddingProvider
    )
    assert isinstance(build_llm_provider(dev_settings), DevGroundedLLMProvider)


def test_storage_provider_factory_uses_noop_by_default_and_dev_local_when_configured(
    tmp_path: Path,
) -> None:
    default_settings = Settings(_env_file=None, environment="development")
    assert isinstance(build_storage_provider(default_settings), NoopStorageProvider)

    dev_dir = tmp_path / "dev_storage"
    dev_settings = Settings(
        _env_file=None,
        environment="development",
        storage_provider="dev_local",
        dev_local_storage_dir=str(dev_dir),
    )
    provider = build_storage_provider(dev_settings)
    assert isinstance(provider, DevLocalStorageProvider)
    assert dev_dir.exists()
