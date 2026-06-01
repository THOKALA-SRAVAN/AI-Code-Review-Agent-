"""Authentication router.

URL map (mounted without an extra prefix in main.py):

  POST  /auth/register   Create a new account
  POST  /auth/login      Exchange credentials for JWT tokens
  POST  /auth/refresh    Rotate tokens using a valid refresh token
  GET   /auth/me         Return the authenticated user's profile
  POST  /auth/api-key    Generate (or replace) the caller's API key
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.auth import (
    create_access_token,
    create_refresh_token,
    decode_token,
    generate_api_key,
    get_current_user,
    get_password_hash,
    verify_password,
)
from app.config import get_settings
from app.database import get_db
from app.models import User
from app.schemas import (
    ApiKeyResponse,
    LoginRequest,
    RefreshRequest,
    TokenResponse,
    UserCreate,
    UserResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])


# ---------------------------------------------------------------------------
# POST /auth/register
# ---------------------------------------------------------------------------


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new user account",
    responses={
        409: {"description": "Username or email already registered"},
    },
)
async def register(
    payload: UserCreate,
    db: Session = Depends(get_db),
) -> UserResponse:
    """Register a new account.

    Passwords are hashed with bcrypt (12 rounds) before storage and are never
    retrievable.  Call ``POST /auth/login`` after registration to receive tokens.
    """
    if db.query(User).filter(User.username == payload.username).first():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Username '{payload.username}' is already taken.",
        )
    if db.query(User).filter(User.email == payload.email).first():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Email '{payload.email}' is already registered.",
        )

    user = User(
        username=payload.username,
        email=payload.email,
        hashed_password=get_password_hash(payload.password),
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    logger.info("User registered: id=%s username=%s", user.id, user.username)
    return UserResponse.model_validate(user)


# ---------------------------------------------------------------------------
# POST /auth/login
# ---------------------------------------------------------------------------


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Log in and receive JWT tokens",
    responses={
        401: {"description": "Invalid credentials"},
    },
)
async def login(
    payload: LoginRequest,
    db: Session = Depends(get_db),
) -> TokenResponse:
    """Exchange username + password for an access token and a refresh token.

    * **Access token** — short-lived (default 30 min).  Send it on every
      protected request as ``Authorization: Bearer <token>``.
    * **Refresh token** — long-lived (default 7 days).  Use
      ``POST /auth/refresh`` to get a new access token without re-entering
      credentials.
    """
    user: User | None = db.query(User).filter(User.username == payload.username).first()
    if user is None or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated.",
        )

    settings = get_settings()
    logger.info("User logged in: id=%s username=%s", user.id, user.username)
    return TokenResponse(
        access_token=create_access_token(user.id),
        refresh_token=create_refresh_token(user.id),
        expires_in=settings.access_token_expire_minutes * 60,
    )


# ---------------------------------------------------------------------------
# POST /auth/refresh
# ---------------------------------------------------------------------------


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Rotate tokens using a refresh token",
    responses={
        401: {"description": "Invalid or expired refresh token"},
    },
)
async def refresh_tokens(
    payload: RefreshRequest,
    db: Session = Depends(get_db),
) -> TokenResponse:
    """Return a new access token (and rotated refresh token) from a valid
    refresh token.

    The refresh token is validated by signature, expiry, and ``type`` claim
    but not consumed — it stays valid until natural expiry.  To implement
    single-use refresh tokens, maintain a Redis revocation set and check it
    here.
    """
    token_data = decode_token(payload.refresh_token)
    if token_data.get("type") != "refresh":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Provided token is not a refresh token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id: str | None = token_data.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token missing subject claim.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user: User | None = (
        db.query(User)
        .filter(User.id == user_id, User.is_active == True)  # noqa: E712
        .first()
    )
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or deactivated.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    settings = get_settings()
    logger.info("Tokens rotated for user id=%s", user.id)
    return TokenResponse(
        access_token=create_access_token(user.id),
        refresh_token=create_refresh_token(user.id),
        expires_in=settings.access_token_expire_minutes * 60,
    )


# ---------------------------------------------------------------------------
# GET /auth/me
# ---------------------------------------------------------------------------


@router.get(
    "/me",
    response_model=UserResponse,
    summary="Get the authenticated user's profile",
)
async def get_me(
    current_user: User = Depends(get_current_user),
) -> UserResponse:
    """Return the profile of the currently authenticated user."""
    return UserResponse.model_validate(current_user)


# ---------------------------------------------------------------------------
# POST /auth/api-key
# ---------------------------------------------------------------------------


@router.post(
    "/api-key",
    response_model=ApiKeyResponse,
    summary="Generate an API key",
    responses={
        200: {"description": "New API key — shown once, never retrievable again"},
    },
)
async def create_api_key(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ApiKeyResponse:
    """Generate a new API key for the authenticated user.

    Only the **bcrypt hash** of the key is stored.  The raw key is returned
    exactly once — if you lose it, generate a new one.  Calling this endpoint
    again replaces the previous key (one key per user).

    Use the raw key as a Bearer token:
    ``Authorization: Bearer apk_<key>``
    """
    raw_key, key_hash = generate_api_key()
    current_user.api_key_hash = key_hash
    db.add(current_user)
    db.commit()

    logger.info("API key generated for user id=%s", current_user.id)
    return ApiKeyResponse(
        api_key=raw_key,
        message=(
            "Store this key securely — it will not be shown again. "
            "Authenticate with: Authorization: Bearer <api_key>"
        ),
    )
