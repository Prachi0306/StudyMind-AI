"""Add composite indexes for active document listing and job concurrency checks.

Revision ID: 0002_document_and_job_indexes
Revises: 0001_initial_schema
Create Date: 2026-12-29 21:15:00
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0002_document_and_job_indexes"
down_revision: str | Sequence[str] | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_documents_user_deleted_created",
        "documents",
        ["user_id", "deleted_at", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_jobs_type_status",
        "jobs",
        ["type", "status"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_jobs_type_status", table_name="jobs")
    op.drop_index("ix_documents_user_deleted_created", table_name="documents")
