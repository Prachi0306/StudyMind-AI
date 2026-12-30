"""Flashcard deck, card, document link, and SM-2 spaced repetition review ORM models."""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, utc_now


class FlashcardDeck(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """User-owned flashcard deck optionally linked to one or more Ready PDFs."""

    __tablename__ = "flashcard_decks"
    __table_args__ = (
        UniqueConstraint("id", "user_id", name="uq_flashcard_decks_id_user_id"),
        UniqueConstraint(
            "user_id",
            "client_request_id",
            name="uq_flashcard_decks_user_client_req",
        ),
        Index("ix_flashcard_decks_user_updated", "user_id", "updated_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    generation_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="idle"
    )
    generation_failure_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    requested_card_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    client_request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class FlashcardDeckDocument(Base):
    """Composite-ownership link ensuring deck and source documents share the same owner."""

    __tablename__ = "flashcard_deck_documents"
    __table_args__ = (
        ForeignKeyConstraint(
            ["deck_id", "user_id"],
            ["flashcard_decks.id", "flashcard_decks.user_id"],
            ondelete="CASCADE",
            name="fk_flashcard_deck_docs_deck_owner",
        ),
        ForeignKeyConstraint(
            ["document_id", "user_id"],
            ["documents.id", "documents.user_id"],
            ondelete="CASCADE",
            name="fk_flashcard_deck_docs_document_owner",
        ),
    )

    deck_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    document_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class Flashcard(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Individual study flashcard with optional PDF citation and SM-2 scheduling state."""

    __tablename__ = "flashcards"
    __table_args__ = (
        ForeignKeyConstraint(
            ["deck_id", "user_id"],
            ["flashcard_decks.id", "flashcard_decks.user_id"],
            ondelete="CASCADE",
            name="fk_flashcards_deck_owner",
        ),
        UniqueConstraint("id", "user_id", name="uq_flashcards_id_user_id"),
        Index("ix_flashcards_user_due", "user_id", "due_at"),
        Index("ix_flashcards_deck_created", "deck_id", "created_at"),
    )

    deck_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    front_text: Mapped[str] = mapped_column(Text, nullable=False)
    back_text: Mapped[str] = mapped_column(Text, nullable=False)
    source_type: Mapped[str] = mapped_column(String(16), nullable=False, default="manual")
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("documents.id", ondelete="SET NULL"),
        nullable=True,
    )
    source_chunk_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("document_chunks.id", ondelete="SET NULL"),
        nullable=True,
    )
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    snippet: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_unavailable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Server-managed SM-2 scheduling state
    ease_factor: Mapped[float] = mapped_column(Float, nullable=False, default=2.5)
    interval_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    repetitions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lapses: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    due_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    last_reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class FlashcardReview(Base, UUIDPrimaryKeyMixin):
    """Immutable audit log of spaced repetition ratings and scheduling transitions."""

    __tablename__ = "flashcard_reviews"
    __table_args__ = (
        ForeignKeyConstraint(
            ["card_id", "user_id"],
            ["flashcards.id", "flashcards.user_id"],
            ondelete="CASCADE",
            name="fk_flashcard_reviews_card_owner",
        ),
        UniqueConstraint(
            "card_id",
            "user_id",
            "client_request_id",
            name="uq_flashcard_reviews_card_user_client_req",
        ),
        Index("ix_flashcard_reviews_user_reviewed", "user_id", "reviewed_at"),
    )

    card_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        nullable=False,
        index=True,
    )
    deck_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("flashcard_decks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    rating: Mapped[str] = mapped_column(String(16), nullable=False)
    client_request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    previous_interval_days: Mapped[int] = mapped_column(Integer, nullable=False)
    new_interval_days: Mapped[int] = mapped_column(Integer, nullable=False)
    previous_ease_factor: Mapped[float] = mapped_column(Float, nullable=False)
    new_ease_factor: Mapped[float] = mapped_column(Float, nullable=False)
    previous_repetitions: Mapped[int] = mapped_column(Integer, nullable=False)
    new_repetitions: Mapped[int] = mapped_column(Integer, nullable=False)
    next_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
