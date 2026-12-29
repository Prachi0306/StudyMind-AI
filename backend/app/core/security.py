"""Password hashing, JWT lifecycle, opaque token hashing, CSRF/Origin checks, and HTTP security."""

import contextlib
import hashlib
import ipaddress
import logging
import re
import secrets
import time
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse

import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from jwt import InvalidTokenError
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import Settings
from app.core.exceptions import ForbiddenError, UnauthorizedError, error_payload
from app.core.logging import request_id_ctx

logger = logging.getLogger(__name__)
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{8,64}$")

# OWASP-aligned Argon2id parameters tuned for small-RAM prototype instances (19 MiB).
_PASSWORD_HASHER = PasswordHasher(
    time_cost=2,
    memory_cost=19456,
    parallelism=1,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)

# Precomputed dummy hash used during unknown-email login attempts to equalize response timing.
DUMMY_PASSWORD_HASH = _PASSWORD_HASHER.hash("StudyMind-Timing-Guard-Dummy-99!")


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _PASSWORD_HASHER.hash(password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a password against an Argon2id hash in constant time."""
    try:
        return _PASSWORD_HASHER.verify(password_hash, plain_password)
    except (VerifyMismatchError, InvalidHashError, VerificationError):
        return False


def needs_password_rehash(password_hash: str) -> bool:
    """Return True if stored hash parameters differ from current Argon2id settings."""
    return _PASSWORD_HASHER.check_needs_rehash(password_hash)


def create_access_token(*, user_id: uuid.UUID, settings: Settings) -> tuple[str, int]:
    """Mint a short-lived signed HS256 JWT access token with minimal claims."""
    now = datetime.now(UTC)
    expires_delta = timedelta(minutes=settings.access_token_expire_minutes)
    expires_at = now + expires_delta
    payload = {
        "sub": str(user_id),
        "jti": str(uuid.uuid4()),
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
        "typ": "access",
    }
    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return token, int(expires_delta.total_seconds())


def decode_access_token(token: str, settings: Settings) -> uuid.UUID:
    """Validate signature, algorithm, issuer, audience, and expiry of an access JWT."""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            options={"require": ["exp", "iat", "sub", "iss", "aud", "typ"]},
        )
    except InvalidTokenError as exc:
        raise UnauthorizedError("Invalid or expired access token.") from exc

    if payload.get("typ") != "access":
        raise UnauthorizedError("Invalid access token type.")

    subject = payload.get("sub")
    if not isinstance(subject, str):
        raise UnauthorizedError("Invalid access token subject.")
    try:
        return uuid.UUID(subject)
    except ValueError as exc:
        raise UnauthorizedError("Invalid access token subject.") from exc


def generate_opaque_token() -> str:
    """Generate a cryptographically random 384-bit URL-safe token."""
    return secrets.token_urlsafe(48)


def hash_refresh_token(raw_token: str) -> str:
    """Hash an opaque refresh token with SHA-256 before database persistence."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _extract_origin(url_value: str) -> str | None:
    parsed = urlparse(url_value.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return f"{parsed.scheme}://{parsed.netloc}".lower()


def verify_origin_and_csrf(request: Request, settings: Settings) -> None:
    """Enforce exact Origin/Referer validation and double-submit CSRF check."""
    allowed = {origin.rstrip("/").lower() for origin in settings.cors_origins}
    origin_header = request.headers.get("Origin")
    referer_header = request.headers.get("Referer")

    if origin_header:
        normalized_origin = _extract_origin(origin_header)
        if not normalized_origin or normalized_origin not in allowed:
            raise ForbiddenError("Request origin is not permitted.")
    elif referer_header:
        normalized_referer = _extract_origin(referer_header)
        if not normalized_referer or normalized_referer not in allowed:
            raise ForbiddenError("Request referer is not permitted.")
    elif settings.environment in {"staging", "production"}:
        raise ForbiddenError("Missing request origin.")

    csrf_cookie = request.cookies.get(settings.csrf_cookie_name, "")
    csrf_header = request.headers.get("X-CSRF-Token", "")
    if not csrf_cookie or not csrf_header or not secrets.compare_digest(csrf_cookie, csrf_header):
        raise ForbiddenError("Missing or invalid CSRF token.")


def extract_client_ip(request: Request, trusted_proxy_count: int) -> str:
    """Extract and validate client IP safely using trusted rightmost proxy hops."""
    forwarded_for = request.headers.get("X-Forwarded-For")
    if forwarded_for and trusted_proxy_count > 0:
        hops = [part.strip() for part in forwarded_for.split(",") if part.strip()]
        if hops:
            index = max(0, len(hops) - trusted_proxy_count)
            candidate = hops[index]
            try:
                return str(ipaddress.ip_address(candidate))
            except ValueError:
                pass
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Attach a validated correlation ID and log non-sensitive request timing metadata."""

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        incoming_id = request.headers.get("X-Request-ID", "")
        request_id = (
            incoming_id if REQUEST_ID_PATTERN.match(incoming_id) else str(uuid.uuid4())
        )
        token = request_id_ctx.set(request_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            request_id_ctx.reset(token)

        response.headers["X-Request-ID"] = request_id
        logger.info(
            "HTTP request completed",
            extra={
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
            },
        )
        return response


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Apply baseline HTTP security headers across API responses."""

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Referrer-Policy", "strict-origin-when-cross-origin"
        )
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response


class _RequestBodyTooLargeError(Exception):
    """Internal control-flow signal when streamed ASGI body exceeds cap."""


class UploadBodyLimitMiddleware:
    """Enforce upload size caps while streaming ASGI request bytes before multipart spooling."""

    _MULTIPART_ENVELOPE_OVERHEAD = 262_144

    def __init__(self, app: ASGIApp, *, default_max_upload_bytes: int, upload_path: str) -> None:
        self.app = app
        self._default_max_upload_bytes = default_max_upload_bytes
        self._upload_path = upload_path

    def _resolve_limits(self, scope: Scope) -> tuple[int, int]:
        asgi_app = scope.get("app")
        state = getattr(asgi_app, "state", None)
        settings = getattr(state, "settings", None)
        raw_limit = getattr(settings, "max_upload_bytes", self._default_max_upload_bytes)
        max_upload_bytes = int(raw_limit)
        return max_upload_bytes, max_upload_bytes + self._MULTIPART_ENVELOPE_OVERHEAD

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return

        if scope.get("path") != self._upload_path:
            await self.app(scope, receive, send)
            return

        max_pdf_bytes, max_body_bytes = self._resolve_limits(scope)

        for raw_name, raw_value in scope.get("headers", ()):
            if raw_name.lower() == b"content-length":
                try:
                    if int(raw_value.decode("ascii")) > max_body_bytes:
                        await self._send_413(scope, receive, send, max_pdf_bytes)
                        return
                except ValueError:
                    pass
                break

        bytes_seen = 0
        exceeded = False
        response_started = False

        async def limited_receive() -> Message:
            nonlocal bytes_seen, exceeded
            message = await receive()
            if message.get("type") == "http.request":
                body = message.get("body", b"")
                bytes_seen += len(body)
                if bytes_seen > max_body_bytes:
                    exceeded = True
                    raise _RequestBodyTooLargeError()
            return message

        async def tracked_send(message: Message) -> None:
            nonlocal response_started
            if exceeded:
                # FastAPI wraps aborted multipart reads into a 400 HTTPException;
                # suppress it so the client reliably receives 413 Payload Too Large.
                return
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        with contextlib.suppress(_RequestBodyTooLargeError):
            await self.app(scope, limited_receive, tracked_send)

        if exceeded and not response_started:
            await self._send_413(scope, receive, send, max_pdf_bytes)

    async def _send_413(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
        max_pdf_bytes: int,
    ) -> None:
        max_mb = max(1, max_pdf_bytes // (1024 * 1024))
        response = JSONResponse(
            status_code=413,
            content=error_payload(
                code="payload_too_large",
                message=f"Upload exceeds the maximum allowed size of {max_mb} MB.",
            ),
        )
        await response(scope, receive, send)
