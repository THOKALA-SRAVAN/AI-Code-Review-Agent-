"""Shared pytest fixtures for the AI Code Reviewer test suite.

Import order matters: environment variables MUST be set before any app
module is imported so that @lru_cache in config.py picks up test values
and database.py creates its engine with the right URL.
"""

from __future__ import annotations

import os

# ── Set test environment BEFORE any app import ────────────────────────────
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["ENVIRONMENT"] = "testing"
os.environ["SECRET_KEY"] = "test-secret-key-not-for-production"
os.environ["DEBUG"] = "false"
os.environ["REDIS_URL"] = "redis://localhost:6379"
os.environ["OLLAMA_URL"] = "http://localhost:11434"
# Rate limiting uses in-memory storage and is disabled by default in tests so
# that submit-heavy test classes don't exhaust per-minute/day counters.
os.environ["RATE_LIMIT_STORAGE_URI"] = "memory://"
os.environ["RATE_LIMIT_ENABLED"] = "false"

# ── Standard-library imports ──────────────────────────────────────────────
from unittest.mock import AsyncMock, MagicMock, patch

# ── Third-party imports ───────────────────────────────────────────────────
import pytest
from fastapi import Depends, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

# ── App imports (after env vars are set) ─────────────────────────────────
from app.auth import require_auth
from app.database import Base, get_db
from app.main import app
from app.models import (  # noqa: F401 — needed for Base.metadata
    Review,
    ReviewCache,
    User,
)
from app.services.github_service import GitHubService, PRFile, get_github_service
from app.services.ollama_service import OllamaResult, OllamaService, get_ollama_service

# Fixed ID used when no X-User-Id header is present in tests
_TEST_USER_ID = "testuser-default-0000-0000-000000000000"

# ---------------------------------------------------------------------------
# In-memory test database
#
# StaticPool: every engine.connect() call returns the same underlying SQLite
# connection, so all sessions share one in-memory database.  This lets the
# test session (test_db) and the override_get_db closure both operate on the
# same data without needing a file.
# ---------------------------------------------------------------------------

TEST_ENGINE = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)

TestingSession = sessionmaker(
    bind=TEST_ENGINE,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
)


@pytest.fixture(scope="session", autouse=True)
def setup_test_database():
    """Create all ORM tables once for the entire test session."""
    Base.metadata.create_all(bind=TEST_ENGINE)
    yield
    Base.metadata.drop_all(bind=TEST_ENGINE)


@pytest.fixture()
def test_db(setup_test_database):
    """Provide a function-scoped SQLAlchemy session.

    All rows are deleted after each test so tests start with a clean slate.
    Deletion happens in reverse FK-dependency order to avoid constraint errors.
    """
    session = TestingSession()
    yield session
    session.close()

    # Wipe all data between tests (reverse sorted_tables = children before parents)
    cleanup = TestingSession()
    try:
        for table in reversed(Base.metadata.sorted_tables):
            cleanup.execute(table.delete())
        cleanup.commit()
    finally:
        cleanup.close()


# ---------------------------------------------------------------------------
# Ollama mocks
# ---------------------------------------------------------------------------

#: Canned LLM result returned by the default mock.
MOCK_OLLAMA_RESULT = OllamaResult(
    issues=[
        {
            "severity": "high",
            "category": "security",
            "line": 4,
            "message": "Hardcoded credential detected.",
            "suggestion": "Move secrets to environment variables.",
            "confidence": 0.95,
        },
        {
            "severity": "medium",
            "category": "performance",
            "line": 6,
            "message": "eval() is slow and dangerous.",
            "suggestion": "Replace eval() with a direct function call.",
            "confidence": 0.80,
        },
    ],
    summary="Two issues found: one security and one performance.",
    processing_time_ms=1_500,
    prompt_tokens=150,
    completion_tokens=300,
    raw_response='{"issues": [...], "summary": "Two issues found."}',
)


@pytest.fixture()
def mock_ollama() -> MagicMock:
    """OllamaService mock that returns a canned, successful review."""
    mock = MagicMock(spec=OllamaService)
    mock.generate_review = AsyncMock(return_value=MOCK_OLLAMA_RESULT)
    mock.health_check = AsyncMock(return_value=True)
    return mock


@pytest.fixture()
def mock_ollama_down() -> MagicMock:
    """OllamaService mock that simulates the LLM service being unreachable."""
    mock = MagicMock(spec=OllamaService)
    mock.health_check = AsyncMock(return_value=False)
    mock.generate_review = AsyncMock(
        return_value=OllamaService._fallback_result("Connection refused", 50)
    )
    return mock


# ---------------------------------------------------------------------------
# TestClient factory
# ---------------------------------------------------------------------------


def _make_user_on_demand(user_id: str, db: Session) -> User:
    """Return an existing User or create an ephemeral one for test purposes."""
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        safe_name = f"t_{user_id}"[:50]
        user = User(
            id=user_id,
            username=safe_name,
            email=f"{user_id[:40]}@test.local",
            hashed_password="!disabled",  # never used — auth is bypassed in tests
            is_active=True,
        )
        db.add(user)
        db.commit()
    return user


def _build_test_client(db_session, ollama_mock) -> TestClient:
    """Return a configured TestClient with dependency overrides applied.

    Patches:
    - ``get_db``             → per-test in-memory SQLite session
    - ``get_ollama_service`` → provided mock
    - ``require_auth``       → reads X-User-Id header (creates user on demand);
                               falls back to a fixed default test user when the
                               header is absent.  This lets all existing tests
                               work without real JWT tokens.
    - ``create_tables`` / ``_check_all_services`` → no-ops
    """

    def _override_db():
        yield db_session

    def _auth_override(request: Request, db: Session = Depends(get_db)) -> User:
        user_id = request.headers.get("x-user-id", _TEST_USER_ID)
        user = _make_user_on_demand(user_id, db)
        request.state.user_id = user.id  # for rate-limiting key function
        return user

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_ollama_service] = lambda: ollama_mock
    app.dependency_overrides[require_auth] = _auth_override

    with (
        patch(
            "app.main._check_all_services",
            new_callable=AsyncMock,
            return_value={"database": "ok", "redis": "ok", "ollama": "ok"},
        ),
        patch("app.main.create_tables"),
    ):
        with TestClient(app, raise_server_exceptions=True) as client:
            yield client

    app.dependency_overrides.clear()


@pytest.fixture()
def test_client(test_db, mock_ollama):
    """TestClient backed by a healthy mock Ollama."""
    yield from _build_test_client(test_db, mock_ollama)


@pytest.fixture()
def test_client_ollama_down(test_db, mock_ollama_down):
    """TestClient where Ollama is unavailable (triggers static-analysis fallback)."""
    yield from _build_test_client(test_db, mock_ollama_down)


@pytest.fixture()
def unauthenticated_client(test_db, mock_ollama):
    """TestClient WITHOUT the auth override — used to verify 401 responses.

    ``require_auth`` is intentionally NOT overridden so that requests without
    a valid Bearer token are rejected with HTTP 401.
    """

    def _override_db():
        yield test_db

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_ollama_service] = lambda: mock_ollama
    # require_auth is left in place

    with (
        patch(
            "app.main._check_all_services",
            new_callable=AsyncMock,
            return_value={"database": "ok", "redis": "ok", "ollama": "ok"},
        ),
        patch("app.main.create_tables"),
    ):
        with TestClient(app, raise_server_exceptions=True) as client:
            yield client

    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# GitHub webhook fixtures
# ---------------------------------------------------------------------------

#: Default canned response posted as a PR comment.
MOCK_COMMENT_URL = "https://github.com/owner/repo/pull/42#issuecomment-999"


@pytest.fixture()
def mock_github_service() -> MagicMock:
    """GitHubService mock with one reviewable Python file and a working comment post."""
    mock = MagicMock(spec=GitHubService)
    mock.verify_signature.return_value = True
    mock.get_pr_files.return_value = [
        PRFile(filename="src/app.py", status="modified"),
        PRFile(filename="README.md", status="modified"),  # .md → no language → skipped
        PRFile(filename="src/gone.py", status="removed"),  # removed → skipped
    ]
    mock.get_file_content.return_value = "def add(a, b):\n    return a + b\n"
    mock.post_pr_comment.return_value = MOCK_COMMENT_URL
    return mock


def _build_webhook_client(db_session, ollama_mock, github_mock) -> TestClient:
    """TestClient wired for webhook tests — no require_auth override needed."""

    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_ollama_service] = lambda: ollama_mock
    app.dependency_overrides[get_github_service] = lambda: github_mock

    with (
        patch(
            "app.main._check_all_services",
            new_callable=AsyncMock,
            return_value={"database": "ok", "redis": "ok", "ollama": "ok"},
        ),
        patch("app.main.create_tables"),
    ):
        with TestClient(app, raise_server_exceptions=True) as client:
            yield client

    app.dependency_overrides.clear()


@pytest.fixture()
def webhook_client(test_db, mock_ollama, mock_github_service):
    """TestClient configured for GitHub webhook endpoint tests."""
    yield from _build_webhook_client(test_db, mock_ollama, mock_github_service)


# ---------------------------------------------------------------------------
# Rate-limit testing fixture
# ---------------------------------------------------------------------------


@pytest.fixture()
def rate_limited_client(test_db, mock_ollama):
    """TestClient with rate limiting *enabled* and a fresh in-memory counter store.

    Rate limiting is disabled globally for tests (via RATE_LIMIT_ENABLED=false).
    This fixture temporarily re-enables it and resets the storage so each test
    starts from zero, making limit-boundary assertions reliable.
    """
    from app.rate_limit import limiter

    was_enabled = limiter.enabled
    limiter.enabled = True
    limiter._storage.reset()

    yield from _build_test_client(test_db, mock_ollama)

    limiter._storage.reset()
    limiter.enabled = was_enabled


# ---------------------------------------------------------------------------
# Sample code snippets
# ---------------------------------------------------------------------------


@pytest.fixture()
def sample_code() -> dict[str, str]:
    return {
        "python_with_issues": (
            "import os\n\n"
            "def get_user(user_id):\n"
            "    password = 'hardcoded_secret'\n"
            "    query = f'SELECT * FROM users WHERE id = {user_id}'\n"
            "    return eval(query)\n"
        ),
        "python_clean": ("def add(a: int, b: int) -> int:\n" "    return a + b\n"),
        "go_clean": (
            "package main\n\n" "func Add(a, b int) int {\n" "    return a + b\n" "}\n"
        ),
        "javascript_with_issues": (
            "function getUser(id) {\n"
            "    var q = 'SELECT * FROM users WHERE id = ' + id;\n"
            "    return eval(q);\n"
            "}\n"
        ),
        "rust_clean": ("pub fn add(a: i32, b: i32) -> i32 {\n" "    a + b\n" "}\n"),
        # Unique per-test snippets (generated in tests that need many distinct codes)
        "too_long": "x = 1\n" * 20_000,  # ~120 KB — exceeds 100 KB limit
    }
