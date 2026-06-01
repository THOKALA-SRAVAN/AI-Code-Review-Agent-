"""Tests for the analytics endpoints (GET /api/v1/analytics and /export).

Analytics are computed from real DB rows — each test that needs data inserts
rows directly via ``test_db`` before calling the endpoint.
"""

from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Review

_ANALYTICS_URL = "/api/v1/analytics"
_EXPORT_URL = "/api/v1/analytics/export"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_review(
    db: Session,
    *,
    language: str = "python",
    cached: bool = False,
    processing_time_ms: int | None = 500,
    issues: list[dict] | None = None,
    days_ago: int = 0,
) -> Review:
    """Insert a Review row and return it."""
    created = datetime.now(timezone.utc) - timedelta(days=days_ago)
    review = Review(
        id=str(uuid.uuid4()),
        user_id=None,
        code="def foo(): pass",
        language=language,
        issues=issues
        or [
            {
                "severity": "high",
                "category": "security",
                "message": "test issue",
                "confidence": 0.9,
            }
        ],
        summary="Test summary",
        processing_time_ms=processing_time_ms,
        cached=cached,
        created_at=created,
    )
    db.add(review)
    db.commit()
    db.refresh(review)
    return review


# ---------------------------------------------------------------------------
# GET /api/v1/analytics
# ---------------------------------------------------------------------------


class TestGetAnalytics:
    def test_requires_auth(self, unauthenticated_client: TestClient) -> None:
        resp = unauthenticated_client.get(_ANALYTICS_URL)
        assert resp.status_code == 401

    def test_empty_db_returns_zero_totals(self, test_client: TestClient) -> None:
        resp = test_client.get(_ANALYTICS_URL)
        assert resp.status_code == 200
        data = resp.json()
        assert data["total_reviews"] == 0
        assert data["total_issues"] == 0
        assert data["cache_hit_rate"] == 0.0
        assert data["avg_processing_time_ms"] is None
        assert data["reviews_per_day"] == []
        assert data["reviews_by_language"] == []
        assert data["issues_by_severity"] == []
        assert data["period_days"] == 30

    def test_counts_reviews_in_window(
        self, test_client: TestClient, test_db: Session
    ) -> None:
        _make_review(test_db, days_ago=1)
        _make_review(test_db, days_ago=5)
        # Outside default 30-day window
        _make_review(test_db, days_ago=40)

        resp = test_client.get(_ANALYTICS_URL)
        assert resp.status_code == 200
        assert resp.json()["total_reviews"] == 2

    def test_custom_days_parameter(
        self, test_client: TestClient, test_db: Session
    ) -> None:
        _make_review(test_db, days_ago=3)
        _make_review(test_db, days_ago=10)

        resp = test_client.get(_ANALYTICS_URL, params={"days": 7})
        assert resp.status_code == 200
        assert resp.json()["total_reviews"] == 1

    def test_cache_hit_rate(self, test_client: TestClient, test_db: Session) -> None:
        _make_review(test_db, cached=True)
        _make_review(test_db, cached=True)
        _make_review(test_db, cached=False)

        resp = test_client.get(_ANALYTICS_URL)
        assert resp.status_code == 200
        assert abs(resp.json()["cache_hit_rate"] - 2 / 3) < 0.001

    def test_avg_processing_time(
        self, test_client: TestClient, test_db: Session
    ) -> None:
        _make_review(test_db, processing_time_ms=200)
        _make_review(test_db, processing_time_ms=600)

        resp = test_client.get(_ANALYTICS_URL)
        assert resp.status_code == 200
        assert resp.json()["avg_processing_time_ms"] == pytest.approx(400.0)

    def test_avg_processing_time_excludes_nulls(
        self, test_client: TestClient, test_db: Session
    ) -> None:
        _make_review(test_db, processing_time_ms=None)
        _make_review(test_db, processing_time_ms=300)

        resp = test_client.get(_ANALYTICS_URL)
        assert resp.json()["avg_processing_time_ms"] == pytest.approx(300.0)

    def test_reviews_by_language(
        self, test_client: TestClient, test_db: Session
    ) -> None:
        _make_review(test_db, language="python")
        _make_review(test_db, language="python")
        _make_review(test_db, language="go")

        resp = test_client.get(_ANALYTICS_URL)
        by_lang = {
            r["language"]: r["count"] for r in resp.json()["reviews_by_language"]
        }
        assert by_lang["python"] == 2
        assert by_lang["go"] == 1

    def test_issues_counted(self, test_client: TestClient, test_db: Session) -> None:
        _make_review(
            test_db,
            issues=[
                {
                    "severity": "high",
                    "category": "security",
                    "message": "a",
                    "confidence": 0.9,
                },
                {
                    "severity": "medium",
                    "category": "style",
                    "message": "b",
                    "confidence": 0.7,
                },
            ],
        )
        resp = test_client.get(_ANALYTICS_URL)
        assert resp.json()["total_issues"] == 2

    def test_issues_by_severity(
        self, test_client: TestClient, test_db: Session
    ) -> None:
        _make_review(
            test_db,
            issues=[
                {
                    "severity": "high",
                    "category": "security",
                    "message": "x",
                    "confidence": 1.0,
                },
                {
                    "severity": "high",
                    "category": "bug",
                    "message": "y",
                    "confidence": 0.8,
                },
                {
                    "severity": "low",
                    "category": "style",
                    "message": "z",
                    "confidence": 0.5,
                },
            ],
        )
        resp = test_client.get(_ANALYTICS_URL)
        by_sev = {r["severity"]: r["count"] for r in resp.json()["issues_by_severity"]}
        assert by_sev["high"] == 2
        assert by_sev["low"] == 1

    def test_reviews_per_day_sorted(
        self, test_client: TestClient, test_db: Session
    ) -> None:
        _make_review(test_db, days_ago=2)
        _make_review(test_db, days_ago=2)
        _make_review(test_db, days_ago=0)

        resp = test_client.get(_ANALYTICS_URL)
        per_day = resp.json()["reviews_per_day"]
        assert len(per_day) >= 1
        dates = [r["date"] for r in per_day]
        assert dates == sorted(dates)

    def test_days_param_out_of_range_returns_422(self, test_client: TestClient) -> None:
        resp = test_client.get(_ANALYTICS_URL, params={"days": 0})
        assert resp.status_code == 422

        resp = test_client.get(_ANALYTICS_URL, params={"days": 366})
        assert resp.status_code == 422

    def test_period_days_echoed_in_response(self, test_client: TestClient) -> None:
        resp = test_client.get(_ANALYTICS_URL, params={"days": 7})
        assert resp.json()["period_days"] == 7


# ---------------------------------------------------------------------------
# GET /api/v1/analytics/export
# ---------------------------------------------------------------------------


class TestAnalyticsExport:
    def test_requires_auth(self, unauthenticated_client: TestClient) -> None:
        resp = unauthenticated_client.get(_EXPORT_URL)
        assert resp.status_code == 401

    def test_returns_csv_content_type(self, test_client: TestClient) -> None:
        resp = test_client.get(_EXPORT_URL)
        assert resp.status_code == 200
        assert "text/csv" in resp.headers["content-type"]

    def test_csv_has_header_row(self, test_client: TestClient) -> None:
        resp = test_client.get(_EXPORT_URL)
        reader = csv.reader(io.StringIO(resp.text))
        header = next(reader)
        assert "date" in header
        assert "total_reviews" in header
        assert "cached_reviews" in header

    def test_csv_contains_data_rows(
        self, test_client: TestClient, test_db: Session
    ) -> None:
        _make_review(test_db, days_ago=1)
        _make_review(test_db, days_ago=1, cached=True)

        resp = test_client.get(_EXPORT_URL)
        reader = csv.DictReader(io.StringIO(resp.text))
        rows = list(reader)
        assert len(rows) == 1  # both reviews on the same day
        assert int(rows[0]["total_reviews"]) == 2
        assert int(rows[0]["cached_reviews"]) == 1

    def test_csv_filename_includes_days(self, test_client: TestClient) -> None:
        resp = test_client.get(_EXPORT_URL, params={"days": 7})
        disposition = resp.headers.get("content-disposition", "")
        assert "7d" in disposition

    def test_empty_db_produces_header_only(self, test_client: TestClient) -> None:
        resp = test_client.get(_EXPORT_URL)
        reader = csv.reader(io.StringIO(resp.text))
        rows = list(reader)
        assert len(rows) == 1  # header only


# ---------------------------------------------------------------------------
# GET /metrics (Prometheus scrape)
# ---------------------------------------------------------------------------


class TestPrometheusMetrics:
    def test_metrics_endpoint_returns_200(self, test_client: TestClient) -> None:
        resp = test_client.get("/metrics")
        assert resp.status_code == 200

    def test_metrics_content_type_is_prometheus(self, test_client: TestClient) -> None:
        resp = test_client.get("/metrics")
        assert "text/plain" in resp.headers["content-type"]

    def test_metrics_contain_review_counter(self, test_client: TestClient) -> None:
        resp = test_client.get("/metrics")
        assert "review_requests_total" in resp.text
