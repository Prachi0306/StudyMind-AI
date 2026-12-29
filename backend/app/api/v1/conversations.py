"""Authenticated multi-PDF conversation and RAG chat routes."""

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
from app.schemas.conversation import (
    AskQuestionRequest,
    AskQuestionResponse,
    ConversationCreateRequest,
    ConversationDeleteResponse,
    ConversationDetailResponse,
    ConversationListResponse,
    ConversationUpdateRequest,
    MessageResponse,
)
from app.services.conversations import ConversationService
from app.services.limits import enforce_auth_rate_limit

router = APIRouter(prefix="/conversations", tags=["conversations"])


@router.post(
    "",
    response_model=ConversationDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_conversation(
    payload: ConversationCreateRequest,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> ConversationDetailResponse:
    """Create a multi-PDF conversation scoped to the authenticated user's Ready documents."""
    return ConversationService(db=db, settings=settings).create_conversation(
        user=current_user,
        document_ids=payload.document_ids,
        title=payload.title,
    )


@router.get("", response_model=ConversationListResponse)
def list_conversations(
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    q: Annotated[str | None, Query(max_length=120)] = None,
    days: Annotated[int | None, Query(ge=1, le=365)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ConversationListResponse:
    """List saved conversations belonging to the authenticated user."""
    return ConversationService(db=db, settings=settings).list_conversations(
        user=current_user,
        search=q,
        days=days,
        limit=limit,
        offset=offset,
    )


@router.get("/{conversation_id}", response_model=ConversationDetailResponse)
def get_conversation(
    conversation_id: uuid.UUID,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> ConversationDetailResponse:
    """Retrieve conversation details, selected PDFs, messages, and verified citations."""
    return ConversationService(db=db, settings=settings).get_conversation(
        conversation_id=conversation_id,
        user=current_user,
    )


@router.patch("/{conversation_id}", response_model=ConversationDetailResponse)
def update_conversation(
    conversation_id: uuid.UUID,
    payload: ConversationUpdateRequest,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> ConversationDetailResponse:
    """Rename a conversation or replace its selected Ready PDFs."""
    return ConversationService(db=db, settings=settings).update_conversation(
        conversation_id=conversation_id,
        user=current_user,
        title=payload.title,
        document_ids=payload.document_ids,
    )


@router.delete("/{conversation_id}", response_model=ConversationDeleteResponse)
def delete_conversation(
    conversation_id: uuid.UUID,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> ConversationDeleteResponse:
    """Delete an owned conversation and its messages without touching source PDFs."""
    ConversationService(db=db, settings=settings).delete_conversation(
        conversation_id=conversation_id,
        user=current_user,
    )
    return ConversationDeleteResponse(id=conversation_id)


@router.get("/{conversation_id}/messages", response_model=list[MessageResponse])
def list_messages(
    conversation_id: uuid.UUID,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> list[MessageResponse]:
    """List chronological messages and citations for an owned conversation."""
    return ConversationService(db=db, settings=settings).list_messages(
        conversation_id=conversation_id,
        user=current_user,
    )


@router.post("/{conversation_id}/messages", response_model=AskQuestionResponse)
async def ask_question(
    conversation_id: uuid.UUID,
    payload: AskQuestionRequest,
    request: Request,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    vectors: VectorStoreProviderDep,
    embeddings: EmbeddingProviderDep,
    llm: LLMProviderDep,
) -> AskQuestionResponse:
    """Run grounded multi-PDF RAG retrieval and persist the verified Q&A exchange."""
    client_ip = extract_client_ip(request, settings.trusted_proxy_count)
    enforce_auth_rate_limit(
        db,
        scope="conversations:ask",
        client_ip=f"{current_user.id}:{client_ip}",
        settings=settings,
        max_attempts=settings.chat_rate_limit_max_attempts,
        window_seconds=settings.chat_rate_limit_window_seconds,
    )
    return await ConversationService(
        db=db,
        settings=settings,
        vectors=vectors,
        embeddings=embeddings,
        llm=llm,
    ).ask_question(
        conversation_id=conversation_id,
        user=current_user,
        question=payload.question,
        client_request_id=payload.client_request_id,
    )
