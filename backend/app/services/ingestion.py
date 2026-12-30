"""Durable PDF ingestion, isolated extraction, embedding, Qdrant verification, and cleanup."""

import asyncio
import contextlib
import json
import logging
import os
import subprocess
import sys
import tempfile
import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.document import Document
from app.models.job import Job
from app.providers.embeddings.base import EmbeddingProvider
from app.providers.errors import (
    ProviderConfigurationError,
    ProviderPermanentError,
    ProviderTransientError,
)
from app.providers.storage.base import StorageProvider
from app.providers.vectors.base import VectorPointRecord, VectorStoreProvider
from app.repositories.document import DocumentRepository
from app.repositories.job import JobRepository
from app.services.chunking import ChunkDraft, build_page_bounded_chunks
from app.services.pdf_subprocess import ExtractedPage, PdfExtractionOutput

logger = logging.getLogger(__name__)


class PermanentIngestionError(Exception):
    """Non-retryable PDF or configuration failure with a stable user-safe failure code."""

    def __init__(self, failure_code: str) -> None:
        super().__init__(failure_code)
        self.failure_code = failure_code


class TransientIngestionError(Exception):
    """Retryable infrastructure or provider failure."""

    def __init__(self, failure_code: str, *, retry_after: int | None = None) -> None:
        super().__init__(failure_code)
        self.failure_code = failure_code
        self.retry_after = retry_after


class _DocumentDeletedDuringIngestError(Exception):
    """Raised when the target document was soft-deleted during ingestion."""


def _run_subprocess_extraction_sync(
    pdf_bytes: bytes,
    *,
    max_pages: int,
    timeout_seconds: int,
    memory_mb: int,
) -> PdfExtractionOutput:
    """Write bytes to a temporary file and parse inside an isolated Python subprocess."""
    fd, tmp_path = tempfile.mkstemp(suffix=".pdf", prefix="studymind_")
    os.close(fd)
    try:
        with open(tmp_path, "wb") as fh:
            fh.write(pdf_bytes)

        backend_root = os.path.abspath(
            os.path.join(os.path.dirname(__file__), "..", "..")
        )
        try:
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "app.services.pdf_subprocess",
                    tmp_path,
                    str(max_pages),
                    str(memory_mb),
                ],
                cwd=backend_root,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise PermanentIngestionError("extraction_timeout") from exc

        if proc.returncode != 0 or not proc.stdout:
            raise PermanentIngestionError("corrupt_pdf")

        try:
            payload = json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            raise PermanentIngestionError("corrupt_pdf") from exc

        pages = [
            ExtractedPage(
                page_number=int(p["page_number"]),
                text=str(p["text"]),
            )
            for p in payload.get("pages", [])
        ]
        return PdfExtractionOutput(
            ok=bool(payload.get("ok")),
            page_count=int(payload.get("page_count", 0)),
            pages=pages,
            warning=payload.get("warning"),
            failure_code=payload.get("failure_code"),
            permanent=bool(payload.get("permanent", True)),
        )
    finally:
        if os.path.exists(tmp_path):
            with contextlib.suppress(OSError):
                os.remove(tmp_path)


async def extract_pdf_in_subprocess(
    pdf_bytes: bytes, *, settings: Settings
) -> PdfExtractionOutput:
    """Run pypdf extraction in a child process without blocking the event loop."""
    return await asyncio.to_thread(
        _run_subprocess_extraction_sync,
        pdf_bytes,
        max_pages=settings.max_pdf_pages,
        timeout_seconds=settings.pdf_extract_timeout_seconds,
        memory_mb=settings.pdf_extract_memory_mb,
    )


def verify_indexed_vectors_exact(
    *,
    expected_chunks: list[ChunkDraft],
    actual_points: list[VectorPointRecord],
    user_id: uuid.UUID,
    document_id: uuid.UUID,
) -> bool:
    """Verify exact point-ID set and ownership/page metadata match PostgreSQL chunks."""
    expected_by_id = {chunk.id: chunk for chunk in expected_chunks}
    actual_by_id = {point.point_id: point for point in actual_points}

    if set(expected_by_id.keys()) != set(actual_by_id.keys()):
        return False

    for point_id, chunk in expected_by_id.items():
        point = actual_by_id[point_id]
        if point.user_id != user_id or point.document_id != document_id:
            return False
        if point.page_number != chunk.page_number or point.chunk_index != chunk.chunk_index:
            return False
    return True


class IngestionService:
    """Executes durable document ingestion and deletion cleanup jobs."""

    def __init__(
        self,
        *,
        db: Session,
        settings: Settings,
        storage: StorageProvider,
        vectors: VectorStoreProvider,
        embeddings: EmbeddingProvider,
    ) -> None:
        self.db = db
        self.settings = settings
        self.storage = storage
        self.vectors = vectors
        self.embeddings = embeddings
        self.docs = DocumentRepository(db)
        self.jobs = JobRepository(db)

    def _assert_lease(
        self, job_id: uuid.UUID, lease_token: uuid.UUID, *, commit: bool = True
    ) -> None:
        ok = self.jobs.renew_lease(
            job_id,
            lease_token,
            lease_seconds=self.settings.worker_lease_seconds,
            commit=commit,
        )
        if not ok:
            raise TransientIngestionError("lease_lost")

    async def _compensate_deleted_vectors(
        self, *, user_id: uuid.UUID, document_id: uuid.UUID
    ) -> None:
        """Remove any vectors written by an in-flight worker after concurrent deletion."""
        if self.settings.vector_provider == "noop":
            return
        try:
            await self.vectors.delete_document_points(
                self.settings.qdrant_collection_name,
                user_id=user_id,
                document_id=document_id,
            )
        except Exception as exc:
            self.db.rollback()
            now = datetime.now(UTC)
            self.docs.mark_cleanup_needed(document_id, now)
            self.jobs.enqueue(
                job_type="cleanup",
                user_id=user_id,
                document_id=document_id,
                max_attempts=max(5, self.settings.worker_max_attempts),
            )
            self.db.commit()
            logger.warning(
                "Scheduled follow-up cleanup after concurrent delete/ingest vector race",
                extra={
                    "document_id": str(document_id),
                    "exception_class": exc.__class__.__name__,
                },
            )

    async def process_ingest_job(self, job: Job) -> None:
        """Process an ingestion job end-to-end with lease checks and Qdrant verification."""
        if job.lease_token is None or job.document_id is None:
            return
        job_id = job.id
        lease_token = job.lease_token
        doc_id = job.document_id
        job_attempts = job.attempts
        job_max_attempts = job.max_attempts

        doc = self.docs.get_by_id_for_worker(doc_id)
        if doc is None:
            self.jobs.complete_job_if_lease_valid(job_id, lease_token)
            self.db.commit()
            return
        user_id = doc.user_id
        if doc.deleted_at is not None:
            self.jobs.complete_job_if_lease_valid(job_id, lease_token)
            self.db.commit()
            return

        try:
            await self._run_ingest_steps(doc, job_id, lease_token)
        except _DocumentDeletedDuringIngestError:
            self.db.rollback()
            self.jobs.complete_job_if_lease_valid(job_id, lease_token)
            self.db.commit()
            await self._compensate_deleted_vectors(user_id=user_id, document_id=doc_id)
        except PermanentIngestionError as exc:
            self.db.rollback()
            self._mark_document_failed(
                doc_id,
                job,
                lease_token,
                exc.failure_code,
                retryable=False,
                attempts=job_attempts,
                max_attempts=job_max_attempts,
            )
        except TransientIngestionError as exc:
            self.db.rollback()
            if exc.failure_code == "lease_lost" and not self.docs.is_active(doc_id):
                await self._compensate_deleted_vectors(user_id=user_id, document_id=doc_id)
            self._handle_transient_failure(
                doc_id,
                job,
                lease_token,
                exc.failure_code,
                exc.retry_after,
                attempts=job_attempts,
                max_attempts=job_max_attempts,
            )
        except ProviderConfigurationError:
            self.db.rollback()
            self._mark_document_failed(
                doc_id,
                job,
                lease_token,
                "provider_not_configured",
                retryable=False,
                attempts=job_attempts,
                max_attempts=job_max_attempts,
            )
        except ProviderPermanentError:
            self.db.rollback()
            self._mark_document_failed(
                doc_id,
                job,
                lease_token,
                "corrupt_pdf",
                retryable=False,
                attempts=job_attempts,
                max_attempts=job_max_attempts,
            )
        except ProviderTransientError as exc:
            self.db.rollback()
            if not self.docs.is_active(doc_id):
                await self._compensate_deleted_vectors(user_id=user_id, document_id=doc_id)
                self.jobs.complete_job_if_lease_valid(job_id, lease_token)
                self.db.commit()
                return
            self._handle_transient_failure(
                doc_id,
                job,
                lease_token,
                "provider_transient_error",
                exc.retry_after,
                attempts=job_attempts,
                max_attempts=job_max_attempts,
            )
        except Exception as exc:
            self.db.rollback()
            logger.error(
                "Unexpected ingestion error",
                extra={"job_id": str(job_id), "exception_class": exc.__class__.__name__},
            )
            self._handle_transient_failure(
                doc_id,
                job,
                lease_token,
                "unexpected_ingestion_error",
                None,
                attempts=job_attempts,
                max_attempts=job_max_attempts,
            )

    async def _run_ingest_steps(
        self, doc: Document, job_id: uuid.UUID, lease_token: uuid.UUID
    ) -> None:
        doc_id = doc.id
        user_id = doc.user_id

        # 1. Stream raw PDF from private object storage
        buffer = bytearray()
        async for chunk in self.storage.stream_get(doc.storage_key):
            buffer.extend(chunk)
        pdf_bytes = bytes(buffer)

        self._assert_lease(job_id, lease_token)
        if not self.docs.is_active(doc_id):
            raise _DocumentDeletedDuringIngestError()

        # 2. Isolated subprocess extraction
        extraction = await extract_pdf_in_subprocess(pdf_bytes, settings=self.settings)
        if not extraction.ok:
            raise PermanentIngestionError(extraction.failure_code or "corrupt_pdf")

        # 3. Page-bounded chunking with deterministic point IDs
        index_version = self.settings.index_version
        try:
            chunks = build_page_bounded_chunks(
                extraction.pages,
                document_id=doc_id,
                index_version=index_version,
                target_chars=self.settings.chunk_target_chars,
                overlap_chars=self.settings.chunk_overlap_chars,
                max_chunks=self.settings.max_chunks_per_document,
            )
        except ValueError as exc:
            raise PermanentIngestionError("chunk_limit_exceeded") from exc

        if not chunks:
            raise PermanentIngestionError("scanned_or_empty_pdf")

        # 4. Persist chunks only while document is active AND lease valid (documents -> jobs order)
        if not self.docs.is_active(doc_id):
            raise _DocumentDeletedDuringIngestError()
        self.docs.replace_chunks(doc_id, chunks)
        self._assert_lease(job_id, lease_token, commit=False)
        if not self.docs.is_active(doc_id):
            raise _DocumentDeletedDuringIngestError()
        self.db.commit()

        # 5. Ensure Qdrant collection & payload indexes exist
        collection_name = self.settings.qdrant_collection_name
        await self.vectors.ensure_collection(collection_name, self.embeddings.dimension)

        # 6. Embed in bounded batches and upsert deterministic points to Qdrant
        batch_size = self.settings.embedding_batch_size
        all_points: list[VectorPointRecord] = []
        wrote_vectors = False
        for start in range(0, len(chunks), batch_size):
            self._assert_lease(job_id, lease_token)
            if not self.docs.is_active(doc_id):
                if wrote_vectors:
                    await self._compensate_deleted_vectors(user_id=user_id, document_id=doc_id)
                raise _DocumentDeletedDuringIngestError()
            batch = chunks[start : start + batch_size]
            vectors = await self.embeddings.embed_documents([c.content for c in batch])
            if len(vectors) != len(batch):
                raise TransientIngestionError("embedding_count_mismatch")

            points = [
                VectorPointRecord(
                    point_id=c.id,
                    vector=vec,
                    user_id=user_id,
                    document_id=doc_id,
                    page_number=c.page_number,
                    chunk_index=c.chunk_index,
                )
                for c, vec in zip(batch, vectors, strict=True)
            ]
            await self.vectors.upsert_points(collection_name, points)
            wrote_vectors = True
            all_points.extend(points)

            # Re-verify deletion right after wire write so cleanup races cannot orphan points
            if not self.docs.is_active(doc_id):
                await self._compensate_deleted_vectors(user_id=user_id, document_id=doc_id)
                raise _DocumentDeletedDuringIngestError()

        # 7. Mandatory full-set ID & payload verification before marking Ready
        actual_points = await self.vectors.scroll_document_points(
            collection_name,
            user_id=user_id,
            document_id=doc_id,
        )
        if not verify_indexed_vectors_exact(
            expected_chunks=chunks,
            actual_points=actual_points,
            user_id=user_id,
            document_id=doc_id,
        ):
            raise TransientIngestionError("vector_verification_mismatch")

        # 8. Finalize Ready atomically: update documents first, then jobs (documents -> jobs order)
        now = datetime.now(UTC)
        if not self.docs.finalize_ready_if_active(
            document_id=doc_id,
            warning=extraction.warning,
            page_count=extraction.page_count,
            chunk_count=len(all_points),
            index_version=index_version,
            now=now,
        ):
            self.db.rollback()
            await self._compensate_deleted_vectors(user_id=user_id, document_id=doc_id)
            self.jobs.complete_job_if_lease_valid(job_id, lease_token)
            self.db.commit()
            return

        if not self.jobs.complete_job_if_lease_valid(job_id, lease_token):
            self.db.rollback()
            if not self.docs.is_active(doc_id):
                await self._compensate_deleted_vectors(user_id=user_id, document_id=doc_id)
            return

        self.db.commit()
        logger.info(
            "Document ingestion completed",
            extra={
                "document_id": str(doc_id),
                "job_id": str(job_id),
                "page_count": extraction.page_count,
                "chunk_count": len(all_points),
            },
        )

    def _mark_document_failed(
        self,
        document_id: uuid.UUID,
        job: Job,
        lease_token: uuid.UUID,
        failure_code: str,
        *,
        retryable: bool,
        attempts: int,
        max_attempts: int,
    ) -> None:
        now = datetime.now(UTC)
        self.docs.mark_failed_if_active(
            document_id=document_id,
            failure_code=failure_code,
            now=now,
        )
        outcome = self.jobs.fail_or_requeue_if_lease_valid(
            job,
            lease_token,
            error_code=failure_code,
            retryable=retryable,
            delay_seconds=0,
            attempts=attempts,
            max_attempts=max_attempts,
        )
        if outcome == "lease_lost":
            self.db.rollback()
            return
        self.db.commit()

    def _handle_transient_failure(
        self,
        document_id: uuid.UUID,
        job: Job,
        lease_token: uuid.UUID,
        error_code: str,
        retry_after: int | None,
        *,
        attempts: int,
        max_attempts: int,
    ) -> None:
        if error_code == "lease_lost":
            return
        now = datetime.now(UTC)
        backoff = self.settings.worker_backoff_base_seconds * (2 ** max(0, attempts - 1))
        delay = max(backoff, retry_after or 0)
        if attempts >= max_attempts:
            self.docs.mark_failed_if_active(
                document_id=document_id,
                failure_code="ingestion_failed_retry_exhausted",
                now=now,
            )
        outcome = self.jobs.fail_or_requeue_if_lease_valid(
            job,
            lease_token,
            error_code=error_code,
            retryable=True,
            delay_seconds=delay,
            attempts=attempts,
            max_attempts=max_attempts,
        )
        if outcome == "lease_lost":
            self.db.rollback()
            return
        self.db.commit()

    async def process_reindex_job(self, job: Job) -> None:
        """Re-embed existing PostgreSQL chunks into Qdrant and verify IDs before version bump."""
        if job.lease_token is None or job.document_id is None:
            return
        job_id = job.id
        lease_token = job.lease_token
        doc_id = job.document_id
        job_attempts = job.attempts
        job_max_attempts = job.max_attempts

        doc = self.docs.get_by_id_for_worker(doc_id)
        if doc is None or doc.deleted_at is not None:
            self.jobs.complete_job_if_lease_valid(job_id, lease_token)
            self.db.commit()
            return
        user_id = doc.user_id

        try:
            await self._run_reindex_steps(doc, job_id, lease_token)
        except _DocumentDeletedDuringIngestError:
            self.db.rollback()
            self.jobs.complete_job_if_lease_valid(job_id, lease_token)
            self.db.commit()
            await self._compensate_deleted_vectors(user_id=user_id, document_id=doc_id)
        except PermanentIngestionError as exc:
            self.db.rollback()
            self._fail_reindex_job(
                job=job,
                lease_token=lease_token,
                error_code=exc.failure_code,
                retryable=False,
                delay_seconds=0,
                attempts=job_attempts,
                max_attempts=job_max_attempts,
            )
        except ProviderConfigurationError:
            self.db.rollback()
            self._fail_reindex_job(
                job=job,
                lease_token=lease_token,
                error_code="provider_not_configured",
                retryable=False,
                delay_seconds=0,
                attempts=job_attempts,
                max_attempts=job_max_attempts,
            )
        except ProviderPermanentError:
            self.db.rollback()
            self._fail_reindex_job(
                job=job,
                lease_token=lease_token,
                error_code="reindex_provider_rejected",
                retryable=False,
                delay_seconds=0,
                attempts=job_attempts,
                max_attempts=job_max_attempts,
            )
        except TransientIngestionError as exc:
            self.db.rollback()
            if exc.failure_code == "lease_lost":
                if not self.docs.is_active(doc_id):
                    await self._compensate_deleted_vectors(user_id=user_id, document_id=doc_id)
                return
            backoff = self.settings.worker_backoff_base_seconds * (2 ** max(0, job_attempts - 1))
            delay = max(backoff, exc.retry_after or 0)
            self._fail_reindex_job(
                job=job,
                lease_token=lease_token,
                error_code=exc.failure_code,
                retryable=True,
                delay_seconds=delay,
                attempts=job_attempts,
                max_attempts=job_max_attempts,
            )
        except ProviderTransientError as exc:
            self.db.rollback()
            if not self.docs.is_active(doc_id):
                await self._compensate_deleted_vectors(user_id=user_id, document_id=doc_id)
                self.jobs.complete_job_if_lease_valid(job_id, lease_token)
                self.db.commit()
                return
            backoff = self.settings.worker_backoff_base_seconds * (2 ** max(0, job_attempts - 1))
            delay = max(backoff, exc.retry_after or 0)
            self._fail_reindex_job(
                job=job,
                lease_token=lease_token,
                error_code="provider_transient_error",
                retryable=True,
                delay_seconds=delay,
                attempts=job_attempts,
                max_attempts=job_max_attempts,
            )
        except Exception as exc:
            self.db.rollback()
            logger.error(
                "Unexpected reindex error",
                extra={"job_id": str(job_id), "exception_class": exc.__class__.__name__},
            )
            self._fail_reindex_job(
                job=job,
                lease_token=lease_token,
                error_code="unexpected_reindex_error",
                retryable=True,
                delay_seconds=self.settings.worker_backoff_base_seconds,
                attempts=job_attempts,
                max_attempts=job_max_attempts,
            )

    def _fail_reindex_job(
        self,
        *,
        job: Job,
        lease_token: uuid.UUID,
        error_code: str,
        retryable: bool,
        delay_seconds: int,
        attempts: int,
        max_attempts: int,
    ) -> None:
        outcome = self.jobs.fail_or_requeue_if_lease_valid(
            job,
            lease_token,
            error_code=error_code,
            retryable=retryable,
            delay_seconds=delay_seconds,
            attempts=attempts,
            max_attempts=max_attempts,
        )
        if outcome == "lease_lost":
            self.db.rollback()
            return
        self.db.commit()

    async def _run_reindex_steps(
        self, doc: Document, job_id: uuid.UUID, lease_token: uuid.UUID
    ) -> None:
        doc_id = doc.id
        user_id = doc.user_id

        self._assert_lease(job_id, lease_token)
        if not self.docs.is_active(doc_id):
            raise _DocumentDeletedDuringIngestError()

        pg_chunks = self.docs.list_chunks(doc_id)
        if not pg_chunks:
            raise PermanentIngestionError("chunks_missing")

        expected_chunks = [
            ChunkDraft(
                id=chunk.id,
                chunk_index=chunk.chunk_index,
                page_number=chunk.page_number,
                content=chunk.content,
            )
            for chunk in pg_chunks
        ]

        index_version = self.settings.index_version
        collection_name = self.settings.qdrant_collection_name
        await self.vectors.ensure_collection(collection_name, self.embeddings.dimension)

        # Clear stale points for this document in the target collection before re-upserting
        existing_target_points = await self.vectors.scroll_document_points(
            collection_name,
            user_id=user_id,
            document_id=doc_id,
        )
        expected_ids = {c.id for c in expected_chunks}
        if any(pt.point_id not in expected_ids for pt in existing_target_points):
            await self.vectors.delete_document_points(
                collection_name,
                user_id=user_id,
                document_id=doc_id,
            )

        batch_size = self.settings.embedding_batch_size
        for start in range(0, len(expected_chunks), batch_size):
            self._assert_lease(job_id, lease_token)
            if not self.docs.is_active(doc_id):
                await self._compensate_deleted_vectors(user_id=user_id, document_id=doc_id)
                raise _DocumentDeletedDuringIngestError()

            batch = expected_chunks[start : start + batch_size]
            vectors = await self.embeddings.embed_documents([c.content for c in batch])
            if len(vectors) != len(batch):
                raise TransientIngestionError("embedding_count_mismatch")

            points = [
                VectorPointRecord(
                    point_id=c.id,
                    vector=vec,
                    user_id=user_id,
                    document_id=doc_id,
                    page_number=c.page_number,
                    chunk_index=c.chunk_index,
                )
                for c, vec in zip(batch, vectors, strict=True)
            ]
            await self.vectors.upsert_points(collection_name, points)

            if not self.docs.is_active(doc_id):
                await self._compensate_deleted_vectors(user_id=user_id, document_id=doc_id)
                raise _DocumentDeletedDuringIngestError()

        actual_points = await self.vectors.scroll_document_points(
            collection_name,
            user_id=user_id,
            document_id=doc_id,
        )
        if not verify_indexed_vectors_exact(
            expected_chunks=expected_chunks,
            actual_points=actual_points,
            user_id=user_id,
            document_id=doc_id,
        ):
            raise TransientIngestionError("vector_verification_mismatch")

        # Update document index_version only after exact Qdrant ID-set & payload verification
        # (preserving documents -> jobs lock ordering).
        now = datetime.now(UTC)
        if not self.docs.finalize_reindex_if_active(
            document_id=doc_id,
            chunk_count=len(expected_chunks),
            index_version=index_version,
            now=now,
        ):
            self.db.rollback()
            await self._compensate_deleted_vectors(user_id=user_id, document_id=doc_id)
            self.jobs.complete_job_if_lease_valid(job_id, lease_token)
            self.db.commit()
            return

        if not self.jobs.complete_job_if_lease_valid(job_id, lease_token):
            self.db.rollback()
            if not self.docs.is_active(doc_id):
                await self._compensate_deleted_vectors(user_id=user_id, document_id=doc_id)
            return

        self.db.commit()
        logger.info(
            "Document reindex completed",
            extra={
                "document_id": str(doc_id),
                "job_id": str(job_id),
                "chunk_count": len(expected_chunks),
                "index_version": index_version,
            },
        )

    async def process_cleanup_job(self, job: Job) -> None:
        """Idempotently purge Qdrant vectors and private object storage for a deleted doc."""
        if job.lease_token is None or job.document_id is None:
            return
        job_id = job.id
        lease_token = job.lease_token
        job_attempts = job.attempts
        job_max_attempts = job.max_attempts
        doc = self.docs.get_by_id_for_worker(job.document_id)
        if doc is None:
            self.jobs.complete_job_if_lease_valid(job_id, lease_token)
            self.db.commit()
            return

        doc_id = doc.id
        user_id = doc.user_id
        storage_key = doc.storage_key

        try:
            if self.settings.vector_provider != "noop":
                await self.vectors.delete_document_points(
                    self.settings.qdrant_collection_name,
                    user_id=user_id,
                    document_id=doc_id,
                )
            if self.settings.storage_provider != "noop":
                await self.storage.delete(storage_key)
        except ProviderTransientError as exc:
            self.db.rollback()
            delay = max(
                self.settings.worker_backoff_base_seconds * (2 ** max(0, job_attempts - 1)),
                exc.retry_after or 0,
            )
            self.jobs.fail_or_requeue_if_lease_valid(
                job,
                lease_token,
                error_code="cleanup_transient_error",
                retryable=True,
                delay_seconds=delay,
                attempts=job_attempts,
                max_attempts=job_max_attempts,
            )
            self.db.commit()
            return
        except Exception as exc:
            self.db.rollback()
            logger.error(
                "Cleanup job failed",
                extra={"job_id": str(job_id), "exception_class": exc.__class__.__name__},
            )
            self.jobs.fail_or_requeue_if_lease_valid(
                job,
                lease_token,
                error_code="cleanup_error",
                retryable=True,
                delay_seconds=self.settings.worker_backoff_base_seconds,
                attempts=job_attempts,
                max_attempts=job_max_attempts,
            )
            self.db.commit()
            return

        if self.jobs.complete_job_if_lease_valid(job_id, lease_token):
            purged_doc = self.docs.get_by_id_for_worker(doc_id)
            if purged_doc is not None:
                purged_doc.purged_at = datetime.now(UTC)
            self.db.commit()
            logger.info("Document purge completed", extra={"document_id": str(doc_id)})
