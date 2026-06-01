"""slowapi Limiter instance shared across the application.

The limiter is keyed by the authenticated user's ID, which is stored on
``request.state.user_id`` by ``get_current_user`` in auth.py.  When the
attribute is absent (e.g. a bug in the call path), it falls back to the
client's remote IP so rate limiting still applies.

Storage backend is driven by ``settings.rate_limit_storage_uri``:
  - ``memory://``  (default) — in-process, resets on restart; safe for tests
  - ``redis://...``          — persistent, shared across workers; use in prod
"""

from __future__ import annotations

from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import get_settings


def _user_id_key(request: Request) -> str:
    """Return the authenticated user ID, falling back to remote IP."""
    return getattr(request.state, "user_id", None) or get_remote_address(request)


def _build_limiter() -> Limiter:
    settings = get_settings()
    return Limiter(
        key_func=_user_id_key,
        storage_uri=settings.rate_limit_storage_uri,
        headers_enabled=True,
        enabled=settings.rate_limit_enabled,
    )


limiter: Limiter = _build_limiter()
