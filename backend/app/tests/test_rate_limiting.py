"""Tests for per-user rate limiting on POST /api/v1/reviews/submit.

Rate limiting is disabled for the rest of the test suite (RATE_LIMIT_ENABLED=false
in conftest.py).  These tests use the ``rate_limited_client`` fixture, which
temporarily enables the limiter with a fresh in-memory counter store.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

_SUBMIT_URL = "/api/v1/reviews/submit"
_LIMIT = 10  # must match review_rate_limit_per_minute in config.py


def _submit(client: TestClient, user_id: str, code: str = "x = 1") -> int:
    return client.post(
        _SUBMIT_URL,
        json={"code": code, "language": "python"},
        headers={"X-User-Id": user_id},
    ).status_code


class TestPerMinuteLimit:
    def test_first_ten_requests_succeed(
        self, rate_limited_client: TestClient, sample_code: dict
    ) -> None:
        for i in range(_LIMIT):
            sc = _submit(rate_limited_client, "rl-user-10", sample_code["python_clean"])
            assert sc == 202, f"Request {i + 1} of {_LIMIT} should be accepted"

    def test_eleventh_request_returns_429(
        self, rate_limited_client: TestClient, sample_code: dict
    ) -> None:
        for _ in range(_LIMIT):
            _submit(rate_limited_client, "rl-user-11", sample_code["python_clean"])

        resp = rate_limited_client.post(
            _SUBMIT_URL,
            json={"code": sample_code["python_clean"], "language": "python"},
            headers={"X-User-Id": "rl-user-11"},
        )
        assert resp.status_code == 429

    def test_429_body_matches_error_schema(
        self, rate_limited_client: TestClient, sample_code: dict
    ) -> None:
        for _ in range(_LIMIT):
            _submit(rate_limited_client, "rl-user-schema", sample_code["python_clean"])

        resp = rate_limited_client.post(
            _SUBMIT_URL,
            json={"code": sample_code["python_clean"], "language": "python"},
            headers={"X-User-Id": "rl-user-schema"},
        )
        data = resp.json()
        assert data.get("code") == "RATE_LIMIT_EXCEEDED"
        assert "10" in data.get("detail", "")  # limit value appears in message

    def test_retry_after_header_present_on_429(
        self, rate_limited_client: TestClient, sample_code: dict
    ) -> None:
        for _ in range(_LIMIT):
            _submit(rate_limited_client, "rl-user-retry", sample_code["python_clean"])

        resp = rate_limited_client.post(
            _SUBMIT_URL,
            json={"code": sample_code["python_clean"], "language": "python"},
            headers={"X-User-Id": "rl-user-retry"},
        )
        assert resp.status_code == 429
        assert "retry-after" in resp.headers


class TestRateLimitHeaders:
    def test_ratelimit_headers_present_on_success(
        self, rate_limited_client: TestClient, sample_code: dict
    ) -> None:
        resp = rate_limited_client.post(
            _SUBMIT_URL,
            json={"code": sample_code["python_clean"], "language": "python"},
            headers={"X-User-Id": "rl-headers-user"},
        )
        assert resp.status_code == 202
        assert "x-ratelimit-limit" in resp.headers
        assert "x-ratelimit-remaining" in resp.headers
        assert "x-ratelimit-reset" in resp.headers

    def test_remaining_decrements_with_each_request(
        self, rate_limited_client: TestClient, sample_code: dict
    ) -> None:
        r1 = rate_limited_client.post(
            _SUBMIT_URL,
            json={"code": sample_code["python_clean"], "language": "python"},
            headers={"X-User-Id": "rl-decrement-user"},
        )
        r2 = rate_limited_client.post(
            _SUBMIT_URL,
            json={"code": sample_code["python_clean"] + "\n# v2", "language": "python"},
            headers={"X-User-Id": "rl-decrement-user"},
        )
        # Each @limiter.limit() decorator appends its own value, resulting in
        # a comma-separated list when multiple limits are active (e.g. "9, 99").
        # Take the minimum to find the most-constrained window.

        def _min_remaining(header: str) -> int:
            return min(int(v.strip()) for v in header.split(","))

        remaining1 = _min_remaining(r1.headers["x-ratelimit-remaining"])
        remaining2 = _min_remaining(r2.headers["x-ratelimit-remaining"])
        assert remaining2 < remaining1


class TestRateLimitIsolation:
    def test_limit_is_per_user_not_global(
        self, rate_limited_client: TestClient, sample_code: dict
    ) -> None:
        """Exhausting one user's limit must not affect another user."""
        for _ in range(_LIMIT):
            _submit(rate_limited_client, "isolated-user-a", sample_code["python_clean"])

        # User A is now rate limited
        assert (
            _submit(rate_limited_client, "isolated-user-a", sample_code["python_clean"])
            == 429
        )

        # User B is completely unaffected
        assert (
            _submit(rate_limited_client, "isolated-user-b", sample_code["python_clean"])
            == 202
        )

    def test_other_endpoints_not_rate_limited(
        self, rate_limited_client: TestClient, sample_code: dict
    ) -> None:
        """History and detail endpoints have no rate limit — only /submit does."""
        for _ in range(_LIMIT):
            _submit(rate_limited_client, "rl-other-ep", sample_code["python_clean"])

        # /submit is now blocked for this user
        assert (
            _submit(rate_limited_client, "rl-other-ep", sample_code["python_clean"])
            == 429
        )

        # /history is not rate limited — should return 200, not 429
        resp = rate_limited_client.get(
            "/api/v1/reviews/history",
            headers={"X-User-Id": "rl-other-ep"},
        )
        assert resp.status_code == 200
