"""Flashcard decks, AI card generation, SM-2 spaced repetition, and progress service."""

import logging
import threading
import uuid
from dataclasses import dataclass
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
from app.models.document import Document
from app.models.flashcard import Flashcard, FlashcardDeck, FlashcardReview
from app.models.job import Job
from app.models.user import User
from app.providers.embeddings.base import EmbeddingProvider
from app.providers.errors import (
    ProviderConfigurationError,
    ProviderPermanentError,
    ProviderTransientError,
)
from app.providers.llm.base import FlashcardDraft, LLMProvider
from app.providers.vectors.base import VectorStoreProvider
from app.repositories.conversation import ConversationRepository
from app.repositories.flashcard import (
    FlashcardRepository,
    ValidatedFlashcardDraftRecord,
)
from app.repositories.job import JobRepository
from app.schemas.flashcard import (
    DailyReviewActivityPoint,
    DeckDetailResponse,
    DeckDocumentSummary,
    DeckListResponse,
    DeckSummaryResponse,
    FlashcardProgressResponse,
    FlashcardResponse,
    FlashcardReviewRecordResponse,
    FlashcardReviewSubmitResponse,
    GenerationStatus,
    ReviewRating,
    StudyQueueResponse,
    resolve_flashcard_failure_message,
)
from app.services.retrieval import RetrievalService, RetrievedSource, sanitize_model_output

logger = logging.getLogger(__name__)
_CARD_LOCKS_GUARD = threading.Lock()
_CARD_LOCKS: dict[uuid.UUID, threading.Lock] = {}

MAX_INTERVAL_DAYS = 3650
MIN_EASE_FACTOR = 1.3
MAX_EASE_FACTOR = 3.5


def _get_card_lock(card_id: uuid.UUID) -> threading.Lock:
    with _CARD_LOCKS_GUARD:
        lock = _CARD_LOCKS.get(card_id)
        if lock is None:
            lock = threading.Lock()
            _CARD_LOCKS[card_id] = lock
        return lock


@dataclass(frozen=True, slots=True)
class Sm2ScheduleResult:
    """Deterministic server-calculated SM-2 next review schedule."""

    next_ease_factor: float
    next_interval_days: int
    next_repetitions: int
    next_lapses: int
    next_due_at: datetime


def compute_next_sm2_schedule(
    *,
    rating: ReviewRating,
    current_ease_factor: float,
    current_interval_days: int,
    current_repetitions: int,
    current_lapses: int,
    reviewed_at: datetime,
) -> Sm2ScheduleResult:
    """Compute next spaced-repetition interval using deterministic SM-2 rules.

    Ratings map to difficulty steps:
    - again: lapse/relearn step (repetitions=0, interval_days=0, due in 10 minutes, EF - 0.20)
    - hard: constrained growth (EF - 0.14; 1d first pass, otherwise ~1.2x previous interval)
    - good: classic SM-2 progression (1d -> 6d -> round(interval * EF), repetitions + 1)
    - easy: boosted progression (EF + 0.15; 4d -> 8d -> round(interval * EF * 1.3))
    Ease factor is clamped to [1.3, 3.5], intervals capped at 3650 days.
    """
    if rating == "again":
        next_ef = max(MIN_EASE_FACTOR, round(current_ease_factor - 0.2, 2))
        return Sm2ScheduleResult(
            next_ease_factor=next_ef,
            next_interval_days=0,
            next_repetitions=0,
            next_lapses=current_lapses + 1,
            next_due_at=reviewed_at + timedelta(minutes=10),
        )

    if rating == "hard":
        next_ef = max(MIN_EASE_FACTOR, round(current_ease_factor - 0.14, 2))
        if current_repetitions == 0:
            next_interval = 1
            next_reps = 1
        else:
            next_interval = min(
                MAX_INTERVAL_DAYS,
                max(current_interval_days + 1, round(current_interval_days * 1.2)),
            )
            next_reps = current_repetitions + 1
        return Sm2ScheduleResult(
            next_ease_factor=next_ef,
            next_interval_days=next_interval,
            next_repetitions=next_reps,
            next_lapses=current_lapses,
            next_due_at=reviewed_at + timedelta(days=next_interval),
        )

    if rating == "good":
        next_ef = max(MIN_EASE_FACTOR, min(MAX_EASE_FACTOR, round(current_ease_factor, 2)))
        if current_repetitions == 0:
            next_interval = 1
        elif current_repetitions == 1:
            next_interval = 6
        else:
            next_interval = min(
                MAX_INTERVAL_DAYS,
                max(current_interval_days + 1, round(current_interval_days * next_ef)),
            )
        return Sm2ScheduleResult(
            next_ease_factor=next_ef,
            next_interval_days=next_interval,
            next_repetitions=current_repetitions + 1,
            next_lapses=current_lapses,
            next_due_at=reviewed_at + timedelta(days=next_interval),
        )

    # rating == "easy"
    next_ef = min(MAX_EASE_FACTOR, round(current_ease_factor + 0.15, 2))
    if current_repetitions == 0:
        next_interval = 4
    elif current_repetitions == 1:
        next_interval = 8
    else:
        next_interval = min(
            MAX_INTERVAL_DAYS,
            max(current_interval_days + 1, round(current_interval_days * next_ef * 1.3)),
        )
    return Sm2ScheduleResult(
        next_ease_factor=next_ef,
        next_interval_days=next_interval,
        next_repetitions=current_repetitions + 1,
        next_lapses=current_lapses,
        next_due_at=reviewed_at + timedelta(days=next_interval),
    )


def _dedupe_uuids(ids: list[uuid.UUID]) -> list[uuid.UUID]:
    seen: set[uuid.UUID] = set()
    out: list[uuid.UUID] = []
    for item in ids:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _to_deck_doc_summary(doc: Document) -> DeckDocumentSummary:
    return DeckDocumentSummary(
        id=doc.id,
        title=doc.title,
        status=doc.status,
        page_count=doc.page_count,
        is_deleted=doc.deleted_at is not None,
    )


def _derive_deck_title(docs: list[Document]) -> str:
    if not docs:
        return "Study Flashcard Deck"
    if len(docs) == 1:
        return f"{docs[0].title} Flashcards"[:255]
    return f"{docs[0].title} + {len(docs) - 1} more Flashcards"[:255]


def _make_snippet(content: str, max_len: int = 220) -> str:
    compact = " ".join(content.split())
    if len(compact) <= max_len:
        return compact
    return compact[: max_len - 3].rstrip() + "..."


def _as_gen_status(raw: str) -> GenerationStatus:
    if raw in {"idle", "generating", "ready", "failed"}:
        return raw  # type: ignore[return-value]
    return "idle"


def _as_rating(raw: str) -> ReviewRating:
    if raw in {"again", "hard", "good", "easy"}:
        return raw  # type: ignore[return-value]
    return "good"


class FlashcardValidationError(Exception):
    """Raised when LLM flashcard output fails validation or citation verification."""

    def __init__(self, failure_code: str) -> None:
        super().__init__(failure_code)
        self.failure_code = failure_code


def validate_generated_flashcards(
    *,
    drafts: list[FlashcardDraft],
    sources: list[RetrievedSource],
    requested_count: int,
    existing_fronts: set[str] | None = None,
) -> list[ValidatedFlashcardDraftRecord]:
    """Validate LLM flashcards, deduplicate fronts, and bind strictly to PG citations."""
    sources_by_label = {src.label.upper(): src for src in sources}
    validated: list[ValidatedFlashcardDraftRecord] = []
    seen_fronts = set(existing_fronts or set())

    for draft in drafts:
        clean_front = sanitize_model_output(" ".join(draft.front.split()))
        clean_back = sanitize_model_output(" ".join(draft.back.split()))
        if len(clean_front) < 5 or len(clean_back) < 3:
            raise FlashcardValidationError("invalid_model_output")

        norm_front = clean_front.lower()
        if norm_front in seen_fronts:
            continue

        matched_source: RetrievedSource | None = None
        for raw_label in draft.source_labels:
            candidate = sources_by_label.get(raw_label.strip().upper())
            if candidate is not None:
                matched_source = candidate
                break

        if matched_source is None:
            raise FlashcardValidationError("invalid_model_output")

        seen_fronts.add(norm_front)
        validated.append(
            ValidatedFlashcardDraftRecord(
                front_text=clean_front[:1000],
                back_text=clean_back[:2000],
                document_id=matched_source.document_id,
                source_chunk_id=matched_source.chunk_id,
                page_number=matched_source.page_number,
                snippet=_make_snippet(matched_source.content),
            )
        )
        if len(validated) >= requested_count:
            break

    if len(validated) < requested_count:
        raise FlashcardValidationError("insufficient_evidence")

    return validated


class FlashcardService:
    """User-scoped flashcard deck management, durable AI generation, and SM-2 study."""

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
        self.repo = FlashcardRepository(db)
        self.conv_repo = ConversationRepository(db)
        self.jobs = JobRepository(db)

    def _validate_selected_documents(
        self, *, user_id: uuid.UUID, raw_document_ids: list[uuid.UUID]
    ) -> list[Document]:
        unique_ids = _dedupe_uuids(raw_document_ids)
        if not unique_ids:
            raise UnprocessableError(
                "Select at least one Ready document for flashcard generation.",
                code="no_documents_selected",
            )
        if len(unique_ids) > self.settings.max_selected_docs:
            raise UnprocessableError(
                f"You can select at most {self.settings.max_selected_docs} documents per deck.",
                code="too_many_documents_selected",
            )

        found_docs = self.conv_repo.get_documents_by_ids_owned(unique_ids, user_id)
        if len(found_docs) != len(unique_ids):
            raise NotFoundError("One or more selected documents were not found.")

        docs_by_id = {doc.id: doc for doc in found_docs}
        ordered_docs = [docs_by_id[doc_id] for doc_id in unique_ids]
        for doc in ordered_docs:
            if doc.status != "ready":
                raise ConflictError(
                    "All selected documents must finish processing before generating flashcards."
                )
            if doc.index_version != self.settings.index_version or doc.chunk_count <= 0:
                raise ConflictError(
                    "One or more selected documents are not indexed for the current model."
                )
        return ordered_docs

    def _hydrate_card(
        self,
        card: Flashcard,
        doc_title: str | None,
        doc_deleted_at: datetime | None,
        *,
        now: datetime,
    ) -> FlashcardResponse:
        unavailable = card.source_unavailable or (
            card.source_type == "ai"
            and (card.document_id is None or doc_deleted_at is not None)
        )
        due_norm = (
            card.due_at.replace(tzinfo=UTC)
            if card.due_at.tzinfo is None
            else card.due_at
        )
        resolved_title: str | None = None
        if card.source_type == "ai":
            resolved_title = "Deleted document" if unavailable else doc_title

        return FlashcardResponse(
            id=card.id,
            deck_id=card.deck_id,
            front_text=card.front_text,
            back_text=card.back_text,
            source_type="ai" if card.source_type == "ai" else "manual",
            document_id=None if (unavailable or card.source_type != "ai") else card.document_id,
            document_title=resolved_title,
            source_chunk_id=(
                None if (unavailable or card.source_type != "ai") else card.source_chunk_id
            ),
            page_number=card.page_number,
            snippet=None if unavailable else card.snippet,
            source_unavailable=unavailable,
            ease_factor=card.ease_factor,
            interval_days=card.interval_days,
            repetitions=card.repetitions,
            lapses=card.lapses,
            due_at=card.due_at,
            last_reviewed_at=card.last_reviewed_at,
            is_due=due_norm <= now,
            created_at=card.created_at,
            updated_at=card.updated_at,
        )

    def _build_deck_detail(self, deck: FlashcardDeck, user_id: uuid.UUID) -> DeckDetailResponse:
        now = datetime.now(UTC)
        docs = self.repo.get_attached_documents(deck.id, user_id)
        card_rows = self.repo.list_cards_for_deck(deck.id, user_id)
        cards = [
            self._hydrate_card(card, doc_title, doc_deleted_at, now=now)
            for card, doc_title, doc_deleted_at in card_rows
        ]
        due_count = sum(1 for c in cards if c.is_due)
        reviewed_count = sum(1 for c in cards if c.last_reviewed_at is not None)
        return DeckDetailResponse(
            id=deck.id,
            title=deck.title,
            generation_status=_as_gen_status(deck.generation_status),
            generation_failure_code=deck.generation_failure_code,
            generation_failure_message=resolve_flashcard_failure_message(
                deck.generation_failure_code
            ),
            requested_card_count=deck.requested_card_count,
            card_count=len(cards),
            due_count=due_count,
            reviewed_count=reviewed_count,
            documents=[_to_deck_doc_summary(d) for d in docs],
            cards=cards,
            created_at=deck.created_at,
            updated_at=deck.updated_at,
        )

    def create_deck(
        self,
        *,
        user: User,
        title: str | None,
        document_ids: list[uuid.UUID],
        card_count: int,
        client_request_id: str | None = None,
    ) -> DeckDetailResponse:
        if client_request_id:
            existing = self.repo.find_deck_by_client_request_id(user.id, client_request_id)
            if existing is not None:
                return self._build_deck_detail(existing, user.id)

        wants_generation = card_count > 0
        if wants_generation:
            if card_count > self.settings.max_flashcards_per_generation:
                raise UnprocessableError(
                    f"Card count cannot exceed {self.settings.max_flashcards_per_generation}.",
                    code="invalid_card_count",
                )
            if not document_ids:
                raise UnprocessableError(
                    "Select at least one Ready PDF when generating flashcards.",
                    code="no_documents_selected",
                )
            if not self.settings.ai_enabled:
                raise ServiceUnavailableError(
                    "Flashcard AI generation is currently disabled by server configuration."
                )
            if self.vectors is None or self.embeddings is None or self.llm is None:
                raise ServiceUnavailableError("Flashcard AI providers are not configured.")

        docs: list[Document] = []
        if document_ids:
            docs = self._validate_selected_documents(
                user_id=user.id, raw_document_ids=document_ids
            )

        resolved_title = title or _derive_deck_title(docs)
        reservation_id: uuid.UUID | None = None
        if wants_generation:
            reservation_id = self.conv_repo.reserve_daily_quota(
                user_id=user.id,
                kind="flashcard_gen",
                daily_limit=self.settings.daily_flashcard_gen_limit,
            )
            if reservation_id is None:
                raise RateLimitError(
                    message="Daily flashcard AI generation limit reached. Try again tomorrow.",
                    retry_after=3600,
                )

        try:
            deck = self.repo.create_deck(
                user_id=user.id,
                title=resolved_title,
                generation_status="generating" if wants_generation else "idle",
                requested_card_count=card_count if wants_generation else 0,
                document_ids=[d.id for d in docs],
                client_request_id=client_request_id,
            )
            if wants_generation and reservation_id is not None:
                self.conv_repo.attach_usage_reference(
                    event_id=reservation_id,
                    reference_id=deck.id,
                )
                self.jobs.enqueue(
                    job_type="flashcard",
                    user_id=user.id,
                    deck_id=deck.id,
                    max_attempts=self.settings.worker_max_attempts,
                )
            self.db.commit()
            self.db.refresh(deck)
        except IntegrityError:
            self.db.rollback()
            if reservation_id is not None:
                self.conv_repo.release_usage_reservation(reservation_id)
            if client_request_id:
                existing = self.repo.find_deck_by_client_request_id(user.id, client_request_id)
                if existing is not None:
                    return self._build_deck_detail(existing, user.id)
            raise
        except Exception:
            self.db.rollback()
            if reservation_id is not None:
                self.conv_repo.release_usage_reservation(reservation_id)
            raise

        return self._build_deck_detail(deck, user.id)

    def trigger_generate_for_deck(
        self,
        *,
        deck_id: uuid.UUID,
        user: User,
        document_ids: list[uuid.UUID],
        card_count: int,
    ) -> DeckDetailResponse:
        deck = self.repo.get_deck_owned(deck_id, user.id)
        if deck is None:
            raise NotFoundError("Flashcard deck not found.")
        if deck.generation_status == "generating":
            raise ConflictError("Flashcards are already generating for this deck.")
        if card_count < 1 or card_count > self.settings.max_flashcards_per_generation:
            raise UnprocessableError(
                f"Card count must be between 1 and {self.settings.max_flashcards_per_generation}.",
                code="invalid_card_count",
            )
        if not self.settings.ai_enabled:
            raise ServiceUnavailableError(
                "Flashcard AI generation is currently disabled by server configuration."
            )
        if self.vectors is None or self.embeddings is None or self.llm is None:
            raise ServiceUnavailableError("Flashcard AI providers are not configured.")

        docs = self._validate_selected_documents(
            user_id=user.id, raw_document_ids=document_ids
        )

        reservation_id = self.conv_repo.reserve_daily_quota(
            user_id=user.id,
            kind="flashcard_gen",
            daily_limit=self.settings.daily_flashcard_gen_limit,
        )
        if reservation_id is None:
            raise RateLimitError(
                message="Daily flashcard AI generation limit reached. Try again tomorrow.",
                retry_after=3600,
            )

        try:
            deck = self.repo.get_deck_owned(deck_id, user.id)
            if deck is None:
                raise NotFoundError("Flashcard deck not found.")
            self.repo.replace_deck_documents(
                deck_id=deck.id, user_id=user.id, document_ids=[d.id for d in docs]
            )
            deck.generation_status = "generating"
            deck.generation_failure_code = None
            deck.requested_card_count = card_count
            deck.updated_at = datetime.now(UTC)
            self.conv_repo.attach_usage_reference(
                event_id=reservation_id, reference_id=deck.id
            )
            self.jobs.enqueue(
                job_type="flashcard",
                user_id=user.id,
                deck_id=deck.id,
                max_attempts=self.settings.worker_max_attempts,
            )
            self.db.commit()
            self.db.refresh(deck)
        except Exception:
            self.db.rollback()
            self.conv_repo.release_usage_reservation(reservation_id)
            raise

        return self._build_deck_detail(deck, user.id)

    async def process_flashcard_job(self, job: Job) -> None:
        """Execute durable AI flashcard generation job with lease & citation validation."""
        if job.lease_token is None or job.deck_id is None:
            return
        job_id = job.id
        lease_token = job.lease_token
        deck_id = job.deck_id
        job_attempts = job.attempts
        job_max_attempts = job.max_attempts

        deck = self.repo.get_deck_for_worker(deck_id)
        if deck is None:
            self.jobs.complete_job_if_lease_valid(job_id, lease_token)
            self.db.commit()
            return

        try:
            await self._run_generation_steps(deck, job_id, lease_token)
        except FlashcardValidationError as exc:
            self.db.rollback()
            self._fail_generation(
                deck_id=deck_id,
                job=job,
                lease_token=lease_token,
                failure_code=exc.failure_code,
                retryable=False,
                attempts=job_attempts,
                max_attempts=job_max_attempts,
            )
        except ProviderConfigurationError:
            self.db.rollback()
            self._fail_generation(
                deck_id=deck_id,
                job=job,
                lease_token=lease_token,
                failure_code="provider_not_configured",
                retryable=False,
                attempts=job_attempts,
                max_attempts=job_max_attempts,
            )
        except ProviderPermanentError:
            self.db.rollback()
            self._fail_generation(
                deck_id=deck_id,
                job=job,
                lease_token=lease_token,
                failure_code="invalid_model_output",
                retryable=False,
                attempts=job_attempts,
                max_attempts=job_max_attempts,
            )
        except ProviderTransientError as exc:
            self.db.rollback()
            self._handle_transient_generation_error(
                deck_id=deck_id,
                job=job,
                lease_token=lease_token,
                error_code="flashcard_generation_timeout",
                retry_after=exc.retry_after,
                attempts=job_attempts,
                max_attempts=job_max_attempts,
            )
        except Exception as exc:
            self.db.rollback()
            logger.error(
                "Unexpected flashcard generation error",
                extra={
                    "job_id": str(job_id),
                    "deck_id": str(deck_id),
                    "exception_class": exc.__class__.__name__,
                },
            )
            self._handle_transient_generation_error(
                deck_id=deck_id,
                job=job,
                lease_token=lease_token,
                error_code="flashcard_generation_failed",
                retry_after=None,
                attempts=job_attempts,
                max_attempts=job_max_attempts,
            )

    async def _run_generation_steps(
        self, deck: FlashcardDeck, job_id: uuid.UUID, lease_token: uuid.UUID
    ) -> None:
        if not self.jobs.renew_lease(
            job_id, lease_token, lease_seconds=self.settings.worker_lease_seconds
        ):
            return
        if not self.settings.ai_enabled:
            raise ProviderConfigurationError("AI disabled")
        if self.vectors is None or self.embeddings is None or self.llm is None:
            raise ProviderConfigurationError("Flashcard AI providers not configured")

        docs = self.repo.get_attached_documents(deck.id, deck.user_id)
        active_ready = [
            d
            for d in docs
            if d.deleted_at is None
            and d.status == "ready"
            and d.index_version == self.settings.index_version
            and d.chunk_count > 0
        ]
        if not docs or len(active_ready) != len(docs):
            raise FlashcardValidationError("documents_unavailable")

        requested_count = max(1, deck.requested_card_count)
        retrieval = RetrievalService(
            db=self.db,
            settings=self.settings,
            vectors=self.vectors,
            embeddings=self.embeddings,
        )
        sources = await retrieval.retrieve_for_quiz(
            user_id=deck.user_id,
            difficulty="medium",
            requested_count=requested_count,
            selected_docs=active_ready,
        )
        if not sources:
            raise FlashcardValidationError("insufficient_evidence")

        if not self.jobs.renew_lease(
            job_id, lease_token, lease_seconds=self.settings.worker_lease_seconds
        ):
            return

        drafts = await self.llm.generate_flashcards(
            count=requested_count,
            sources=retrieval.to_llm_blocks(sources),
            max_output_tokens=self.settings.flashcard_generation_max_output_tokens,
        )
        existing_rows = self.repo.list_cards_for_deck(deck.id, deck.user_id)
        existing_fronts = {c.front_text.strip().lower() for c, _, _ in existing_rows}

        validated_cards = validate_generated_flashcards(
            drafts=drafts,
            sources=sources,
            requested_count=requested_count,
            existing_fronts=existing_fronts,
        )

        fresh_deck = self.repo.get_deck_for_worker(deck.id)
        if fresh_deck is None:
            self.jobs.complete_job_if_lease_valid(job_id, lease_token)
            self.db.commit()
            return

        self.repo.append_ai_cards_and_mark_ready(
            deck=fresh_deck,
            cards=validated_cards,
            now=datetime.now(UTC),
        )
        if not self.jobs.complete_job_if_lease_valid(job_id, lease_token):
            self.db.rollback()
            return

        self.db.commit()
        logger.info(
            "Flashcard generation completed",
            extra={"deck_id": str(deck.id), "card_count": len(validated_cards)},
        )

    def _release_generation_quota(self, deck_id: uuid.UUID) -> None:
        self.conv_repo.release_usage_reservation_by_reference(
            kind="flashcard_gen", reference_id=deck_id
        )

    def _fail_generation(
        self,
        *,
        deck_id: uuid.UUID,
        job: Job,
        lease_token: uuid.UUID,
        failure_code: str,
        retryable: bool,
        attempts: int,
        max_attempts: int,
    ) -> None:
        now = datetime.now(UTC)
        self.repo.mark_generation_failed(
            deck_id=deck_id, failure_code=failure_code, now=now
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
        self._release_generation_quota(deck_id)
        self.db.commit()

    def _handle_transient_generation_error(
        self,
        *,
        deck_id: uuid.UUID,
        job: Job,
        lease_token: uuid.UUID,
        error_code: str,
        retry_after: int | None,
        attempts: int,
        max_attempts: int,
    ) -> None:
        now = datetime.now(UTC)
        backoff = self.settings.worker_backoff_base_seconds * (2 ** max(0, attempts - 1))
        delay = max(backoff, retry_after or 0)
        if attempts >= max_attempts:
            self.repo.mark_generation_failed(
                deck_id=deck_id, failure_code=error_code, now=now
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
        if outcome == "failed":
            self._release_generation_quota(deck_id)
        self.db.commit()

    def list_decks(
        self,
        *,
        user: User,
        search: str | None = None,
        limit: int = 30,
        offset: int = 0,
    ) -> DeckListResponse:
        now = datetime.now(UTC)
        decks, total = self.repo.list_decks_by_user(
            user.id, search=search, limit=limit, offset=offset
        )
        items: list[DeckSummaryResponse] = []
        for deck in decks:
            docs = self.repo.get_attached_documents(deck.id, user.id)
            card_count, due_count, reviewed_count = self.repo.count_deck_stats(
                deck.id, now
            )
            items.append(
                DeckSummaryResponse(
                    id=deck.id,
                    title=deck.title,
                    generation_status=_as_gen_status(deck.generation_status),
                    generation_failure_code=deck.generation_failure_code,
                    generation_failure_message=resolve_flashcard_failure_message(
                        deck.generation_failure_code
                    ),
                    requested_card_count=deck.requested_card_count,
                    card_count=card_count,
                    due_count=due_count,
                    reviewed_count=reviewed_count,
                    documents=[_to_deck_doc_summary(d) for d in docs],
                    created_at=deck.created_at,
                    updated_at=deck.updated_at,
                )
            )
        return DeckListResponse(items=items, total=total, limit=limit, offset=offset)

    def get_deck(self, *, deck_id: uuid.UUID, user: User) -> DeckDetailResponse:
        deck = self.repo.get_deck_owned(deck_id, user.id)
        if deck is None:
            raise NotFoundError("Flashcard deck not found.")
        return self._build_deck_detail(deck, user.id)

    def update_deck(
        self,
        *,
        deck_id: uuid.UUID,
        user: User,
        title: str | None = None,
        document_ids: list[uuid.UUID] | None = None,
    ) -> DeckDetailResponse:
        deck = self.repo.get_deck_owned(deck_id, user.id)
        if deck is None:
            raise NotFoundError("Flashcard deck not found.")
        if document_ids is not None:
            docs = self._validate_selected_documents(
                user_id=user.id, raw_document_ids=document_ids
            )
            self.repo.replace_deck_documents(
                deck_id=deck.id, user_id=user.id, document_ids=[d.id for d in docs]
            )
        if title is not None:
            deck.title = title
        deck.updated_at = datetime.now(UTC)
        self.db.commit()
        return self._build_deck_detail(deck, user.id)

    def delete_deck(self, *, deck_id: uuid.UUID, user: User) -> None:
        deleted = self.repo.delete_deck_owned(deck_id, user.id)
        if not deleted:
            raise NotFoundError("Flashcard deck not found.")
        self.db.commit()

    def add_manual_card(
        self,
        *,
        deck_id: uuid.UUID,
        user: User,
        front_text: str,
        back_text: str,
    ) -> FlashcardResponse:
        deck = self.repo.get_deck_owned(deck_id, user.id)
        if deck is None:
            raise NotFoundError("Flashcard deck not found.")
        now = datetime.now(UTC)
        card = self.repo.create_manual_card(
            deck_id=deck.id,
            user_id=user.id,
            front_text=front_text,
            back_text=back_text,
            now=now,
        )
        self.db.commit()
        self.db.refresh(card)
        return self._hydrate_card(card, None, None, now=now)

    def update_card(
        self,
        *,
        card_id: uuid.UUID,
        user: User,
        front_text: str | None = None,
        back_text: str | None = None,
        target_deck_id: uuid.UUID | None = None,
    ) -> FlashcardResponse:
        """Edit card content or move to another owned deck without resetting SM-2 state."""
        pair = self.repo.get_card_owned_with_doc(card_id, user.id)
        if pair is None:
            raise NotFoundError("Flashcard not found.")
        card, doc_title, doc_deleted_at = pair

        if target_deck_id is not None and target_deck_id != card.deck_id:
            target_deck = self.repo.get_deck_owned(target_deck_id, user.id)
            if target_deck is None:
                raise NotFoundError("Target flashcard deck not found.")
            card.deck_id = target_deck.id

        if front_text is not None:
            card.front_text = front_text
        if back_text is not None:
            card.back_text = back_text
        now = datetime.now(UTC)
        card.updated_at = now
        self.db.commit()
        self.db.refresh(card)
        return self._hydrate_card(card, doc_title, doc_deleted_at, now=now)

    def delete_card(self, *, card_id: uuid.UUID, user: User) -> None:
        deleted = self.repo.delete_card_owned(card_id, user.id)
        if not deleted:
            raise NotFoundError("Flashcard not found.")
        self.db.commit()

    def get_study_queue(
        self,
        *,
        user: User,
        deck_id: uuid.UUID | None = None,
        due_only: bool = True,
        limit: int = 50,
    ) -> StudyQueueResponse:
        deck_title: str | None = None
        if deck_id is not None:
            deck = self.repo.get_deck_owned(deck_id, user.id)
            if deck is None:
                raise NotFoundError("Flashcard deck not found.")
            deck_title = deck.title

        now = datetime.now(UTC)
        total_due, total_cards = self.repo.count_study_totals(
            user_id=user.id, deck_id=deck_id, now=now
        )
        rows = self.repo.list_study_cards(
            user_id=user.id, deck_id=deck_id, due_only=due_only, now=now, limit=limit
        )
        cards = [
            self._hydrate_card(card, doc_title, doc_deleted_at, now=now)
            for card, doc_title, doc_deleted_at in rows
        ]
        return StudyQueueResponse(
            deck_id=deck_id,
            deck_title=deck_title,
            due_only=due_only,
            total_due=total_due,
            total_cards=total_cards,
            cards=cards,
        )

    def submit_review(
        self,
        *,
        card_id: uuid.UUID,
        user: User,
        rating: ReviewRating,
        client_request_id: str | None = None,
    ) -> FlashcardReviewSubmitResponse:
        bind = self.db.get_bind()
        if bind.dialect.name == "postgresql":
            return self._submit_review_locked(
                card_id=card_id,
                user=user,
                rating=rating,
                client_request_id=client_request_id,
            )
        with _get_card_lock(card_id):
            return self._submit_review_locked(
                card_id=card_id,
                user=user,
                rating=rating,
                client_request_id=client_request_id,
            )

    def _submit_review_locked(
        self,
        *,
        card_id: uuid.UUID,
        user: User,
        rating: ReviewRating,
        client_request_id: str | None,
    ) -> FlashcardReviewSubmitResponse:
        card = self.repo.lock_card_owned_for_update(card_id, user.id)
        if card is None:
            raise NotFoundError("Flashcard not found.")

        if client_request_id:
            existing = self.repo.find_review_by_client_request_id(
                card.id, user.id, client_request_id
            )
            if existing is not None:
                hydrated_pair = self.repo.get_card_owned_with_doc(card.id, user.id)
                assert hydrated_pair is not None
                c_row, doc_title, doc_deleted_at = hydrated_pair
                now = datetime.now(UTC)
                self.db.rollback()
                return FlashcardReviewSubmitResponse(
                    card=self._hydrate_card(c_row, doc_title, doc_deleted_at, now=now),
                    review=FlashcardReviewRecordResponse(
                        id=existing.id,
                        card_id=existing.card_id,
                        deck_id=existing.deck_id,
                        rating=_as_rating(existing.rating),
                        previous_interval_days=existing.previous_interval_days,
                        new_interval_days=existing.new_interval_days,
                        previous_ease_factor=existing.previous_ease_factor,
                        new_ease_factor=existing.new_ease_factor,
                        previous_repetitions=existing.previous_repetitions,
                        new_repetitions=existing.new_repetitions,
                        next_due_at=existing.next_due_at,
                        reviewed_at=existing.reviewed_at,
                    ),
                    deduplicated=True,
                )

        now = datetime.now(UTC)
        prev_interval = card.interval_days
        prev_ef = card.ease_factor
        prev_reps = card.repetitions

        schedule = compute_next_sm2_schedule(
            rating=rating,
            current_ease_factor=prev_ef,
            current_interval_days=prev_interval,
            current_repetitions=prev_reps,
            current_lapses=card.lapses,
            reviewed_at=now,
        )

        card.ease_factor = schedule.next_ease_factor
        card.interval_days = schedule.next_interval_days
        card.repetitions = schedule.next_repetitions
        card.lapses = schedule.next_lapses
        card.due_at = schedule.next_due_at
        card.last_reviewed_at = now
        card.updated_at = now

        review = FlashcardReview(
            card_id=card.id,
            deck_id=card.deck_id,
            user_id=user.id,
            rating=rating,
            client_request_id=client_request_id,
            previous_interval_days=prev_interval,
            new_interval_days=schedule.next_interval_days,
            previous_ease_factor=prev_ef,
            new_ease_factor=schedule.next_ease_factor,
            previous_repetitions=prev_reps,
            new_repetitions=schedule.next_repetitions,
            next_due_at=schedule.next_due_at,
            reviewed_at=now,
        )
        self.db.add(review)

        try:
            self.db.commit()
            self.db.refresh(card)
            self.db.refresh(review)
        except IntegrityError:
            self.db.rollback()
            if client_request_id:
                existing = self.repo.find_review_by_client_request_id(
                    card_id, user.id, client_request_id
                )
                hydrated_pair = self.repo.get_card_owned_with_doc(card_id, user.id)
                if existing is not None and hydrated_pair is not None:
                    c_row, doc_title, doc_deleted_at = hydrated_pair
                    return FlashcardReviewSubmitResponse(
                        card=self._hydrate_card(
                            c_row, doc_title, doc_deleted_at, now=datetime.now(UTC)
                        ),
                        review=FlashcardReviewRecordResponse(
                            id=existing.id,
                            card_id=existing.card_id,
                            deck_id=existing.deck_id,
                            rating=_as_rating(existing.rating),
                            previous_interval_days=existing.previous_interval_days,
                            new_interval_days=existing.new_interval_days,
                            previous_ease_factor=existing.previous_ease_factor,
                            new_ease_factor=existing.new_ease_factor,
                            previous_repetitions=existing.previous_repetitions,
                            new_repetitions=existing.new_repetitions,
                            next_due_at=existing.next_due_at,
                            reviewed_at=existing.reviewed_at,
                        ),
                        deduplicated=True,
                    )
            raise

        hydrated_pair = self.repo.get_card_owned_with_doc(card.id, user.id)
        assert hydrated_pair is not None
        c_row, doc_title, doc_deleted_at = hydrated_pair
        return FlashcardReviewSubmitResponse(
            card=self._hydrate_card(c_row, doc_title, doc_deleted_at, now=now),
            review=FlashcardReviewRecordResponse(
                id=review.id,
                card_id=review.card_id,
                deck_id=review.deck_id,
                rating=_as_rating(review.rating),
                previous_interval_days=review.previous_interval_days,
                new_interval_days=review.new_interval_days,
                previous_ease_factor=review.previous_ease_factor,
                new_ease_factor=review.new_ease_factor,
                previous_repetitions=review.previous_repetitions,
                new_repetitions=review.new_repetitions,
                next_due_at=review.next_due_at,
                reviewed_at=review.reviewed_at,
            ),
            deduplicated=False,
        )

    def get_card_reviews(
        self, *, card_id: uuid.UUID, user: User
    ) -> list[FlashcardReviewRecordResponse]:
        pair = self.repo.get_card_owned_with_doc(card_id, user.id)
        if pair is None:
            raise NotFoundError("Flashcard not found.")
        rows = self.repo.list_reviews_for_card(card_id, user.id)
        return [
            FlashcardReviewRecordResponse(
                id=r.id,
                card_id=r.card_id,
                deck_id=r.deck_id,
                rating=_as_rating(r.rating),
                previous_interval_days=r.previous_interval_days,
                new_interval_days=r.new_interval_days,
                previous_ease_factor=r.previous_ease_factor,
                new_ease_factor=r.new_ease_factor,
                previous_repetitions=r.previous_repetitions,
                new_repetitions=r.new_repetitions,
                next_due_at=r.next_due_at,
                reviewed_at=r.reviewed_at,
            )
            for r in rows
        ]

    def get_progress(self, *, user: User) -> FlashcardProgressResponse:
        now = datetime.now(UTC)
        (
            total_decks,
            total_cards,
            due_today,
            reviewed_today,
            total_reviews,
            upcoming_7_days,
            counts_by_day,
        ) = self.repo.count_progress_stats(user.id, now)

        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        activity = []
        for offset_days in range(6, -1, -1):
            day = day_start - timedelta(days=offset_days)
            key = day.strftime("%Y-%m-%d")
            activity.append(
                DailyReviewActivityPoint(date=key, reviews=counts_by_day.get(key, 0))
            )

        return FlashcardProgressResponse(
            total_decks=total_decks,
            total_cards=total_cards,
            due_today=due_today,
            reviewed_today=reviewed_today,
            total_reviews=total_reviews,
            upcoming_7_days=upcoming_7_days,
            review_activity=activity,
        )
