"""Base repository pattern enforcing explicit user-scoped data access."""

from sqlalchemy.orm import Session


class BaseRepository:
    """Shared base class for repositories receiving an active SQLAlchemy session."""

    def __init__(self, db: Session) -> None:
        self.db = db
