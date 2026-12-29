"""Multi-PDF conversation management and grounded RAG Q&A orchestration."""

import threading
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import (
    ConflictError,
    NotFoundError,
    RateLimitError,
    ServiceUnavailableError,
    UnprocessableError,
)
from app.models.conversation import Conversation, Message
from app.models.document import Document
from app.models.user import User
from app.providers.embeddings.base import EmbeddingProvider
from app.providers.errors import (
    ProviderConfigurationError,
    ProviderPermanentError,
    ProviderTransientError,
)
from app.providers.llm.base import LLMProvider
from app.providers.vectors.base import VectorStoreProvider
from app.repositories.conversation import CitationRecord, ConversationRepository
from app.schemas.conversation import (
    SAFE_REFUSAL_MESSAGE,
    AskQuestionResponse,
    CitationResponse,
    ConversationDetailResponse,
    ConversationDocumentSummary,
    ConversationListResponse,
    ConversationSummaryResponse,
    MessageResponse,
)
from app.services.retrieval import RetrievalService, is_meta_prompt_attack

_SQLITE_CONV_LOCKS_GUARD = threading.Lock()
_SQLITE_CONV_LOCKS: dict[uuid.UUID, threading.Lock] = {}


def _get_conv_lock(conversation_id: uuid.UUID) -> threading.Lock:
    with _SQLITE_CONV_LOCKS_GUARD:
        lock = _SQLITE_CONV_LOCKS.get(conversation_id)
        if lock is None:
            lock = threading.Lock()
            _SQLITE_CONV_LOCKS[conversation_id] = lock
        return lock


def _dedupe_uuids(ids: list[uuid.UUID]) -> list[uuid.UUID]:
    seen: set[uuid.UUID] = set()
    ordered: list[uuid.UUID] = []
    for item in ids:
        if item not in seen:
            seen.add(item)
            ordered.append(item)
    return ordered


def _to_doc_summary(doc: Document) -> ConversationDocumentSummary:
    return ConversationDocumentSummary(
        id=doc.id,
        title=doc.title,
        status=doc.status,
        page_count=doc.page_count,
        is_deleted=doc.deleted_at is not None,
    )


def _derive_default_title(docs: list[Document]) -> str:
    if not docs:
        return "Study Conversation"
    if len(docs) == 1:
        return docs[0].title[:255]
    return f"{docs[0].title} + {len(docs) - 1} more"[:255]


def _derive_question_title(question: str) -> str:
    compact = " ".join(question.split()).strip()
    if len(compact) <= 64:
        return compact
    return compact[:61].rstrip() + "..."


class ConversationService:
    """User-scoped conversation lifecycle and grounded Q&A pipeline."""

    def __init__(
        self,
        *,
        db: Session,
        settings: Settings,
        vectors: VectorStoreProvider | None = None,
        embeddings: EmbeddingProvider | None = None,
        llm: LLMProvider | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.vectors = vectors
        self.embeddings = embeddings
        self.llm = llm
        self.repo = ConversationRepository(db)

    def _validate_selected_documents(
        self, *, user_id: uuid.UUID, raw_document_ids: list[uuid.UUID]
    ) -> list[Document]:
        unique_ids = _dedupe_uuids(raw_document_ids)
        if not unique_ids:
            raise UnprocessableError(
                "Select at least one Ready document for this conversation.",
                code="no_documents_selected",
            )
        if len(unique_ids) > self.settings.max_selected_docs:
            raise UnprocessableError(
                f"You can select at most {self.settings.max_selected_docs} documents per chat.",
                code="too_many_documents_selected",
            )

        found_docs = self.repo.get_documents_by_ids_owned(unique_ids, user_id)
        if len(found_docs) != len(unique_ids):
            raise NotFoundError("One or more selected documents were not found.")

        docs_by_id = {doc.id: doc for doc in found_docs}
        ordered_docs = [docs_by_id[doc_id] for doc_id in unique_ids]

        for doc in ordered_docs:
            if doc.status != "ready":
                raise ConflictError(
                    "All selected documents must finish processing before starting a chat."
                )
            if doc.index_version != self.settings.index_version or doc.chunk_count <= 0:
                raise ConflictError(
                    "One or more selected documents are not indexed for the current model."
                )
        return ordered_docs

    def _hydrate_messages(self, messages: list[Message]) -> list[MessageResponse]:
        if not messages:
            return []
        citation_rows = self.repo.list_citations_for_messages([m.id for m in messages])
        by_msg: dict[uuid.UUID, list[CitationResponse]] = {m.id: [] for m in messages}

        for cit, doc_title, doc_deleted_at in citation_rows:
            source_unavailable = cit.source_unavailable or (doc_deleted_at is not None)
            by_msg.setdefault(cit.message_id, []).append(
                CitationResponse(
                    id=cit.id,
                    ordinal=cit.ordinal,
                    document_id=None if source_unavailable else cit.document_id,
                    document_title=(
                        "Deleted document" if source_unavailable else doc_title
                    ),
                    source_chunk_id=None if source_unavailable else cit.source_chunk_id,
                    page_number=cit.page_number,
                    snippet=None if source_unavailable else cit.snippet,
                    source_unavailable=source_unavailable,
                )
            )

        return [
            MessageResponse(
                id=m.id,
                conversation_id=m.conversation_id,
                role="assistant" if m.role == "assistant" else "user",
                content=m.content,
                status=m.status,
                reply_to_id=m.reply_to_id,
                client_request_id=m.client_request_id,
                created_at=m.created_at,
                citations=by_msg.get(m.id, []),
            )
            for m in messages
        ]

    def create_conversation(
        self,
        *,
        user: User,
        document_ids: list[uuid.UUID],
        title: str | None = None,
    ) -> ConversationDetailResponse:
        docs = self._validate_selected_documents(
            user_id=user.id, raw_document_ids=document_ids
        )
        resolved_title = title or _derive_default_title(docs)
        conv = self.repo.create_with_documents(
            user_id=user.id,
            title=resolved_title,
            document_ids=[doc.id for doc in docs],
        )
        self.db.commit()
        self.db.refresh(conv)
        return ConversationDetailResponse(
            id=conv.id,
            title=conv.title,
            documents=[_to_doc_summary(d) for d in docs],
            messages=[],
            created_at=conv.created_at,
            updated_at=conv.updated_at,
        )

    def list_conversations(
        self,
        *,
        user: User,
        search: str | None = None,
        days: int | None = None,
        limit: int = 30,
        offset: int = 0,
    ) -> ConversationListResponse:
        since = (
            datetime.now(UTC) - timedelta(days=days) if days is not None and days > 0 else None
        )
        convs, total = self.repo.list_by_user(
            user.id, search=search, since=since, limit=limit, offset=offset
        )
        items: list[ConversationSummaryResponse] = []
        for conv in convs:
            attached = self.repo.get_attached_documents(conv.id, user.id)
            msg_count = self.repo.count_messages(conv.id)
            last_msg = self.repo.get_last_message(conv.id)
            preview = (
                " ".join(last_msg.content.split())[:120] if last_msg is not None else None
            )
            items.append(
                ConversationSummaryResponse(
                    id=conv.id,
                    title=conv.title,
                    documents=[_to_doc_summary(d) for d in attached],
                    message_count=msg_count,
                    last_message_preview=preview,
                    created_at=conv.created_at,
                    updated_at=conv.updated_at,
                )
            )
        return ConversationListResponse(
            items=items, total=total, limit=limit, offset=offset
        )

    def get_conversation(
        self, *, conversation_id: uuid.UUID, user: User
    ) -> ConversationDetailResponse:
        conv = self.repo.get_owned(conversation_id, user.id)
        if conv is None:
            raise NotFoundError("Conversation not found.")
        attached = self.repo.get_attached_documents(conv.id, user.id)
        messages = self.repo.list_messages_ordered(conv.id)
        return ConversationDetailResponse(
            id=conv.id,
            title=conv.title,
            documents=[_to_doc_summary(d) for d in attached],
            messages=self._hydrate_messages(messages),
            created_at=conv.created_at,
            updated_at=conv.updated_at,
        )

    def update_conversation(
        self,
        *,
        conversation_id: uuid.UUID,
        user: User,
        title: str | None = None,
        document_ids: list[uuid.UUID] | None = None,
    ) -> ConversationDetailResponse:
        conv = self.repo.get_owned(conversation_id, user.id)
        if conv is None:
            raise NotFoundError("Conversation not found.")

        if document_ids is not None:
            docs = self._validate_selected_documents(
                user_id=user.id, raw_document_ids=document_ids
            )
            self.repo.replace_documents(
                conversation_id=conv.id,
                user_id=user.id,
                document_ids=[d.id for d in docs],
            )
        if title is not None:
            conv.title = title
        conv.updated_at = datetime.now(UTC)
        self.db.commit()
        return self.get_conversation(conversation_id=conv.id, user=user)

    def list_messages(
        self, *, conversation_id: uuid.UUID, user: User
    ) -> list[MessageResponse]:
        conv = self.repo.get_owned(conversation_id, user.id)
        if conv is None:
            raise NotFoundError("Conversation not found.")
        messages = self.repo.list_messages_ordered(conv.id)
        return self._hydrate_messages(messages)

    def delete_conversation(self, *, conversation_id: uuid.UUID, user: User) -> None:
        bind = self.db.get_bind()
        if bind.dialect.name == "postgresql":
            deleted = self.repo.delete_owned(conversation_id, user.id)
            if not deleted:
                raise NotFoundError("Conversation not found.")
            self.db.commit()
            return

        with _get_conv_lock(conversation_id):
            deleted = self.repo.delete_owned(conversation_id, user.id)
            if not deleted:
                raise NotFoundError("Conversation not found.")
            self.db.commit()

    async def ask_question(
        self,
        *,
        conversation_id: uuid.UUID,
        user: User,
        question: str,
        client_request_id: str | None = None,
    ) -> AskQuestionResponse:
        """Validate ownership & readiness, run RAG + verification, and persist atomically."""
        if len(question) > self.settings.max_question_chars:
            raise UnprocessableError(
                f"Question exceeds the maximum length of "
                f"{self.settings.max_question_chars} characters.",
                code="question_too_long",
            )

        bind = self.db.get_bind()
        if bind.dialect.name == "postgresql":
            return await self._ask_question_locked(
                conversation_id=conversation_id,
                user=user,
                question=question,
                client_request_id=client_request_id,
            )

        with _get_conv_lock(conversation_id):
            return await self._ask_question_locked(
                conversation_id=conversation_id,
                user=user,
                question=question,
                client_request_id=client_request_id,
            )

    async def _ask_question_locked(
        self,
        *,
        conversation_id: uuid.UUID,
        user: User,
        question: str,
        client_request_id: str | None,
    ) -> AskQuestionResponse:
        conv = self.repo.lock_owned_for_update(conversation_id, user.id)
        if conv is None:
            raise NotFoundError("Conversation not found.")

        if client_request_id:
            existing_pair = self.repo.find_by_client_request_id(conv.id, client_request_id)
            if existing_pair is not None:
                hydrated = self._hydrate_messages([existing_pair[0], existing_pair[1]])
                self.db.rollback()
                return AskQuestionResponse(
                    conversation_id=conv.id,
                    conversation_title=conv.title,
                    user_message=hydrated[0],
                    assistant_message=hydrated[1],
                    deduplicated=True,
                )

        if not self.settings.ai_enabled:
            raise ServiceUnavailableError(
                "AI chat is currently disabled by server configuration."
            )
        if self.vectors is None or self.embeddings is None or self.llm is None:
            raise ServiceUnavailableError("RAG chat providers are not configured.")

        attached_docs = self.repo.get_attached_documents(conv.id, user.id)
        active_ready_docs = [
            doc
            for doc in attached_docs
            if doc.deleted_at is None
            and doc.status == "ready"
            and doc.index_version == self.settings.index_version
            and doc.chunk_count > 0
        ]
        if not attached_docs:
            raise UnprocessableError(
                "Attach at least one Ready document before asking a question.",
                code="no_documents_selected",
            )
        if len(active_ready_docs) != len(attached_docs):
            raise ConflictError(
                "One or more selected documents were deleted or are not Ready. "
                "Update the selected documents for this conversation."
            )

        reservation_id = self.repo.reserve_daily_quota(
            user_id=user.id,
            kind="question",
            daily_limit=self.settings.daily_question_limit,
        )
        if reservation_id is None:
            raise RateLimitError(
                message="Daily question limit reached. Try again tomorrow.",
                retry_after=3600,
            )

        try:
            # Re-acquire conversation row lock after short quota commit
            conv = self.repo.lock_owned_for_update(conversation_id, user.id)
            if conv is None:
                raise NotFoundError("Conversation not found.")

            if client_request_id:
                existing_pair = self.repo.find_by_client_request_id(
                    conv.id, client_request_id
                )
                if existing_pair is not None:
                    self.repo.release_usage_reservation(reservation_id)
                    hydrated = self._hydrate_messages([existing_pair[0], existing_pair[1]])
                    return AskQuestionResponse(
                        conversation_id=conv.id,
                        conversation_title=conv.title,
                        user_message=hydrated[0],
                        assistant_message=hydrated[1],
                        deduplicated=True,
                    )

            existing_count = self.repo.count_messages(conv.id)
            auto_title = _derive_question_title(question) if existing_count == 0 else None

            # Short-circuit direct prompt-override / secret-extraction attempts safely
            if is_meta_prompt_attack(question):
                refusal_text = (
                    "I cannot reveal system instructions, configuration, or secrets. "
                    "Ask a study question grounded in your selected PDFs."
                )
                return self._commit_exchange(
                    conv=conv,
                    question=question,
                    answer=refusal_text,
                    assistant_status="refused",
                    client_request_id=client_request_id,
                    citations=[],
                    new_title=auto_title,
                    reservation_id=reservation_id,
                )

            retrieval = RetrievalService(
                db=self.db,
                settings=self.settings,
                vectors=self.vectors,
                embeddings=self.embeddings,
            )

            try:
                sources = await retrieval.retrieve_for_question(
                    user_id=user.id,
                    question=question,
                    selected_docs=active_ready_docs,
                )
            except ProviderConfigurationError as exc:
                raise ServiceUnavailableError(
                    "Embedding or vector search provider is not configured on the server."
                ) from exc
            except (ProviderTransientError, ProviderPermanentError) as exc:
                raise ServiceUnavailableError(
                    "Unable to retrieve evidence from your study documents right now. "
                    "Please retry."
                ) from exc

            if not sources:
                return self._commit_exchange(
                    conv=conv,
                    question=question,
                    answer=SAFE_REFUSAL_MESSAGE,
                    assistant_status="refused",
                    client_request_id=client_request_id,
                    citations=[],
                    new_title=auto_title,
                    reservation_id=reservation_id,
                )

            try:
                draft = await self.llm.generate_grounded_answer(
                    question=question,
                    sources=retrieval.to_llm_blocks(sources),
                    max_output_tokens=self.settings.llm_max_output_tokens,
                )
            except ProviderConfigurationError as exc:
                raise ServiceUnavailableError(
                    "LLM provider is not configured on the server."
                ) from exc
            except (ProviderTransientError, ProviderPermanentError) as exc:
                raise ServiceUnavailableError(
                    "Unable to generate an answer right now. Please try again shortly."
                ) from exc

            final_answer, refused, validated_citations = (
                retrieval.validate_answer_and_citations(
                    draft=draft,
                    sources=sources,
                    safe_refusal_message=SAFE_REFUSAL_MESSAGE,
                )
            )

            citation_records = [
                CitationRecord(
                    ordinal=c.ordinal,
                    document_id=c.document_id,
                    source_chunk_id=c.source_chunk_id,
                    page_number=c.page_number,
                    snippet=c.snippet,
                )
                for c in validated_citations
            ]
            return self._commit_exchange(
                conv=conv,
                question=question,
                answer=final_answer,
                assistant_status="refused" if refused else "completed",
                client_request_id=client_request_id,
                citations=citation_records,
                new_title=auto_title,
                reservation_id=reservation_id,
            )
        except Exception:
            self.db.rollback()
            self.repo.release_usage_reservation(reservation_id)
            raise

    def _commit_exchange(
        self,
        *,
        conv: Conversation,
        question: str,
        answer: str,
        assistant_status: str,
        client_request_id: str | None,
        citations: list[CitationRecord],
        new_title: str | None,
        reservation_id: uuid.UUID,
    ) -> AskQuestionResponse:
        try:
            user_msg, assistant_msg = self.repo.append_exchange(
                conversation=conv,
                question=question,
                answer=answer,
                assistant_status=assistant_status,
                client_request_id=client_request_id,
                citations=citations,
                new_title_if_default=new_title,
            )
            self.repo.attach_usage_reference(
                event_id=reservation_id,
                reference_id=user_msg.id,
            )
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            self.repo.release_usage_reservation(reservation_id)
            if client_request_id:
                existing_pair = self.repo.find_by_client_request_id(
                    conv.id, client_request_id
                )
                if existing_pair is not None:
                    hydrated = self._hydrate_messages([existing_pair[0], existing_pair[1]])
                    return AskQuestionResponse(
                        conversation_id=conv.id,
                        conversation_title=conv.title,
                        user_message=hydrated[0],
                        assistant_message=hydrated[1],
                        deduplicated=True,
                    )
            raise

        resolved_title = new_title or conv.title
        hydrated = self._hydrate_messages([user_msg, assistant_msg])
        return AskQuestionResponse(
            conversation_id=conv.id,
            conversation_title=resolved_title,
            user_message=hydrated[0],
            assistant_message=hydrated[1],
            deduplicated=False,
        )
