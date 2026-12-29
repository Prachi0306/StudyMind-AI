"""PostgreSQL/SQLite compatible rate-limit bucket repository."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.models.usage import RateLimit
from app.repositories.base import BaseRepository


class RateLimitRepository(BaseRepository):
    """Atomic window counter persistence using the rate_limits table."""

    def increment_window(self, *, hashed_key: str, window_start: datetime) -> int:
        """Increment and return the request count for a hashed key and time window."""
        dialect = self.db.get_bind().dialect.name
        if dialect == "postgresql":
            stmt = (
                pg_insert(RateLimit)
                .values(hashed_key=hashed_key, window_start=window_start, count=1)
                .on_conflict_do_update(
                    index_elements=["hashed_key", "window_start"],
                    set_={"count": RateLimit.count + 1},
                )
                .returning(RateLimit.count)
            )
            return int(self.db.scalar(stmt) or 1)

        if dialect == "sqlite":
            stmt_sq = (
                sqlite_insert(RateLimit)
                .values(hashed_key=hashed_key, window_start=window_start, count=1)
                .on_conflict_do_update(
                    index_elements=["hashed_key", "window_start"],
                    set_={"count": RateLimit.count + 1},
                )
            )
            self.db.execute(stmt_sq)
            row = self.db.scalar(
                select(RateLimit.count).where(
                    RateLimit.hashed_key == hashed_key,
                    RateLimit.window_start == window_start,
                )
            )
            return int(row or 1)

        existing = self.db.get(RateLimit, (hashed_key, window_start))
        if existing is None:
            self.db.add(RateLimit(hashed_key=hashed_key, window_start=window_start, count=1))
            self.db.flush()
            return 1
        existing.count += 1
        self.db.flush()
        return existing.count
