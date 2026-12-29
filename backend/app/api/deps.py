"""Shared FastAPI dependencies including verified user authentication."""

from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.exceptions import UnauthorizedError
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models.user import User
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


CurrentUserDep = Annotated[User, Depends(get_current_user)]
