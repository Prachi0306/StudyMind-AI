"""User-scoped persistence for flashcard decks, cards, document links, and SM-2 reviews."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.engine import CursorResult

from app.models.document import Document
from app.models.flashcard import (
    Flashcard,
    FlashcardDeck,
    FlashcardDeckDocument,
    FlashcardReview,
)
from app.repositories.base import BaseRepository


@dataclass(frozen=True, slots=True)
class ValidatedFlashcardDraftRecord:
    """Validated AI-generated flashcard paired with authoritative PostgreSQL citation."""

    front_text: str
    back_text: str
    document_id: uuid.UUID
    source_chunk_id: uuid.UUID
    page_number: int
    snippet: str


class FlashcardRepository(BaseRepository):
    """User-scoped CRUD, locking, and SM-2 query helpers for flashcards."""

    def get_deck_owned(
        self, deck_id: uuid.UUID, user_id: uuid.UUID
    ) -> FlashcardDeck | None:
        stmt = select(FlashcardDeck).where(
            FlashcardDeck.id == deck_id, FlashcardDeck.user_id == user_id
        )
        return self.db.scalar(stmt)

    def get_deck_for_worker(self, deck_id: uuid.UUID) -> FlashcardDeck | None:
        return self.db.get(FlashcardDeck, deck_id)

    def find_deck_by_client_request_id(
        self, user_id: uuid.UUID, client_request_id: str
    ) -> FlashcardDeck | None:
        stmt = select(FlashcardDeck).where(
            FlashcardDeck.user_id == user_id,
            FlashcardDeck.client_request_id == client_request_id,
        )
        return self.db.scalar(stmt)

    def create_deck(
        self,
        *,
        user_id: uuid.UUID,
        title: str,
        generation_status: str,
        requested_card_count: int,
        document_ids: list[uuid.UUID],
        client_request_id: str | None,
    ) -> FlashcardDeck:
        deck = FlashcardDeck(
            user_id=user_id,
            title=title,
            generation_status=generation_status,
            requested_card_count=requested_card_count,
            client_request_id=client_request_id,
        )
        self.db.add(deck)
        self.db.flush()

        for doc_id in document_ids:
            self.db.add(
                FlashcardDeckDocument(
                    deck_id=deck.id,
                    document_id=doc_id,
                    user_id=user_id,
                )
            )
        self.db.flush()
        return deck

    def replace_deck_documents(
        self,
        *,
        deck_id: uuid.UUID,
        user_id: uuid.UUID,
        document_ids: list[uuid.UUID],
    ) -> None:
        self.db.execute(
            delete(FlashcardDeckDocument)
            .where(
                FlashcardDeckDocument.deck_id == deck_id,
                FlashcardDeckDocument.user_id == user_id,
            )
            .execution_options(synchronize_session=False)
        )
        for doc_id in document_ids:
            self.db.add(
                FlashcardDeckDocument(
                    deck_id=deck_id,
                    document_id=doc_id,
                    user_id=user_id,
                )
            )
        self.db.flush()

    def get_attached_documents(
        self, deck_id: uuid.UUID, user_id: uuid.UUID
    ) -> list[Document]:
        stmt = (
            select(Document)
            .join(
                FlashcardDeckDocument,
                (FlashcardDeckDocument.document_id == Document.id)
                & (FlashcardDeckDocument.user_id == Document.user_id),
            )
            .where(
                FlashcardDeckDocument.deck_id == deck_id,
                FlashcardDeckDocument.user_id == user_id,
            )
            .order_by(FlashcardDeckDocument.created_at.asc(), Document.title.asc())
        )
        return list(self.db.scalars(stmt).all())

    def list_decks_by_user(
        self,
        user_id: uuid.UUID,
        *,
        search: str | None = None,
        limit: int = 30,
        offset: int = 0,
    ) -> tuple[list[FlashcardDeck], int]:
        filters = [FlashcardDeck.user_id == user_id]
        if search and search.strip():
            filters.append(FlashcardDeck.title.ilike(f"%{search.strip()}%"))

        total = int(
            self.db.scalar(select(func.count()).select_from(FlashcardDeck).where(*filters))
            or 0
        )
        items = list(
            self.db.scalars(
                select(FlashcardDeck)
                .where(*filters)
                .order_by(FlashcardDeck.updated_at.desc(), FlashcardDeck.id.desc())
                .limit(limit)
                .offset(offset)
            ).all()
        )
        return items, total

    def count_deck_stats(self, deck_id: uuid.UUID, now: datetime) -> tuple[int, int, int]:
        """Return (total_cards, due_cards, reviewed_cards_count) for a deck."""
        total = int(
            self.db.scalar(
                select(func.count())
                .select_from(Flashcard)
                .where(Flashcard.deck_id == deck_id)
            )
            or 0
        )
        due = int(
            self.db.scalar(
                select(func.count())
                .select_from(Flashcard)
                .where(Flashcard.deck_id == deck_id, Flashcard.due_at <= now)
            )
            or 0
        )
        reviewed = int(
            self.db.scalar(
                select(func.count())
                .select_from(Flashcard)
                .where(
                    Flashcard.deck_id == deck_id,
                    Flashcard.last_reviewed_at.is_not(None),
                )
            )
            or 0
        )
        return total, due, reviewed

    def delete_deck_owned(self, deck_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        stmt = (
            delete(FlashcardDeck)
            .where(FlashcardDeck.id == deck_id, FlashcardDeck.user_id == user_id)
            .execution_options(synchronize_session=False)
        )
        result = self.db.execute(stmt)
        return isinstance(result, CursorResult) and result.rowcount == 1

    def list_cards_for_deck(
        self, deck_id: uuid.UUID, user_id: uuid.UUID
    ) -> list[tuple[Flashcard, str | None, datetime | None]]:
        stmt = (
            select(Flashcard, Document.title, Document.deleted_at)
            .outerjoin(Document, Flashcard.document_id == Document.id)
            .where(Flashcard.deck_id == deck_id, Flashcard.user_id == user_id)
            .order_by(Flashcard.created_at.asc(), Flashcard.id.asc())
        )
        rows = self.db.execute(stmt).all()
        return [(row[0], row[1], row[2]) for row in rows]

    def list_study_cards(
        self,
        *,
        user_id: uuid.UUID,
        deck_id: uuid.UUID | None,
        due_only: bool,
        now: datetime,
        limit: int = 50,
    ) -> list[tuple[Flashcard, str | None, datetime | None]]:
        filters = [Flashcard.user_id == user_id]
        if deck_id is not None:
            filters.append(Flashcard.deck_id == deck_id)
        if due_only:
            filters.append(Flashcard.due_at <= now)

        stmt = (
            select(Flashcard, Document.title, Document.deleted_at)
            .outerjoin(Document, Flashcard.document_id == Document.id)
            .where(*filters)
            .order_by(Flashcard.due_at.asc(), Flashcard.created_at.asc(), Flashcard.id.asc())
            .limit(limit)
        )
        rows = self.db.execute(stmt).all()
        return [(row[0], row[1], row[2]) for row in rows]

    def count_study_totals(
        self, *, user_id: uuid.UUID, deck_id: uuid.UUID | None, now: datetime
    ) -> tuple[int, int]:
        base = [Flashcard.user_id == user_id]
        if deck_id is not None:
            base.append(Flashcard.deck_id == deck_id)
        total_cards = int(
            self.db.scalar(select(func.count()).select_from(Flashcard).where(*base)) or 0
        )
        total_due = int(
            self.db.scalar(
                select(func.count())
                .select_from(Flashcard)
                .where(*base, Flashcard.due_at <= now)
            )
            or 0
        )
        return total_due, total_cards

    def get_card_owned_with_doc(
        self, card_id: uuid.UUID, user_id: uuid.UUID
    ) -> tuple[Flashcard, str | None, datetime | None] | None:
        stmt = (
            select(Flashcard, Document.title, Document.deleted_at)
            .outerjoin(Document, Flashcard.document_id == Document.id)
            .where(Flashcard.id == card_id, Flashcard.user_id == user_id)
        )
        row = self.db.execute(stmt).first()
        if row is None:
            return None
        return (row[0], row[1], row[2])

    def lock_card_owned_for_update(
        self, card_id: uuid.UUID, user_id: uuid.UUID
    ) -> Flashcard | None:
        stmt = select(Flashcard).where(
            Flashcard.id == card_id, Flashcard.user_id == user_id
        )
        bind = self.db.get_bind()
        if bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update()
        return self.db.scalar(stmt)

    def create_manual_card(
        self,
        *,
        deck_id: uuid.UUID,
        user_id: uuid.UUID,
        front_text: str,
        back_text: str,
        now: datetime,
    ) -> Flashcard:
        card = Flashcard(
            deck_id=deck_id,
            user_id=user_id,
            front_text=front_text,
            back_text=back_text,
            source_type="manual",
            due_at=now,
        )
        self.db.add(card)
        self.db.execute(
            update(FlashcardDeck)
            .where(FlashcardDeck.id == deck_id, FlashcardDeck.user_id == user_id)
            .values(updated_at=now)
            .execution_options(synchronize_session=False)
        )
        self.db.flush()
        return card

    def append_ai_cards_and_mark_ready(
        self,
        *,
        deck: FlashcardDeck,
        cards: list[ValidatedFlashcardDraftRecord],
        now: datetime,
    ) -> None:
        """Persist validated AI cards without overwriting existing cards or SM-2 progress."""
        for idx, item in enumerate(cards):
            self.db.add(
                Flashcard(
                    deck_id=deck.id,
                    user_id=deck.user_id,
                    front_text=item.front_text,
                    back_text=item.back_text,
                    source_type="ai",
                    document_id=item.document_id,
                    source_chunk_id=item.source_chunk_id,
                    page_number=item.page_number,
                    snippet=item.snippet,
                    source_unavailable=False,
                    due_at=now + timedelta(microseconds=idx),
                    created_at=now + timedelta(microseconds=idx),
                    updated_at=now + timedelta(microseconds=idx),
                )
            )
        self.db.execute(
            update(FlashcardDeck)
            .where(FlashcardDeck.id == deck.id)
            .values(
                generation_status="ready",
                generation_failure_code=None,
                updated_at=now,
            )
            .execution_options(synchronize_session=False)
        )
        self.db.flush()

    def mark_generation_failed(
        self, *, deck_id: uuid.UUID, failure_code: str, now: datetime
    ) -> None:
        self.db.execute(
            update(FlashcardDeck)
            .where(FlashcardDeck.id == deck_id)
            .values(
                generation_status="failed",
                generation_failure_code=failure_code,
                updated_at=now,
            )
            .execution_options(synchronize_session=False)
        )
        self.db.flush()

    def delete_card_owned(self, card_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        stmt = (
            delete(Flashcard)
            .where(Flashcard.id == card_id, Flashcard.user_id == user_id)
            .execution_options(synchronize_session=False)
        )
        result = self.db.execute(stmt)
        return isinstance(result, CursorResult) and result.rowcount == 1

    def find_review_by_client_request_id(
        self, card_id: uuid.UUID, user_id: uuid.UUID, client_request_id: str
    ) -> FlashcardReview | None:
        stmt = select(FlashcardReview).where(
            FlashcardReview.card_id == card_id,
            FlashcardReview.user_id == user_id,
            FlashcardReview.client_request_id == client_request_id,
        )
        return self.db.scalar(stmt)

    def list_reviews_for_card(
        self, card_id: uuid.UUID, user_id: uuid.UUID, limit: int = 50
    ) -> list[FlashcardReview]:
        stmt = (
            select(FlashcardReview)
            .where(FlashcardReview.card_id == card_id, FlashcardReview.user_id == user_id)
            .order_by(FlashcardReview.reviewed_at.desc(), FlashcardReview.id.desc())
            .limit(limit)
        )
        return list(self.db.scalars(stmt).all())

    def count_progress_stats(
        self, user_id: uuid.UUID, now: datetime
    ) -> tuple[int, int, int, int, int, int, dict[str, int]]:
        """Compute aggregate progress metrics strictly from persisted database rows."""
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        end_of_today = day_start + timedelta(days=1)
        horizon_7d = now + timedelta(days=7)
        activity_start = day_start - timedelta(days=6)

        total_decks = int(
            self.db.scalar(
                select(func.count())
                .select_from(FlashcardDeck)
                .where(FlashcardDeck.user_id == user_id)
            )
            or 0
        )
        total_cards = int(
            self.db.scalar(
                select(func.count())
                .select_from(Flashcard)
                .where(Flashcard.user_id == user_id)
            )
            or 0
        )
        due_today = int(
            self.db.scalar(
                select(func.count())
                .select_from(Flashcard)
                .where(Flashcard.user_id == user_id, Flashcard.due_at <= end_of_today)
            )
            or 0
        )
        upcoming_7_days = int(
            self.db.scalar(
                select(func.count())
                .select_from(Flashcard)
                .where(
                    Flashcard.user_id == user_id,
                    Flashcard.due_at > end_of_today,
                    Flashcard.due_at <= horizon_7d,
                )
            )
            or 0
        )
        total_reviews = int(
            self.db.scalar(
                select(func.count())
                .select_from(FlashcardReview)
                .where(FlashcardReview.user_id == user_id)
            )
            or 0
        )
        reviewed_today = int(
            self.db.scalar(
                select(func.count())
                .select_from(FlashcardReview)
                .where(
                    FlashcardReview.user_id == user_id,
                    FlashcardReview.reviewed_at >= day_start,
                )
            )
            or 0
        )

        recent_timestamps = list(
            self.db.scalars(
                select(FlashcardReview.reviewed_at).where(
                    FlashcardReview.user_id == user_id,
                    FlashcardReview.reviewed_at >= activity_start,
                )
            ).all()
        )
        counts_by_day: dict[str, int] = {}
        for ts in recent_timestamps:
            utc_ts = ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)
            key = utc_ts.strftime("%Y-%m-%d")
            counts_by_day[key] = counts_by_day.get(key, 0) + 1

        return (
            total_decks,
            total_cards,
            due_today,
            reviewed_today,
            total_reviews,
            upcoming_7_days,
            counts_by_day,
        )
