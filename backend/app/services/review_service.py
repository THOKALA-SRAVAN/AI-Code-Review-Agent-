"""Review orchestration service.

Coordinates input validation, cache lookup, Ollama LLM review, static
analysis fallback, and database persistence.  All public methods are async;
blocking SQLAlchemy calls are dispatched to a thread pool so the event loop
is never stalled.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any

from fastapi import Depends
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Review, ReviewCache
from app.services.ollama_service import OllamaResult, OllamaService, get_ollama_service

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Canonical lowercase aliases accepted by the API.
SUPPORTED_LANGUAGES: frozenset[str] = frozenset(
    {
        "python",
        "javascript",
        "typescript",
        "java",
        "go",
        "rust",
        "c++",
        "cpp",
        "c",
        "c#",
        "csharp",
        "ruby",
        "php",
        "swift",
        "kotlin",
        "scala",
        "bash",
        "shell",
        "sql",
    }
)

MAX_CODE_BYTES: int = 100 * 1_024  # 100 KB hard ceiling
_SLOW_REVIEW_MS: int = 10_000  # warn when a single review takes longer


# ---------------------------------------------------------------------------
# Input validation
# ---------------------------------------------------------------------------


def _validate_language(language: str) -> str:
    """Return the normalised language string or raise :class:`ValueError`.

    Normalises to lowercase so callers can pass ``"Python"`` or ``"PYTHON"``.
    """
    lang = language.strip().lower()
    if lang not in SUPPORTED_LANGUAGES:
        supported = ", ".join(sorted(SUPPORTED_LANGUAGES))
        raise ValueError(
            f"Language '{language}' is not supported. " f"Supported: {supported}."
        )
    return lang


def _validate_code(code: str) -> None:
    """Raise :class:`ValueError` if *code* violates size constraints."""
    if not code.strip():
        raise ValueError("Code must not be empty or whitespace-only.")
    byte_len = len(code.encode("utf-8"))
    if byte_len > MAX_CODE_BYTES:
        raise ValueError(
            f"Code exceeds the {MAX_CODE_BYTES // 1_024} KB limit "
            f"({byte_len // 1_024} KB submitted). "
            "Please submit a smaller snippet."
        )


# ---------------------------------------------------------------------------
# Static analysis fallback
# Lightweight rule-based checks that run when Ollama is unavailable.
# ---------------------------------------------------------------------------

# (pattern, severity, category, message, suggestion)
_STATIC_RULES: list[tuple[re.Pattern[str], str, str, str, str]] = [
    (
        re.compile(
            r'(?:password|passwd|secret|api_key|token)\s*=\s*["\'][^"\']{4,}["\']',
            re.IGNORECASE,
        ),
        "critical",
        "security",
        "Possible hardcoded credential detected.",
        "Move secrets to environment variables or a secrets manager.",
    ),
    (
        re.compile(r"\beval\s*\(", re.IGNORECASE),
        "high",
        "security",
        "Use of eval() can execute arbitrary code.",
        "Avoid eval(); use safer alternatives such as ast.literal_eval().",
    ),
    (
        re.compile(r"\bexec\s*\(", re.IGNORECASE),
        "high",
        "security",
        "Use of exec() can execute arbitrary code.",
        "Avoid exec(); refactor to call functions directly.",
    ),
    (
        re.compile(r"SELECT\s+\*\s+FROM", re.IGNORECASE),
        "medium",
        "performance",
        "SELECT * fetches all columns, which may be inefficient.",
        "Select only the columns you need.",
    ),
    (
        re.compile(r"#\s*TODO|#\s*FIXME|#\s*HACK|//\s*TODO|//\s*FIXME", re.IGNORECASE),
        "low",
        "maintainability",
        "Unresolved TODO / FIXME comment found.",
        "Resolve or track this as a proper issue before shipping.",
    ),
    (
        re.compile(r".{201,}"),  # any line longer than 200 chars
        "info",
        "style",
        "Line exceeds 200 characters.",
        "Break long lines for readability.",
    ),
]


def _run_static_analysis(code: str, language: str) -> list[dict[str, Any]]:
    """Return a list of issues found by pattern-matching *code*.

    This runs in O(lines × rules) and is intentionally simple — it exists
    only as a safety net when Ollama is unavailable.
    """
    issues: list[dict[str, Any]] = []
    lines = code.splitlines()

    for lineno, line in enumerate(lines, start=1):
        for pattern, severity, category, message, suggestion in _STATIC_RULES:
            if pattern.search(line):
                issues.append(
                    {
                        "severity": severity,
                        "category": category,
                        "line": lineno,
                        "message": message,
                        "suggestion": suggestion,
                        "confidence": 0.75,
                    }
                )
                break  # one issue per line per pass is enough

    if not issues:
        issues.append(
            {
                "severity": "info",
                "category": "maintainability",
                "line": None,
                "message": (
                    "Static analysis found no obvious issues, but the AI reviewer "
                    "was unavailable for a deeper analysis. Please retry."
                ),
                "suggestion": "Ensure Ollama is running at the configured OLLAMA_URL.",
                "confidence": 1.0,
            }
        )

    logger.info(
        "Static analysis complete: language=%s issues=%d", language, len(issues)
    )
    return issues


# ---------------------------------------------------------------------------
# Synchronous DB helpers
# All functions here are sync; they must be called via asyncio.to_thread.
# ---------------------------------------------------------------------------


def _db_find_cached(db: Session, code_hash: str) -> Review | None:
    """Return the cached :class:`Review` for *code_hash*, or ``None``."""
    entry = db.query(ReviewCache).filter(ReviewCache.code_hash == code_hash).first()
    if entry is None:
        return None
    return db.query(Review).filter(Review.id == entry.review_id).first()


def _db_insert_review_and_cache(
    db: Session,
    *,
    code: str,
    language: str,
    user_id: str | None,
    issues: list[dict[str, Any]],
    summary: str,
    processing_time_ms: int,
    code_hash: str,
) -> Review:
    """Persist a new :class:`Review` and its :class:`ReviewCache` entry atomically."""
    review = Review(
        code=code,
        language=language,
        user_id=user_id,
        issues=issues,
        summary=summary,
        processing_time_ms=processing_time_ms,
        cached=False,
    )
    db.add(review)
    db.flush()  # populate review.id before creating the cache FK

    cache_entry = ReviewCache(code_hash=code_hash, review_id=review.id)
    db.add(cache_entry)
    db.commit()
    db.refresh(review)
    return review


def _db_get_review(db: Session, review_id: str) -> Review | None:
    return db.query(Review).filter(Review.id == review_id).first()


def _db_get_history(
    db: Session,
    user_id: str,
    limit: int,
    offset: int,
) -> list[Review]:
    return (
        db.query(Review)
        .filter(Review.user_id == user_id)
        .order_by(desc(Review.created_at))
        .limit(limit)
        .offset(offset)
        .all()
    )


# ---------------------------------------------------------------------------
# ReviewService
# ---------------------------------------------------------------------------


class ReviewService:
    """Orchestrates the full review lifecycle for a single request.

    Designed for per-request instantiation via :func:`get_review_service`.
    """

    def __init__(self, db: Session, ollama: OllamaService) -> None:
        self._db = db
        self._ollama = ollama

    # ------------------------------------------------------------------
    # Public async API
    # ------------------------------------------------------------------

    async def submit_review(
        self,
        code: str,
        language: str,
        user_id: str | None = None,
    ) -> Review:
        """Validate → cache lookup → LLM review → persist → return.

        Args:
            code:     Raw source code to review.
            language: Programming language (normalised to lowercase).
            user_id:  Optional user UUID for ownership tracking.

        Returns:
            A fully persisted :class:`~app.models.Review` ORM instance.
            When served from cache the in-memory ``cached`` attribute is
            set to ``True`` without touching the database record.

        Raises:
            ValueError: Input fails validation (mapped to HTTP 400).
            RuntimeError: Database write fails (mapped to HTTP 500).
        """
        language = _validate_language(language)
        _validate_code(code)

        code_hash = ReviewCache.make_hash(code, language)
        logger.debug(
            "submit_review: hash=%s language=%s code_bytes=%d user=%s",
            code_hash[:12],
            language,
            len(code.encode()),
            user_id or "anonymous",
        )

        # ---- Cache hit ----
        cached = await asyncio.to_thread(_db_find_cached, self._db, code_hash)
        if cached is not None:
            logger.info("Cache hit: hash=%s review_id=%s", code_hash[:12], cached.id)
            cached.cached = True  # signal to caller without a DB write
            return cached

        # ---- LLM review ----
        logger.info(
            "Cache miss — calling Ollama: language=%s code_bytes=%d",
            language,
            len(code.encode()),
        )
        wall_start = time.perf_counter()
        ollama_result: OllamaResult = await self._ollama.generate_review(code, language)
        elapsed_ms = int((time.perf_counter() - wall_start) * 1_000)

        if elapsed_ms > _SLOW_REVIEW_MS:
            logger.warning(
                "Slow review: %dms for language=%s code_bytes=%d",
                elapsed_ms,
                language,
                len(code.encode()),
            )

        # ---- Static analysis fallback ----
        # prompt_tokens == 0 means Ollama never actually ran (service error).
        if ollama_result.prompt_tokens == 0:
            logger.warning(
                "Ollama returned no token counts — supplementing with static analysis"
            )
            static_issues = await asyncio.to_thread(
                _run_static_analysis, code, language
            )
            # Merge: static issues go first so the client sees them even if
            # the Ollama "service unavailable" issue is also present.
            combined = static_issues + [
                i
                for i in ollama_result.issues
                if "temporarily unavailable" not in i.get("message", "")
            ]
            ollama_result = OllamaResult(
                issues=combined,
                summary=ollama_result.summary,
                processing_time_ms=elapsed_ms,
                prompt_tokens=0,
                completion_tokens=0,
                raw_response=ollama_result.raw_response,
            )

        # ---- Persist ----
        try:
            review = await asyncio.to_thread(
                _db_insert_review_and_cache,
                self._db,
                code=code,
                language=language,
                user_id=user_id,
                issues=ollama_result.issues,
                summary=ollama_result.summary,
                processing_time_ms=elapsed_ms,
                code_hash=code_hash,
            )
        except Exception as exc:
            logger.exception(
                "DB error persisting review: hash=%s language=%s — %s",
                code_hash[:12],
                language,
                exc,
            )
            raise RuntimeError("Failed to save review. Please try again.") from exc

        logger.info(
            "Review saved: review_id=%s issues=%d elapsed_ms=%d",
            review.id,
            len(review.issues),
            elapsed_ms,
        )
        return review

    async def get_review(self, review_id: str) -> Review:
        """Fetch a single review by primary key.

        Args:
            review_id: UUID string of the review.

        Returns:
            The :class:`~app.models.Review` ORM instance.

        Raises:
            FileNotFoundError: Mapped to HTTP 404 by the global exception handler.
        """
        review = await asyncio.to_thread(_db_get_review, self._db, review_id)
        if review is None:
            raise FileNotFoundError(f"Review '{review_id}' not found.")
        logger.debug(
            "get_review: found review_id=%s language=%s", review_id, review.language
        )
        return review

    async def get_user_history(
        self,
        user_id: str,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Review]:
        """Return the user's most recent reviews, newest first.

        Args:
            user_id: UUID of the requesting user.
            limit:   Page size.  Clamped to [1, 200].
            offset:  Number of rows to skip (for pagination).

        Returns:
            Possibly-empty list of :class:`~app.models.Review` instances.
        """
        limit = min(max(1, limit), 200)
        offset = max(0, offset)

        reviews = await asyncio.to_thread(
            _db_get_history, self._db, user_id, limit, offset
        )
        logger.debug(
            "get_user_history: user_id=%s returned=%d limit=%d offset=%d",
            user_id,
            len(reviews),
            limit,
            offset,
        )
        return reviews


# ---------------------------------------------------------------------------
# FastAPI dependency
# ---------------------------------------------------------------------------


def get_review_service(
    db: Session = Depends(get_db),
    ollama: OllamaService = Depends(get_ollama_service),
) -> ReviewService:
    """Inject a :class:`ReviewService` into route handlers.

    SQLAlchemy session and OllamaService singleton are resolved by FastAPI's
    dependency injection system, giving each request its own DB session.
    """
    return ReviewService(db=db, ollama=ollama)
