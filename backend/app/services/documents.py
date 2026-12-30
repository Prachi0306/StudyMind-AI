"""Document management service enforcing ownership, quotas, and durable cleanup."""

import logging
import uuid
from datetime import UTC, datetime

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import (
    ConflictError,
    NotFoundError,
    ServiceUnavailableError,
    UnprocessableError,
)
from app.models.document import Document
from app.models.user import User
from app.providers.errors import ProviderConfigurationError, ProviderError
from app.providers.storage.base import StorageProvider
from app.repositories.document import DocumentRepository
from app.repositories.job import JobRepository
from app.schemas.document import (
    DocumentListResponse,
    DocumentResponse,
    DocumentStatusResponse,
    resolve_failure_message,
)
from app.services.pdf_validation import (
    build_storage_key,
    read_and_validate_pdf_upload,
    sanitize_document_title,
)

logger = logging.getLogger(__name__)


def to_document_response(doc: Document) -> DocumentResponse:
    """Convert ORM Document into safe API schema."""
    return DocumentResponse(
        id=doc.id,
        title=doc.title,
        original_filename=doc.original_filename,
        size_bytes=doc.size_bytes,
        page_count=doc.page_count,
        status=doc.status,
        failure_code=doc.failure_code,
        failure_message=resolve_failure_message(doc.failure_code),
        warning=doc.warning,
        chunk_count=doc.chunk_count,
        index_version=doc.index_version,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
    )


class DocumentService:
    """User-scoped document upload, listing, rename, retry, stream, and deletion."""

    def __init__(
        self,
        *,
        db: Session,
        settings: Settings,
        storage: StorageProvider,
    ) -> None:
        self.db = db
        self.settings = settings
        self.storage = storage
        self.docs = DocumentRepository(db)
        self.jobs = JobRepository(db)

    async def upload_pdf(
        self,
        *,
        user: User,
        upload: UploadFile,
        title: str | None = None,
    ) -> DocumentResponse:
        """Validate, store privately, persist metadata, and enqueue durable ingestion job."""
        active_count = self.docs.count_active_by_user(user.id)
        if active_count >= self.settings.max_documents_per_user:
            raise UnprocessableError(
                f"Maximum limit of {self.settings.max_documents_per_user} documents reached. "
                "Delete an existing document before uploading another.",
                code="document_quota_exceeded",
            )

        validated = await read_and_validate_pdf_upload(
            upload, max_upload_bytes=self.settings.max_upload_bytes
        )

        document_id = uuid.uuid4()
        storage_key = build_storage_key(user.id, document_id)
        resolved_title = sanitize_document_title(title, validated.default_title)

        try:
            await self.storage.put_bytes(storage_key, validated.data, "application/pdf")
        except ProviderConfigurationError as exc:
            raise ServiceUnavailableError(
                "Document storage provider is not configured on the server."
            ) from exc
        except ProviderError as exc:
            raise ServiceUnavailableError(
                "Unable to store uploaded PDF right now. Please try again."
            ) from exc

        try:
            doc = self.docs.create(
                document_id=document_id,
                user_id=user.id,
                title=resolved_title,
                original_filename=validated.sanitized_filename,
                storage_key=storage_key,
                size_bytes=validated.size_bytes,
                sha256=validated.sha256,
            )
            self.jobs.enqueue(
                job_type="ingest",
                user_id=user.id,
                document_id=doc.id,
                max_attempts=self.settings.worker_max_attempts,
            )
            self.db.commit()
            self.db.refresh(doc)
        except Exception:
            self.db.rollback()
            await self._compensate_storage_delete(document_id=document_id, storage_key=storage_key)
            raise

        return to_document_response(doc)

    async def _compensate_storage_delete(
        self, *, document_id: uuid.UUID, storage_key: str
    ) -> None:
        """Retry object deletion once on failure and log structured error telemetry."""
        last_exc: Exception | None = None
        for _attempt in range(2):
            try:
                await self.storage.delete(storage_key)
                return
            except Exception as exc:
                last_exc = exc
        if last_exc is not None:
            logger.error(
                "Compensating storage delete failed after database upload error",
                extra={
                    "document_id": str(document_id),
                    "storage_key": storage_key,
                    "exception_class": last_exc.__class__.__name__,
                },
            )

    def list_documents(
        self,
        *,
        user: User,
        status: str | None = None,
        search: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> DocumentListResponse:
        items, total = self.docs.list_active_by_user(
            user.id,
            status=status,
            search=search,
            limit=limit,
            offset=offset,
        )
        return DocumentListResponse(
            items=[to_document_response(item) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        )

    def get_owned_document_or_404(
        self, *, document_id: uuid.UUID, user: User
    ) -> Document:
        doc = self.docs.get_active_owned(document_id, user.id)
        if doc is None:
            raise NotFoundError("Document not found.")
        return doc

    def get_document(self, *, document_id: uuid.UUID, user: User) -> DocumentResponse:
        doc = self.get_owned_document_or_404(document_id=document_id, user=user)
        return to_document_response(doc)

    def get_document_status(
        self, *, document_id: uuid.UUID, user: User
    ) -> DocumentStatusResponse:
        doc = self.get_owned_document_or_404(document_id=document_id, user=user)
        return DocumentStatusResponse(
            id=doc.id,
            status=doc.status,
            failure_code=doc.failure_code,
            failure_message=resolve_failure_message(doc.failure_code),
            warning=doc.warning,
            page_count=doc.page_count,
            chunk_count=doc.chunk_count,
            updated_at=doc.updated_at,
        )

    def rename_document(
        self, *, document_id: uuid.UUID, user: User, new_title: str
    ) -> DocumentResponse:
        doc = self.get_owned_document_or_404(document_id=document_id, user=user)
        doc.title = new_title
        doc.updated_at = datetime.now(UTC)
        self.db.commit()
        self.db.refresh(doc)
        return to_document_response(doc)

    def retry_document(
        self, *, document_id: uuid.UUID, user: User
    ) -> DocumentResponse:
        now = datetime.now(UTC)
        outcome = self.docs.claim_for_retry_if_failed(document_id, user.id, now)
        if outcome == "not_found":
            raise NotFoundError("Document not found.")
        if outcome == "conflict":
            raise ConflictError("Only failed documents can be retried.")

        self.jobs.cancel_active_document_jobs(document_id)
        self.jobs.enqueue(
            job_type="ingest",
            user_id=user.id,
            document_id=document_id,
            max_attempts=self.settings.worker_max_attempts,
        )
        self.db.commit()
        doc = self.get_owned_document_or_404(document_id=document_id, user=user)
        return to_document_response(doc)

    def reindex_document(
        self, *, document_id: uuid.UUID, user: User
    ) -> DocumentResponse:
        """Enqueue durable vector reindexing from persisted PostgreSQL chunks."""
        doc = self.docs.lock_active_owned_for_update(document_id, user.id)
        if doc is None:
            raise NotFoundError("Document not found.")
        if doc.status != "ready":
            raise ConflictError("Only ready documents can be reindexed.")
        if self.jobs.has_active_document_job(document_id):
            raise ConflictError("Document already has an active indexing job.")
        if not self.docs.list_chunks(document_id):
            raise ConflictError("Document has no extracted chunks to reindex.")

        self.jobs.enqueue(
            job_type="reindex",
            user_id=user.id,
            document_id=document_id,
            max_attempts=self.settings.worker_max_attempts,
        )
        self.db.commit()
        self.db.refresh(doc)
        return to_document_response(doc)

    def delete_document(self, *, document_id: uuid.UUID, user: User) -> None:
        now = datetime.now(UTC)
        deleted = self.docs.mark_deleted_and_purge_chunks(document_id, user.id, now)
        if not deleted:
            raise NotFoundError("Document not found.")

        self.jobs.cancel_active_document_jobs(document_id)
        self.jobs.enqueue(
            job_type="cleanup",
            user_id=user.id,
            document_id=document_id,
            max_attempts=max(5, self.settings.worker_max_attempts),
        )
        self.db.commit()
