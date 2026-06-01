"""JWT token utilities, password hashing, and FastAPI auth dependencies."""

from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Annotated

import bcrypt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import User

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Password hashing — bcrypt, 12 rounds
# ---------------------------------------------------------------------------


def get_password_hash(password: str) -> str:
    """Return a bcrypt hash of *password*."""
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode()


def verify_password(plain: str, hashed: str) -> bool:
    """Return True when *plain* matches the stored bcrypt *hashed* value."""
    try:
        return bcrypt.checkpw(plain.encode(), hashed.encode())
    except Exception:
        return False


# ---------------------------------------------------------------------------
# API key helpers
# ---------------------------------------------------------------------------

_API_KEY_PREFIX = "apk_"


def generate_api_key() -> tuple[str, str]:
    """Create a cryptographically random API key.

    Returns ``(raw_key, hashed_key)``.  Only the hash is persisted; the raw
    key is shown to the user once and then discarded.
    """
    raw = _API_KEY_PREFIX + secrets.token_urlsafe(32)
    return raw, get_password_hash(raw)


# ---------------------------------------------------------------------------
# JWT creation and decoding
# ---------------------------------------------------------------------------

_oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False)


def create_access_token(subject: str, expires_delta: timedelta | None = None) -> str:
    """Return a signed HS256 access token for *subject* (user ID)."""
    settings = get_settings()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.access_token_expire_minutes)
    )
    return jwt.encode(
        {"sub": subject, "exp": expire, "type": "access"},
        settings.secret_key,
        algorithm=settings.algorithm,
    )


def create_refresh_token(subject: str, expires_delta: timedelta | None = None) -> str:
    """Return a signed HS256 refresh token for *subject* (user ID)."""
    settings = get_settings()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(days=settings.refresh_token_expire_days)
    )
    return jwt.encode(
        {"sub": subject, "exp": expire, "type": "refresh"},
        settings.secret_key,
        algorithm=settings.algorithm,
    )


def decode_token(token: str) -> dict:
    """Decode and validate a JWT; raise HTTP 401 on any failure."""
    settings = get_settings()
    try:
        return jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
    except JWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _require_active_user(db: Session, user_id: str) -> User:
    user: User | None = (
        db.query(User)
        .filter(User.id == user_id, User.is_active == True)  # noqa: E712
        .first()
    )
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or account deactivated.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def _lookup_by_api_key(db: Session, raw_key: str) -> User:
    """Scan active users for a bcrypt-matching API key.

    Linear scan is acceptable at small scale; for large user bases, add a
    prefix index or switch to a separate ``api_keys`` table.
    """
    candidates = (
        db.query(User)
        .filter(User.api_key_hash.isnot(None), User.is_active == True)  # noqa: E712
        .all()
    )
    for user in candidates:
        # The query filters api_key_hash.isnot(None), so this is always set.
        if user.api_key_hash and verify_password(raw_key, user.api_key_hash):
            return user
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid API key.",
        headers={"WWW-Authenticate": "Bearer"},
    )


# ---------------------------------------------------------------------------
# FastAPI dependency — resolves Bearer token → authenticated User
# ---------------------------------------------------------------------------


async def get_current_user(
    request: Request,
    token: Annotated[str | None, Depends(_oauth2_scheme)],
    db: Session = Depends(get_db),
) -> User:
    """Resolve a Bearer token to the authenticated :class:`~app.models.User`.

    Accepts two formats:

    * **JWT access token** — HS256-signed token with ``"type": "access"``.
    * **API key** — raw key prefixed with ``apk_``, verified against its
      stored bcrypt hash.

    Raises ``HTTP 401`` when the token is absent, invalid, or expired.
    Sets ``request.state.user_id`` so the rate-limiting key function can
    identify requests by user rather than by IP.
    """
    if token is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Provide a Bearer token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if token.startswith(_API_KEY_PREFIX):
        user = _lookup_by_api_key(db, token)
    else:
        payload = decode_token(token)
        if payload.get("type") != "access":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token type — supply an access token, not a refresh token.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        user_id: str | None = payload.get("sub")
        if not user_id:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token missing subject claim.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        user = _require_active_user(db, user_id)

    request.state.user_id = user.id
    return user


# Readable alias: ``Depends(require_auth)`` is clearer at the call site.
require_auth = get_current_user
