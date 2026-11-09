"""Authentication, revocable sessions, and CSRF dependencies."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, cast

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from orapulse.api.dependencies import get_db
from orapulse.core.config import Settings
from orapulse.core.passwords import hash_password, password_needs_rehash, verify_password
from orapulse.core.rate_limit import LoginThrottle
from orapulse.models.session import AuthSession
from orapulse.models.user import User, UserRole
from orapulse.schemas.auth import AuthenticatedUser, LoginRequest

router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])
_DUMMY_PASSWORD_HASH = hash_password("dummy-password-used-for-timing-only")

SESSION_COOKIE_NAME = "orapulse_session"
CSRF_COOKIE_NAME = "orapulse_csrf"
SESSION_COOKIE_PATH = "/api/v1"
_SESSION_BYTES = 32
_CSRF_BYTES = 32


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _utc_naive(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None)


def _dummy_password_hash() -> str:
    return _DUMMY_PASSWORD_HASH


def _settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def _login_throttle(request: Request) -> LoginThrottle:
    return cast(LoginThrottle, request.app.state.login_throttle)


def _client_host(request: Request) -> str | None:
    return request.client.host if request.client is not None else None


def bootstrap_admin(session: Session, settings: Settings) -> None:
    """Create an initial Admin only from complete explicit local configuration."""

    username = settings.bootstrap_admin_username
    password = settings.bootstrap_admin_password
    if session.scalar(select(User.id).limit(1)) is not None:
        return
    if username is None or password is None:
        raise RuntimeError(
            "Initial administrator credentials are required while the user table is empty"
        )
    session.add(
        User(
            username=username,
            password_hash=hash_password(password.get_secret_value()),
            role=UserRole.ADMIN.value,
            active=True,
        )
    )
    session.flush()


def get_authenticated_session(
    request: Request,
    session: Annotated[Session, Depends(get_db)],
) -> tuple[User, AuthSession]:
    """Resolve a cookie token to a fresh, active user and unexpired server session."""

    token = request.cookies.get(SESSION_COOKIE_NAME)
    if token is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
        )
    auth_session = session.scalar(
        select(AuthSession).where(AuthSession.token_hash == _sha256(token))
    )
    if auth_session is None or auth_session.expires_at <= _utc_naive(datetime.now(UTC)):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
        )
    user = session.get(User, auth_session.user_id)
    if user is None or not user.active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
        )
    return user, auth_session


def _csrf_token_for_session(request: Request, session_id: str, csrf_hash: str) -> str:
    """Reuse a session-bound CSRF token from this browser's CSRF cookie, if valid."""

    supplied = request.cookies.get(CSRF_COOKIE_NAME)
    if supplied is not None and hmac.compare_digest(csrf_hash, _sha256(supplied)):
        return supplied

    token = secrets.token_urlsafe(_CSRF_BYTES)
    session = request.app.state.session_factory()
    try:
        auth_session = session.get(AuthSession, session_id)
        if auth_session is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
            )
        auth_session.csrf_hash = _sha256(token)
        session.commit()
    finally:
        session.close()
    return token


def require_admin(
    authenticated: Annotated[tuple[User, AuthSession], Depends(get_authenticated_session)],
) -> tuple[User, AuthSession]:
    """Enforce the Admin role for target-configuration and user-management APIs."""

    if authenticated[0].role != UserRole.ADMIN.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Administrator role required"
        )
    return authenticated


def require_csrf(
    request: Request,
    authenticated: Annotated[tuple[User, AuthSession], Depends(get_authenticated_session)],
) -> tuple[User, AuthSession]:
    """Require session-bound CSRF proof and a trusted same-origin signal on writes."""

    settings = _settings(request)
    origin = request.headers.get("origin")
    expected_origins = set(settings.cors_origins)
    if origin is None or origin.rstrip("/") not in expected_origins:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Request origin rejected")

    supplied_header = request.headers.get("x-csrf-token")
    supplied_cookie = request.cookies.get(CSRF_COOKIE_NAME)
    if supplied_header is None or supplied_cookie is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF token required")
    if not hmac.compare_digest(supplied_header, supplied_cookie):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF token required")
    if not hmac.compare_digest(authenticated[1].csrf_hash, _sha256(supplied_header)):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF token required")
    return authenticated


def require_admin_csrf(
    authenticated: Annotated[tuple[User, AuthSession], Depends(require_csrf)],
) -> tuple[User, AuthSession]:
    """Compose origin-bound CSRF and Admin role checks for configuration writes."""

    if authenticated[0].role != UserRole.ADMIN.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Administrator role required"
        )
    return authenticated


@router.post("/login", response_model=AuthenticatedUser)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: Annotated[Session, Depends(get_db)],
) -> AuthenticatedUser:
    """Authenticate an existing user and issue an opaque HttpOnly cookie."""

    settings = _settings(request)
    throttle = _login_throttle(request)
    client_host = _client_host(request)
    retry_after = throttle.retry_after(client_host, payload.username)
    if retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed sign-in attempts. Try again later.",
            headers={"Retry-After": str(retry_after)},
        )
    user = session.scalar(
        select(User).where(User.username == payload.username, User.active == True)  # noqa: E712
    )
    password = payload.password.get_secret_value()
    if user is None:
        verify_password(password, _DUMMY_PASSWORD_HASH)
        throttle.record_failure(client_host, payload.username)
        request.app.state.logger.warning(
            "Authentication attempt failed", reason="invalid_credentials"
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password"
        )
    if not verify_password(password, user.password_hash):
        throttle.record_failure(client_host, payload.username)
        request.app.state.logger.warning(
            "Authentication attempt failed", reason="invalid_credentials"
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password"
        )

    token = secrets.token_urlsafe(_SESSION_BYTES)
    csrf_token = secrets.token_urlsafe(_CSRF_BYTES)
    now = datetime.now(UTC)
    now_naive = _utc_naive(now)
    # Drop this user's expired server-side sessions; the indexed expiry column bounds the scan.
    session.execute(
        delete(AuthSession).where(
            AuthSession.user_id == user.id,
            AuthSession.expires_at <= now_naive,
        )
    )
    if password_needs_rehash(user.password_hash) and 12 <= len(password) <= 1024:
        user.password_hash = hash_password(password)
    auth_session = AuthSession(
        user_id=user.id,
        token_hash=_sha256(token),
        csrf_hash=_sha256(csrf_token),
        created_at=now_naive,
        expires_at=_utc_naive(now + timedelta(seconds=settings.session_ttl_seconds)),
    )
    session.add(auth_session)
    session.commit()
    throttle.record_success(client_host, payload.username)
    response.set_cookie(
        SESSION_COOKIE_NAME,
        token,
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite="strict",
        max_age=settings.session_ttl_seconds,
        path=SESSION_COOKIE_PATH,
    )
    response.set_cookie(
        CSRF_COOKIE_NAME,
        csrf_token,
        httponly=False,
        secure=settings.session_cookie_secure,
        samesite="strict",
        max_age=settings.session_ttl_seconds,
        path=SESSION_COOKIE_PATH,
    )
    return AuthenticatedUser(
        username=user.username, role=UserRole(user.role), csrf_token=csrf_token
    )


@router.get("/me", response_model=AuthenticatedUser)
def current_user(
    request: Request,
    response: Response,
    authenticated: Annotated[tuple[User, AuthSession], Depends(get_authenticated_session)],
) -> AuthenticatedUser:
    """Return the current principal and renew CSRF state after a browser reload."""

    csrf_token = _csrf_token_for_session(request, authenticated[1].id, authenticated[1].csrf_hash)
    if request.cookies.get(CSRF_COOKIE_NAME) != csrf_token:
        settings = _settings(request)
        response.set_cookie(
            CSRF_COOKIE_NAME,
            csrf_token,
            httponly=False,
            secure=settings.session_cookie_secure,
            samesite="strict",
            max_age=settings.session_ttl_seconds,
            path=SESSION_COOKIE_PATH,
        )
    return AuthenticatedUser(
        username=authenticated[0].username,
        role=UserRole(authenticated[0].role),
        csrf_token=csrf_token,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    authenticated: Annotated[tuple[User, AuthSession], Depends(require_csrf)],
    session: Annotated[Session, Depends(get_db)],
    response: Response,
) -> Response:
    """Revoke the server session and expire its cookie."""

    session.delete(authenticated[1])
    session.commit()
    response.delete_cookie(
        SESSION_COOKIE_NAME, path=SESSION_COOKIE_PATH, httponly=True, samesite="strict"
    )
    response.delete_cookie(
        CSRF_COOKIE_NAME, path=SESSION_COOKIE_PATH, httponly=False, samesite="strict"
    )
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


__all__ = [
    "get_authenticated_session",
    "login",
    "require_admin",
    "require_admin_csrf",
    "require_csrf",
    "router",
]
