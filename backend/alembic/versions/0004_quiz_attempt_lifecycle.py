"""Add attempt lifecycle columns (status, started_at, nullable submitted_at) and quiz indexes.

Revision ID: 0004_quiz_attempt_lifecycle
Revises: 0003_conversation_indexes
Create Date: 2026-12-29 22:55:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0004_quiz_attempt_lifecycle"
down_revision: str | Sequence[str] | None = "0003_conversation_indexes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("quiz_attempts") as batch_op:
        batch_op.add_column(
            sa.Column(
                "status",
                sa.String(length=16),
                nullable=False,
                server_default="submitted",
            )
        )
        batch_op.add_column(
            sa.Column(
                "started_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            )
        )
        batch_op.alter_column(
            "submitted_at",
            existing_type=sa.DateTime(timezone=True),
            nullable=True,
        )

    op.create_index(
        "ix_quizzes_user_created",
        "quizzes",
        ["user_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_quiz_attempts_quiz_user_submitted",
        "quiz_attempts",
        ["quiz_id", "user_id", "submitted_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_quiz_attempts_quiz_user_submitted", table_name="quiz_attempts")
    op.drop_index("ix_quizzes_user_created", table_name="quizzes")

    with op.batch_alter_table("quiz_attempts") as batch_op:
        batch_op.alter_column(
            "submitted_at",
            existing_type=sa.DateTime(timezone=True),
            nullable=False,
        )
        batch_op.drop_column("started_at")
        batch_op.drop_column("status")
