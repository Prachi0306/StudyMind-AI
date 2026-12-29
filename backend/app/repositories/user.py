"""User and refresh token repositories."""

import uuid
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from app.models.user import RefreshToken, User
from app.repositories.base import BaseRepository


class UserRepository(BaseRepository):
    """Data access for registered user accounts."""

    def get_by_id(self, user_id: uuid.UUID) -> User | None:
        return self.db.get(User, user_id)

    def get_by_email(self, normalized_email: str) -> User | None:
        stmt = select(User).where(User.email == normalized_email)
        return self.db.scalar(stmt)

    def create(self, *, email: str, password_hash: str) -> User:
        user = User(email=email, password_hash=password_hash)
        self.db.add(user)
        self.db.flush()
        return user

    def update_password_hash(self, user: User, new_hash: str) -> None:
        user.password_hash = new_hash
        self.db.flush()


class RefreshTokenRepository(BaseRepository):
    """Data access for hashed opaque refresh tokens and rotation families."""

    def __init__(self, db: Session) -> None:
        super().__init__(db)

    def create(
        self,
        *,
        user_id: uuid.UUID,
        token_hash: str,
        family_id: uuid.UUID,
        expires_at: datetime,
        family_expires_at: datetime,
    ) -> RefreshToken:
        record = RefreshToken(
            user_id=user_id,
            token_hash=token_hash,
            family_id=family_id,
            expires_at=expires_at,
            family_expires_at=family_expires_at,
        )
        self.db.add(record)
        self.db.flush()
        return record

    def get_by_hash_for_update(self, token_hash: str) -> RefreshToken | None:
        stmt = select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        bind = self.db.get_bind()
        if bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update()
        return self.db.scalar(stmt)

    def mark_used_atomically(self, token_id: uuid.UUID, used_at: datetime) -> bool:
        """Atomically mark a token as used only if unused and unrevoked."""
        stmt = (
            update(RefreshToken)
            .where(
                RefreshToken.id == token_id,
                RefreshToken.used_at.is_(None),
                RefreshToken.revoked_at.is_(None),
            )
            .values(used_at=used_at)
        )
        result = self.db.execute(stmt)
        if isinstance(result, CursorResult):
            return result.rowcount == 1
        return False

    def revoke_token(self, token_id: uuid.UUID, revoked_at: datetime) -> None:
        stmt = (
            update(RefreshToken)
            .where(RefreshToken.id == token_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=revoked_at)
        )
        self.db.execute(stmt)

    def revoke_family(self, family_id: uuid.UUID, revoked_at: datetime) -> int:
        stmt = (
            update(RefreshToken)
            .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=revoked_at)
        )
        result = self.db.execute(stmt)
        if isinstance(result, CursorResult):
            return int(result.rowcount or 0)
        return 0
