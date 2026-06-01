"""FastAPI application entry point.

Wires together middleware, exception handlers, lifespan events,
and all API routers under the /api/v1 prefix.
"""

import asyncio
import logging
import logging.config
import time
import traceback
import uuid
from contextlib import asynccontextmanager
from typing import AsyncGenerator

import redis as redis_client
import requests as http_requests
from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from fastapi.openapi.utils import get_openapi
from pydantic import ValidationError
from slowapi.errors import RateLimitExceeded
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from app.config import get_settings
from app.database import check_db_connection, create_tables
from app.rate_limit import limiter
from app.schemas import ErrorResponse, HealthResponse

# Routers
from app.routers import analytics
from app.routers import auth as auth_router
from app.routers import code_review
from app.routers import health as health_router
from app.routers import webhooks as webhooks_router

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

_LOG_CONFIG: dict = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "json": {
            "format": (
                "%(asctime)s | %(levelname)-8s | %(name)s | "
                "request_id=%(request_id)s | %(message)s"
            ),
            "datefmt": "%Y-%m-%dT%H:%M:%S",
        },
        "plain": {
            "format": "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            "datefmt": "%Y-%m-%dT%H:%M:%S",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "plain",
            "stream": "ext://sys.stdout",
        },
    },
    "root": {
        "level": "INFO",
        "handlers": ["console"],
    },
    "loggers": {
        "uvicorn": {"propagate": True},
        "uvicorn.access": {"propagate": True},
        "sqlalchemy.engine": {"level": "WARNING", "propagate": True},
    },
}


def _configure_logging(debug: bool = False) -> None:
    """Apply logging config and escalate to DEBUG level when requested."""
    logging.config.dictConfig(_LOG_CONFIG)
    if debug:
        logging.getLogger().setLevel(logging.DEBUG)
        logging.getLogger("sqlalchemy.engine").setLevel(logging.INFO)


# Module-level logger (configured during lifespan startup)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Service health probes
# ---------------------------------------------------------------------------


def _probe_database() -> str:
    """Return 'ok' or 'error' for the database connection."""
    return check_db_connection()


def _probe_redis() -> str:
    """Return 'ok' or 'error' for the Redis connection."""
    try:
        settings = get_settings()
        r = redis_client.from_url(settings.redis_url, socket_connect_timeout=3)
        r.ping()
        return "ok"
    except Exception as exc:
        logger.warning("Redis probe failed: %s", exc)
        return "error"


def _probe_ollama() -> str:
    """Return 'ok' or 'error' for the Ollama service."""
    try:
        settings = get_settings()
        resp = http_requests.get(
            f"{settings.ollama_url}/api/tags",
            timeout=5,
        )
        resp.raise_for_status()
        return "ok"
    except Exception as exc:
        logger.warning("Ollama probe failed: %s", exc)
        return "error"


async def _check_all_services() -> dict[str, str]:
    """Run all service probes concurrently and return a status dict."""
    db, redis, ollama = await asyncio.gather(
        asyncio.to_thread(_probe_database),
        asyncio.to_thread(_probe_redis),
        asyncio.to_thread(_probe_ollama),
    )
    return {"database": db, "redis": redis, "ollama": ollama}


# ---------------------------------------------------------------------------
# Lifespan (startup / shutdown)
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Handle startup and graceful shutdown."""
    settings = get_settings()
    _configure_logging(debug=settings.debug)

    logger.info(
        "Starting %s v%s [%s]",
        settings.app_name,
        settings.app_version,
        settings.environment,
    )

    # --- Startup ---
    create_tables()

    statuses = await _check_all_services()
    for service, st in statuses.items():
        level = logging.INFO if st == "ok" else logging.WARNING
        logger.log(level, "Service check — %s: %s", service, st)

    if statuses["database"] != "ok":
        # Database is required; abort startup so the process restarts cleanly
        raise RuntimeError("Database is unavailable — refusing to start")

    logger.info("Application startup complete")

    yield  # app is running

    # --- Shutdown ---
    logger.info("Application shutting down")


# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------

settings = get_settings()

app = FastAPI(
    title="AI Code Review Agent",
    version="1.0.0",
    description=(
        "Production-grade AI-powered code review API backed by a local Ollama LLM.\n\n"
        "Submit code snippets in any supported language and receive structured feedback "
        "including security issues, performance hotspots, style violations, and actionable "
        "suggestions — all with zero external API costs.\n\n"
        "**Quick start**\n"
        "```\n"
        "POST /api/v1/reviews/submit\n"
        '{ "code": "def foo(): pass", "language": "python" }\n'
        "```"
    ),
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
    # Suppress the default 422 handler so our custom one takes over
    responses={
        400: {"model": ErrorResponse, "description": "Bad request / validation error"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        500: {"model": ErrorResponse, "description": "Internal server error"},
    },
)

# Attach rate limiter so @limiter.limit() decorators can resolve it.
app.state.limiter = limiter


# ---------------------------------------------------------------------------
# Custom OpenAPI schema (adds contact / licence metadata)
# ---------------------------------------------------------------------------


def _custom_openapi() -> dict:
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        routes=app.routes,
        contact={
            "name": "AI Code Reviewer",
            "url": "https://github.com/your-org/ai-code-reviewer",
        },
        license_info={"name": "MIT"},
        tags=[
            {
                "name": "reviews",
                "description": "Submit code and retrieve review results",
            },
            {
                "name": "analytics",
                "description": "Aggregated usage statistics and trends",
            },
            {
                "name": "health",
                "description": "Service liveness and readiness probes",
            },
        ],
    )
    app.openapi_schema = schema
    return schema


app.openapi = _custom_openapi  # type: ignore[method-assign]


# ---------------------------------------------------------------------------
# Middleware — registration order matters.
# Starlette wraps in reverse order: last registered = outermost (first to run).
# Desired order (outermost → innermost): CORS → RequestID → RequestLogging
# So we register: RequestLogging first, then RequestID, then CORS last.
# ---------------------------------------------------------------------------


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """Log method, path, status code, and wall-clock time for every request."""

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        start = time.perf_counter()
        request_id = (
            request.state.request_id if hasattr(request.state, "request_id") else "-"
        )

        logger.info(
            "→ %s %s  request_id=%s  client=%s",
            request.method,
            request.url.path,
            request_id,
            request.client.host if request.client else "unknown",
        )

        try:
            response = await call_next(request)
        except Exception as exc:
            elapsed_ms = int((time.perf_counter() - start) * 1000)
            logger.error(
                "✗ %s %s  request_id=%s  error=%s  elapsed_ms=%d\n%s",
                request.method,
                request.url.path,
                request_id,
                exc,
                elapsed_ms,
                traceback.format_exc(),
            )
            raise

        elapsed_ms = int((time.perf_counter() - start) * 1000)
        logger.info(
            "← %s %s  request_id=%s  status=%d  elapsed_ms=%d",
            request.method,
            request.url.path,
            request_id,
            response.status_code,
            elapsed_ms,
        )
        response.headers["X-Process-Time-Ms"] = str(elapsed_ms)
        return response


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Attach a unique request ID to every request for distributed tracing."""

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response


# Register innermost first
app.add_middleware(RequestLoggingMiddleware)
app.add_middleware(RequestIDMiddleware)

# CORS — outermost so it handles OPTIONS preflight before anything else
_cors_origins = ["*"] if settings.is_development else settings.allowed_origins

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=not settings.is_development,  # credentials require explicit origins
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=[
        "X-Request-ID",
        "X-Process-Time-Ms",
        "X-RateLimit-Limit",
        "X-RateLimit-Remaining",
        "X-RateLimit-Reset",
    ],
)


# ---------------------------------------------------------------------------
# Exception handlers
# ---------------------------------------------------------------------------


def _error_response(detail: str, code: str, status_code: int) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=ErrorResponse(detail=detail, code=code).model_dump(),
    )


@app.exception_handler(RateLimitExceeded)
async def _rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    logger.warning("Rate limit exceeded on %s: %s", request.url.path, exc.detail)
    response = JSONResponse(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        content=ErrorResponse(
            detail=f"Rate limit exceeded: {exc.detail}",
            code="RATE_LIMIT_EXCEEDED",
        ).model_dump(),
        headers={"Retry-After": "60"},
    )
    # Inject X-RateLimit-* headers when a previous limit window stat is available.
    view_limit = getattr(request.state, "view_rate_limit", None)
    if view_limit is not None:
        response = request.app.state.limiter._inject_headers(response, view_limit)
    return response


@app.exception_handler(ValidationError)
async def _pydantic_validation_handler(
    request: Request, exc: ValidationError
) -> JSONResponse:
    """Translate Pydantic validation errors into structured 422 responses."""
    errors = exc.errors()
    detail = errors[0].get("msg", str(exc)) if errors else str(exc)
    logger.warning("Validation error on %s: %s", request.url.path, exc)
    return _error_response(detail=detail, code="VALIDATION_ERROR", status_code=422)


@app.exception_handler(ValueError)
async def _value_error_handler(request: Request, exc: ValueError) -> JSONResponse:
    logger.warning("Bad request on %s: %s", request.url.path, exc)
    return _error_response(
        detail=str(exc),
        code="BAD_REQUEST",
        status_code=status.HTTP_400_BAD_REQUEST,
    )


@app.exception_handler(FileNotFoundError)
async def _not_found_handler(request: Request, exc: FileNotFoundError) -> JSONResponse:
    logger.warning("Not found on %s: %s", request.url.path, exc)
    return _error_response(
        detail=str(exc) or "The requested resource was not found.",
        code="NOT_FOUND",
        status_code=status.HTTP_404_NOT_FOUND,
    )


@app.exception_handler(Exception)
async def _generic_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    request_id = getattr(request.state, "request_id", "-")
    logger.error(
        "Unhandled exception on %s  request_id=%s\n%s",
        request.url.path,
        request_id,
        traceback.format_exc(),
    )
    return _error_response(
        detail="An unexpected error occurred. Please try again later.",
        code="INTERNAL_ERROR",
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
    )


# ---------------------------------------------------------------------------
# Core endpoints (not versioned — infrastructure-level)
# ---------------------------------------------------------------------------


@app.get("/metrics", include_in_schema=False)
async def prometheus_metrics() -> Response:
    """Prometheus scrape endpoint — exposes all registered metrics."""
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get(
    "/",
    include_in_schema=False,
    summary="Root redirect",
)
async def _root() -> RedirectResponse:
    """Redirect bare root requests to the interactive API docs."""
    return RedirectResponse(url="/docs", status_code=status.HTTP_302_FOUND)


@app.get(
    "/health",
    response_model=HealthResponse,
    tags=["health"],
    summary="Service health check",
    description=(
        "Returns the liveness status of the API and its three backing services: "
        "database, Redis cache, and Ollama LLM.\n\n"
        "- `ok` — service is reachable and responding normally\n"
        "- `error` — service is unreachable or returned an error\n\n"
        "The overall `status` field is `ok` only when **all** services are healthy."
    ),
)
async def health_check() -> HealthResponse:
    """Probe all backing services and return an aggregated health report."""
    statuses = await _check_all_services()
    overall = "ok" if all(v == "ok" for v in statuses.values()) else "degraded"
    return HealthResponse(
        status=overall,
        version=settings.app_version,
        environment=settings.environment,
        **statuses,
    )


# ---------------------------------------------------------------------------
# Routers
# ---------------------------------------------------------------------------

# Auth endpoints live at /auth/* (no version prefix — they are infrastructure)
app.include_router(auth_router.router)

app.include_router(health_router.router, prefix="/api/v1", tags=["health"])
app.include_router(code_review.router, prefix="/api/v1", tags=["reviews"])
app.include_router(analytics.router, prefix="/api/v1", tags=["analytics"])
# Webhooks have no version prefix — GitHub needs a stable URL.
app.include_router(webhooks_router.router)
