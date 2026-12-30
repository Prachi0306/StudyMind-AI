"""Authenticated flashcard deck management, AI generation, study queue, and SM-2 routes."""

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
from app.schemas.flashcard import (
    DeckCreateRequest,
    DeckDetailResponse,
    DeckListResponse,
    DeckUpdateRequest,
    DeleteResponse,
    FlashcardCreateRequest,
    FlashcardProgressResponse,
    FlashcardResponse,
    FlashcardReviewRecordResponse,
    FlashcardReviewRequest,
    FlashcardReviewSubmitResponse,
    FlashcardUpdateRequest,
    GenerateDeckCardsRequest,
    StudyQueueResponse,
)
from app.services.flashcards import FlashcardService
from app.services.limits import enforce_auth_rate_limit

router = APIRouter(prefix="/flashcards", tags=["flashcards"])


def _notify_worker(request: Request) -> None:
    worker = getattr(request.app.state, "job_worker", None)
    if worker is not None:
        worker.notify()


@router.get("/progress", response_model=FlashcardProgressResponse)
def get_flashcard_progress(
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> FlashcardProgressResponse:
    """Return real persisted flashcard counts, due workload, and 7-day review activity."""
    return FlashcardService(db=db, settings=settings).get_progress(user=current_user)


@router.get("/study/due", response_model=StudyQueueResponse)
def get_global_study_queue(
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    due_only: bool = True,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> StudyQueueResponse:
    """Return due (or all) flashcards across all decks owned by the current user."""
    return FlashcardService(db=db, settings=settings).get_study_queue(
        user=current_user, deck_id=None, due_only=due_only, limit=limit
    )


@router.post(
    "/decks",
    response_model=DeckDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_deck(
    payload: DeckCreateRequest,
    request: Request,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    vectors: VectorStoreProviderDep,
    embeddings: EmbeddingProviderDep,
    llm: LLMProviderDep,
) -> DeckDetailResponse:
    """Create a manual flashcard deck or queue durable AI flashcard generation from PDFs."""
    if payload.card_count > 0:
        client_ip = extract_client_ip(request, settings.trusted_proxy_count)
        enforce_auth_rate_limit(
            db,
            scope="flashcards:generate",
            client_ip=f"{current_user.id}:{client_ip}",
            settings=settings,
            max_attempts=settings.flashcard_rate_limit_max_attempts,
            window_seconds=settings.flashcard_rate_limit_window_seconds,
        )

    deck = FlashcardService(
        db=db,
        settings=settings,
        vectors=vectors,
        embeddings=embeddings,
        llm=llm,
    ).create_deck(
        user=current_user,
        title=payload.title,
        document_ids=payload.document_ids,
        card_count=payload.card_count,
        client_request_id=payload.client_request_id,
    )
    if payload.card_count > 0:
        _notify_worker(request)
    return deck


@router.get("/decks", response_model=DeckListResponse)
def list_decks(
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    q: Annotated[str | None, Query(max_length=120)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DeckListResponse:
    """List flashcard decks owned by the authenticated user."""
    return FlashcardService(db=db, settings=settings).list_decks(
        user=current_user, search=q, limit=limit, offset=offset
    )


@router.get("/decks/{deck_id}", response_model=DeckDetailResponse)
def get_deck(
    deck_id: uuid.UUID,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> DeckDetailResponse:
    """Retrieve deck metadata, cards, and verified source citations."""
    return FlashcardService(db=db, settings=settings).get_deck(
        deck_id=deck_id, user=current_user
    )


@router.patch("/decks/{deck_id}", response_model=DeckDetailResponse)
def update_deck(
    deck_id: uuid.UUID,
    payload: DeckUpdateRequest,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> DeckDetailResponse:
    """Rename a deck or update its linked source documents."""
    return FlashcardService(db=db, settings=settings).update_deck(
        deck_id=deck_id,
        user=current_user,
        title=payload.title,
        document_ids=payload.document_ids,
    )


@router.delete("/decks/{deck_id}", response_model=DeleteResponse)
def delete_deck(
    deck_id: uuid.UUID,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> DeleteResponse:
    """Delete an owned flashcard deck and its cards without deleting source PDFs."""
    FlashcardService(db=db, settings=settings).delete_deck(
        deck_id=deck_id, user=current_user
    )
    return DeleteResponse(id=deck_id)


@router.post("/decks/{deck_id}/generate", response_model=DeckDetailResponse)
def generate_cards_into_deck(
    deck_id: uuid.UUID,
    payload: GenerateDeckCardsRequest,
    request: Request,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    vectors: VectorStoreProviderDep,
    embeddings: EmbeddingProviderDep,
    llm: LLMProviderDep,
) -> DeckDetailResponse:
    """Queue durable AI generation of additional grounded cards into an owned deck."""
    client_ip = extract_client_ip(request, settings.trusted_proxy_count)
    enforce_auth_rate_limit(
        db,
        scope="flashcards:generate",
        client_ip=f"{current_user.id}:{client_ip}",
        settings=settings,
        max_attempts=settings.flashcard_rate_limit_max_attempts,
        window_seconds=settings.flashcard_rate_limit_window_seconds,
    )
    deck = FlashcardService(
        db=db,
        settings=settings,
        vectors=vectors,
        embeddings=embeddings,
        llm=llm,
    ).trigger_generate_for_deck(
        deck_id=deck_id,
        user=current_user,
        document_ids=payload.document_ids,
        card_count=payload.card_count,
    )
    _notify_worker(request)
    return deck


@router.get("/decks/{deck_id}/study", response_model=StudyQueueResponse)
def get_deck_study_queue(
    deck_id: uuid.UUID,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    due_only: bool = True,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> StudyQueueResponse:
    """Return ordered study cards for a specific owned deck."""
    return FlashcardService(db=db, settings=settings).get_study_queue(
        user=current_user, deck_id=deck_id, due_only=due_only, limit=limit
    )


@router.post(
    "/decks/{deck_id}/cards",
    response_model=FlashcardResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_manual_card(
    deck_id: uuid.UUID,
    payload: FlashcardCreateRequest,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> FlashcardResponse:
    """Manually add a flashcard to an owned deck."""
    return FlashcardService(db=db, settings=settings).add_manual_card(
        deck_id=deck_id,
        user=current_user,
        front_text=payload.front_text,
        back_text=payload.back_text,
    )


@router.patch("/cards/{card_id}", response_model=FlashcardResponse)
def update_card(
    card_id: uuid.UUID,
    payload: FlashcardUpdateRequest,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> FlashcardResponse:
    """Edit flashcard text or move between user's own decks without resetting review state."""
    return FlashcardService(db=db, settings=settings).update_card(
        card_id=card_id,
        user=current_user,
        front_text=payload.front_text,
        back_text=payload.back_text,
        target_deck_id=payload.deck_id,
    )


@router.delete("/cards/{card_id}", response_model=DeleteResponse)
def delete_card(
    card_id: uuid.UUID,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> DeleteResponse:
    """Delete an individual owned flashcard."""
    FlashcardService(db=db, settings=settings).delete_card(
        card_id=card_id, user=current_user
    )
    return DeleteResponse(id=card_id)


@router.post("/cards/{card_id}/review", response_model=FlashcardReviewSubmitResponse)
def submit_card_review(
    card_id: uuid.UUID,
    payload: FlashcardReviewRequest,
    request: Request,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> FlashcardReviewSubmitResponse:
    """Apply server-side SM-2 spaced repetition rating atomically."""
    client_ip = extract_client_ip(request, settings.trusted_proxy_count)
    enforce_auth_rate_limit(
        db,
        scope="flashcards:review",
        client_ip=f"{current_user.id}:{client_ip}",
        settings=settings,
        max_attempts=settings.flashcard_rate_limit_max_attempts * 5,
        window_seconds=settings.flashcard_rate_limit_window_seconds,
    )
    return FlashcardService(db=db, settings=settings).submit_review(
        card_id=card_id,
        user=current_user,
        rating=payload.rating,
        client_request_id=payload.client_request_id,
    )


@router.get("/cards/{card_id}/reviews", response_model=list[FlashcardReviewRecordResponse])
def list_card_reviews(
    card_id: uuid.UUID,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> list[FlashcardReviewRecordResponse]:
    """Return immutable SM-2 review history for an owned card."""
    return FlashcardService(db=db, settings=settings).get_card_reviews(
        card_id=card_id, user=current_user
    )
