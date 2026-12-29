"""Shared FastAPI dependencies including verified user authentication and providers."""

from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.exceptions import UnauthorizedError
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models.user import User
from app.providers.storage.base import StorageProvider
from app.providers.storage.dev import build_storage_provider
from app.repositories.user import UserRepository


def get_app_settings(request: Request) -> Settings:
    """Resolve settings from app.state when injected (e.g., tests) or cached env."""
    app_settings = getattr(request.app.state, "settings", None)
    if isinstance(app_settings, Settings):
        return app_settings
    return get_settings()


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
DbSessionDep = Annotated[Session, Depends(get_db)]

_bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    db: DbSessionDep,
    settings: SettingsDep,
) -> User:
    """Validate Bearer JWT access token and load the authenticated User."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise UnauthorizedError("Authentication required.")

    user_id = decode_access_token(credentials.credentials, settings)
    user = UserRepository(db).get_by_id(user_id)
    if user is None:
        raise UnauthorizedError("Authenticated account not found.")
    return user


def get_storage_provider(request: Request, settings: SettingsDep) -> StorageProvider:
    """Resolve storage provider from app.state override (tests) or settings."""
    override = getattr(request.app.state, "storage_provider", None)
    if override is not None:
        return override  # type: ignore[no-any-return]
    return build_storage_provider(settings)


CurrentUserDep = Annotated[User, Depends(get_current_user)]
StorageProviderDep = Annotated[StorageProvider, Depends(get_storage_provider)]
