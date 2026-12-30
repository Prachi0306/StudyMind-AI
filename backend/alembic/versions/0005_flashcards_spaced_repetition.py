"""Add flashcard decks, cards, SM-2 reviews, and durable flashcard job link.

Revision ID: 0005_flashcards_spaced_repetition
Revises: 0004_quiz_attempt_lifecycle
Create Date: 2026-12-30 09:58:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0005_flashcards_spaced_repetition"
down_revision: str | Sequence[str] | None = "0004_quiz_attempt_lifecycle"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "flashcard_decks",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("generation_status", sa.String(length=32), nullable=False),
        sa.Column("generation_failure_code", sa.String(length=64), nullable=True),
        sa.Column("requested_card_count", sa.Integer(), nullable=False),
        sa.Column("client_request_id", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_flashcard_decks_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_flashcard_decks"),
        sa.UniqueConstraint("id", "user_id", name="uq_flashcard_decks_id_user_id"),
        sa.UniqueConstraint(
            "user_id",
            "client_request_id",
            name="uq_flashcard_decks_user_client_req",
        ),
    )
    op.create_index(
        "ix_flashcard_decks_user_id", "flashcard_decks", ["user_id"], unique=False
    )
    op.create_index(
        "ix_flashcard_decks_user_updated",
        "flashcard_decks",
        ["user_id", "updated_at"],
        unique=False,
    )

    op.create_table(
        "flashcard_deck_documents",
        sa.Column("deck_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("document_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["deck_id", "user_id"],
            ["flashcard_decks.id", "flashcard_decks.user_id"],
            name="fk_flashcard_deck_docs_deck_owner",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["document_id", "user_id"],
            ["documents.id", "documents.user_id"],
            name="fk_flashcard_deck_docs_document_owner",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "deck_id", "document_id", name="pk_flashcard_deck_documents"
        ),
    )
    op.create_index(
        "ix_flashcard_deck_documents_user_id",
        "flashcard_deck_documents",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "flashcards",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("deck_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("front_text", sa.Text(), nullable=False),
        sa.Column("back_text", sa.Text(), nullable=False),
        sa.Column("source_type", sa.String(length=16), nullable=False),
        sa.Column("document_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("source_chunk_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.Column("snippet", sa.Text(), nullable=True),
        sa.Column("source_unavailable", sa.Boolean(), nullable=False),
        sa.Column("ease_factor", sa.Float(), nullable=False),
        sa.Column("interval_days", sa.Integer(), nullable=False),
        sa.Column("repetitions", sa.Integer(), nullable=False),
        sa.Column("lapses", sa.Integer(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["deck_id", "user_id"],
            ["flashcard_decks.id", "flashcard_decks.user_id"],
            name="fk_flashcards_deck_owner",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name="fk_flashcards_document_id_documents",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["source_chunk_id"],
            ["document_chunks.id"],
            name="fk_flashcards_source_chunk_id_document_chunks",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_flashcards_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_flashcards"),
        sa.UniqueConstraint("id", "user_id", name="uq_flashcards_id_user_id"),
    )
    op.create_index("ix_flashcards_deck_id", "flashcards", ["deck_id"], unique=False)
    op.create_index("ix_flashcards_user_id", "flashcards", ["user_id"], unique=False)
    op.create_index("ix_flashcards_user_due", "flashcards", ["user_id", "due_at"], unique=False)
    op.create_index(
        "ix_flashcards_deck_created", "flashcards", ["deck_id", "created_at"], unique=False
    )

    op.create_table(
        "flashcard_reviews",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("card_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("deck_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("rating", sa.String(length=16), nullable=False),
        sa.Column("client_request_id", sa.String(length=64), nullable=True),
        sa.Column("previous_interval_days", sa.Integer(), nullable=False),
        sa.Column("new_interval_days", sa.Integer(), nullable=False),
        sa.Column("previous_ease_factor", sa.Float(), nullable=False),
        sa.Column("new_ease_factor", sa.Float(), nullable=False),
        sa.Column("previous_repetitions", sa.Integer(), nullable=False),
        sa.Column("new_repetitions", sa.Integer(), nullable=False),
        sa.Column("next_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["card_id", "user_id"],
            ["flashcards.id", "flashcards.user_id"],
            name="fk_flashcard_reviews_card_owner",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["deck_id"],
            ["flashcard_decks.id"],
            name="fk_flashcard_reviews_deck_id_flashcard_decks",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_flashcard_reviews"),
        sa.UniqueConstraint(
            "card_id",
            "user_id",
            "client_request_id",
            name="uq_flashcard_reviews_card_user_client_req",
        ),
    )
    op.create_index(
        "ix_flashcard_reviews_card_id", "flashcard_reviews", ["card_id"], unique=False
    )
    op.create_index(
        "ix_flashcard_reviews_deck_id", "flashcard_reviews", ["deck_id"], unique=False
    )
    op.create_index(
        "ix_flashcard_reviews_user_id", "flashcard_reviews", ["user_id"], unique=False
    )
    op.create_index(
        "ix_flashcard_reviews_user_reviewed",
        "flashcard_reviews",
        ["user_id", "reviewed_at"],
        unique=False,
    )

    with op.batch_alter_table("jobs") as batch_op:
        batch_op.add_column(sa.Column("deck_id", sa.Uuid(as_uuid=True), nullable=True))
        batch_op.create_foreign_key(
            "fk_jobs_deck_id_flashcard_decks",
            "flashcard_decks",
            ["deck_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch_op.create_index("ix_jobs_deck_id", ["deck_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("jobs") as batch_op:
        batch_op.drop_index("ix_jobs_deck_id")
        batch_op.drop_constraint("fk_jobs_deck_id_flashcard_decks", type_="foreignkey")
        batch_op.drop_column("deck_id")

    op.drop_index("ix_flashcard_reviews_user_reviewed", table_name="flashcard_reviews")
    op.drop_index("ix_flashcard_reviews_user_id", table_name="flashcard_reviews")
    op.drop_index("ix_flashcard_reviews_deck_id", table_name="flashcard_reviews")
    op.drop_index("ix_flashcard_reviews_card_id", table_name="flashcard_reviews")
    op.drop_table("flashcard_reviews")

    op.drop_index("ix_flashcards_deck_created", table_name="flashcards")
    op.drop_index("ix_flashcards_user_due", table_name="flashcards")
    op.drop_index("ix_flashcards_user_id", table_name="flashcards")
    op.drop_index("ix_flashcards_deck_id", table_name="flashcards")
    op.drop_table("flashcards")

    op.drop_index("ix_flashcard_deck_documents_user_id", table_name="flashcard_deck_documents")
    op.drop_table("flashcard_deck_documents")

    op.drop_index("ix_flashcard_decks_user_updated", table_name="flashcard_decks")
    op.drop_index("ix_flashcard_decks_user_id", table_name="flashcard_decks")
    op.drop_table("flashcard_decks")
