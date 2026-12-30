"""In-process PostgreSQL-leased background worker for durable M3+ jobs."""

import asyncio
import contextlib
import logging
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.providers.embeddings.base import EmbeddingProvider
from app.providers.embeddings.dev import build_embedding_provider
from app.providers.llm.base import LLMProvider
from app.providers.llm.dev import build_llm_provider
from app.providers.storage.base import StorageProvider
from app.providers.storage.dev import build_storage_provider
from app.providers.vectors.base import VectorStoreProvider
from app.providers.vectors.dev import build_vector_provider
from app.repositories.job import JobRepository
from app.services.flashcards import FlashcardService
from app.services.ingestion import IngestionService
from app.services.quizzes import QuizService

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class WorkerConfig:
    """Concurrency and lease settings for the prototype single-process worker."""

    max_concurrent_ingestion_jobs: int = 1
    lease_seconds: int = 120
    heartbeat_seconds: int = 30


class BackgroundJobWorker:
    """Event-driven worker sweeping durable jobs without continuous idle DB polling."""

    def __init__(
        self,
        *,
        session_factory: Callable[[], Session],
        settings: Settings,
        storage_factory: Callable[[], StorageProvider] | None = None,
        vector_factory: Callable[[], VectorStoreProvider] | None = None,
        embedding_factory: Callable[[], EmbeddingProvider] | None = None,
        llm_factory: Callable[[], LLMProvider] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._storage_factory = storage_factory or (lambda: build_storage_provider(settings))
        self._vector_factory = vector_factory or (lambda: build_vector_provider(settings))
        self._embedding_factory = embedding_factory or (
            lambda: build_embedding_provider(settings)
        )
        self._llm_factory = llm_factory or (lambda: build_llm_provider(settings))
        self._wake_event = asyncio.Event()
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def notify(self) -> None:
        """Wake the worker immediately when a new job is enqueued."""
        self._wake_event.set()

    def start(self) -> None:
        """Start the background loop and trigger an immediate startup sweep."""
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._wake_event.set()
        self._task = asyncio.create_task(self._run_loop(), name="studymind-job-worker")

    async def stop(self) -> None:
        """Signal shutdown and await clean loop exit."""
        self._stop_event.set()
        self._wake_event.set()
        if self._task is not None:
            try:
                await asyncio.wait_for(self._task, timeout=10.0)
            except TimeoutError:
                self._task.cancel()
            self._task = None

    async def run_once(self) -> bool:
        """Claim and execute at most one runnable job. Returns True if a job was processed."""
        db = self._session_factory()
        try:
            job_repo = JobRepository(db)
            job = job_repo.claim_next_job(lease_seconds=self._settings.worker_lease_seconds)
            if job is None:
                return False

            service = IngestionService(
                db=db,
                settings=self._settings,
                storage=self._storage_factory(),
                vectors=self._vector_factory(),
                embeddings=self._embedding_factory(),
            )
            if job.type == "ingest":
                await service.process_ingest_job(job)
            elif job.type == "reindex":
                await service.process_reindex_job(job)
            elif job.type == "cleanup":
                await service.process_cleanup_job(job)
            elif job.type == "quiz":
                quiz_service = QuizService(
                    db=db,
                    settings=self._settings,
                    vectors=self._vector_factory(),
                    embeddings=self._embedding_factory(),
                    llm=self._llm_factory(),
                )
                await quiz_service.process_quiz_job(job)
            elif job.type == "flashcard":
                flashcard_service = FlashcardService(
                    db=db,
                    settings=self._settings,
                    vectors=self._vector_factory(),
                    embeddings=self._embedding_factory(),
                    llm=self._llm_factory(),
                )
                await flashcard_service.process_flashcard_job(job)
            else:
                logger.warning("Unknown job type encountered", extra={"job_type": job.type})
                if job.lease_token is not None:
                    job_repo.fail_or_requeue_if_lease_valid(
                        job,
                        job.lease_token,
                        error_code="unknown_job_type",
                        retryable=False,
                        delay_seconds=0,
                    )
                    db.commit()
            return True
        finally:
            db.close()

    def _compute_next_wait(self) -> float | None:
        db = self._session_factory()
        try:
            repo = JobRepository(db)
            if repo.has_pending_work():
                delay = repo.next_scheduled_delay_seconds()
                if delay is None:
                    return 0.5
                return min(delay, float(self._settings.worker_lease_seconds))
            return None
        finally:
            db.close()

    async def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                processed = await self.run_once()
                if processed:
                    continue

                wait_seconds = self._compute_next_wait()
                self._wake_event.clear()
                if self._stop_event.is_set():
                    break

                if wait_seconds is None:
                    # Sleep until notify() or shutdown (scale-to-zero friendly)
                    await self._wake_event.wait()
                else:
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(
                            self._wake_event.wait(), timeout=max(0.1, wait_seconds)
                        )
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.error(
                    "Worker loop iteration error",
                    extra={"exception_class": exc.__class__.__name__},
                )
                await asyncio.sleep(1.0)
