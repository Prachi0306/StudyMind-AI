"""User-scoped document and page-chunk repository."""

import uuid
from datetime import datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.engine import CursorResult

from app.models.conversation import MessageCitation
from app.models.document import Document, DocumentChunk
from app.models.flashcard import Flashcard
from app.models.quiz import QuizQuestionSource
from app.repositories.base import BaseRepository
from app.services.chunking import ChunkDraft


class DocumentRepository(BaseRepository):
    """User-scoped persistence for uploaded PDFs and extracted chunks."""

    def count_active_by_user(self, user_id: uuid.UUID) -> int:
        stmt = (
            select(func.count())
            .select_from(Document)
            .where(Document.user_id == user_id, Document.deleted_at.is_(None))
        )
        return int(self.db.scalar(stmt) or 0)

    def get_active_owned(
        self, document_id: uuid.UUID, user_id: uuid.UUID
    ) -> Document | None:
        stmt = select(Document).where(
            Document.id == document_id,
            Document.user_id == user_id,
            Document.deleted_at.is_(None),
        )
        return self.db.scalar(stmt)

    def lock_active_owned_for_update(
        self, document_id: uuid.UUID, user_id: uuid.UUID
    ) -> Document | None:
        """Lock active owned document row to serialize reindex queueing."""
        stmt = select(Document).where(
            Document.id == document_id,
            Document.user_id == user_id,
            Document.deleted_at.is_(None),
        )
        bind = self.db.get_bind()
        if bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update()
        return self.db.scalar(stmt)

    def get_by_id_for_worker(self, document_id: uuid.UUID) -> Document | None:
        return self.db.get(Document, document_id)

    def is_active(self, document_id: uuid.UUID) -> bool:
        """Return True iff the document exists and has not been soft-deleted."""
        stmt = select(Document.id).where(
            Document.id == document_id,
            Document.deleted_at.is_(None),
        )
        return self.db.scalar(stmt) is not None

    def claim_for_retry_if_failed(
        self,
        document_id: uuid.UUID,
        user_id: uuid.UUID,
        now: datetime,
    ) -> str:
        """Atomically transition an active owned failed document back to processing.

        Locks the documents row first (preserving documents -> jobs lock ordering)
        and returns 'claimed', 'not_found', or 'conflict'.
        """
        stmt = (
            update(Document)
            .where(
                Document.id == document_id,
                Document.user_id == user_id,
                Document.status == "failed",
                Document.deleted_at.is_(None),
            )
            .values(
                status="processing",
                failure_code=None,
                warning=None,
                updated_at=now,
            )
        )
        result = self.db.execute(stmt.execution_options(synchronize_session=False))
        if isinstance(result, CursorResult) and result.rowcount == 1:
            return "claimed"
        active = self.get_active_owned(document_id, user_id)
        return "not_found" if active is None else "conflict"

    def finalize_ready_if_active(
        self,
        *,
        document_id: uuid.UUID,
        warning: str | None,
        page_count: int,
        chunk_count: int,
        index_version: str,
        now: datetime,
    ) -> bool:
        """Mark document Ready only if not soft-deleted (documents lock first)."""
        stmt = (
            update(Document)
            .where(
                Document.id == document_id,
                Document.deleted_at.is_(None),
            )
            .values(
                status="ready",
                failure_code=None,
                warning=warning,
                page_count=page_count,
                chunk_count=chunk_count,
                index_version=index_version,
                updated_at=now,
            )
        )
        result = self.db.execute(stmt.execution_options(synchronize_session=False))
        return isinstance(result, CursorResult) and result.rowcount == 1

    def finalize_reindex_if_active(
        self,
        *,
        document_id: uuid.UUID,
        chunk_count: int,
        index_version: str,
        now: datetime,
    ) -> bool:
        """Update document index_version only after exact Qdrant verification succeeds."""
        stmt = (
            update(Document)
            .where(
                Document.id == document_id,
                Document.deleted_at.is_(None),
            )
            .values(
                chunk_count=chunk_count,
                index_version=index_version,
                updated_at=now,
            )
        )
        result = self.db.execute(stmt.execution_options(synchronize_session=False))
        return isinstance(result, CursorResult) and result.rowcount == 1

    def mark_failed_if_active(
        self,
        *,
        document_id: uuid.UUID,
        failure_code: str,
        now: datetime,
    ) -> bool:
        """Mark document failed only if not soft-deleted."""
        stmt = (
            update(Document)
            .where(
                Document.id == document_id,
                Document.deleted_at.is_(None),
            )
            .values(
                status="failed",
                failure_code=failure_code,
                updated_at=now,
            )
        )
        result = self.db.execute(stmt.execution_options(synchronize_session=False))
        return isinstance(result, CursorResult) and result.rowcount == 1

    def mark_cleanup_needed(self, document_id: uuid.UUID, now: datetime) -> None:
        """Clear purged_at if a deleted document required compensating cleanup."""
        stmt = (
            update(Document)
            .where(Document.id == document_id, Document.deleted_at.is_not(None))
            .values(purged_at=None, updated_at=now)
        )
        self.db.execute(stmt.execution_options(synchronize_session=False))

    def list_active_by_user(
        self,
        user_id: uuid.UUID,
        *,
        status: str | None = None,
        search: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Document], int]:
        filters = [Document.user_id == user_id, Document.deleted_at.is_(None)]
        if status:
            filters.append(Document.status == status)
        if search:
            term = f"%{search.strip()}%"
            filters.append(Document.title.ilike(term))

        total_stmt = select(func.count()).select_from(Document).where(*filters)
        total = int(self.db.scalar(total_stmt) or 0)

        items_stmt = (
            select(Document)
            .where(*filters)
            .order_by(Document.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        items = list(self.db.scalars(items_stmt).all())
        return items, total

    def create(
        self,
        *,
        document_id: uuid.UUID,
        user_id: uuid.UUID,
        title: str,
        original_filename: str,
        storage_key: str,
        size_bytes: int,
        sha256: str,
    ) -> Document:
        doc = Document(
            id=document_id,
            user_id=user_id,
            title=title,
            original_filename=original_filename,
            storage_key=storage_key,
            size_bytes=size_bytes,
            sha256=sha256,
            status="processing",
            chunk_count=0,
        )
        self.db.add(doc)
        self.db.flush()
        return doc

    def replace_chunks(self, document_id: uuid.UUID, chunks: list[ChunkDraft]) -> None:
        """Idempotently replace stored PostgreSQL chunks for a document."""
        self.db.execute(
            delete(DocumentChunk)
            .where(DocumentChunk.document_id == document_id)
            .execution_options(synchronize_session=False)
        )
        for chunk in chunks:
            self.db.add(
                DocumentChunk(
                    id=chunk.id,
                    document_id=document_id,
                    chunk_index=chunk.chunk_index,
                    page_number=chunk.page_number,
                    content=chunk.content,
                )
            )
        self.db.flush()

    def list_chunks(self, document_id: uuid.UUID) -> list[DocumentChunk]:
        stmt = (
            select(DocumentChunk)
            .where(DocumentChunk.document_id == document_id)
            .order_by(DocumentChunk.chunk_index.asc())
        )
        return list(self.db.scalars(stmt).all())

    def mark_deleted_and_purge_chunks(
        self,
        document_id: uuid.UUID,
        user_id: uuid.UUID,
        deleted_at: datetime,
    ) -> bool:
        """Tombstone an owned document, clear derived snippets, and remove chunks."""
        stmt = (
            update(Document)
            .where(
                Document.id == document_id,
                Document.user_id == user_id,
                Document.deleted_at.is_(None),
            )
            .values(deleted_at=deleted_at, chunk_count=0, updated_at=deleted_at)
        )
        result = self.db.execute(stmt.execution_options(synchronize_session=False))
        if not isinstance(result, CursorResult) or result.rowcount != 1:
            return False

        self.db.execute(
            delete(DocumentChunk)
            .where(DocumentChunk.document_id == document_id)
            .execution_options(synchronize_session=False)
        )
        self.db.execute(
            update(MessageCitation)
            .where(MessageCitation.document_id == document_id)
            .values(snippet=None, source_chunk_id=None, source_unavailable=True)
            .execution_options(synchronize_session=False)
        )
        self.db.execute(
            update(QuizQuestionSource)
            .where(QuizQuestionSource.document_id == document_id)
            .values(snippet=None, source_chunk_id=None, source_unavailable=True)
            .execution_options(synchronize_session=False)
        )
        self.db.execute(
            update(Flashcard)
            .where(Flashcard.document_id == document_id)
            .values(snippet=None, source_chunk_id=None, source_unavailable=True)
            .execution_options(synchronize_session=False)
        )
        self.db.flush()
        return True
