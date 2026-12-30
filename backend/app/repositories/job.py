"""Durable PostgreSQL-backed background job repository with lease locking."""

import threading
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, or_, select, text, update
from sqlalchemy.engine import CursorResult

from app.models.job import Job
from app.repositories.base import BaseRepository

_PROCESS_CLAIM_LOCK = threading.Lock()
_PG_CLAIM_ADVISORY_LOCK_KEY = 83920141


class JobRepository(BaseRepository):
    """Transactional claiming, leasing, heartbeating, and recovery of durable jobs."""

    def enqueue(
        self,
        *,
        job_type: str,
        user_id: uuid.UUID | None,
        document_id: uuid.UUID | None = None,
        quiz_id: uuid.UUID | None = None,
        deck_id: uuid.UUID | None = None,
        max_attempts: int = 3,
    ) -> Job:
        job = Job(
            type=job_type,
            user_id=user_id,
            document_id=document_id,
            quiz_id=quiz_id,
            deck_id=deck_id,
            status="queued",
            attempts=0,
            max_attempts=max_attempts,
            run_after=datetime.now(UTC),
        )
        self.db.add(job)
        self.db.flush()
        return job

    def cancel_active_document_jobs(self, document_id: uuid.UUID) -> int:
        """Invalidate queued or running ingest/reindex jobs when a document is deleted."""
        stmt = (
            update(Job)
            .where(
                Job.document_id == document_id,
                Job.type.in_(["ingest", "reindex"]),
                Job.status.in_(["queued", "running"]),
            )
            .values(
                status="cancelled",
                lease_token=None,
                lease_expires_at=None,
                updated_at=datetime.now(UTC),
            )
        )
        result = self.db.execute(stmt.execution_options(synchronize_session=False))
        if isinstance(result, CursorResult):
            return int(result.rowcount or 0)
        return 0

    def has_active_document_job(
        self,
        document_id: uuid.UUID,
        *,
        job_types: tuple[str, ...] = ("ingest", "reindex"),
    ) -> bool:
        """Return True if an active queued/running job exists for the given document."""
        stmt = (
            select(Job.id)
            .where(
                Job.document_id == document_id,
                Job.type.in_(job_types),
                Job.status.in_(["queued", "running"]),
            )
            .limit(1)
        )
        return self.db.scalar(stmt) is not None

    def has_pending_work(self) -> bool:
        """Return True if any immediately claimable or delayed queued job exists."""
        now = datetime.now(UTC)
        ingest_busy = self._has_active_ingest_lease(now)
        filters = [
            and_(Job.status == "queued", *([Job.type != "ingest"] if ingest_busy else [])),
            and_(Job.status == "running", Job.lease_expires_at <= now),
        ]
        stmt = select(Job.id).where(or_(*filters)).limit(1)
        if self.db.scalar(stmt) is not None:
            return True
        if ingest_busy:
            # Sleep until active ingest lease expires (or wake early on notify())
            queued_ingest = select(Job.id).where(
                Job.status == "queued", Job.type == "ingest"
            ).limit(1)
            return self.db.scalar(queued_ingest) is not None
        return False

    def next_scheduled_delay_seconds(self) -> float | None:
        """Return seconds until the next job can actually be claimed."""
        now = datetime.now(UTC)
        if (
            self.db.scalar(
                select(Job.id)
                .where(Job.status == "running", Job.lease_expires_at <= now)
                .limit(1)
            )
            is not None
        ):
            return 0.0

        ingest_busy = self._has_active_ingest_lease(now)
        non_ingest_filter = [Job.status == "queued"]
        if ingest_busy:
            non_ingest_filter.append(Job.type != "ingest")

        candidates: list[float] = []
        next_run = self.db.scalar(
            select(Job.run_after)
            .where(*non_ingest_filter)
            .order_by(Job.run_after.asc())
            .limit(1)
        )
        if next_run is not None:
            normalized = next_run.replace(tzinfo=UTC) if next_run.tzinfo is None else next_run
            candidates.append(max(0.0, (normalized - now).total_seconds()))

        if ingest_busy:
            has_queued_ingest = (
                self.db.scalar(
                    select(Job.id)
                    .where(Job.status == "queued", Job.type == "ingest")
                    .limit(1)
                )
                is not None
            )
            if has_queued_ingest:
                active_lease_end = self.db.scalar(
                    select(Job.lease_expires_at)
                    .where(
                        Job.type == "ingest",
                        Job.status == "running",
                        Job.lease_expires_at > now,
                    )
                    .order_by(Job.lease_expires_at.asc())
                    .limit(1)
                )
                if active_lease_end is not None:
                    normalized_end = (
                        active_lease_end.replace(tzinfo=UTC)
                        if active_lease_end.tzinfo is None
                        else active_lease_end
                    )
                    candidates.append(max(0.5, (normalized_end - now).total_seconds()))

        return min(candidates) if candidates else None

    def _has_active_ingest_lease(self, now: datetime) -> bool:
        stmt = (
            select(Job.id)
            .where(
                Job.type == "ingest",
                Job.status == "running",
                Job.lease_expires_at > now,
            )
            .limit(1)
        )
        return self.db.scalar(stmt) is not None

    def claim_next_job(self, *, lease_seconds: int) -> Job | None:
        """Claim the next runnable job or expired-lease job atomically.

        Uses a PostgreSQL transaction advisory lock (plus FOR UPDATE SKIP LOCKED)
        so two concurrent workers cannot both pass the global ingest concurrency
        check and simultaneously claim separate ingest jobs.
        """
        bind = self.db.get_bind()
        if bind.dialect.name == "postgresql":
            return self._claim_next_job_locked(
                lease_seconds=lease_seconds, is_postgres=True
            )
        with _PROCESS_CLAIM_LOCK:
            return self._claim_next_job_locked(
                lease_seconds=lease_seconds, is_postgres=False
            )

    def _claim_next_job_locked(self, *, lease_seconds: int, is_postgres: bool) -> Job | None:
        for _ in range(3):
            if is_postgres:
                self.db.execute(
                    text("SELECT pg_advisory_xact_lock(:key)").bindparams(
                        key=_PG_CLAIM_ADVISORY_LOCK_KEY
                    )
                )
            now = datetime.now(UTC)
            ingest_busy = self._has_active_ingest_lease(now)

            claimable_filter = or_(
                and_(Job.status == "queued", Job.run_after <= now),
                and_(Job.status == "running", Job.lease_expires_at <= now),
            )
            stmt = select(Job).where(claimable_filter)
            if ingest_busy:
                stmt = stmt.where(Job.type != "ingest")
            stmt = stmt.order_by(Job.run_after.asc(), Job.created_at.asc()).limit(1)

            if is_postgres:
                stmt = stmt.with_for_update(skip_locked=True)

            candidate = self.db.scalar(stmt)
            if candidate is None:
                if is_postgres:
                    self.db.rollback()
                return None

            lease_token = uuid.uuid4()
            lease_expires_at = now + timedelta(seconds=lease_seconds)

            update_stmt = (
                update(Job)
                .where(
                    Job.id == candidate.id,
                    or_(
                        and_(Job.status == "queued", Job.run_after <= now),
                        and_(Job.status == "running", Job.lease_expires_at <= now),
                    ),
                )
                .values(
                    status="running",
                    attempts=Job.attempts + 1,
                    lease_token=lease_token,
                    lease_expires_at=lease_expires_at,
                    updated_at=now,
                )
            )
            result = self.db.execute(
                update_stmt.execution_options(synchronize_session=False)
            )
            if not isinstance(result, CursorResult) or result.rowcount != 1:
                self.db.rollback()
                continue

            self.db.commit()
            self.db.refresh(candidate)
            return candidate
        return None

    def renew_lease(
        self,
        job_id: uuid.UUID,
        lease_token: uuid.UUID,
        *,
        lease_seconds: int,
        commit: bool = True,
    ) -> bool:
        """Extend lease expiry only if this worker still holds the active lease."""
        now = datetime.now(UTC)
        stmt = (
            update(Job)
            .where(
                Job.id == job_id,
                Job.status == "running",
                Job.lease_token == lease_token,
            )
            .values(
                lease_expires_at=now + timedelta(seconds=lease_seconds),
                updated_at=now,
            )
        )
        result = self.db.execute(stmt.execution_options(synchronize_session=False))
        if commit:
            self.db.commit()
        return isinstance(result, CursorResult) and result.rowcount == 1

    def complete_job_if_lease_valid(
        self, job_id: uuid.UUID, lease_token: uuid.UUID
    ) -> bool:
        """Mark job completed only if caller still holds the current lease token."""
        now = datetime.now(UTC)
        stmt = (
            update(Job)
            .where(
                Job.id == job_id,
                Job.status == "running",
                Job.lease_token == lease_token,
            )
            .values(
                status="completed",
                lease_token=None,
                lease_expires_at=None,
                last_error=None,
                updated_at=now,
            )
        )
        result = self.db.execute(stmt.execution_options(synchronize_session=False))
        return isinstance(result, CursorResult) and result.rowcount == 1

    def fail_or_requeue_if_lease_valid(
        self,
        job: Job,
        lease_token: uuid.UUID,
        *,
        error_code: str,
        retryable: bool,
        delay_seconds: int,
        attempts: int | None = None,
        max_attempts: int | None = None,
    ) -> str:
        """Either requeue with exponential backoff or permanently fail the job."""
        now = datetime.now(UTC)
        resolved_attempts = attempts if attempts is not None else job.attempts
        resolved_max = max_attempts if max_attempts is not None else job.max_attempts
        should_retry = retryable and resolved_attempts < resolved_max
        if should_retry:
            stmt = (
                update(Job)
                .where(
                    Job.id == job.id,
                    Job.status == "running",
                    Job.lease_token == lease_token,
                )
                .values(
                    status="queued",
                    run_after=now + timedelta(seconds=delay_seconds),
                    lease_token=None,
                    lease_expires_at=None,
                    last_error=error_code,
                    updated_at=now,
                )
            )
            result = self.db.execute(stmt.execution_options(synchronize_session=False))
            return (
                "requeued"
                if isinstance(result, CursorResult) and result.rowcount == 1
                else "lease_lost"
            )

        stmt = (
            update(Job)
            .where(
                Job.id == job.id,
                Job.status == "running",
                Job.lease_token == lease_token,
            )
            .values(
                status="failed",
                lease_token=None,
                lease_expires_at=None,
                last_error=error_code,
                updated_at=now,
            )
        )
        result = self.db.execute(stmt.execution_options(synchronize_session=False))
        return (
            "failed"
            if isinstance(result, CursorResult) and result.rowcount == 1
            else "lease_lost"
        )
