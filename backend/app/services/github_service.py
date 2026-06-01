"""GitHub API service for webhook processing.

Handles HMAC-SHA256 webhook signature verification, PR file listing, file
content retrieval at a specific ref, and posting review comments.

All methods that call the GitHub API are synchronous; callers in async
contexts should dispatch them via ``asyncio.to_thread``.
"""

import hashlib
import hmac
import logging
from pathlib import Path
from typing import Optional

from github import Auth, Github, GithubException

from app.config import get_settings

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Language detection
# ---------------------------------------------------------------------------

_EXTENSION_TO_LANGUAGE: dict[str, str] = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".java": "java",
    ".go": "go",
    ".rs": "rust",
    ".cpp": "c++",
    ".cc": "c++",
    ".cxx": "c++",
    ".c": "c",
    ".cs": "c#",
    ".rb": "ruby",
    ".php": "php",
    ".swift": "swift",
    ".kt": "kotlin",
    ".kts": "kotlin",
    ".scala": "scala",
    ".sc": "scala",
    ".sh": "bash",
    ".bash": "bash",
    ".sql": "sql",
}


def detect_language(filename: str) -> Optional[str]:
    """Return the review-service language name for *filename*, or ``None`` if unsupported."""
    ext = Path(filename).suffix.lower()
    return _EXTENSION_TO_LANGUAGE.get(ext)


# ---------------------------------------------------------------------------
# PR file value object
# ---------------------------------------------------------------------------


class PRFile:
    """Lightweight representation of a file changed in a pull request."""

    __slots__ = ("filename", "status")

    def __init__(self, filename: str, status: str) -> None:
        self.filename = filename
        self.status = status  # "added" | "modified" | "removed" | "renamed" | "copied"

    def __repr__(self) -> str:
        return f"PRFile({self.filename!r}, status={self.status!r})"


# ---------------------------------------------------------------------------
# GitHub service
# ---------------------------------------------------------------------------


class GitHubService:
    """Encapsulates all GitHub API interactions needed by the webhook handler."""

    def __init__(self, token: Optional[str], webhook_secret: str) -> None:
        self._token = token
        self._webhook_secret = webhook_secret

    # ------------------------------------------------------------------ #
    # Signature verification                                               #
    # ------------------------------------------------------------------ #

    def verify_signature(self, payload: bytes, signature_header: str) -> bool:
        """Return ``True`` when *payload* matches the ``X-Hub-Signature-256`` header.

        When no webhook secret is configured (empty string) the check is
        skipped and ``True`` is always returned — intended for local dev only.
        """
        if not self._webhook_secret:
            logger.warning(
                "GITHUB_WEBHOOK_SECRET is not set — skipping signature verification"
            )
            return True

        if not signature_header.startswith("sha256="):
            return False

        expected = (
            "sha256="
            + hmac.new(
                self._webhook_secret.encode("utf-8"),
                payload,
                hashlib.sha256,
            ).hexdigest()
        )
        return hmac.compare_digest(expected, signature_header)

    # ------------------------------------------------------------------ #
    # GitHub API helpers (all synchronous)                                #
    # ------------------------------------------------------------------ #

    def _client(self) -> Github:
        if self._token:
            return Github(auth=Auth.Token(self._token))
        return Github()  # unauthenticated: 60 req/hr — set a token in production

    def get_pr_files(self, repo_full_name: str, pr_number: int) -> list[PRFile]:
        """Return the files changed in *pr_number* as a list of :class:`PRFile`."""
        g = self._client()
        repo = g.get_repo(repo_full_name)
        pr = repo.get_pull(pr_number)
        return [PRFile(filename=f.filename, status=f.status) for f in pr.get_files()]

    def get_file_content(
        self, repo_full_name: str, file_path: str, ref: str
    ) -> Optional[str]:
        """Return the UTF-8 text of *file_path* at commit *ref*, or ``None`` on error.

        Returns ``None`` rather than raising so the caller can skip the file
        gracefully instead of aborting the entire review.
        """
        try:
            g = self._client()
            repo = g.get_repo(repo_full_name)
            contents = repo.get_contents(file_path, ref=ref)
            if isinstance(contents, list):
                return None  # path resolved to a directory
            return contents.decoded_content.decode("utf-8")
        except (GithubException, UnicodeDecodeError) as exc:
            logger.warning("Could not fetch %s @ %s: %s", file_path, ref[:8], exc)
            return None

    def post_pr_comment(self, repo_full_name: str, pr_number: int, body: str) -> str:
        """Post *body* as an issue comment on *pr_number* and return the comment URL."""
        g = self._client()
        repo = g.get_repo(repo_full_name)
        pr = repo.get_pull(pr_number)
        comment = pr.create_issue_comment(body=body)
        return comment.html_url


# ---------------------------------------------------------------------------
# FastAPI dependency
# ---------------------------------------------------------------------------


def get_github_service() -> GitHubService:
    """Return a :class:`GitHubService` configured from application settings."""
    settings = get_settings()
    return GitHubService(
        token=settings.github_token,
        webhook_secret=settings.github_webhook_secret,
    )
