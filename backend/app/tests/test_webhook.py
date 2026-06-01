"""Tests for the GitHub webhook endpoint (POST /webhooks/github).

All GitHub API calls are intercepted via the ``mock_github_service`` fixture
so tests never hit the real GitHub API.  BackgroundTasks run synchronously
inside TestClient, so the full processing pipeline is exercised in each test.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.services.github_service import GitHubService, PRFile, detect_language

_WEBHOOK_URL = "/webhooks/github"
_TEST_SECRET = "test-webhook-secret-xyz"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_BASE_PR_PAYLOAD: dict = {
    "action": "opened",
    "number": 42,
    "pull_request": {
        "number": 42,
        "head": {"sha": "abc123def456789abcdef"},
        "title": "Add awesome feature",
    },
    "repository": {
        "full_name": "owner/repo",
        "name": "repo",
    },
    "sender": {"login": "developer"},
}


def _sign(payload: bytes, secret: str = _TEST_SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()


def _post(
    client: TestClient,
    payload: dict | None = None,
    *,
    event: str = "pull_request",
    signature: str | None = "auto",
    content_type: str = "application/json",
) -> ...:
    body = json.dumps(payload or _BASE_PR_PAYLOAD).encode()
    sig = _sign(body) if signature == "auto" else (signature or "")
    headers = {"X-GitHub-Event": event, "X-Hub-Signature-256": sig}
    return client.post(_WEBHOOK_URL, content=body, headers=headers)


# ---------------------------------------------------------------------------
# Signature verification (unit tests on GitHubService directly)
# ---------------------------------------------------------------------------


class TestSignatureVerification:
    def _service(self, secret: str = _TEST_SECRET) -> GitHubService:
        return GitHubService(token=None, webhook_secret=secret)

    def test_valid_signature_accepted(self) -> None:
        svc = self._service()
        payload = b'{"action":"opened"}'
        sig = _sign(payload)
        assert svc.verify_signature(payload, sig) is True

    def test_wrong_secret_rejected(self) -> None:
        svc = self._service(secret="correct-secret")
        payload = b'{"action":"opened"}'
        sig = _sign(payload, secret="wrong-secret")
        assert svc.verify_signature(payload, sig) is False

    def test_tampered_payload_rejected(self) -> None:
        svc = self._service()
        payload = b'{"action":"opened"}'
        sig = _sign(payload)
        tampered = b'{"action":"closed"}'
        assert svc.verify_signature(tampered, sig) is False

    def test_missing_sha256_prefix_rejected(self) -> None:
        svc = self._service()
        payload = b'{"action":"opened"}'
        sig = hmac.new(_TEST_SECRET.encode(), payload, hashlib.sha256).hexdigest()
        assert svc.verify_signature(payload, sig) is False  # no "sha256=" prefix

    def test_empty_signature_rejected(self) -> None:
        svc = self._service()
        assert svc.verify_signature(b"payload", "") is False

    def test_no_secret_configured_skips_check(self) -> None:
        svc = GitHubService(token=None, webhook_secret="")
        assert svc.verify_signature(b"any payload", "sha256=garbage") is True


# ---------------------------------------------------------------------------
# Language detection (unit tests)
# ---------------------------------------------------------------------------


class TestLanguageDetection:
    @pytest.mark.parametrize(
        "filename, expected",
        [
            ("main.py", "python"),
            ("app.js", "javascript"),
            ("component.tsx", "typescript"),
            ("main.go", "go"),
            ("lib.rs", "rust"),
            ("Util.java", "java"),
            ("helper.rb", "ruby"),
            ("query.sql", "sql"),
            ("script.sh", "bash"),
            ("CamelCase.CS", "c#"),  # case-insensitive extension
        ],
    )
    def test_known_extension_maps_to_language(
        self, filename: str, expected: str
    ) -> None:
        assert detect_language(filename) == expected

    @pytest.mark.parametrize(
        "filename",
        ["README.md", "config.yaml", "Dockerfile", "image.png", "data.json", ""],
    )
    def test_unknown_extension_returns_none(self, filename: str) -> None:
        assert detect_language(filename) is None


# ---------------------------------------------------------------------------
# HTTP endpoint — authentication / routing
# ---------------------------------------------------------------------------


class TestWebhookRouting:
    def test_invalid_signature_returns_403(
        self, webhook_client: TestClient, mock_github_service: MagicMock
    ) -> None:
        mock_github_service.verify_signature.return_value = False
        resp = _post(webhook_client, signature="sha256=badbadbadbad")
        assert resp.status_code == 403
        assert resp.json()["detail"] == "Invalid webhook signature."

    def test_non_pr_event_returns_skipped(self, webhook_client: TestClient) -> None:
        resp = _post(webhook_client, event="push")
        assert resp.status_code == 202
        data = resp.json()
        assert data["status"] == "skipped"
        assert "push" in data["message"]

    def test_unhandled_pr_action_returns_skipped(
        self, webhook_client: TestClient
    ) -> None:
        payload = {**_BASE_PR_PAYLOAD, "action": "closed"}
        resp = _post(webhook_client, payload)
        assert resp.status_code == 202
        assert resp.json()["status"] == "skipped"

    @pytest.mark.parametrize("action", ["opened", "synchronize", "reopened"])
    def test_handled_pr_actions_return_accepted(
        self, webhook_client: TestClient, action: str
    ) -> None:
        payload = {**_BASE_PR_PAYLOAD, "action": action}
        resp = _post(webhook_client, payload)
        assert resp.status_code == 202
        assert resp.json()["status"] == "accepted"

    def test_malformed_json_returns_400(self, webhook_client: TestClient) -> None:
        resp = webhook_client.post(
            _WEBHOOK_URL,
            content=b"not json {{",
            headers={
                "X-GitHub-Event": "pull_request",
                "X-Hub-Signature-256": _sign(b"not json {{"),
            },
        )
        assert resp.status_code == 400

    def test_missing_pr_fields_returns_400(self, webhook_client: TestClient) -> None:
        payload = {"action": "opened", "pull_request": {}, "repository": {}}
        resp = _post(webhook_client, payload)
        assert resp.status_code == 400


# ---------------------------------------------------------------------------
# Background processing — full flow
# ---------------------------------------------------------------------------


class TestWebhookProcessing:
    def test_accepted_response_body(self, webhook_client: TestClient) -> None:
        resp = _post(webhook_client)
        data = resp.json()
        assert data["status"] == "accepted"
        assert "42" in data["message"]
        assert "owner/repo" in data["message"]

    def test_background_task_fetches_pr_files(
        self, webhook_client: TestClient, mock_github_service: MagicMock
    ) -> None:
        _post(webhook_client)
        mock_github_service.get_pr_files.assert_called_once_with("owner/repo", 42)

    def test_background_task_fetches_reviewable_file_content(
        self, webhook_client: TestClient, mock_github_service: MagicMock
    ) -> None:
        _post(webhook_client)
        # Only src/app.py is reviewable (README.md and removed file are skipped).
        mock_github_service.get_file_content.assert_called_once_with(
            "owner/repo", "src/app.py", "abc123def456789abcdef"
        )

    def test_background_task_posts_pr_comment(
        self, webhook_client: TestClient, mock_github_service: MagicMock
    ) -> None:
        _post(webhook_client)
        mock_github_service.post_pr_comment.assert_called_once()
        args = mock_github_service.post_pr_comment.call_args
        repo, pr_num, body = args[0]
        assert repo == "owner/repo"
        assert pr_num == 42
        assert isinstance(body, str)

    def test_comment_contains_file_name(
        self, webhook_client: TestClient, mock_github_service: MagicMock
    ) -> None:
        _post(webhook_client)
        _, _, body = mock_github_service.post_pr_comment.call_args[0]
        assert "src/app.py" in body

    def test_comment_contains_review_header(
        self, webhook_client: TestClient, mock_github_service: MagicMock
    ) -> None:
        _post(webhook_client)
        _, _, body = mock_github_service.post_pr_comment.call_args[0]
        assert "AI Code Review" in body

    def test_no_comment_when_all_files_skipped(
        self, webhook_client: TestClient, mock_github_service: MagicMock
    ) -> None:
        """When every changed file is either removed or has an unsupported extension,
        no PR comment should be posted."""
        mock_github_service.get_pr_files.return_value = [
            PRFile(filename="config.yaml", status="modified"),
            PRFile(filename="Makefile", status="modified"),
            PRFile(filename="src/gone.py", status="removed"),
        ]
        _post(webhook_client)
        mock_github_service.post_pr_comment.assert_not_called()

    def test_no_comment_when_file_content_unavailable(
        self, webhook_client: TestClient, mock_github_service: MagicMock
    ) -> None:
        mock_github_service.get_file_content.return_value = None
        _post(webhook_client)
        mock_github_service.post_pr_comment.assert_not_called()

    def test_file_count_capped_at_configured_maximum(
        self, webhook_client: TestClient, mock_github_service: MagicMock
    ) -> None:
        """Files beyond github_max_files_per_pr must not be reviewed."""
        mock_github_service.get_pr_files.return_value = [
            PRFile(filename=f"src/file_{i}.py", status="added") for i in range(20)
        ]
        _post(webhook_client)
        # Default max is 10; get_file_content called once per reviewable file.
        assert mock_github_service.get_file_content.call_count <= 10

    def test_github_api_failure_does_not_crash_endpoint(
        self, webhook_client: TestClient, mock_github_service: MagicMock
    ) -> None:
        """A GitHub API error in the background task must not surface as a 5xx."""
        mock_github_service.get_pr_files.side_effect = Exception("GitHub API down")
        resp = _post(webhook_client)
        assert resp.status_code == 202  # endpoint itself still returns 202

    def test_comment_post_failure_does_not_crash_endpoint(
        self, webhook_client: TestClient, mock_github_service: MagicMock
    ) -> None:
        mock_github_service.post_pr_comment.side_effect = Exception("Rate limited")
        resp = _post(webhook_client)
        assert resp.status_code == 202
