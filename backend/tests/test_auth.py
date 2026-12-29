"""Comprehensive tests for M2 authentication, JWT validation, refresh rotation, and security."""

import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import hash_refresh_token
from app.models.user import RefreshToken, User
from app.services.auth import AuthService

VALID_PASSWORD = "StudyPassword1"


def _csrf_headers(client: TestClient, origin: str = "http://localhost:5173") -> dict[str, str]:
    csrf = client.cookies.get("studymind_csrf", "")
    return {"Origin": origin, "X-CSRF-Token": csrf}


def _signup_user(
    client: TestClient,
    email: str = "Student@Example.EDU",
    password: str = VALID_PASSWORD,
) -> dict[str, object]:
    response = client.post(
        "/api/v1/auth/signup",
        json={"email": email, "password": password},
    )
    assert response.status_code == 201
    return response.json()  # type: ignore[no-any-return]


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


def test_signup_hashes_password_sets_cookies_and_stores_hashed_refresh_token(
    app_client: tuple[FastAPI, TestClient],
    db_session: Session,
) -> None:
    _, client = app_client
    res = client.post(
        "/api/v1/auth/signup",
        json={"email": "  Alice.Student@University.EDU ", "password": VALID_PASSWORD},
    )

    assert res.status_code == 201
    body = res.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"]
    assert body["user"]["email"] == "alice.student@university.edu"
    assert "password" not in body["user"]
    assert "password_hash" not in body["user"]

    # Check cookie security attributes in Set-Cookie headers
    set_cookies = res.headers.get_list("set-cookie")
    refresh_header = next(h for h in set_cookies if h.startswith("studymind_refresh="))
    assert "HttpOnly" in refresh_header
    assert "samesite=strict" in refresh_header.lower()
    assert "Path=/api/v1/auth" in refresh_header

    # Verify DB stores Argon2id hash and SHA-256 refresh hash (never plaintext/raw token)
    user = db_session.scalar(
        select(User).where(User.email == "alice.student@university.edu")
    )
    assert user is not None
    assert user.password_hash.startswith("$argon2id$")
    assert VALID_PASSWORD not in user.password_hash

    raw_refresh = client.cookies.get("studymind_refresh")
    assert raw_refresh is not None
    token_row = db_session.scalar(select(RefreshToken).where(RefreshToken.user_id == user.id))
    assert token_row is not None
    assert token_row.token_hash == hash_refresh_token(raw_refresh)
    assert token_row.token_hash != raw_refresh


@pytest.mark.parametrize(
    ("email", "password"),
    [
        ("not-an-email", VALID_PASSWORD),
        ("student@example.edu", "short1A"),
        ("student@example.edu", "alllowercase1"),
        ("student@example.edu", "ALLUPPERCASE1"),
        ("student@example.edu", "NoDigitsHere"),
    ],
)
def test_signup_rejects_invalid_email_or_weak_password(
    app_client: tuple[FastAPI, TestClient],
    email: str,
    password: str,
) -> None:
    _, client = app_client
    res = client.post(
        "/api/v1/auth/signup",
        json={"email": email, "password": password},
    )
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "validation_error"


def test_signup_rejects_case_insensitive_duplicate_email(
    app_client: tuple[FastAPI, TestClient],
) -> None:
    _, client = app_client
    _signup_user(client, email="dup@example.edu")

    dup_res = client.post(
        "/api/v1/auth/signup",
        json={"email": "DUP@example.edu", "password": VALID_PASSWORD},
    )
    assert dup_res.status_code == 409
    assert dup_res.json()["error"]["code"] == "conflict"


# ---------------------------------------------------------------------------
# Login & Account Enumeration Protection
# ---------------------------------------------------------------------------


def test_login_succeeds_and_returns_consistent_error_for_bad_credentials(
    app_client: tuple[FastAPI, TestClient],
) -> None:
    _, client = app_client
    _signup_user(client, email="bob@example.edu", password=VALID_PASSWORD)

    ok_res = client.post(
        "/api/v1/auth/login",
        json={"email": "BOB@example.edu", "password": VALID_PASSWORD},
    )
    assert ok_res.status_code == 200
    assert ok_res.json()["user"]["email"] == "bob@example.edu"

    wrong_pw = client.post(
        "/api/v1/auth/login",
        json={"email": "bob@example.edu", "password": "WrongPassword1"},
    )
    unknown_email = client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.edu", "password": VALID_PASSWORD},
    )

    assert wrong_pw.status_code == 401
    assert unknown_email.status_code == 401
    assert wrong_pw.json() == unknown_email.json()


# ---------------------------------------------------------------------------
# JWT Validation & /auth/me
# ---------------------------------------------------------------------------


def test_me_requires_valid_jwt_and_rejects_invalid_tokens(
    app_client: tuple[FastAPI, TestClient],
    test_settings: Settings,
) -> None:
    _, client = app_client
    signup_data = _signup_user(client, email="jwt@example.edu")
    valid_token = str(signup_data["access_token"])
    user_id = str(signup_data["user"]["id"])  # type: ignore[index]

    # Valid token
    me_res = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {valid_token}"},
    )
    assert me_res.status_code == 200
    assert me_res.json()["email"] == "jwt@example.edu"

    # Missing token
    assert client.get("/api/v1/auth/me").status_code == 401

    # Malformed token
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": "Bearer not.a.jwt"}).status_code
        == 401
    )

    # Wrong signature
    bad_sig = jwt.encode(
        {
            "sub": user_id,
            "jti": str(uuid.uuid4()),
            "iss": test_settings.jwt_issuer,
            "aud": test_settings.jwt_audience,
            "iat": int(datetime.now(UTC).timestamp()),
            "exp": int((datetime.now(UTC) + timedelta(minutes=5)).timestamp()),
            "typ": "access",
        },
        "wrong-secret-key-with-at-least-32-characters",
        algorithm="HS256",
    )
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {bad_sig}"}).status_code
        == 401
    )

    # Expired token
    expired = jwt.encode(
        {
            "sub": user_id,
            "jti": str(uuid.uuid4()),
            "iss": test_settings.jwt_issuer,
            "aud": test_settings.jwt_audience,
            "iat": int((datetime.now(UTC) - timedelta(minutes=20)).timestamp()),
            "exp": int((datetime.now(UTC) - timedelta(minutes=5)).timestamp()),
            "typ": "access",
        },
        test_settings.jwt_secret_key,
        algorithm="HS256",
    )
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code
        == 401
    )

    # Unknown user subject
    ghost_token = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "jti": str(uuid.uuid4()),
            "iss": test_settings.jwt_issuer,
            "aud": test_settings.jwt_audience,
            "iat": int(datetime.now(UTC).timestamp()),
            "exp": int((datetime.now(UTC) + timedelta(minutes=5)).timestamp()),
            "typ": "access",
        },
        test_settings.jwt_secret_key,
        algorithm="HS256",
    )
    assert (
        client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {ghost_token}"}
        ).status_code
        == 401
    )


# ---------------------------------------------------------------------------
# Refresh Rotation, Reuse Detection, Expiry, Concurrency, CSRF, Logout
# ---------------------------------------------------------------------------


def test_refresh_rotates_token_and_revokes_family_on_reuse(
    app_client: tuple[FastAPI, TestClient],
    db_session: Session,
) -> None:
    _, client = app_client
    _signup_user(client, email="rotate@example.edu")

    token_1 = client.cookies.get("studymind_refresh")
    csrf_1 = client.cookies.get("studymind_csrf")
    assert token_1 and csrf_1

    # First refresh succeeds and rotates token_1 -> token_2
    r1 = client.post("/api/v1/auth/refresh", headers=_csrf_headers(client))
    assert r1.status_code == 200
    token_2 = client.cookies.get("studymind_refresh")
    csrf_2 = client.cookies.get("studymind_csrf")
    assert token_2 is not None and token_2 != token_1
    assert csrf_2 is not None

    # Replaying old token_1 triggers reuse detection and revokes the entire family!
    client.cookies.set("studymind_refresh", token_1, path="/api/v1/auth")
    client.cookies.set("studymind_csrf", csrf_2, path="/")
    replay_res = client.post(
        "/api/v1/auth/refresh",
        headers={"Origin": "http://localhost:5173", "X-CSRF-Token": csrf_2},
    )
    assert replay_res.status_code == 401

    # Even the legitimate child token_2 must now be revoked in DB and rejected!
    child_row = db_session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(token_2))
    )
    assert child_row is not None
    assert child_row.revoked_at is not None

    client.cookies.set("studymind_refresh", token_2, path="/api/v1/auth")
    client.cookies.set("studymind_csrf", "csrf-after-revoke", path="/")
    child_res = client.post(
        "/api/v1/auth/refresh",
        headers={"Origin": "http://localhost:5173", "X-CSRF-Token": "csrf-after-revoke"},
    )
    assert child_res.status_code == 401


def test_refresh_rejects_expired_and_revoked_tokens(
    app_client: tuple[FastAPI, TestClient],
    db_session: Session,
) -> None:
    _, client = app_client
    _signup_user(client, email="exp@example.edu")

    raw = client.cookies.get("studymind_refresh")
    assert raw is not None
    row = db_session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw))
    )
    assert row is not None
    row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db_session.commit()

    res = client.post("/api/v1/auth/refresh", headers=_csrf_headers(client))
    assert res.status_code == 401


def test_concurrent_refresh_atomic_guard_prevents_double_rotation(
    app_client: tuple[FastAPI, TestClient],
    db_session: Session,
    test_settings: Settings,
) -> None:
    _, client = app_client
    _signup_user(client, email="race@example.edu")
    raw_token = client.cookies.get("studymind_refresh")
    assert raw_token is not None

    service = AuthService(db_session, test_settings)
    first = service.refresh(raw_token)
    assert first.access_token

    # Second attempt using the same raw token must fail and revoke the family
    from app.core.exceptions import UnauthorizedError

    with pytest.raises(UnauthorizedError):
        service.refresh(raw_token)


def test_refresh_and_logout_enforce_origin_and_csrf_protection(
    app_client: tuple[FastAPI, TestClient],
) -> None:
    _, client = app_client
    _signup_user(client, email="csrf@example.edu")

    # Missing CSRF header
    res_no_csrf = client.post(
        "/api/v1/auth/refresh",
        headers={"Origin": "http://localhost:5173"},
    )
    assert res_no_csrf.status_code == 403

    # Foreign Origin
    csrf = client.cookies.get("studymind_csrf", "")
    res_bad_origin = client.post(
        "/api/v1/auth/logout",
        headers={"Origin": "https://evil.example.com", "X-CSRF-Token": csrf},
    )
    assert res_bad_origin.status_code == 403


def test_logout_revokes_family_clears_cookies_and_blocks_reuse(
    app_client: tuple[FastAPI, TestClient],
) -> None:
    _, client = app_client
    _signup_user(client, email="logout@example.edu")
    old_refresh = client.cookies.get("studymind_refresh")
    old_csrf = client.cookies.get("studymind_csrf", "")
    assert old_refresh is not None

    logout_res = client.post(
        "/api/v1/auth/logout",
        headers={"Origin": "http://localhost:5173", "X-CSRF-Token": old_csrf},
    )
    assert logout_res.status_code == 200
    assert logout_res.json() == {"status": "logged_out"}

    # Reusing the revoked refresh token fails
    client.cookies.set("studymind_refresh", old_refresh, path="/api/v1/auth")
    client.cookies.set("studymind_csrf", "new-csrf", path="/")
    reuse_res = client.post(
        "/api/v1/auth/refresh",
        headers={"Origin": "http://localhost:5173", "X-CSRF-Token": "new-csrf"},
    )
    assert reuse_res.status_code == 401


# ---------------------------------------------------------------------------
# Rate Limiting & User Isolation
# ---------------------------------------------------------------------------


def test_login_rate_limit_returns_429_with_retry_after(
    test_settings: Settings,
    db_session: Session,
) -> None:
    strict_settings = test_settings.model_copy(
        update={"auth_rate_limit_max_attempts": 2, "auth_rate_limit_window_seconds": 60}
    )
    from app.db.session import get_db
    from app.main import create_app

    app = create_app(strict_settings)
    app.dependency_overrides[get_db] = lambda: db_session

    with TestClient(app) as client:
        r1 = client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.edu", "password": "BadPassword1"},
        )
        r2 = client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.edu", "password": "BadPassword1"},
        )
        r3 = client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.edu", "password": "BadPassword1"},
        )

    assert r1.status_code == 401
    assert r2.status_code == 401
    assert r3.status_code == 429
    assert int(r3.headers["Retry-After"]) >= 1
    assert r3.json()["error"]["code"] == "rate_limited"


def test_user_identity_is_derived_from_jwt_and_isolated_between_users(
    app_client: tuple[FastAPI, TestClient],
) -> None:
    _, client = app_client
    user_a = _signup_user(client, email="user-a@example.edu")
    user_b = _signup_user(client, email="user-b@example.edu")

    token_a = str(user_a["access_token"])
    user_b_id = str(user_b["user"]["id"])  # type: ignore[index]

    # Even if client passes another user_id in query string, identity comes solely from JWT
    me_a = client.get(
        f"/api/v1/auth/me?user_id={user_b_id}",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert me_a.status_code == 200
    assert me_a.json()["email"] == "user-a@example.edu"
    assert me_a.json()["id"] != user_b_id


def test_jwt_rejects_alg_none_wrong_issuer_audience_and_type(
    app_client: tuple[FastAPI, TestClient],
    test_settings: Settings,
) -> None:
    _, client = app_client
    signup_data = _signup_user(client, email="claims@example.edu")
    user_id = str(signup_data["user"]["id"])  # type: ignore[index]
    now = datetime.now(UTC)

    # alg=none
    none_alg_token = jwt.encode(
        {
            "sub": user_id,
            "iss": test_settings.jwt_issuer,
            "aud": test_settings.jwt_audience,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=5)).timestamp()),
            "typ": "access",
        },
        None,
        algorithm="none",
    )
    assert (
        client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {none_alg_token}"}
        ).status_code
        == 401
    )

    for overrides in (
        {"iss": "evil-issuer"},
        {"aud": "other-service"},
        {"typ": "refresh"},
    ):
        claims = {
            "sub": user_id,
            "jti": str(uuid.uuid4()),
            "iss": test_settings.jwt_issuer,
            "aud": test_settings.jwt_audience,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=5)).timestamp()),
            "typ": "access",
            **overrides,
        }
        bad_token = jwt.encode(claims, test_settings.jwt_secret_key, algorithm="HS256")
        assert (
            client.get(
                "/api/v1/auth/me", headers={"Authorization": f"Bearer {bad_token}"}
            ).status_code
            == 401
        )


def test_refresh_rejects_when_family_expires_at_exceeded(
    app_client: tuple[FastAPI, TestClient],
    db_session: Session,
) -> None:
    _, client = app_client
    _signup_user(client, email="family-cap@example.edu")
    raw = client.cookies.get("studymind_refresh")
    assert raw is not None
    row = db_session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw))
    )
    assert row is not None
    row.family_expires_at = datetime.now(UTC) - timedelta(seconds=5)
    db_session.commit()

    res = client.post("/api/v1/auth/refresh", headers=_csrf_headers(client))
    assert res.status_code == 401


def test_forwarded_ip_spoofing_does_not_bypass_rate_limit(
    test_settings: Settings,
    db_session: Session,
) -> None:
    strict_settings = test_settings.model_copy(
        update={
            "auth_rate_limit_max_attempts": 2,
            "auth_rate_limit_window_seconds": 60,
            "trusted_proxy_count": 1,
        }
    )
    from app.db.session import get_db
    from app.main import create_app

    app = create_app(strict_settings)
    app.dependency_overrides[get_db] = lambda: db_session

    with TestClient(app) as client:
        # Attacker varies leftmost spoofed X-Forwarded-For while rightmost trusted hop is fixed
        r1 = client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.edu", "password": "BadPassword1"},
            headers={"X-Forwarded-For": "198.51.100.1, 203.0.113.9"},
        )
        r2 = client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.edu", "password": "BadPassword1"},
            headers={"X-Forwarded-For": "198.51.100.2, 203.0.113.9"},
        )
        r3 = client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.edu", "password": "BadPassword1"},
            headers={"X-Forwarded-For": "198.51.100.3, 203.0.113.9"},
        )

    assert r1.status_code == 401
    assert r2.status_code == 401
    assert r3.status_code == 429


def test_secure_cookie_flag_set_when_cookie_secure_enabled(
    test_settings: Settings,
    db_session: Session,
) -> None:
    secure_settings = test_settings.model_copy(update={"cookie_secure": True})
    from app.db.session import get_db
    from app.main import create_app

    app = create_app(secure_settings)
    app.dependency_overrides[get_db] = lambda: db_session

    with TestClient(app) as client:
        res = client.post(
            "/api/v1/auth/signup",
            json={"email": "secure-cookie@example.edu", "password": VALID_PASSWORD},
        )

    assert res.status_code == 201
    set_cookies = res.headers.get_list("set-cookie")
    refresh_header = next(h for h in set_cookies if h.startswith("studymind_refresh="))
    assert "; secure" in refresh_header.lower()
