"""Tests for ORM schema, composite ownership integrity, and Alembic migrations."""

import uuid
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from alembic import command
from app.db.base import Base
from app.models import (
    Conversation,
    ConversationDocument,
    Document,
    Flashcard,
    FlashcardDeck,
    FlashcardDeckDocument,
    FlashcardReview,
    Quiz,
    QuizAttempt,
    QuizAttemptAnswer,
    QuizDocument,
    QuizQuestion,
    User,
)

EXPECTED_TABLES = {
    "users",
    "refresh_tokens",
    "documents",
    "document_chunks",
    "jobs",
    "conversations",
    "conversation_documents",
    "messages",
    "message_citations",
    "quizzes",
    "quiz_documents",
    "quiz_questions",
    "quiz_question_sources",
    "quiz_attempts",
    "quiz_attempt_answers",
    "flashcard_decks",
    "flashcard_deck_documents",
    "flashcards",
    "flashcard_reviews",
    "usage_events",
    "rate_limits",
}


def test_all_expected_tables_registered() -> None:
    assert EXPECTED_TABLES.issubset(set(Base.metadata.tables.keys()))


def test_alembic_upgrade_and_downgrade_offline_and_sqlite(tmp_path: Path) -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    alembic_ini = backend_dir / "alembic.ini"
    db_path = tmp_path / "alembic_test.db"
    db_url = f"sqlite:///{db_path.as_posix()}"

    cfg = Config(str(alembic_ini))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(cfg, "head")
    engine = create_engine(db_url)
    tables_after_upgrade = set(inspect(engine).get_table_names())
    assert EXPECTED_TABLES.issubset(tables_after_upgrade)
    with engine.connect() as conn:
        mc = MigrationContext.configure(conn)
        assert compare_metadata(mc, Base.metadata) == []
    engine.dispose()

    command.downgrade(cfg, "base")
    engine = create_engine(db_url)
    tables_after_downgrade = set(inspect(engine).get_table_names())
    assert EXPECTED_TABLES.isdisjoint(tables_after_downgrade)
    engine.dispose()


def test_database_rejects_cross_user_conversation_document_link(
    db_session: Session,
) -> None:
    user_a = User(email="a@example.edu", password_hash="hash-a")
    user_b = User(email="b@example.edu", password_hash="hash-b")
    db_session.add_all([user_a, user_b])
    db_session.flush()

    doc_b = Document(
        user_id=user_b.id,
        title="User B Notes",
        original_filename="notes.pdf",
        storage_key=f"docs/{uuid.uuid4()}.pdf",
        size_bytes=1024,
        sha256="0" * 64,
        status="ready",
    )
    conv_a = Conversation(user_id=user_a.id, title="User A Chat")
    db_session.add_all([doc_b, conv_a])
    db_session.flush()

    cross_user_link = ConversationDocument(
        conversation_id=conv_a.id,
        document_id=doc_b.id,
        user_id=user_a.id,
    )
    db_session.add(cross_user_link)

    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()



def test_database_rejects_cross_user_quiz_document_link(
    db_session: Session,
) -> None:
    user_a = User(email="quiz-a@example.edu", password_hash="hash-a")
    user_b = User(email="quiz-b@example.edu", password_hash="hash-b")
    db_session.add_all([user_a, user_b])
    db_session.flush()

    doc_b = Document(
        user_id=user_b.id,
        title="User B Quiz Source",
        original_filename="source.pdf",
        storage_key=f"docs/{uuid.uuid4()}.pdf",
        size_bytes=2048,
        sha256="1" * 64,
        status="ready",
    )
    quiz_a = Quiz(
        user_id=user_a.id,
        title="User A Quiz",
        difficulty="easy",
        question_count=5,
        status="ready",
    )
    db_session.add_all([doc_b, quiz_a])
    db_session.flush()

    cross_user_quiz_doc = QuizDocument(
        quiz_id=quiz_a.id,
        document_id=doc_b.id,
        user_id=user_a.id,
    )
    db_session.add(cross_user_quiz_doc)

    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()



def test_database_rejects_cross_user_quiz_attempt(
    db_session: Session,
) -> None:
    owner = User(email="owner@example.edu", password_hash="hash-owner")
    other_user = User(email="other@example.edu", password_hash="hash-other")
    db_session.add_all([owner, other_user])
    db_session.flush()

    owners_quiz = Quiz(
        user_id=owner.id,
        title="Owner Quiz",
        difficulty="medium",
        question_count=3,
        status="ready",
    )
    db_session.add(owners_quiz)
    db_session.flush()

    cross_user_attempt = QuizAttempt(
        quiz_id=owners_quiz.id,
        user_id=other_user.id,
        score=0,
        total=3,
    )
    db_session.add(cross_user_attempt)

    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()



def test_database_rejects_quiz_attempt_answer_for_different_quiz(
    db_session: Session,
) -> None:
    user = User(email="student@example.edu", password_hash="hash")
    db_session.add(user)
    db_session.flush()

    quiz_1 = Quiz(
        user_id=user.id,
        title="Quiz 1",
        difficulty="easy",
        question_count=1,
        status="ready",
    )
    quiz_2 = Quiz(
        user_id=user.id,
        title="Quiz 2",
        difficulty="medium",
        question_count=1,
        status="ready",
    )
    db_session.add_all([quiz_1, quiz_2])
    db_session.flush()

    q_from_quiz_2 = QuizQuestion(
        quiz_id=quiz_2.id,
        ordinal=1,
        prompt="What is 2+2?",
        options=["1", "2", "3", "4"],
        correct_index=3,
        explanation="Basic arithmetic.",
    )
    attempt_on_quiz_1 = QuizAttempt(
        quiz_id=quiz_1.id,
        user_id=user.id,
        score=0,
        total=1,
    )
    db_session.add_all([q_from_quiz_2, attempt_on_quiz_1])
    db_session.flush()

    mismatched_answer = QuizAttemptAnswer(
        attempt_id=attempt_on_quiz_1.id,
        question_id=q_from_quiz_2.id,
        quiz_id=quiz_1.id,
        selected_index=3,
        is_correct=True,
    )
    db_session.add(mismatched_answer)

    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_database_rejects_cross_user_flashcard_deck_document_and_card_links(
    db_session: Session,
) -> None:
    owner = User(email="fc-owner@example.edu", password_hash="hash")
    other_user = User(email="fc-other@example.edu", password_hash="hash")
    db_session.add_all([owner, other_user])
    db_session.flush()

    other_doc = Document(
        user_id=other_user.id,
        title="Other Study Guide",
        original_filename="other.pdf",
        storage_key=f"{other_user.id}/other.pdf",
        size_bytes=2048,
        sha256="2" * 64,
        status="ready",
    )
    owners_deck = FlashcardDeck(
        user_id=owner.id,
        title="Owner Deck",
        generation_status="idle",
    )
    db_session.add_all([other_doc, owners_deck])
    db_session.flush()

    cross_user_link = FlashcardDeckDocument(
        deck_id=owners_deck.id,
        document_id=other_doc.id,
        user_id=owner.id,
    )
    db_session.add(cross_user_link)

    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_database_rejects_cross_user_flashcard_card_and_review_links(
    db_session: Session,
) -> None:
    owner = User(email="fc-card-owner@example.edu", password_hash="hash")
    other_user = User(email="fc-card-other@example.edu", password_hash="hash")
    db_session.add_all([owner, other_user])
    db_session.flush()

    owners_deck = FlashcardDeck(
        user_id=owner.id,
        title="Owner Deck",
        generation_status="idle",
    )
    db_session.add(owners_deck)
    db_session.commit()

    cross_user_card = Flashcard(
        deck_id=owners_deck.id,
        user_id=other_user.id,
        front_text="Cross-user Q?",
        back_text="Cross-user A",
    )
    db_session.add(cross_user_card)

    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    owners_card = Flashcard(
        deck_id=owners_deck.id,
        user_id=owner.id,
        front_text="Valid Q?",
        back_text="Valid A",
    )
    db_session.add(owners_card)
    db_session.commit()

    cross_user_review = FlashcardReview(
        card_id=owners_card.id,
        deck_id=owners_deck.id,
        user_id=other_user.id,
        rating="good",
        previous_interval_days=0,
        new_interval_days=1,
        previous_ease_factor=2.5,
        new_ease_factor=2.5,
        previous_repetitions=0,
        new_repetitions=1,
        next_due_at=owners_card.due_at,
    )
    db_session.add(cross_user_review)

    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

