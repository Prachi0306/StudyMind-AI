"""Authenticated grounded MCQ quiz generation, attempt execution, scoring, and history."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, status

from app.api.deps import (
    CurrentUserDep,
    DbSessionDep,
    EmbeddingProviderDep,
    LLMProviderDep,
    SettingsDep,
    VectorStoreProviderDep,
)
from app.core.security import extract_client_ip
from app.schemas.quiz import (
    QuizAttemptDetailResponse,
    QuizAttemptSummaryResponse,
    QuizCreateRequest,
    QuizDeleteResponse,
    QuizDetailResponse,
    QuizDifficulty,
    QuizListResponse,
    QuizStatus,
    SubmitQuizAttemptRequest,
)
from app.services.limits import enforce_auth_rate_limit
from app.services.quizzes import QuizService

router = APIRouter(prefix="/quizzes", tags=["quizzes"])
attempts_router = APIRouter(prefix="/quiz-attempts", tags=["quiz-attempts"])


def _notify_worker(request: Request) -> None:
    worker = getattr(request.app.state, "job_worker", None)
    if worker is not None:
        worker.notify()


@router.post(
    "",
    response_model=QuizDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_quiz(
    payload: QuizCreateRequest,
    request: Request,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    vectors: VectorStoreProviderDep,
    embeddings: EmbeddingProviderDep,
    llm: LLMProviderDep,
) -> QuizDetailResponse:
    """Create a grounded MCQ quiz generation job scoped to owned Ready PDFs."""
    client_ip = extract_client_ip(request, settings.trusted_proxy_count)
    enforce_auth_rate_limit(
        db,
        scope="quizzes:create",
        client_ip=f"{current_user.id}:{client_ip}",
        settings=settings,
        max_attempts=settings.quiz_rate_limit_max_attempts,
        window_seconds=settings.quiz_rate_limit_window_seconds,
    )
    quiz = QuizService(
        db=db,
        settings=settings,
        vectors=vectors,
        embeddings=embeddings,
        llm=llm,
    ).create_quiz(
        user=current_user,
        document_ids=payload.document_ids,
        difficulty=payload.difficulty,
        question_count=payload.question_count,
        title=payload.title,
        client_request_id=payload.client_request_id,
    )
    _notify_worker(request)
    return quiz


@router.get("", response_model=QuizListResponse)
def list_quizzes(
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    difficulty: QuizDifficulty | None = None,
    status_filter: Annotated[QuizStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> QuizListResponse:
    """List paginated quizzes belonging to the authenticated user."""
    return QuizService(db=db, settings=settings).list_quizzes(
        user=current_user,
        difficulty=difficulty,
        status=status_filter,
        limit=limit,
        offset=offset,
    )


@router.get("/{quiz_id}", response_model=QuizDetailResponse)
def get_quiz(
    quiz_id: uuid.UUID,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> QuizDetailResponse:
    """Retrieve quiz details and questions without revealing correct answers or explanations."""
    return QuizService(db=db, settings=settings).get_quiz(
        quiz_id=quiz_id, user=current_user
    )


@router.delete("/{quiz_id}", response_model=QuizDeleteResponse)
def delete_quiz(
    quiz_id: uuid.UUID,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> QuizDeleteResponse:
    """Delete an owned quiz and its attempts without touching source PDFs."""
    QuizService(db=db, settings=settings).delete_quiz(quiz_id=quiz_id, user=current_user)
    return QuizDeleteResponse(id=quiz_id)


@router.get("/{quiz_id}/attempts", response_model=list[QuizAttemptSummaryResponse])
def list_quiz_attempts(
    quiz_id: uuid.UUID,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> list[QuizAttemptSummaryResponse]:
    """List all attempts for an owned quiz."""
    return QuizService(db=db, settings=settings).list_quiz_attempts(
        quiz_id=quiz_id, user=current_user
    )


@router.post(
    "/{quiz_id}/attempts/start",
    response_model=QuizAttemptDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
def start_quiz_attempt(
    quiz_id: uuid.UUID,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> QuizAttemptDetailResponse:
    """Start a new active attempt returning questions strictly without answer keys."""
    return QuizService(db=db, settings=settings).start_attempt(
        quiz_id=quiz_id, user=current_user
    )


@router.post(
    "/{quiz_id}/attempts",
    response_model=QuizAttemptDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
def submit_direct_quiz_attempt(
    quiz_id: uuid.UUID,
    payload: SubmitQuizAttemptRequest,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> QuizAttemptDetailResponse:
    """Create and deterministically score a quiz attempt in one idempotent step."""
    return QuizService(db=db, settings=settings).create_and_submit_attempt(
        quiz_id=quiz_id,
        user=current_user,
        answers=payload.answers,
        client_request_id=payload.client_request_id,
    )


@attempts_router.get("/{attempt_id}", response_model=QuizAttemptDetailResponse)
def get_quiz_attempt(
    attempt_id: uuid.UUID,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> QuizAttemptDetailResponse:
    """Get an active attempt (no keys) or a submitted attempt (full review & citations)."""
    return QuizService(db=db, settings=settings).get_attempt(
        attempt_id=attempt_id, user=current_user
    )


@attempts_router.post("/{attempt_id}/submit", response_model=QuizAttemptDetailResponse)
def submit_started_attempt(
    attempt_id: uuid.UUID,
    payload: SubmitQuizAttemptRequest,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> QuizAttemptDetailResponse:
    """Deterministically score and lock a previously started quiz attempt."""
    return QuizService(db=db, settings=settings).submit_attempt(
        attempt_id=attempt_id,
        user=current_user,
        answers=payload.answers,
        client_request_id=payload.client_request_id,
    )
