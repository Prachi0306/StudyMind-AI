"""Environment-driven application configuration with safety validation."""

import json
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_DEV_JWT_SECRET = "CHANGE_ME_LOCAL_DEV_ONLY_MIN_32_BYTES_LONG"


class Settings(BaseSettings):
    """Centralized typed configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_name: str = "StudyMind AI"
    app_version: str = "0.2.0"
    milestone: str = "M2 Authentication"
    environment: Literal["development", "test", "staging", "production"] = "development"
    debug: bool = False
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    api_v1_prefix: str = "/api/v1"

    # Database
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/studymind"
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=5, ge=0, le=50)
    db_pool_timeout: int = Field(default=30, ge=5, le=120)
    db_pool_recycle: int = Field(default=300, ge=60, le=3600)
    db_echo: bool = False

    # Security & HTTP
    jwt_secret_key: str = Field(default=DEFAULT_DEV_JWT_SECRET, min_length=32)
    jwt_algorithm: Literal["HS256"] = "HS256"
    jwt_issuer: str = "studymind-ai"
    jwt_audience: str = "studymind-ai-api"
    access_token_expire_minutes: int = Field(default=15, ge=5, le=60)
    refresh_token_expire_days: int = Field(default=14, ge=1, le=30)
    refresh_cookie_name: str = "studymind_refresh"
    csrf_cookie_name: str = "studymind_csrf"
    cookie_secure: bool | None = None
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])
    trusted_proxy_count: int = Field(default=1, ge=0, le=5)
    auth_rate_limit_max_attempts: int = Field(default=15, ge=1, le=500)
    auth_rate_limit_window_seconds: int = Field(default=60, ge=10, le=3600)

    # V1 Product Limits & Cost Controls (PRD Section 6 & Architecture Section 16)
    ai_enabled: bool = False
    max_upload_bytes: int = Field(default=10 * 1024 * 1024, ge=1024, le=10 * 1024 * 1024)
    max_pdf_pages: int = Field(default=100, ge=1, le=100)
    max_documents_per_user: int = Field(default=10, ge=1, le=100)
    max_selected_docs: int = Field(default=5, ge=1, le=10)
    max_question_chars: int = Field(default=2000, ge=1000, le=2000)
    daily_question_limit: int = Field(default=30, ge=1, le=500)
    daily_quiz_limit: int = Field(default=5, ge=1, le=100)
    max_quiz_questions: int = Field(default=30, ge=1, le=30)

    # Provider selection (gates open in M1; default noop until M3+)
    storage_provider: str = "noop"
    vector_provider: str = "noop"
    embedding_provider: str = "noop"
    llm_provider: str = "noop"

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> list[str]:
        """Support JSON array or comma-separated origins in environment variables."""
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                parsed = json.loads(stripped)
                if not isinstance(parsed, list):
                    raise ValueError("CORS_ORIGINS JSON must be a list of origin strings")
                return [str(item).strip() for item in parsed if str(item).strip()]
            return [origin.strip() for origin in stripped.split(",") if origin.strip()]
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        raise ValueError("CORS_ORIGINS must be a list or comma-separated string")

    @property
    def effective_cookie_secure(self) -> bool:
        """Enforce Secure cookies in staging/production unless explicitly configured."""
        if self.cookie_secure is not None:
            return self.cookie_secure
        return self.environment in {"staging", "production"}

    @model_validator(mode="after")
    def validate_non_local_security(self) -> "Settings":
        """Reject unsafe development defaults when deployed to staging or production."""
        if self.environment in {"staging", "production"}:
            if self.jwt_secret_key == DEFAULT_DEV_JWT_SECRET:
                raise ValueError("JWT_SECRET_KEY must be overridden outside development/test")
            if self.debug:
                raise ValueError("DEBUG must be false in staging/production")
            if "*" in self.cors_origins:
                raise ValueError("Wildcard CORS origin is not allowed in staging/production")
            if self.cookie_secure is False:
                raise ValueError("COOKIE_SECURE cannot be false in staging/production")
        return self


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
