"""Code review API router.

Full URL map (combined with the /api/v1 prefix in main.py):

  POST   /api/v1/reviews/submit          Submit code for AI review
  GET    /api/v1/reviews/history         Paginated review history for the caller
  GET    /api/v1/reviews/{review_id}     Fetch a single completed review
  DELETE /api/v1/reviews/{review_id}     Delete a review the caller owns

Route ordering is intentional: literal paths (/submit, /history) are
registered before the parameterised path (/{review_id}) so FastAPI never
mistakes the literal segments for review IDs.

All routes require a valid Bearer token (JWT or API key) via require_auth.
"""

import asyncio
import logging
from typing import Any

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from sqlalchemy.orm import Session

from app.auth import require_auth
from app.database import get_db
from app.metrics import (
    cache_hits_total,
    cache_misses_total,
    review_duration_ms,
    reviews_total,
)
from app.models import Review, User
from app.rate_limit import limiter
from app.schemas import (
    CodeReviewRequest,
    ErrorResponse,
    IssueSchema,
    ReviewResponse,
    ReviewStatus,
    ReviewSummary,
)
from app.services.review_service import ReviewService, get_review_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/reviews")


# ---------------------------------------------------------------------------
# Response builder
# ---------------------------------------------------------------------------


def _to_response(review: Review) -> ReviewResponse:
    """Convert a Review ORM instance to a ReviewResponse.

    Issues stored as raw dicts in the JSON column are validated through
    IssueSchema.model_validate so unexpected fields are stripped before the
    data leaves the service layer.
    """
    try:
        issues = [IssueSchema.model_validate(i) for i in (review.issues or [])]
    except Exception as exc:
        logger.warning("Could not parse issues for review_id=%s: %s", review.id, exc)
        issues = []

    return ReviewResponse(
        review_id=review.id,
        status=ReviewStatus.COMPLETED,
        issues=issues,
        summary=review.summary,
        processing_time_ms=review.processing_time_ms,
        cached=review.cached,
    )


# ---------------------------------------------------------------------------
# POST /submit
# ---------------------------------------------------------------------------

_SUBMIT_EXAMPLE: dict[str, Any] = {
    "python_function": {
        "summary": "Python function with issues",
        "value": {
            "code": (
                "import os\n\n"
                "def get_user(id):\n"
                "    password = 'hunter2'\n"  # noqa: S105
                '    query = f"SELECT * FROM users WHERE id = {id}"\n'
                "    return eval(query)\n"
            ),
            "language": "python",
            "context": {"file": "db.py"},
        },
    },
    "clean_go": {
        "summary": "Clean Go snippet (no issues expected)",
        "value": {
            "code": ("func Add(a, b int) int {\n" "    return a + b\n" "}\n"),
            "language": "go",
        },
    },
}


@router.post(
    "/submit",
    response_model=ReviewResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Submit code for review",
    response_description="Review accepted; result included when processing completes",
    responses={
        202: {"description": "Review accepted and result returned"},
        400: {"model": ErrorResponse, "description": "Invalid language or code"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        422: {
            "model": ErrorResponse,
            "description": "Request body fails schema validation",
        },
        429: {"model": ErrorResponse, "description": "Rate limit exceeded"},
        500: {"model": ErrorResponse, "description": "Unexpected server error"},
    },
    openapi_extra={
        "requestBody": {"content": {"application/json": {"examples": _SUBMIT_EXAMPLE}}}
    },
)
@limiter.limit("10/minute")
@limiter.limit("100/day")
async def submit_review(
    request: Request,
    response: Response,
    payload: CodeReviewRequest,
    current_user: User = Depends(require_auth),
    service: ReviewService = Depends(get_review_service),
) -> ReviewResponse:
    """Submit a code snippet for AI-powered review.

    **Processing**
    Synchronous from the caller's perspective — the full result is returned in
    the 202 body.  The 202 status allows future async processing without a
    client-side change.

    **Caching**
    Results are keyed by ``SHA-256(language + code)``.  Identical submissions
    return within milliseconds with ``"cached": true``.

    **Fallback**
    When Ollama is unreachable a lightweight static-analysis pass runs instead.
    """
    request_id: str = getattr(request.state, "request_id", "-")
    logger.info(
        "submit_review start: language=%s code_len=%d user=%s request_id=%s",
        payload.language,
        len(payload.code),
        current_user.id,
        request_id,
    )

    try:
        review = await service.submit_review(
            code=payload.code,
            language=payload.language,
            user_id=current_user.id,
        )
    except ValueError:
        logger.warning(
            "submit_review validation error: language=%s request_id=%s",
            payload.language,
            request_id,
            exc_info=True,
        )
        raise
    except RuntimeError:
        logger.error(
            "submit_review server error: request_id=%s", request_id, exc_info=True
        )
        raise

    logger.info(
        "submit_review done: review_id=%s issues=%d cached=%s elapsed_ms=%s request_id=%s",
        review.id,
        len(review.issues or []),
        review.cached,
        review.processing_time_ms,
        request_id,
    )

    # Record Prometheus metrics
    reviews_total.labels(
        language=payload.language, cached=str(review.cached).lower()
    ).inc()
    if review.processing_time_ms is not None:
        review_duration_ms.labels(language=payload.language).observe(
            review.processing_time_ms
        )
    if review.cached:
        cache_hits_total.inc()
    else:
        cache_misses_total.inc()

    return _to_response(review)


# ---------------------------------------------------------------------------
# GET /history   — MUST be declared before GET /{review_id}
# ---------------------------------------------------------------------------


@router.get(
    "/history",
    response_model=list[ReviewSummary],
    summary="Get review history",
    response_description="Paginated list of the caller's past reviews, newest first",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        500: {"model": ErrorResponse, "description": "Unexpected server error"},
    },
)
async def get_history(
    request: Request,
    current_user: User = Depends(require_auth),
    limit: int = Query(
        default=50,
        ge=1,
        le=200,
        description="Maximum number of records to return (1–200)",
    ),
    offset: int = Query(
        default=0,
        ge=0,
        description="Number of records to skip for pagination",
    ),
    service: ReviewService = Depends(get_review_service),
) -> list[ReviewSummary]:
    """Return the caller's review history, sorted newest-first.

    **Pagination**
    Use ``limit`` and ``offset`` for cursor-free pagination:
    - Page 1: ``?limit=50&offset=0``
    - Page 2: ``?limit=50&offset=50``

    Returns an empty list when the user has no reviews — never a 404.
    """
    request_id: str = getattr(request.state, "request_id", "-")
    logger.info(
        "get_history: user=%s limit=%d offset=%d request_id=%s",
        current_user.id,
        limit,
        offset,
        request_id,
    )

    reviews = await service.get_user_history(
        user_id=current_user.id, limit=limit, offset=offset
    )

    logger.info(
        "get_history done: user=%s returned=%d request_id=%s",
        current_user.id,
        len(reviews),
        request_id,
    )
    return [
        ReviewSummary(
            review_id=r.id,
            language=r.language,
            issue_count=len(r.issues or []),
            cached=r.cached,
            created_at=r.created_at,
        )
        for r in reviews
    ]


# ---------------------------------------------------------------------------
# GET /{review_id}
# ---------------------------------------------------------------------------


@router.get(
    "/{review_id}",
    response_model=ReviewResponse,
    summary="Get a review by ID",
    response_description="Full review result including all issues and summary",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        404: {"model": ErrorResponse, "description": "Review not found"},
        500: {"model": ErrorResponse, "description": "Unexpected server error"},
    },
)
async def get_review(
    review_id: str,
    request: Request,
    current_user: User = Depends(require_auth),  # noqa: ARG001
    service: ReviewService = Depends(get_review_service),
) -> ReviewResponse:
    """Fetch the full result of a previously submitted review.

    Any authenticated user may retrieve a review by UUID — ownership is not
    checked here because UUIDs are effectively unguessable.  Ownership is
    enforced on DELETE and history endpoints.
    """
    request_id: str = getattr(request.state, "request_id", "-")
    logger.info("get_review: review_id=%s request_id=%s", review_id, request_id)

    try:
        review = await service.get_review(review_id)
    except FileNotFoundError:
        logger.info(
            "get_review not found: review_id=%s request_id=%s", review_id, request_id
        )
        raise

    logger.debug(
        "get_review done: review_id=%s issues=%d cached=%s request_id=%s",
        review.id,
        len(review.issues or []),
        review.cached,
        request_id,
    )
    return _to_response(review)


# ---------------------------------------------------------------------------
# DELETE /{review_id}
# ---------------------------------------------------------------------------


def _sync_fetch_and_delete(db: Session, review_id: str, caller_user_id: str) -> None:
    """Fetch, authorise, and delete a review in one synchronous transaction.

    Raises:
        FileNotFoundError: Review does not exist (→ 404).
        PermissionError:   Caller does not own the review (→ 403).
    """
    review: Review | None = db.query(Review).filter(Review.id == review_id).first()
    if review is None:
        raise FileNotFoundError(f"Review '{review_id}' not found.")

    if review.user_id != caller_user_id:
        raise PermissionError(f"Review '{review_id}' belongs to a different user.")

    # ORM cascade (defined on Review.cache_entry) removes the ReviewCache row.
    db.delete(review)
    db.commit()


@router.delete(
    "/{review_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Delete a review",
    response_description="Review deleted; no content returned",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Caller does not own this review"},
        404: {"model": ErrorResponse, "description": "Review not found"},
        500: {"model": ErrorResponse, "description": "Unexpected server error"},
    },
)
async def delete_review(
    review_id: str,
    request: Request,
    current_user: User = Depends(require_auth),
    db: Session = Depends(get_db),
) -> Response:
    """Delete a review that the caller owns.

    The caller's identity is determined by the Bearer token — no header needed.
    Returns ``204 No Content`` on success.  The linked cache entry is removed
    automatically by the database cascade.
    """
    request_id: str = getattr(request.state, "request_id", "-")
    logger.info(
        "delete_review: review_id=%s user=%s request_id=%s",
        review_id,
        current_user.id,
        request_id,
    )

    try:
        await asyncio.to_thread(_sync_fetch_and_delete, db, review_id, current_user.id)
    except FileNotFoundError:
        logger.info(
            "delete_review not found: review_id=%s request_id=%s",
            review_id,
            request_id,
        )
        raise
    except PermissionError as exc:
        logger.warning(
            "delete_review forbidden: review_id=%s user=%s request_id=%s",
            review_id,
            current_user.id,
            request_id,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc

    logger.info(
        "delete_review done: review_id=%s user=%s request_id=%s",
        review_id,
        current_user.id,
        request_id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
