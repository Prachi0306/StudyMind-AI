"""Quiz, question, source citation, attempt, and answer ORM models (activated in M8)."""

import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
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


class Quiz(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Generated MCQ quiz bound to one or more owned documents."""

    __tablename__ = "quizzes"
    __table_args__ = (
        UniqueConstraint("id", "user_id", name="uq_quizzes_id_user_id"),
        UniqueConstraint("user_id", "client_request_id", name="uq_quizzes_user_client_req"),
        Index("ix_quizzes_user_created", "user_id", "created_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    difficulty: Mapped[str] = mapped_column(String(16), nullable=False)
    question_count: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="generating")
    failure_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    client_request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class QuizDocument(Base):
    """Composite-ownership join table ensuring quiz and documents share the same owner."""

    __tablename__ = "quiz_documents"
    __table_args__ = (
        ForeignKeyConstraint(
            ["quiz_id", "user_id"],
            ["quizzes.id", "quizzes.user_id"],
            ondelete="CASCADE",
            name="fk_quiz_docs_quiz_owner",
        ),
        ForeignKeyConstraint(
            ["document_id", "user_id"],
            ["documents.id", "documents.user_id"],
            ondelete="CASCADE",
            name="fk_quiz_docs_document_owner",
        ),
    )

    quiz_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    document_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class QuizQuestion(Base, UUIDPrimaryKeyMixin):
    """Single MCQ question within a quiz."""

    __tablename__ = "quiz_questions"
    __table_args__ = (
        UniqueConstraint("id", "quiz_id", name="uq_quiz_questions_id_quiz_id"),
        UniqueConstraint("quiz_id", "ordinal", name="uq_quiz_questions_quiz_ordinal"),
    )

    quiz_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("quizzes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    options: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    correct_index: Mapped[int] = mapped_column(Integer, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)


class QuizQuestionSource(Base, UUIDPrimaryKeyMixin):
    """Page-level source citation supporting a quiz question."""

    __tablename__ = "quiz_question_sources"

    question_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("quiz_questions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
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
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    snippet: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_unavailable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class QuizAttempt(Base, UUIDPrimaryKeyMixin):
    """Immutable scored quiz submission."""

    __tablename__ = "quiz_attempts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["quiz_id", "user_id"],
            ["quizzes.id", "quizzes.user_id"],
            ondelete="CASCADE",
            name="fk_quiz_attempts_quiz_owner",
        ),
        UniqueConstraint("id", "quiz_id", name="uq_quiz_attempts_id_quiz_id"),
        UniqueConstraint(
            "quiz_id",
            "user_id",
            "client_request_id",
            name="uq_quiz_attempts_client_req",
        ),
        Index("ix_quiz_attempts_quiz_user_submitted", "quiz_id", "user_id", "submitted_at"),
    )

    quiz_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="in_progress")
    score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total: Mapped[int] = mapped_column(Integer, nullable=False)
    client_request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class QuizAttemptAnswer(Base):
    """Submitted answer constrained to a question belonging to the same quiz as the attempt."""

    __tablename__ = "quiz_attempt_answers"
    __table_args__ = (
        ForeignKeyConstraint(
            ["attempt_id", "quiz_id"],
            ["quiz_attempts.id", "quiz_attempts.quiz_id"],
            ondelete="CASCADE",
            name="fk_attempt_answers_attempt_quiz",
        ),
        ForeignKeyConstraint(
            ["question_id", "quiz_id"],
            ["quiz_questions.id", "quiz_questions.quiz_id"],
            ondelete="CASCADE",
            name="fk_attempt_answers_question_quiz",
        ),
    )

    attempt_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    question_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    quiz_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    selected_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_correct: Mapped[bool] = mapped_column(Boolean, nullable=False)
