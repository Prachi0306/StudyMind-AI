"""Authentication service implementing Argon2id, JWT access tokens, and rotating refresh tokens."""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import ConflictError, UnauthorizedError
from app.core.security import (
    DUMMY_PASSWORD_HASH,
    create_access_token,
    generate_opaque_token,
    hash_password,
    hash_refresh_token,
    needs_password_rehash,
    verify_password,
)
from app.models.user import User
from app.repositories.user import RefreshTokenRepository, UserRepository

logger = logging.getLogger(__name__)


def _ensure_utc(dt: datetime) -> datetime:
    """Normalize naive datetimes (e.g., SQLite) to UTC for consistent comparisons."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class AuthSessionBundle:
    """Issued access/refresh/CSRF bundle returned by auth service operations."""

    user: User
    access_token: str
    expires_in: int
    raw_refresh_token: str
    csrf_token: str


class AuthService:
    """Coordinates user registration, login, session rotation, and revocation."""

    def __init__(self, db: Session, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.users = UserRepository(db)
        self.refresh_tokens = RefreshTokenRepository(db)

    def _issue_new_family(self, user: User) -> AuthSessionBundle:
        now = datetime.now(UTC)
        refresh_ttl = timedelta(days=self.settings.refresh_token_expire_days)
        family_id = uuid.uuid4()
        expires_at = now + refresh_ttl
        raw_refresh_token = generate_opaque_token()

        self.refresh_tokens.create(
            user_id=user.id,
            token_hash=hash_refresh_token(raw_refresh_token),
            family_id=family_id,
            expires_at=expires_at,
            family_expires_at=expires_at,
        )
        access_token, expires_in = create_access_token(
            user_id=user.id, settings=self.settings
        )
        csrf_token = generate_opaque_token()
        return AuthSessionBundle(
            user=user,
            access_token=access_token,
            expires_in=expires_in,
            raw_refresh_token=raw_refresh_token,
            csrf_token=csrf_token,
        )

    def signup(self, *, email: str, password: str) -> AuthSessionBundle:
        """Create a new user account and initial session family transactionally."""
        if self.users.get_by_email(email) is not None:
            raise ConflictError("An account with this email already exists.")

        password_hash = hash_password(password)
        try:
            user = self.users.create(email=email, password_hash=password_hash)
            bundle = self._issue_new_family(user)
            self.db.commit()
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("An account with this email already exists.") from exc

        logger.info("User registered", extra={"user_id": str(user.id)})
        return bundle

    def login(self, *, email: str, password: str) -> AuthSessionBundle:
        """Authenticate credentials with constant-time dummy verification on miss."""
        user = self.users.get_by_email(email)
        if user is None:
            verify_password(password, DUMMY_PASSWORD_HASH)
            raise UnauthorizedError("Invalid email or password.")

        if not verify_password(password, user.password_hash):
            raise UnauthorizedError("Invalid email or password.")

        if needs_password_rehash(user.password_hash):
            self.users.update_password_hash(user, hash_password(password))

        bundle = self._issue_new_family(user)
        self.db.commit()
        logger.info("User authenticated", extra={"user_id": str(user.id)})
        return bundle

    def refresh(self, raw_refresh_token: str | None) -> AuthSessionBundle:
        """Rotate an opaque refresh token and revoke the entire family on reuse."""
        if not raw_refresh_token:
            raise UnauthorizedError("Refresh session missing.")

        token_hash = hash_refresh_token(raw_refresh_token)
        record = self.refresh_tokens.get_by_hash_for_update(token_hash)
        if record is None:
            raise UnauthorizedError("Invalid or expired session.")

        now = datetime.now(UTC)
        if record.used_at is not None or record.revoked_at is not None:
            self.refresh_tokens.revoke_family(record.family_id, now)
            self.db.commit()
            logger.warning(
                "Refresh token reuse detected; revoked token family",
                extra={
                    "user_id": str(record.user_id),
                    "family_id": str(record.family_id),
                },
            )
            raise UnauthorizedError("Session invalidated. Please sign in again.")

        expires_at = _ensure_utc(record.expires_at)
        family_expires_at = _ensure_utc(record.family_expires_at)
        if now >= expires_at or now >= family_expires_at:
            self.refresh_tokens.revoke_token(record.id, now)
            self.db.commit()
            raise UnauthorizedError("Session expired. Please sign in again.")

        claimed = self.refresh_tokens.mark_used_atomically(record.id, now)
        if not claimed:
            self.refresh_tokens.revoke_family(record.family_id, now)
            self.db.commit()
            logger.warning(
                "Concurrent refresh race detected; revoked token family",
                extra={
                    "user_id": str(record.user_id),
                    "family_id": str(record.family_id),
                },
            )
            raise UnauthorizedError("Session invalidated. Please sign in again.")

        user = self.users.get_by_id(record.user_id)
        if user is None:
            self.refresh_tokens.revoke_family(record.family_id, now)
            self.db.commit()
            raise UnauthorizedError("Account no longer exists.")

        next_raw_token = generate_opaque_token()
        next_expires_at = min(
            now + timedelta(days=self.settings.refresh_token_expire_days),
            family_expires_at,
        )
        self.refresh_tokens.create(
            user_id=user.id,
            token_hash=hash_refresh_token(next_raw_token),
            family_id=record.family_id,
            expires_at=next_expires_at,
            family_expires_at=family_expires_at,
        )
        access_token, expires_in = create_access_token(
            user_id=user.id, settings=self.settings
        )
        self.db.commit()

        return AuthSessionBundle(
            user=user,
            access_token=access_token,
            expires_in=expires_in,
            raw_refresh_token=next_raw_token,
            csrf_token=generate_opaque_token(),
        )

    def logout(self, raw_refresh_token: str | None) -> None:
        """Revoke the refresh token family associated with the active cookie."""
        if not raw_refresh_token:
            return
        token_hash = hash_refresh_token(raw_refresh_token)
        record = self.refresh_tokens.get_by_hash_for_update(token_hash)
        if record is None:
            return
        now = datetime.now(UTC)
        self.refresh_tokens.revoke_family(record.family_id, now)
        self.db.commit()
        logger.info("User session logged out", extra={"user_id": str(record.user_id)})
