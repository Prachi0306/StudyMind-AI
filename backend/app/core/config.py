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
    app_version: str = "0.6.0"
    milestone: str = "M6 Flashcards & Spaced Repetition"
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
    upload_rate_limit_max_attempts: int = Field(default=20, ge=1, le=500)
    upload_rate_limit_window_seconds: int = Field(default=60, ge=10, le=3600)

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

    # PDF Extraction & Chunking Controls
    chunk_target_chars: int = Field(default=1600, ge=400, le=4000)
    chunk_overlap_chars: int = Field(default=240, ge=0, le=800)
    max_chunks_per_document: int = Field(default=1500, ge=50, le=5000)
    pdf_extract_timeout_seconds: int = Field(default=60, ge=5, le=300)
    pdf_extract_memory_mb: int = Field(default=256, ge=64, le=1024)

    # Durable Job Worker Controls
    worker_enabled: bool = True
    worker_lease_seconds: int = Field(default=120, ge=15, le=600)
    worker_heartbeat_seconds: int = Field(default=30, ge=5, le=120)
    worker_max_attempts: int = Field(default=3, ge=1, le=10)
    worker_backoff_base_seconds: int = Field(default=5, ge=1, le=120)

    # Provider selection (dev_* options are strictly forbidden in staging/production)
    storage_provider: Literal["noop", "s3", "dev_local"] = "noop"
    s3_endpoint_url: str | None = None
    s3_region: str = "auto"
    s3_bucket_name: str = ""
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""
    dev_local_storage_dir: str = ""

    vector_provider: Literal["noop", "qdrant", "dev_memory"] = "noop"
    qdrant_url: str = ""
    qdrant_api_key: str = ""
    qdrant_collection_prefix: str = "studymind_chunks"
    qdrant_timeout_seconds: float = Field(default=15.0, ge=2.0, le=120.0)

    embedding_provider: Literal["noop", "openai_compatible", "dev_deterministic"] = "noop"
    embedding_api_base_url: str = "https://api.openai.com/v1"
    embedding_api_key: str = ""
    embedding_model_name: str = ""
    embedding_dimension: int = Field(default=1536, ge=64, le=4096)
    embedding_batch_size: int = Field(default=16, ge=1, le=64)
    embedding_timeout_seconds: float = Field(default=30.0, ge=5.0, le=120.0)

    # LLM & RAG Controls
    llm_provider: Literal["noop", "openai_compatible", "dev_grounded"] = "noop"
    llm_api_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model_name: str = ""
    llm_timeout_seconds: float = Field(default=30.0, ge=5.0, le=120.0)
    llm_max_output_tokens: int = Field(default=800, ge=128, le=4096)

    rag_top_k_chunks: int = Field(default=8, ge=1, le=20)
    rag_search_limit: int = Field(default=16, ge=1, le=40)
    rag_min_similarity_score: float = Field(default=0.15, ge=-1.0, le=1.0)
    rag_max_context_chars: int = Field(default=12000, ge=1000, le=40000)
    rag_max_citations: int = Field(default=5, ge=1, le=10)
    chat_rate_limit_max_attempts: int = Field(default=30, ge=1, le=500)
    chat_rate_limit_window_seconds: int = Field(default=60, ge=10, le=3600)

    # Quiz Generation Controls (M5)
    quiz_rate_limit_max_attempts: int = Field(default=15, ge=1, le=200)
    quiz_rate_limit_window_seconds: int = Field(default=60, ge=10, le=3600)
    quiz_generation_max_output_tokens: int = Field(default=2400, ge=500, le=8192)
    quiz_batch_size: int = Field(default=10, ge=1, le=15)

    # Flashcards & Spaced Repetition Controls (M6)
    daily_flashcard_gen_limit: int = Field(default=5, ge=1, le=100)
    max_flashcards_per_generation: int = Field(default=30, ge=1, le=30)
    flashcard_rate_limit_max_attempts: int = Field(default=20, ge=1, le=500)
    flashcard_rate_limit_window_seconds: int = Field(default=60, ge=10, le=3600)
    flashcard_generation_max_output_tokens: int = Field(default=2200, ge=400, le=8192)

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

    @property
    def index_version(self) -> str:
        """Explicit vector index version encoding model and vector dimension."""
        model_slug = (
            self.embedding_model_name.strip().replace("/", "_").replace(" ", "-")
            or self.embedding_provider
        )
        return f"{model_slug}:d{self.embedding_dimension}:v1"

    @property
    def qdrant_collection_name(self) -> str:
        """Versioned Qdrant collection name encoding model and dimension."""
        safe_model = "".join(
            ch if ch.isalnum() or ch in {"_", "-"} else "_"
            for ch in (self.embedding_model_name.strip() or self.embedding_provider)
        )
        return f"{self.qdrant_collection_prefix}_{safe_model}_{self.embedding_dimension}"

    @model_validator(mode="after")
    def validate_non_local_security(self) -> "Settings":
        """Reject unsafe development defaults when deployed to staging or production."""
        if self.chunk_overlap_chars >= self.chunk_target_chars:
            raise ValueError("CHUNK_OVERLAP_CHARS must be less than CHUNK_TARGET_CHARS")

        if self.environment in {"staging", "production"}:
            if self.jwt_secret_key == DEFAULT_DEV_JWT_SECRET:
                raise ValueError("JWT_SECRET_KEY must be overridden outside development/test")
            if self.debug:
                raise ValueError("DEBUG must be false in staging/production")
            if "*" in self.cors_origins:
                raise ValueError("Wildcard CORS origin is not allowed in staging/production")
            if self.cookie_secure is False:
                raise ValueError("COOKIE_SECURE cannot be false in staging/production")
            if self.storage_provider == "dev_local":
                raise ValueError("dev_local storage is forbidden in staging/production")
            if self.vector_provider == "dev_memory":
                raise ValueError("dev_memory vector store is forbidden in staging/production")
            if self.embedding_provider == "dev_deterministic":
                raise ValueError(
                    "dev_deterministic embeddings are forbidden in staging/production"
                )
            if self.llm_provider == "dev_grounded":
                raise ValueError(
                    "dev_grounded LLM provider is forbidden in staging/production"
                )
        return self


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
