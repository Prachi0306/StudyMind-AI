"""In-process PostgreSQL-leased worker runner contract for M3+ ingestion and quiz jobs."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class WorkerConfig:
    """Concurrency and lease settings for the prototype single-process worker."""

    max_concurrent_ingestion_jobs: int = 1
    lease_seconds: int = 120
    heartbeat_seconds: int = 30
