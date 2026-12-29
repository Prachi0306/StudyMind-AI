"""Authentication routes: signup, login, refresh rotation, logout, and current user."""

from fastapi import APIRouter, Request, Response, status
from fastapi.responses import JSONResponse

from app.api.deps import CurrentUserDep, DbSessionDep, SettingsDep
from app.core.config import Settings
from app.core.exceptions import UnauthorizedError, error_payload
from app.core.security import extract_client_ip, verify_origin_and_csrf
from app.schemas.auth import (
    AuthSessionResponse,
    LoginRequest,
    LogoutResponse,
    SignupRequest,
    UserResponse,
)
from app.services.auth import AuthService, AuthSessionBundle
from app.services.limits import enforce_auth_rate_limit

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_auth_cookies(
    response: Response, bundle: AuthSessionBundle, settings: Settings
) -> None:
    refresh_cookie_path = f"{settings.api_v1_prefix}/auth"
    max_age = settings.refresh_token_expire_days * 86400
    secure = settings.effective_cookie_secure

    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=bundle.raw_refresh_token,
        max_age=max_age,
        path=refresh_cookie_path,
        httponly=True,
        secure=secure,
        samesite="strict",
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=bundle.csrf_token,
        max_age=max_age,
        path="/",
        httponly=False,
        secure=secure,
        samesite="strict",
    )


def _clear_auth_cookies(response: Response, settings: Settings) -> None:
    refresh_cookie_path = f"{settings.api_v1_prefix}/auth"
    secure = settings.effective_cookie_secure

    response.delete_cookie(
        key=settings.refresh_cookie_name,
        path=refresh_cookie_path,
        httponly=True,
        secure=secure,
        samesite="strict",
    )
    response.delete_cookie(
        key=settings.csrf_cookie_name,
        path="/",
        httponly=False,
        secure=secure,
        samesite="strict",
    )


@router.post(
    "/signup",
    response_model=AuthSessionResponse,
    status_code=status.HTTP_201_CREATED,
)
def signup(
    payload: SignupRequest,
    request: Request,
    response: Response,
    db: DbSessionDep,
    settings: SettingsDep,
) -> AuthSessionResponse:
    """Create a user account and start a session."""
    client_ip = extract_client_ip(request, settings.trusted_proxy_count)
    enforce_auth_rate_limit(db, scope="auth:signup", client_ip=client_ip, settings=settings)

    bundle = AuthService(db, settings).signup(
        email=str(payload.email), password=payload.password
    )
    _set_auth_cookies(response, bundle, settings)
    return AuthSessionResponse(
        access_token=bundle.access_token,
        expires_in=bundle.expires_in,
        user=UserResponse.model_validate(bundle.user),
    )


@router.post("/login", response_model=AuthSessionResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: DbSessionDep,
    settings: SettingsDep,
) -> AuthSessionResponse:
    """Authenticate an existing user and issue access + rotating refresh tokens."""
    client_ip = extract_client_ip(request, settings.trusted_proxy_count)
    enforce_auth_rate_limit(db, scope="auth:login", client_ip=client_ip, settings=settings)

    bundle = AuthService(db, settings).login(
        email=str(payload.email), password=payload.password
    )
    _set_auth_cookies(response, bundle, settings)
    return AuthSessionResponse(
        access_token=bundle.access_token,
        expires_in=bundle.expires_in,
        user=UserResponse.model_validate(bundle.user),
    )


@router.post("/refresh", response_model=AuthSessionResponse)
def refresh_session(
    request: Request,
    response: Response,
    db: DbSessionDep,
    settings: SettingsDep,
) -> AuthSessionResponse | JSONResponse:
    """Rotate refresh token cookie and issue a fresh short-lived access token."""
    verify_origin_and_csrf(request, settings)
    client_ip = extract_client_ip(request, settings.trusted_proxy_count)
    enforce_auth_rate_limit(db, scope="auth:refresh", client_ip=client_ip, settings=settings)

    raw_refresh_token = request.cookies.get(settings.refresh_cookie_name)
    try:
        bundle = AuthService(db, settings).refresh(raw_refresh_token)
    except UnauthorizedError as exc:
        err_response = JSONResponse(
            status_code=exc.status_code,
            content=error_payload(code=exc.code, message=exc.message, details=exc.details),
        )
        _clear_auth_cookies(err_response, settings)
        return err_response

    _set_auth_cookies(response, bundle, settings)
    return AuthSessionResponse(
        access_token=bundle.access_token,
        expires_in=bundle.expires_in,
        user=UserResponse.model_validate(bundle.user),
    )


@router.post("/logout", response_model=LogoutResponse)
def logout(
    request: Request,
    response: Response,
    db: DbSessionDep,
    settings: SettingsDep,
) -> LogoutResponse:
    """Revoke the current refresh token family and clear session cookies."""
    verify_origin_and_csrf(request, settings)
    raw_refresh_token = request.cookies.get(settings.refresh_cookie_name)
    AuthService(db, settings).logout(raw_refresh_token)
    _clear_auth_cookies(response, settings)
    return LogoutResponse()


@router.get("/me", response_model=UserResponse)
def read_current_user(current_user: CurrentUserDep) -> UserResponse:
    """Return the authenticated user derived exclusively from the verified JWT."""
    return UserResponse.model_validate(current_user)
