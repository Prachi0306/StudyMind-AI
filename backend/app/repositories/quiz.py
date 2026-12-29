"""User-scoped quiz, question, source citation, and attempt repository."""

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.engine import CursorResult

from app.models.document import Document
from app.models.quiz import (
    Quiz,
    QuizAttempt,
    QuizAttemptAnswer,
    QuizDocument,
    QuizQuestion,
    QuizQuestionSource,
)
from app.repositories.base import BaseRepository


@dataclass(frozen=True, slots=True)
class ValidatedQuizSourceRecord:
    """Server-verified citation record to persist on a quiz question."""

    document_id: uuid.UUID
    source_chunk_id: uuid.UUID
    page_number: int
    snippet: str


@dataclass(frozen=True, slots=True)
class ValidatedQuizQuestionRecord:
    """Server-validated MCQ question draft paired with verified PostgreSQL sources."""

    ordinal: int
    prompt: str
    options: list[str]
    correct_index: int
    explanation: str
    sources: list[ValidatedQuizSourceRecord]


class QuizRepository(BaseRepository):
    """Persistence for quizzes, questions, citations, and immutable attempts."""

    def get_owned(self, quiz_id: uuid.UUID, user_id: uuid.UUID) -> Quiz | None:
        stmt = select(Quiz).where(Quiz.id == quiz_id, Quiz.user_id == user_id)
        return self.db.scalar(stmt)

    def get_by_id_for_worker(self, quiz_id: uuid.UUID) -> Quiz | None:
        return self.db.get(Quiz, quiz_id)

    def find_by_client_request_id(
        self, user_id: uuid.UUID, client_request_id: str
    ) -> Quiz | None:
        stmt = select(Quiz).where(
            Quiz.user_id == user_id, Quiz.client_request_id == client_request_id
        )
        return self.db.scalar(stmt)

    def create_with_documents(
        self,
        *,
        user_id: uuid.UUID,
        title: str,
        difficulty: str,
        question_count: int,
        document_ids: list[uuid.UUID],
        client_request_id: str | None,
    ) -> Quiz:
        quiz = Quiz(
            user_id=user_id,
            title=title,
            difficulty=difficulty,
            question_count=question_count,
            status="generating",
            client_request_id=client_request_id,
        )
        self.db.add(quiz)
        self.db.flush()

        for doc_id in document_ids:
            self.db.add(
                QuizDocument(
                    quiz_id=quiz.id,
                    document_id=doc_id,
                    user_id=user_id,
                )
            )
        self.db.flush()
        return quiz

    def get_attached_documents(
        self, quiz_id: uuid.UUID, user_id: uuid.UUID
    ) -> list[Document]:
        stmt = (
            select(Document)
            .join(
                QuizDocument,
                (QuizDocument.document_id == Document.id)
                & (QuizDocument.user_id == Document.user_id),
            )
            .where(QuizDocument.quiz_id == quiz_id, QuizDocument.user_id == user_id)
            .order_by(QuizDocument.created_at.asc(), Document.title.asc())
        )
        return list(self.db.scalars(stmt).all())

    def replace_questions_and_mark_ready(
        self,
        *,
        quiz: Quiz,
        questions: list[ValidatedQuizQuestionRecord],
        now: datetime,
    ) -> None:
        """Persist validated questions and sources idempotently, then mark quiz Ready."""
        self.db.execute(
            delete(QuizQuestion)
            .where(QuizQuestion.quiz_id == quiz.id)
            .execution_options(synchronize_session=False)
        )
        for item in questions:
            question_row = QuizQuestion(
                quiz_id=quiz.id,
                ordinal=item.ordinal,
                prompt=item.prompt,
                options=item.options,
                correct_index=item.correct_index,
                explanation=item.explanation,
            )
            self.db.add(question_row)
            self.db.flush()

            for src in item.sources:
                self.db.add(
                    QuizQuestionSource(
                        question_id=question_row.id,
                        document_id=src.document_id,
                        source_chunk_id=src.source_chunk_id,
                        page_number=src.page_number,
                        snippet=src.snippet,
                        source_unavailable=False,
                    )
                )

        self.db.execute(
            update(Quiz)
            .where(Quiz.id == quiz.id)
            .values(
                status="ready",
                failure_code=None,
                question_count=len(questions),
                updated_at=now,
            )
            .execution_options(synchronize_session=False)
        )
        self.db.flush()

    def mark_failed(
        self, *, quiz_id: uuid.UUID, failure_code: str, now: datetime
    ) -> None:
        self.db.execute(
            update(Quiz)
            .where(Quiz.id == quiz_id)
            .values(status="failed", failure_code=failure_code, updated_at=now)
            .execution_options(synchronize_session=False)
        )
        self.db.flush()

    def list_by_user(
        self,
        user_id: uuid.UUID,
        *,
        difficulty: str | None = None,
        status: str | None = None,
        limit: int = 30,
        offset: int = 0,
    ) -> tuple[list[Quiz], int]:
        filters = [Quiz.user_id == user_id]
        if difficulty:
            filters.append(Quiz.difficulty == difficulty)
        if status:
            filters.append(Quiz.status == status)

        total = int(self.db.scalar(select(func.count()).select_from(Quiz).where(*filters)) or 0)
        items = list(
            self.db.scalars(
                select(Quiz)
                .where(*filters)
                .order_by(Quiz.created_at.desc(), Quiz.id.desc())
                .limit(limit)
                .offset(offset)
            ).all()
        )
        return items, total

    def list_questions(self, quiz_id: uuid.UUID) -> list[QuizQuestion]:
        stmt = (
            select(QuizQuestion)
            .where(QuizQuestion.quiz_id == quiz_id)
            .order_by(QuizQuestion.ordinal.asc(), QuizQuestion.id.asc())
        )
        return list(self.db.scalars(stmt).all())

    def list_sources_for_questions(
        self, question_ids: list[uuid.UUID]
    ) -> list[tuple[QuizQuestionSource, str | None, datetime | None]]:
        if not question_ids:
            return []
        stmt = (
            select(QuizQuestionSource, Document.title, Document.deleted_at)
            .outerjoin(Document, QuizQuestionSource.document_id == Document.id)
            .where(QuizQuestionSource.question_id.in_(question_ids))
            .order_by(QuizQuestionSource.question_id.asc(), QuizQuestionSource.id.asc())
        )
        rows = self.db.execute(stmt).all()
        return [(row[0], row[1], row[2]) for row in rows]

    def list_attempts_for_quiz(
        self, quiz_id: uuid.UUID, user_id: uuid.UUID
    ) -> list[QuizAttempt]:
        stmt = (
            select(QuizAttempt)
            .where(QuizAttempt.quiz_id == quiz_id, QuizAttempt.user_id == user_id)
            .order_by(QuizAttempt.started_at.desc(), QuizAttempt.id.desc())
        )
        return list(self.db.scalars(stmt).all())

    def create_attempt(
        self,
        *,
        quiz_id: uuid.UUID,
        user_id: uuid.UUID,
        total: int,
        status: str = "in_progress",
        score: int = 0,
        client_request_id: str | None = None,
        submitted_at: datetime | None = None,
    ) -> QuizAttempt:
        attempt = QuizAttempt(
            quiz_id=quiz_id,
            user_id=user_id,
            status=status,
            score=score,
            total=total,
            client_request_id=client_request_id,
            submitted_at=submitted_at,
        )
        self.db.add(attempt)
        self.db.flush()
        return attempt

    def get_attempt_owned(
        self, attempt_id: uuid.UUID, user_id: uuid.UUID
    ) -> QuizAttempt | None:
        stmt = select(QuizAttempt).where(
            QuizAttempt.id == attempt_id, QuizAttempt.user_id == user_id
        )
        return self.db.scalar(stmt)

    def lock_attempt_owned_for_update(
        self, attempt_id: uuid.UUID, user_id: uuid.UUID
    ) -> QuizAttempt | None:
        stmt = select(QuizAttempt).where(
            QuizAttempt.id == attempt_id, QuizAttempt.user_id == user_id
        )
        bind = self.db.get_bind()
        if bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update()
        return self.db.scalar(stmt)

    def find_attempt_by_client_request_id(
        self, quiz_id: uuid.UUID, user_id: uuid.UUID, client_request_id: str
    ) -> QuizAttempt | None:
        stmt = select(QuizAttempt).where(
            QuizAttempt.quiz_id == quiz_id,
            QuizAttempt.user_id == user_id,
            QuizAttempt.client_request_id == client_request_id,
        )
        return self.db.scalar(stmt)

    def save_attempt_answers_and_finalize(
        self,
        *,
        attempt: QuizAttempt,
        answer_rows: list[QuizAttemptAnswer],
        score: int,
        total: int,
        client_request_id: str | None,
        submitted_at: datetime,
    ) -> bool:
        """Atomically persist scored answers and transition in_progress -> submitted."""
        stmt = (
            update(QuizAttempt)
            .where(QuizAttempt.id == attempt.id, QuizAttempt.status == "in_progress")
            .values(
                status="submitted",
                score=score,
                total=total,
                client_request_id=client_request_id,
                submitted_at=submitted_at,
            )
            .execution_options(synchronize_session=False)
        )
        result = self.db.execute(stmt)
        if not isinstance(result, CursorResult) or result.rowcount != 1:
            return False

        for row in answer_rows:
            self.db.add(row)
        self.db.flush()
        return True

    def save_direct_attempt_answers(self, answer_rows: list[QuizAttemptAnswer]) -> None:
        for row in answer_rows:
            self.db.add(row)
        self.db.flush()

    def list_answers_for_attempt(self, attempt_id: uuid.UUID) -> list[QuizAttemptAnswer]:
        stmt = select(QuizAttemptAnswer).where(QuizAttemptAnswer.attempt_id == attempt_id)
        return list(self.db.scalars(stmt).all())

    def delete_owned(self, quiz_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        stmt = (
            delete(Quiz)
            .where(Quiz.id == quiz_id, Quiz.user_id == user_id)
            .execution_options(synchronize_session=False)
        )
        result = self.db.execute(stmt)
        return isinstance(result, CursorResult) and result.rowcount == 1
