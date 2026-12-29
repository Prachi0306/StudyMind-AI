"""FastAPI application factory and entrypoint."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.health import router as health_router
from app.api.v1.router import api_v1_router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.core.security import (
    RequestContextMiddleware,
    SecurityHeadersMiddleware,
    UploadBodyLimitMiddleware,
)
from app.db.session import get_session_factory
from app.workers.runner import BackgroundJobWorker

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Handle application startup, durable worker lifecycle, and clean shutdown."""
    settings: Settings = app.state.settings
    logger.info(
        "Starting StudyMind AI API",
        extra={
            "environment": settings.environment,
            "milestone": settings.milestone,
        },
    )
    worker: BackgroundJobWorker | None = None
    if settings.worker_enabled:
        session_factory = getattr(app.state, "session_factory", None) or get_session_factory()
        worker = BackgroundJobWorker(
            session_factory=session_factory,
            settings=settings,
        )
        app.state.job_worker = worker
        worker.start()
    yield
    if worker is not None:
        await worker.stop()
    logger.info("Shutting down StudyMind AI API")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings.log_level)

    app = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        docs_url="/docs" if resolved_settings.environment != "production" else None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings

    # Middleware runs outer-to-inner; add upload limit inside CORS/security/correlation
    app.add_middleware(
        UploadBodyLimitMiddleware,
        default_max_upload_bytes=resolved_settings.max_upload_bytes,
        upload_path=f"{resolved_settings.api_v1_prefix}/documents",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-CSRF-Token", "X-Request-ID"],
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RequestContextMiddleware)

    register_exception_handlers(app)

    # Root health endpoints for Render / infrastructure probes
    app.include_router(health_router)
    # Versioned API endpoints (/api/v1/...)
    app.include_router(api_v1_router, prefix=resolved_settings.api_v1_prefix)

    return app


app = create_app()
