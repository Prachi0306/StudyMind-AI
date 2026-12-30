"""Grounded MCQ quiz generation, validation, deterministic scoring, and management."""

import logging
import threading
import uuid
from datetime import UTC, datetime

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
from app.models.job import Job
from app.models.quiz import Quiz, QuizAttempt, QuizAttemptAnswer, QuizQuestion
from app.models.user import User
from app.providers.embeddings.base import EmbeddingProvider
from app.providers.errors import (
    ProviderConfigurationError,
    ProviderPermanentError,
    ProviderTransientError,
)
from app.providers.llm.base import LLMProvider, QuizQuestionDraft
from app.providers.vectors.base import VectorStoreProvider
from app.repositories.conversation import ConversationRepository
from app.repositories.job import JobRepository
from app.repositories.quiz import (
    QuizRepository,
    ValidatedQuizQuestionRecord,
    ValidatedQuizSourceRecord,
)
from app.schemas.quiz import (
    QuizAttemptDetailResponse,
    QuizAttemptSummaryResponse,
    QuizDetailResponse,
    QuizDifficulty,
    QuizDocumentSummary,
    QuizListResponse,
    QuizQuestionPublicResponse,
    QuizQuestionResultResponse,
    QuizQuestionSourceResponse,
    QuizStatus,
    QuizSummaryResponse,
    SubmittedAnswerInput,
    resolve_quiz_failure_message,
)
from app.services.retrieval import RetrievalService, RetrievedSource, sanitize_model_output

logger = logging.getLogger(__name__)
_ATTEMPT_LOCKS_GUARD = threading.Lock()
_ATTEMPT_LOCKS: dict[uuid.UUID, threading.Lock] = {}


def _get_attempt_lock(attempt_id: uuid.UUID) -> threading.Lock:
    with _ATTEMPT_LOCKS_GUARD:
        lock = _ATTEMPT_LOCKS.get(attempt_id)
        if lock is None:
            lock = threading.Lock()
            _ATTEMPT_LOCKS[attempt_id] = lock
        return lock


def _dedupe_uuids(ids: list[uuid.UUID]) -> list[uuid.UUID]:
    seen: set[uuid.UUID] = set()
    out: list[uuid.UUID] = []
    for item in ids:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _to_quiz_doc_summary(doc: Document) -> QuizDocumentSummary:
    return QuizDocumentSummary(
        id=doc.id,
        title=doc.title,
        status=doc.status,
        page_count=doc.page_count,
        is_deleted=doc.deleted_at is not None,
    )


def _derive_quiz_title(docs: list[Document], difficulty: str) -> str:
    label = difficulty.capitalize()
    if not docs:
        return f"{label} Study Quiz"
    if len(docs) == 1:
        return f"{docs[0].title} ({label})"[:255]
    return f"{docs[0].title} + {len(docs) - 1} more ({label})"[:255]


def _make_snippet(content: str, max_len: int = 220) -> str:
    compact = " ".join(content.split())
    if len(compact) <= max_len:
        return compact
    return compact[: max_len - 3].rstrip() + "..."


def _compute_percentage(score: int, total: int) -> float:
    if total <= 0:
        return 0.0
    return round((score / total) * 100.0, 1)


def _as_difficulty(raw: str) -> QuizDifficulty:
    if raw in {"easy", "medium", "hard"}:
        return raw  # type: ignore[return-value]
    return "medium"


def _as_quiz_status(raw: str) -> QuizStatus:
    if raw in {"generating", "ready", "failed"}:
        return raw  # type: ignore[return-value]
    return "failed"


class QuizValidationError(Exception):
    """Raised when LLM quiz drafts fail strict validation or grounding checks."""

    def __init__(self, failure_code: str) -> None:
        super().__init__(failure_code)
        self.failure_code = failure_code


def validate_question_drafts_batch(
    *,
    drafts: list[QuizQuestionDraft],
    sources: list[RetrievedSource],
    remaining_needed: int,
    seen_prompts: set[str],
    starting_ordinal: int = 1,
) -> list[ValidatedQuizQuestionRecord]:
    """Validate and deduplicate a batch of MCQ drafts against server sources."""
    sources_by_label = {src.label.upper(): src for src in sources}
    accepted: list[ValidatedQuizQuestionRecord] = []

    for draft in drafts:
        if len(accepted) >= remaining_needed:
            break

        clean_prompt = sanitize_model_output(" ".join(draft.prompt.split()))
        if len(clean_prompt) < 8:
            raise QuizValidationError("invalid_model_output")

        norm_prompt = clean_prompt.lower()
        if norm_prompt in seen_prompts:
            continue

        if len(draft.options) != 4:
            raise QuizValidationError("invalid_model_output")

        clean_options = [sanitize_model_output(" ".join(opt.split())) for opt in draft.options]
        if any(not opt for opt in clean_options):
            raise QuizValidationError("invalid_model_output")
        if len({opt.lower() for opt in clean_options}) != 4:
            raise QuizValidationError("invalid_model_output")

        if isinstance(draft.correct_index, bool) or not (0 <= draft.correct_index <= 3):
            raise QuizValidationError("invalid_model_output")

        clean_explanation = sanitize_model_output(" ".join(draft.explanation.split()))
        if len(clean_explanation) < 8:
            raise QuizValidationError("invalid_model_output")

        verified_sources: list[ValidatedQuizSourceRecord] = []
        seen_chunk_ids: set[uuid.UUID] = set()
        for raw_label in draft.source_labels:
            src = sources_by_label.get(raw_label.strip().upper())
            if src is None or src.chunk_id in seen_chunk_ids:
                continue
            seen_chunk_ids.add(src.chunk_id)
            verified_sources.append(
                ValidatedQuizSourceRecord(
                    document_id=src.document_id,
                    source_chunk_id=src.chunk_id,
                    page_number=src.page_number,
                    snippet=_make_snippet(src.content),
                )
            )

        if not verified_sources:
            raise QuizValidationError("invalid_model_output")

        seen_prompts.add(norm_prompt)
        accepted.append(
            ValidatedQuizQuestionRecord(
                ordinal=starting_ordinal + len(accepted),
                prompt=clean_prompt,
                options=clean_options,
                correct_index=draft.correct_index,
                explanation=clean_explanation,
                sources=verified_sources,
            )
        )

    return accepted


def validate_generated_questions(
    *,
    drafts: list[QuizQuestionDraft],
    sources: list[RetrievedSource],
    requested_count: int,
) -> list[ValidatedQuizQuestionRecord]:
    """Strictly validate MCQ structure, distinct options, explanations, and server citations."""
    seen_prompts: set[str] = set()
    validated = validate_question_drafts_batch(
        drafts=drafts,
        sources=sources,
        remaining_needed=requested_count,
        seen_prompts=seen_prompts,
        starting_ordinal=1,
    )
    if len(validated) < requested_count:
        raise QuizValidationError("insufficient_evidence")
    return validated


class QuizService:
    """User-scoped quiz generation, durable processing, attempt execution, and scoring."""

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
        self.repo = QuizRepository(db)
        self.conv_repo = ConversationRepository(db)
        self.jobs = JobRepository(db)

    def _validate_selected_documents(
        self, *, user_id: uuid.UUID, raw_document_ids: list[uuid.UUID]
    ) -> list[Document]:
        unique_ids = _dedupe_uuids(raw_document_ids)
        if not unique_ids:
            raise UnprocessableError(
                "Select at least one Ready document before generating a quiz.",
                code="no_documents_selected",
            )
        if len(unique_ids) > self.settings.max_selected_docs:
            raise UnprocessableError(
                f"You can select at most {self.settings.max_selected_docs} documents per quiz.",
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
                    "All selected documents must finish processing before generating a quiz."
                )
            if doc.index_version != self.settings.index_version or doc.chunk_count <= 0:
                raise ConflictError(
                    "One or more selected documents are not indexed for the current model."
                )
        return ordered_docs

    def _build_attempt_summary(self, attempt: QuizAttempt) -> QuizAttemptSummaryResponse:
        status: QuizStatus | str = attempt.status
        return QuizAttemptSummaryResponse(
            id=attempt.id,
            quiz_id=attempt.quiz_id,
            status="submitted" if status == "submitted" else "in_progress",
            score=attempt.score,
            total=attempt.total,
            score_percentage=_compute_percentage(attempt.score, attempt.total),
            started_at=attempt.started_at,
            submitted_at=attempt.submitted_at,
        )

    def _build_quiz_detail(self, quiz: Quiz, user_id: uuid.UUID) -> QuizDetailResponse:
        docs = self.repo.get_attached_documents(quiz.id, user_id)
        attempts = self.repo.list_attempts_for_quiz(quiz.id, user_id)
        questions = (
            self.repo.list_questions(quiz.id) if quiz.status == "ready" else []
        )
        # Strictly exclude correct_index, explanation, and sources from pre-submit views
        public_questions = [
            QuizQuestionPublicResponse(
                id=q.id,
                ordinal=q.ordinal,
                prompt=q.prompt,
                options=list(q.options),
            )
            for q in questions
        ]
        return QuizDetailResponse(
            id=quiz.id,
            title=quiz.title,
            difficulty=_as_difficulty(quiz.difficulty),
            question_count=quiz.question_count,
            status=_as_quiz_status(quiz.status),
            failure_code=quiz.failure_code,
            failure_message=resolve_quiz_failure_message(quiz.failure_code),
            documents=[_to_quiz_doc_summary(d) for d in docs],
            questions=public_questions,
            attempts=[self._build_attempt_summary(a) for a in attempts],
            created_at=quiz.created_at,
            updated_at=quiz.updated_at,
        )

    def create_quiz(
        self,
        *,
        user: User,
        document_ids: list[uuid.UUID],
        difficulty: str,
        question_count: int,
        title: str | None = None,
        client_request_id: str | None = None,
    ) -> QuizDetailResponse:
        if question_count < 1 or question_count > self.settings.max_quiz_questions:
            raise UnprocessableError(
                f"Question count must be between 1 and {self.settings.max_quiz_questions}.",
                code="invalid_question_count",
            )

        if client_request_id:
            existing = self.repo.find_by_client_request_id(user.id, client_request_id)
            if existing is not None:
                return self._build_quiz_detail(existing, user.id)

        if not self.settings.ai_enabled:
            raise ServiceUnavailableError(
                "Quiz AI generation is currently disabled by server configuration."
            )
        if self.vectors is None or self.embeddings is None or self.llm is None:
            raise ServiceUnavailableError("Quiz AI providers are not configured.")

        docs = self._validate_selected_documents(
            user_id=user.id, raw_document_ids=document_ids
        )

        reservation_id = self.conv_repo.reserve_daily_quota(
            user_id=user.id,
            kind="quiz",
            daily_limit=self.settings.daily_quiz_limit,
        )
        if reservation_id is None:
            raise RateLimitError(
                message="Daily quiz generation limit reached. Try again tomorrow.",
                retry_after=3600,
            )

        resolved_title = title or _derive_quiz_title(docs, difficulty)
        try:
            quiz = self.repo.create_with_documents(
                user_id=user.id,
                title=resolved_title,
                difficulty=difficulty,
                question_count=question_count,
                document_ids=[d.id for d in docs],
                client_request_id=client_request_id,
            )
            self.conv_repo.attach_usage_reference(
                event_id=reservation_id,
                reference_id=quiz.id,
            )
            self.jobs.enqueue(
                job_type="quiz",
                user_id=user.id,
                quiz_id=quiz.id,
                max_attempts=self.settings.worker_max_attempts,
            )
            self.db.commit()
            self.db.refresh(quiz)
        except IntegrityError:
            self.db.rollback()
            self.conv_repo.release_usage_reservation(reservation_id)
            if client_request_id:
                existing = self.repo.find_by_client_request_id(user.id, client_request_id)
                if existing is not None:
                    return self._build_quiz_detail(existing, user.id)
            raise
        except Exception:
            self.db.rollback()
            self.conv_repo.release_usage_reservation(reservation_id)
            raise

        return self._build_quiz_detail(quiz, user.id)

    async def process_quiz_job(self, job: Job) -> None:
        """Run durable quiz generation with lease validation and quota release."""
        if job.lease_token is None or job.quiz_id is None:
            return
        job_id = job.id
        lease_token = job.lease_token
        quiz_id = job.quiz_id
        job_attempts = job.attempts
        job_max_attempts = job.max_attempts

        quiz = self.repo.get_by_id_for_worker(quiz_id)
        if quiz is None:
            self.jobs.complete_job_if_lease_valid(job_id, lease_token)
            self.db.commit()
            return
        user_id = quiz.user_id

        try:
            await self._run_quiz_generation_steps(quiz, job_id, lease_token)
        except QuizValidationError as exc:
            self.db.rollback()
            self._fail_quiz(
                quiz_id=quiz_id,
                job=job,
                lease_token=lease_token,
                failure_code=exc.failure_code,
                retryable=False,
                attempts=job_attempts,
                max_attempts=job_max_attempts,
            )
        except ProviderConfigurationError:
            self.db.rollback()
            self._fail_quiz(
                quiz_id=quiz_id,
                job=job,
                lease_token=lease_token,
                failure_code="provider_not_configured",
                retryable=False,
                attempts=job_attempts,
                max_attempts=job_max_attempts,
            )
        except ProviderPermanentError:
            self.db.rollback()
            self._fail_quiz(
                quiz_id=quiz_id,
                job=job,
                lease_token=lease_token,
                failure_code="invalid_model_output",
                retryable=False,
                attempts=job_attempts,
                max_attempts=job_max_attempts,
            )
        except ProviderTransientError as exc:
            self.db.rollback()
            self._handle_transient_quiz_failure(
                quiz_id=quiz_id,
                job=job,
                lease_token=lease_token,
                error_code="quiz_generation_timeout",
                retry_after=exc.retry_after,
                attempts=job_attempts,
                max_attempts=job_max_attempts,
            )
        except Exception as exc:
            self.db.rollback()
            logger.error(
                "Unexpected quiz generation error",
                extra={
                    "job_id": str(job_id),
                    "quiz_id": str(quiz_id),
                    "user_id": str(user_id),
                    "exception_class": exc.__class__.__name__,
                },
            )
            self._handle_transient_quiz_failure(
                quiz_id=quiz_id,
                job=job,
                lease_token=lease_token,
                error_code="quiz_generation_failed",
                retry_after=None,
                attempts=job_attempts,
                max_attempts=job_max_attempts,
            )

    async def _run_quiz_generation_steps(
        self, quiz: Quiz, job_id: uuid.UUID, lease_token: uuid.UUID
    ) -> None:
        if not self.jobs.renew_lease(
            job_id, lease_token, lease_seconds=self.settings.worker_lease_seconds
        ):
            return

        if not self.settings.ai_enabled:
            raise ProviderConfigurationError("AI disabled")
        if self.vectors is None or self.embeddings is None or self.llm is None:
            raise ProviderConfigurationError("Quiz providers not configured")

        docs = self.repo.get_attached_documents(quiz.id, quiz.user_id)
        active_ready = [
            d
            for d in docs
            if d.deleted_at is None
            and d.status == "ready"
            and d.index_version == self.settings.index_version
            and d.chunk_count > 0
        ]
        if not docs or len(active_ready) != len(docs):
            raise QuizValidationError("documents_unavailable")

        retrieval = RetrievalService(
            db=self.db,
            settings=self.settings,
            vectors=self.vectors,
            embeddings=self.embeddings,
        )
        sources = await retrieval.retrieve_for_quiz(
            user_id=quiz.user_id,
            difficulty=quiz.difficulty,
            requested_count=quiz.question_count,
            selected_docs=active_ready,
        )
        if not sources:
            raise QuizValidationError("insufficient_evidence")

        if not self.jobs.renew_lease(
            job_id, lease_token, lease_seconds=self.settings.worker_lease_seconds
        ):
            return

        blocks = retrieval.to_llm_blocks(sources)
        batch_size = max(1, min(self.settings.quiz_batch_size, quiz.question_count))
        validated_questions: list[ValidatedQuizQuestionRecord] = []
        seen_prompts: set[str] = set()
        prior_prompts: list[str] = []
        remaining = quiz.question_count
        max_rounds = (quiz.question_count // batch_size) + 2

        for _ in range(max_rounds):
            if remaining <= 0:
                break
            ask_count = min(batch_size, remaining)
            batch_drafts = await self.llm.generate_quiz_questions(
                difficulty=quiz.difficulty,
                count=ask_count,
                sources=blocks,
                max_output_tokens=self.settings.quiz_generation_max_output_tokens,
                exclude_prompts=prior_prompts if prior_prompts else None,
            )
            if not batch_drafts:
                break
            accepted_batch = validate_question_drafts_batch(
                drafts=batch_drafts,
                sources=sources,
                remaining_needed=remaining,
                seen_prompts=seen_prompts,
                starting_ordinal=len(validated_questions) + 1,
            )
            if not accepted_batch:
                break
            validated_questions.extend(accepted_batch)
            prior_prompts.extend(item.prompt for item in accepted_batch)
            remaining -= len(accepted_batch)

        if len(validated_questions) < quiz.question_count:
            raise QuizValidationError("insufficient_evidence")

        # Ensure quiz still exists and lease is valid before committing Ready
        fresh_quiz = self.repo.get_by_id_for_worker(quiz.id)
        if fresh_quiz is None:
            self.jobs.complete_job_if_lease_valid(job_id, lease_token)
            self.db.commit()
            return

        self.repo.replace_questions_and_mark_ready(
            quiz=fresh_quiz,
            questions=validated_questions,
            now=datetime.now(UTC),
        )
        if not self.jobs.complete_job_if_lease_valid(job_id, lease_token):
            self.db.rollback()
            return

        self.db.commit()
        logger.info(
            "Quiz generation completed",
            extra={
                "quiz_id": str(quiz.id),
                "job_id": str(job_id),
                "question_count": len(validated_questions),
            },
        )

    def _release_quiz_quota(self, quiz_id: uuid.UUID) -> None:
        self.conv_repo.release_usage_reservation_by_reference(
            kind="quiz", reference_id=quiz_id
        )

    def _fail_quiz(
        self,
        *,
        quiz_id: uuid.UUID,
        job: Job,
        lease_token: uuid.UUID,
        failure_code: str,
        retryable: bool,
        attempts: int,
        max_attempts: int,
    ) -> None:
        now = datetime.now(UTC)
        self.repo.mark_failed(quiz_id=quiz_id, failure_code=failure_code, now=now)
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
        self._release_quiz_quota(quiz_id)
        self.db.commit()

    def _handle_transient_quiz_failure(
        self,
        *,
        quiz_id: uuid.UUID,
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
            self.repo.mark_failed(quiz_id=quiz_id, failure_code=error_code, now=now)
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
            self._release_quiz_quota(quiz_id)
        self.db.commit()

    def list_quizzes(
        self,
        *,
        user: User,
        difficulty: str | None = None,
        status: str | None = None,
        limit: int = 30,
        offset: int = 0,
    ) -> QuizListResponse:
        quizzes, total = self.repo.list_by_user(
            user.id, difficulty=difficulty, status=status, limit=limit, offset=offset
        )
        items: list[QuizSummaryResponse] = []
        for quiz in quizzes:
            docs = self.repo.get_attached_documents(quiz.id, user.id)
            attempts = [
                a
                for a in self.repo.list_attempts_for_quiz(quiz.id, user.id)
                if a.status == "submitted"
            ]
            pcts = [_compute_percentage(a.score, a.total) for a in attempts]
            items.append(
                QuizSummaryResponse(
                    id=quiz.id,
                    title=quiz.title,
                    difficulty=_as_difficulty(quiz.difficulty),
                    question_count=quiz.question_count,
                    status=_as_quiz_status(quiz.status),
                    failure_code=quiz.failure_code,
                    failure_message=resolve_quiz_failure_message(quiz.failure_code),
                    documents=[_to_quiz_doc_summary(d) for d in docs],
                    attempt_count=len(attempts),
                    latest_score_percentage=pcts[0] if pcts else None,
                    best_score_percentage=max(pcts) if pcts else None,
                    created_at=quiz.created_at,
                    updated_at=quiz.updated_at,
                )
            )
        return QuizListResponse(items=items, total=total, limit=limit, offset=offset)

    def get_quiz(self, *, quiz_id: uuid.UUID, user: User) -> QuizDetailResponse:
        quiz = self.repo.get_owned(quiz_id, user.id)
        if quiz is None:
            raise NotFoundError("Quiz not found.")
        return self._build_quiz_detail(quiz, user.id)

    def delete_quiz(self, *, quiz_id: uuid.UUID, user: User) -> None:
        deleted = self.repo.delete_owned(quiz_id, user.id)
        if not deleted:
            raise NotFoundError("Quiz not found.")
        self.db.commit()

    def list_quiz_attempts(
        self, *, quiz_id: uuid.UUID, user: User
    ) -> list[QuizAttemptSummaryResponse]:
        quiz = self.repo.get_owned(quiz_id, user.id)
        if quiz is None:
            raise NotFoundError("Quiz not found.")
        return [
            self._build_attempt_summary(a)
            for a in self.repo.list_attempts_for_quiz(quiz.id, user.id)
        ]

    def start_attempt(
        self, *, quiz_id: uuid.UUID, user: User
    ) -> QuizAttemptDetailResponse:
        quiz = self.repo.get_owned(quiz_id, user.id)
        if quiz is None:
            raise NotFoundError("Quiz not found.")
        if quiz.status != "ready":
            raise ConflictError("Quiz is not ready to attempt yet.")

        questions = self.repo.list_questions(quiz.id)
        if not questions:
            raise ConflictError("Quiz has no generated questions.")

        attempt = self.repo.create_attempt(
            quiz_id=quiz.id,
            user_id=user.id,
            total=len(questions),
            status="in_progress",
            score=0,
        )
        self.db.commit()
        self.db.refresh(attempt)
        return self._hydrate_attempt(attempt=attempt, quiz=quiz, questions=questions)

    def get_attempt(
        self, *, attempt_id: uuid.UUID, user: User
    ) -> QuizAttemptDetailResponse:
        attempt = self.repo.get_attempt_owned(attempt_id, user.id)
        if attempt is None:
            raise NotFoundError("Quiz attempt not found.")
        quiz = self.repo.get_owned(attempt.quiz_id, user.id)
        if quiz is None:
            raise NotFoundError("Quiz not found.")
        questions = self.repo.list_questions(quiz.id)
        return self._hydrate_attempt(attempt=attempt, quiz=quiz, questions=questions)

    def submit_attempt(
        self,
        *,
        attempt_id: uuid.UUID,
        user: User,
        answers: list[SubmittedAnswerInput],
        client_request_id: str | None = None,
    ) -> QuizAttemptDetailResponse:
        bind = self.db.get_bind()
        if bind.dialect.name == "postgresql":
            return self._submit_attempt_locked(
                attempt_id=attempt_id,
                user=user,
                answers=answers,
                client_request_id=client_request_id,
            )
        with _get_attempt_lock(attempt_id):
            return self._submit_attempt_locked(
                attempt_id=attempt_id,
                user=user,
                answers=answers,
                client_request_id=client_request_id,
            )

    def _submit_attempt_locked(
        self,
        *,
        attempt_id: uuid.UUID,
        user: User,
        answers: list[SubmittedAnswerInput],
        client_request_id: str | None,
    ) -> QuizAttemptDetailResponse:
        attempt = self.repo.lock_attempt_owned_for_update(attempt_id, user.id)
        if attempt is None:
            raise NotFoundError("Quiz attempt not found.")
        quiz = self.repo.get_owned(attempt.quiz_id, user.id)
        if quiz is None:
            raise NotFoundError("Quiz not found.")
        questions = self.repo.list_questions(quiz.id)

        if attempt.status == "submitted":
            if client_request_id and attempt.client_request_id == client_request_id:
                self.db.rollback()
                return self._hydrate_attempt(
                    attempt=attempt,
                    quiz=quiz,
                    questions=questions,
                    deduplicated=True,
                )
            self.db.rollback()
            raise ConflictError("This quiz attempt has already been submitted.")

        answer_rows, score, total = self._score_answers(
            attempt_id=attempt.id,
            quiz_id=quiz.id,
            questions=questions,
            submitted=answers,
        )
        now = datetime.now(UTC)
        ok = self.repo.save_attempt_answers_and_finalize(
            attempt=attempt,
            answer_rows=answer_rows,
            score=score,
            total=total,
            client_request_id=client_request_id,
            submitted_at=now,
        )
        if not ok:
            self.db.rollback()
            raise ConflictError("This quiz attempt has already been submitted.")
        self.db.commit()
        self.db.refresh(attempt)
        return self._hydrate_attempt(attempt=attempt, quiz=quiz, questions=questions)

    def create_and_submit_attempt(
        self,
        *,
        quiz_id: uuid.UUID,
        user: User,
        answers: list[SubmittedAnswerInput],
        client_request_id: str | None = None,
    ) -> QuizAttemptDetailResponse:
        """One-shot attempt creation and scoring with client_request_id idempotency."""
        quiz = self.repo.get_owned(quiz_id, user.id)
        if quiz is None:
            raise NotFoundError("Quiz not found.")
        if quiz.status != "ready":
            raise ConflictError("Quiz is not ready to attempt yet.")

        questions = self.repo.list_questions(quiz.id)
        if not questions:
            raise ConflictError("Quiz has no generated questions.")

        if client_request_id:
            existing = self.repo.find_attempt_by_client_request_id(
                quiz.id, user.id, client_request_id
            )
            if existing is not None:
                return self._hydrate_attempt(
                    attempt=existing,
                    quiz=quiz,
                    questions=questions,
                    deduplicated=True,
                )

        tmp_attempt = self.repo.create_attempt(
            quiz_id=quiz.id,
            user_id=user.id,
            total=len(questions),
            status="submitted",
            score=0,
            client_request_id=client_request_id,
            submitted_at=datetime.now(UTC),
        )
        answer_rows, score, total = self._score_answers(
            attempt_id=tmp_attempt.id,
            quiz_id=quiz.id,
            questions=questions,
            submitted=answers,
        )
        tmp_attempt.score = score
        tmp_attempt.total = total

        try:
            self.repo.save_direct_attempt_answers(answer_rows)
            self.db.commit()
            self.db.refresh(tmp_attempt)
        except IntegrityError:
            self.db.rollback()
            if client_request_id:
                existing = self.repo.find_attempt_by_client_request_id(
                    quiz.id, user.id, client_request_id
                )
                if existing is not None:
                    return self._hydrate_attempt(
                        attempt=existing,
                        quiz=quiz,
                        questions=questions,
                        deduplicated=True,
                    )
            raise

        return self._hydrate_attempt(attempt=tmp_attempt, quiz=quiz, questions=questions)

    def _score_answers(
        self,
        *,
        attempt_id: uuid.UUID,
        quiz_id: uuid.UUID,
        questions: list[QuizQuestion],
        submitted: list[SubmittedAnswerInput],
    ) -> tuple[list[QuizAttemptAnswer], int, int]:
        by_qid = {q.id: q for q in questions}
        selected_map: dict[uuid.UUID, int | None] = {}
        for item in submitted:
            if item.question_id not in by_qid:
                raise UnprocessableError(
                    "Submitted answer references a question that does not belong to this quiz.",
                    code="invalid_question_id",
                )
            selected_map[item.question_id] = item.selected_index

        answer_rows: list[QuizAttemptAnswer] = []
        score = 0
        for q in questions:
            selected_idx = selected_map.get(q.id)
            is_correct = selected_idx is not None and selected_idx == q.correct_index
            if is_correct:
                score += 1
            answer_rows.append(
                QuizAttemptAnswer(
                    attempt_id=attempt_id,
                    question_id=q.id,
                    quiz_id=quiz_id,
                    selected_index=selected_idx,
                    is_correct=is_correct,
                )
            )
        return answer_rows, score, len(questions)

    def _hydrate_attempt(
        self,
        *,
        attempt: QuizAttempt,
        quiz: Quiz,
        questions: list[QuizQuestion],
        deduplicated: bool = False,
    ) -> QuizAttemptDetailResponse:
        public_questions = [
            QuizQuestionPublicResponse(
                id=q.id,
                ordinal=q.ordinal,
                prompt=q.prompt,
                options=list(q.options),
            )
            for q in questions
        ]
        if attempt.status != "submitted":
            return QuizAttemptDetailResponse(
                id=attempt.id,
                quiz_id=quiz.id,
                quiz_title=quiz.title,
                difficulty=_as_difficulty(quiz.difficulty),
                status="in_progress",
                score=0,
                total=len(questions),
                correct_count=0,
                incorrect_count=0,
                unanswered_count=len(questions),
                score_percentage=0.0,
                started_at=attempt.started_at,
                submitted_at=None,
                questions=public_questions,
                results=None,
                deduplicated=deduplicated,
            )

        stored_answers = {
            ans.question_id: ans for ans in self.repo.list_answers_for_attempt(attempt.id)
        }
        source_rows = self.repo.list_sources_for_questions([q.id for q in questions])
        sources_by_qid: dict[uuid.UUID, list[QuizQuestionSourceResponse]] = {
            q.id: [] for q in questions
        }
        for src, doc_title, doc_deleted_at in source_rows:
            unavailable = src.source_unavailable or (doc_deleted_at is not None)
            sources_by_qid.setdefault(src.question_id, []).append(
                QuizQuestionSourceResponse(
                    id=src.id,
                    document_id=None if unavailable else src.document_id,
                    document_title="Deleted document" if unavailable else doc_title,
                    source_chunk_id=None if unavailable else src.source_chunk_id,
                    page_number=src.page_number,
                    snippet=None if unavailable else src.snippet,
                    source_unavailable=unavailable,
                )
            )

        results: list[QuizQuestionResultResponse] = []
        correct_count = 0
        incorrect_count = 0
        unanswered_count = 0
        for q in questions:
            ans = stored_answers.get(q.id)
            selected_idx = ans.selected_index if ans is not None else None
            is_correct = bool(ans.is_correct) if ans is not None else False
            if selected_idx is None:
                unanswered_count += 1
            elif is_correct:
                correct_count += 1
            else:
                incorrect_count += 1

            results.append(
                QuizQuestionResultResponse(
                    question_id=q.id,
                    ordinal=q.ordinal,
                    prompt=q.prompt,
                    options=list(q.options),
                    selected_index=selected_idx,
                    correct_index=q.correct_index,
                    is_correct=is_correct,
                    explanation=q.explanation,
                    sources=sources_by_qid.get(q.id, []),
                )
            )

        return QuizAttemptDetailResponse(
            id=attempt.id,
            quiz_id=quiz.id,
            quiz_title=quiz.title,
            difficulty=_as_difficulty(quiz.difficulty),
            status="submitted",
            score=attempt.score,
            total=attempt.total,
            correct_count=correct_count,
            incorrect_count=incorrect_count,
            unanswered_count=unanswered_count,
            score_percentage=_compute_percentage(attempt.score, attempt.total),
            started_at=attempt.started_at,
            submitted_at=attempt.submitted_at,
            questions=public_questions,
            results=results,
            deduplicated=deduplicated,
        )
