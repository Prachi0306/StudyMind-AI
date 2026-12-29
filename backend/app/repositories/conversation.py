"""User-scoped persistence for conversations, selected PDFs, messages, citations, and quotas."""

import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.engine import CursorResult

from app.models.conversation import (
    Conversation,
    ConversationDocument,
    Message,
    MessageCitation,
)
from app.models.document import Document
from app.models.usage import UsageEvent
from app.models.user import User
from app.repositories.base import BaseRepository

_QUOTA_LOCK = threading.Lock()


@dataclass(frozen=True, slots=True)
class CitationRecord:
    """Typed verified citation payload to persist cleanly."""

    ordinal: int
    document_id: uuid.UUID
    source_chunk_id: uuid.UUID
    page_number: int
    snippet: str | None


class ConversationRepository(BaseRepository):
    """Database access for multi-PDF conversations with strict user isolation."""

    def get_owned(
        self, conversation_id: uuid.UUID, user_id: uuid.UUID
    ) -> Conversation | None:
        stmt = select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user_id,
        )
        return self.db.scalar(stmt)

    def lock_owned_for_update(
        self, conversation_id: uuid.UUID, user_id: uuid.UUID
    ) -> Conversation | None:
        """Acquire a PostgreSQL row lock on the conversation before appending messages."""
        stmt = select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user_id,
        )
        bind = self.db.get_bind()
        if bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update()
        return self.db.scalar(stmt)

    def create_with_documents(
        self,
        *,
        user_id: uuid.UUID,
        title: str,
        document_ids: list[uuid.UUID],
    ) -> Conversation:
        conv = Conversation(user_id=user_id, title=title)
        self.db.add(conv)
        self.db.flush()

        for doc_id in document_ids:
            self.db.add(
                ConversationDocument(
                    conversation_id=conv.id,
                    document_id=doc_id,
                    user_id=user_id,
                )
            )
        self.db.flush()
        return conv

    def replace_documents(
        self,
        *,
        conversation_id: uuid.UUID,
        user_id: uuid.UUID,
        document_ids: list[uuid.UUID],
    ) -> None:
        self.db.execute(
            delete(ConversationDocument)
            .where(
                ConversationDocument.conversation_id == conversation_id,
                ConversationDocument.user_id == user_id,
            )
            .execution_options(synchronize_session=False)
        )
        for doc_id in document_ids:
            self.db.add(
                ConversationDocument(
                    conversation_id=conversation_id,
                    document_id=doc_id,
                    user_id=user_id,
                )
            )
        self.db.flush()

    def get_attached_documents(
        self, conversation_id: uuid.UUID, user_id: uuid.UUID
    ) -> list[Document]:
        """Return documents linked to this conversation in deterministic order."""
        stmt = (
            select(Document)
            .join(
                ConversationDocument,
                (ConversationDocument.document_id == Document.id)
                & (ConversationDocument.user_id == Document.user_id),
            )
            .where(
                ConversationDocument.conversation_id == conversation_id,
                ConversationDocument.user_id == user_id,
            )
            .order_by(ConversationDocument.created_at.asc(), Document.title.asc())
        )
        return list(self.db.scalars(stmt).all())

    def get_documents_by_ids_owned(
        self, document_ids: list[uuid.UUID], user_id: uuid.UUID
    ) -> list[Document]:
        """Return active owned documents matching IDs."""
        if not document_ids:
            return []
        stmt = select(Document).where(
            Document.id.in_(document_ids),
            Document.user_id == user_id,
            Document.deleted_at.is_(None),
        )
        return list(self.db.scalars(stmt).all())

    def list_by_user(
        self,
        user_id: uuid.UUID,
        *,
        search: str | None = None,
        since: datetime | None = None,
        limit: int = 30,
        offset: int = 0,
    ) -> tuple[list[Conversation], int]:
        filters = [Conversation.user_id == user_id]
        if search and search.strip():
            filters.append(Conversation.title.ilike(f"%{search.strip()}%"))
        if since is not None:
            filters.append(Conversation.updated_at >= since)

        total_stmt = select(func.count()).select_from(Conversation).where(*filters)
        total = int(self.db.scalar(total_stmt) or 0)

        items_stmt = (
            select(Conversation)
            .where(*filters)
            .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
            .limit(limit)
            .offset(offset)
        )
        items = list(self.db.scalars(items_stmt).all())
        return items, total

    def count_messages(self, conversation_id: uuid.UUID) -> int:
        stmt = (
            select(func.count())
            .select_from(Message)
            .where(Message.conversation_id == conversation_id)
        )
        return int(self.db.scalar(stmt) or 0)

    def get_last_message(self, conversation_id: uuid.UUID) -> Message | None:
        stmt = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(1)
        )
        return self.db.scalar(stmt)

    def list_messages_ordered(self, conversation_id: uuid.UUID) -> list[Message]:
        stmt = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc(), Message.id.asc())
        )
        return list(self.db.scalars(stmt).all())

    def list_citations_for_messages(
        self, message_ids: list[uuid.UUID]
    ) -> list[tuple[MessageCitation, str | None, datetime | None]]:
        """Load citations joined with current document title & soft-delete state."""
        if not message_ids:
            return []
        stmt = (
            select(MessageCitation, Document.title, Document.deleted_at)
            .outerjoin(Document, MessageCitation.document_id == Document.id)
            .where(MessageCitation.message_id.in_(message_ids))
            .order_by(MessageCitation.message_id.asc(), MessageCitation.ordinal.asc())
        )
        rows = self.db.execute(stmt).all()
        return [(row[0], row[1], row[2]) for row in rows]

    def find_by_client_request_id(
        self, conversation_id: uuid.UUID, client_request_id: str
    ) -> tuple[Message, Message] | None:
        """Return previously persisted (user, assistant) pair for an idempotent retry."""
        user_msg = self.db.scalar(
            select(Message).where(
                Message.conversation_id == conversation_id,
                Message.client_request_id == client_request_id,
                Message.role == "user",
            )
        )
        if user_msg is None:
            return None
        assistant_msg = self.db.scalar(
            select(Message).where(
                Message.conversation_id == conversation_id,
                Message.reply_to_id == user_msg.id,
                Message.role == "assistant",
            )
        )
        if assistant_msg is None:
            return None
        return user_msg, assistant_msg

    def append_exchange(
        self,
        *,
        conversation: Conversation,
        question: str,
        answer: str,
        assistant_status: str,
        client_request_id: str | None,
        citations: list[CitationRecord],
        new_title_if_default: str | None = None,
    ) -> tuple[Message, Message]:
        """Persist user question, assistant answer, verified citations, and timestamp atomically."""
        user_time = datetime.now(UTC)
        assistant_time = user_time + timedelta(microseconds=1)

        user_msg = Message(
            conversation_id=conversation.id,
            role="user",
            content=question,
            status="completed",
            client_request_id=client_request_id,
            created_at=user_time,
        )
        self.db.add(user_msg)
        self.db.flush()

        assistant_msg = Message(
            conversation_id=conversation.id,
            role="assistant",
            content=answer,
            status=assistant_status,
            reply_to_id=user_msg.id,
            created_at=assistant_time,
        )
        self.db.add(assistant_msg)
        self.db.flush()

        for item in citations:
            self.db.add(
                MessageCitation(
                    message_id=assistant_msg.id,
                    ordinal=item.ordinal,
                    document_id=item.document_id,
                    source_chunk_id=item.source_chunk_id,
                    page_number=item.page_number,
                    snippet=item.snippet,
                    source_unavailable=False,
                )
            )

        updates: dict[str, object] = {"updated_at": assistant_time}
        if new_title_if_default:
            updates["title"] = new_title_if_default

        self.db.execute(
            update(Conversation)
            .where(Conversation.id == conversation.id)
            .values(**updates)
            .execution_options(synchronize_session=False)
        )
        self.db.flush()
        return user_msg, assistant_msg

    def delete_owned(self, conversation_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        """Delete an owned conversation and its messages without touching documents."""
        stmt = (
            delete(Conversation)
            .where(Conversation.id == conversation_id, Conversation.user_id == user_id)
            .execution_options(synchronize_session=False)
        )
        result = self.db.execute(stmt)
        return isinstance(result, CursorResult) and result.rowcount == 1

    def count_daily_usage(self, *, user_id: uuid.UUID, kind: str) -> int:
        day_start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        stmt = (
            select(func.count())
            .select_from(UsageEvent)
            .where(
                UsageEvent.user_id == user_id,
                UsageEvent.kind == kind,
                UsageEvent.created_at >= day_start,
            )
        )
        return int(self.db.scalar(stmt) or 0)

    def reserve_daily_quota(
        self,
        *,
        user_id: uuid.UUID,
        kind: str,
        daily_limit: int,
    ) -> uuid.UUID | None:
        """Atomically reserve one daily quota slot before running external AI calls.

        Serializes per-user quota checks briefly using PostgreSQL user row locking
        (or a process lock on SQLite) so concurrent conversations cannot exceed limits.
        Returns the reserved UsageEvent ID, or None if quota is exhausted.
        """
        bind = self.db.get_bind()
        if bind.dialect.name == "postgresql":
            return self._reserve_quota_locked(
                user_id=user_id, kind=kind, daily_limit=daily_limit, use_pg_lock=True
            )
        with _QUOTA_LOCK:
            return self._reserve_quota_locked(
                user_id=user_id, kind=kind, daily_limit=daily_limit, use_pg_lock=False
            )

    def _reserve_quota_locked(
        self,
        *,
        user_id: uuid.UUID,
        kind: str,
        daily_limit: int,
        use_pg_lock: bool,
    ) -> uuid.UUID | None:
        if use_pg_lock:
            stmt = select(User.id).where(User.id == user_id).with_for_update()
            self.db.execute(stmt)

        used = self.count_daily_usage(user_id=user_id, kind=kind)
        if used >= daily_limit:
            if use_pg_lock:
                self.db.rollback()
            return None

        event = UsageEvent(user_id=user_id, kind=kind, units=1)
        self.db.add(event)
        self.db.commit()
        return event.id

    def release_usage_reservation(self, event_id: uuid.UUID) -> None:
        """Release a reserved quota slot when provider execution fails before completion."""
        self.db.execute(
            delete(UsageEvent)
            .where(UsageEvent.id == event_id)
            .execution_options(synchronize_session=False)
        )
        self.db.commit()

    def release_usage_reservation_by_reference(
        self, *, kind: str, reference_id: uuid.UUID
    ) -> None:
        """Release reserved quota linked to a failed durable job reference."""
        self.db.execute(
            delete(UsageEvent)
            .where(UsageEvent.kind == kind, UsageEvent.reference_id == reference_id)
            .execution_options(synchronize_session=False)
        )
        self.db.flush()

    def attach_usage_reference(
        self, *, event_id: uuid.UUID, reference_id: uuid.UUID
    ) -> None:
        self.db.execute(
            update(UsageEvent)
            .where(UsageEvent.id == event_id)
            .values(reference_id=reference_id)
            .execution_options(synchronize_session=False)
        )
