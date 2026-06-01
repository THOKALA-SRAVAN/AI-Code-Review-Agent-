"""Webhook router — inbound GitHub events.

Full URL map (mounted with no extra prefix in main.py so GitHub can reach it
without an /api/v1 path that may change):

  POST  /webhooks/github   Receive a GitHub pull-request event and queue review

Only ``pull_request`` events with actions ``opened``, ``synchronize``, or
``reopened`` trigger processing.  All other events return 202 with
``status: "skipped"``.

Signature verification uses HMAC-SHA256 against ``X-Hub-Signature-256``.
"""

import asyncio
import json
import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.schemas import ErrorResponse, WebhookResponse
from app.services.github_service import (
    GitHubService,
    PRFile,
    detect_language,
    get_github_service,
)
from app.services.ollama_service import OllamaService, get_ollama_service
from app.services.review_service import ReviewService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["webhooks"])

# PR actions that should trigger a review.
_HANDLED_ACTIONS: frozenset[str] = frozenset({"opened", "synchronize", "reopened"})


# ---------------------------------------------------------------------------
# Comment formatting
# ---------------------------------------------------------------------------

_SEVERITY_EMOJI: dict[str, str] = {
    "critical": "🔴",
    "high": "🟠",
    "medium": "🟡",
    "low": "🟢",
    "info": "ℹ️",
}


def _format_file_review(filename: str, issues: list[dict], summary: str | None) -> str:
    """Render a single-file review as a Markdown section."""
    lines = [f"### `{filename}`"]
    if summary:
        lines.append(f"\n{summary}")
    if not issues:
        lines.append("\n✅ No issues found.")
    else:
        lines.append(f"\n**{len(issues)} issue(s) found:**\n")
        for issue in issues:
            severity = issue.get("severity", "info")
            emoji = _SEVERITY_EMOJI.get(severity, "ℹ️")
            line_ref = f" (line {issue['line']})" if issue.get("line") else ""
            lines.append(
                f"- {emoji} **{severity.upper()}**{line_ref}: {issue.get('message', '')}"
            )
            if issue.get("suggestion"):
                lines.append(f"  - 💡 *{issue['suggestion']}*")
    return "\n".join(lines)


def _format_file_error(filename: str, error: str) -> str:
    return f"### `{filename}`\n\n⚠️ Could not review: {error}"


def _build_pr_comment(sections: list[str]) -> str:
    """Combine per-file sections into a single PR comment body."""
    header = "## 🤖 AI Code Review\n"
    body = "\n\n---\n\n".join(sections)
    footer = (
        "\n\n---\n*Powered by "
        "[AI Code Reviewer](https://github.com/your-org/ai-code-reviewer)*"
    )
    return header + "\n" + body + footer


# ---------------------------------------------------------------------------
# Background task
# ---------------------------------------------------------------------------


async def _process_pr_review(
    *,
    github_service: GitHubService,
    db: Session,
    ollama: OllamaService,
    repo_full_name: str,
    pr_number: int,
    head_sha: str,
) -> None:
    """Fetch changed files, review each one, and post a combined PR comment.

    Runs as a FastAPI BackgroundTask after the 202 response is delivered.
    Any exception is logged but not re-raised so a single failure never
    crashes the worker.
    """
    logger.info(
        "PR review started: repo=%s pr=%d head=%s",
        repo_full_name,
        pr_number,
        head_sha[:8],
    )

    # ---- 1. Fetch changed files ----
    try:
        files: list[PRFile] = await asyncio.to_thread(
            github_service.get_pr_files, repo_full_name, pr_number
        )
    except Exception as exc:
        logger.error(
            "Failed to fetch PR files for %s#%d: %s", repo_full_name, pr_number, exc
        )
        return

    # ---- 2. Filter to reviewable files ----
    settings = get_settings()
    reviewable: list[tuple[str, str]] = []
    for f in files:
        if f.status == "removed":
            continue
        lang = detect_language(f.filename)
        if lang is None:
            logger.debug("Skipping %s — unsupported extension", f.filename)
            continue
        reviewable.append((f.filename, lang))

    reviewable = reviewable[: settings.github_max_files_per_pr]

    if not reviewable:
        logger.info(
            "No reviewable files in %s#%d — skipping comment",
            repo_full_name,
            pr_number,
        )
        return

    # ---- 3. Review each file ----
    review_svc = ReviewService(db=db, ollama=ollama)
    sections: list[str] = []

    for filename, language in reviewable:
        content: str | None = await asyncio.to_thread(
            github_service.get_file_content, repo_full_name, filename, head_sha
        )
        if content is None:
            logger.warning("Skipping %s — content unavailable", filename)
            continue

        try:
            review = await review_svc.submit_review(
                code=content,
                language=language,
                user_id=None,  # webhook reviews are not user-owned
            )
            sections.append(
                _format_file_review(filename, review.issues or [], review.summary)
            )
            logger.info("Reviewed %s: %d issue(s)", filename, len(review.issues or []))
        except (ValueError, RuntimeError) as exc:
            logger.warning("Review failed for %s: %s", filename, exc)
            sections.append(_format_file_error(filename, str(exc)))

    if not sections:
        logger.info(
            "All files skipped for %s#%d — no comment posted", repo_full_name, pr_number
        )
        return

    # ---- 4. Post combined comment ----
    body = _build_pr_comment(sections)
    try:
        url: str = await asyncio.to_thread(
            github_service.post_pr_comment, repo_full_name, pr_number, body
        )
        logger.info(
            "Review comment posted for %s#%d: %s", repo_full_name, pr_number, url
        )
    except Exception as exc:
        logger.error(
            "Failed to post review comment for %s#%d: %s",
            repo_full_name,
            pr_number,
            exc,
        )


# ---------------------------------------------------------------------------
# Route
# ---------------------------------------------------------------------------


@router.post(
    "/github",
    response_model=WebhookResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="GitHub webhook receiver",
    description=(
        "Receives GitHub webhook ``pull_request`` events.\n\n"
        "The ``X-Hub-Signature-256`` header is verified against the configured "
        "``GITHUB_WEBHOOK_SECRET`` before any processing.  Events with actions "
        "other than ``opened``, ``synchronize``, or ``reopened`` are acknowledged "
        'with ``status: "skipped"`` and no review is queued.\n\n'
        "On success the endpoint returns immediately (202) while the review runs "
        "in the background; the AI comment is posted directly to the PR once ready."
    ),
    responses={
        202: {"description": "Event accepted; review queued or event skipped"},
        400: {"model": ErrorResponse, "description": "Malformed JSON payload"},
        403: {"model": ErrorResponse, "description": "Invalid webhook signature"},
    },
)
async def github_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    ollama: OllamaService = Depends(get_ollama_service),
    github_service: GitHubService = Depends(get_github_service),
) -> WebhookResponse:
    """Process a GitHub webhook event and queue a PR review when applicable."""
    payload_bytes = await request.body()

    # ---- Verify HMAC-SHA256 signature ----
    signature = request.headers.get("X-Hub-Signature-256", "")
    if not github_service.verify_signature(payload_bytes, signature):
        logger.warning(
            "Rejected webhook with invalid signature from %s",
            request.client.host if request.client else "unknown",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid webhook signature.",
        )

    # ---- Parse body ----
    try:
        payload: dict = json.loads(payload_bytes)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid JSON payload: {exc}",
        ) from exc

    event_type = request.headers.get("X-GitHub-Event", "")

    # ---- Filter by event type ----
    if event_type != "pull_request":
        logger.debug("Ignored GitHub event: %s", event_type)
        return WebhookResponse(
            status="skipped",
            message=f"Event '{event_type}' is not handled.",
        )

    # ---- Filter by action ----
    action = payload.get("action", "")
    if action not in _HANDLED_ACTIONS:
        logger.debug("Ignored PR action: %s", action)
        return WebhookResponse(
            status="skipped",
            message=f"PR action '{action}' does not trigger a review.",
        )

    # ---- Extract PR metadata ----
    pr_data: dict = payload.get("pull_request", {})
    repo_data: dict = payload.get("repository", {})
    pr_number: int | None = pr_data.get("number")
    repo_full_name: str = repo_data.get("full_name", "")
    head_sha: str = pr_data.get("head", {}).get("sha", "")

    if not pr_number or not repo_full_name or not head_sha:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Payload missing required fields: "
                "pull_request.number, repository.full_name, pull_request.head.sha."
            ),
        )

    logger.info(
        "Queuing review: repo=%s pr=%d action=%s head=%s",
        repo_full_name,
        pr_number,
        action,
        head_sha[:8],
    )

    background_tasks.add_task(
        _process_pr_review,
        github_service=github_service,
        db=db,
        ollama=ollama,
        repo_full_name=repo_full_name,
        pr_number=pr_number,
        head_sha=head_sha,
    )

    return WebhookResponse(
        status="accepted",
        message=f"PR #{pr_number} in {repo_full_name} queued for review.",
    )
