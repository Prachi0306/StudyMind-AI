"""Add composite indexes for conversation history listing and message ordering.

Revision ID: 0003_conversation_indexes
Revises: 0002_document_and_job_indexes
Create Date: 2026-12-29 22:30:00
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0003_conversation_indexes"
down_revision: str | Sequence[str] | None = "0002_document_and_job_indexes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_conversations_user_updated",
        "conversations",
        ["user_id", "updated_at"],
        unique=False,
    )
    op.create_index(
        "ix_messages_conv_created",
        "messages",
        ["conversation_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_messages_conv_created", table_name="messages")
    op.drop_index("ix_conversations_user_updated", table_name="conversations")
