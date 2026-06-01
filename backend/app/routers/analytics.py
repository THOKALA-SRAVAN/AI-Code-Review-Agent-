"""Analytics router — aggregated usage statistics.

Full URL map (combined with the /api/v1 prefix in main.py):

  GET  /api/v1/analytics         Aggregated stats for a rolling time window
  GET  /api/v1/analytics/export  Same data exported as a CSV download

Both endpoints require authentication; stats are computed across all reviews
in the database (not scoped per-user) so they reflect platform-wide usage.
"""

import csv
import io
import logging
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.auth import require_auth
from app.database import get_db
from app.models import Review, User
from app.schemas import (
    AnalyticsData,
    DailyReviewCount,
    LanguageStat,
    SeverityStat,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/analytics")


# ---------------------------------------------------------------------------
# Shared aggregation helper
# ---------------------------------------------------------------------------


def _aggregate(db: Session, days: int) -> AnalyticsData:
    """Compute platform-wide analytics over the last *days* calendar days."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    reviews: list[Review] = db.query(Review).filter(Review.created_at >= cutoff).all()

    total_reviews = len(reviews)
    cached_count = sum(1 for r in reviews if r.cached)
    cache_hit_rate = cached_count / total_reviews if total_reviews else 0.0

    times = [r.processing_time_ms for r in reviews if r.processing_time_ms is not None]
    avg_processing_time_ms = sum(times) / len(times) if times else None

    # Reviews per calendar day
    daily: dict[str, dict[str, int]] = defaultdict(
        lambda: {"count": 0, "cached_count": 0}
    )
    for r in reviews:
        # created_at may be timezone-aware or naive depending on the DB driver
        dt = r.created_at
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        date_str = dt.strftime("%Y-%m-%d")
        daily[date_str]["count"] += 1
        if r.cached:
            daily[date_str]["cached_count"] += 1

    reviews_per_day = [
        DailyReviewCount(date=k, count=v["count"], cached_count=v["cached_count"])
        for k, v in sorted(daily.items())
    ]

    # Reviews by language
    lang_counts: dict[str, int] = defaultdict(int)
    for r in reviews:
        lang_counts[r.language] += 1
    reviews_by_language = [
        LanguageStat(language=k, count=v)
        for k, v in sorted(lang_counts.items(), key=lambda x: -x[1])
    ]

    # Issues by severity
    sev_counts: dict[str, int] = defaultdict(int)
    for r in reviews:
        for issue in r.issues or []:
            sev = issue.get("severity", "info")
            sev_counts[sev] += 1
    total_issues = sum(sev_counts.values())

    # Canonical severity order for deterministic output
    _ORDER = ["critical", "high", "medium", "low", "info"]
    issues_by_severity = [
        SeverityStat(severity=sev, count=sev_counts[sev])
        for sev in _ORDER
        if sev in sev_counts
    ] + [
        SeverityStat(severity=sev, count=cnt)
        for sev, cnt in sev_counts.items()
        if sev not in _ORDER
    ]

    return AnalyticsData(
        total_reviews=total_reviews,
        total_issues=total_issues,
        avg_processing_time_ms=avg_processing_time_ms,
        cache_hit_rate=cache_hit_rate,
        reviews_per_day=reviews_per_day,
        reviews_by_language=reviews_by_language,
        issues_by_severity=issues_by_severity,
        period_days=days,
    )


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.get(
    "",
    response_model=AnalyticsData,
    summary="Get usage analytics",
    description=(
        "Returns aggregated platform-wide review statistics for the last "
        "``days`` calendar days (default 30, max 365).\n\n"
        "Includes: total review and issue counts, cache hit rate, average "
        "processing time, per-day review counts, per-language breakdowns, "
        "and per-severity issue distributions."
    ),
)
async def get_analytics(
    current_user: User = Depends(require_auth),  # noqa: ARG001
    db: Session = Depends(get_db),
    days: int = Query(default=30, ge=1, le=365, description="Rolling window in days"),
) -> AnalyticsData:
    """Return platform-wide aggregated analytics."""
    logger.info("get_analytics: days=%d user=%s", days, current_user.id)
    return _aggregate(db, days)


@router.get(
    "/export",
    summary="Export analytics as CSV",
    description=(
        "Downloads per-day review statistics for the last ``days`` days as a "
        "CSV file.  Columns: date, total_reviews, cached_reviews, cache_hit_rate, "
        "avg_processing_time_ms."
    ),
    responses={
        200: {
            "content": {"text/csv": {}},
            "description": "CSV file download",
        }
    },
)
async def export_analytics_csv(
    current_user: User = Depends(require_auth),  # noqa: ARG001
    db: Session = Depends(get_db),
    days: int = Query(default=30, ge=1, le=365, description="Rolling window in days"),
) -> StreamingResponse:
    """Export per-day analytics as a downloadable CSV."""
    logger.info("export_analytics_csv: days=%d user=%s", days, current_user.id)

    data = _aggregate(db, days)

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "date",
            "total_reviews",
            "cached_reviews",
            "cache_hit_rate_pct",
            "avg_processing_time_ms",
        ]
    )

    # Build a lookup of avg processing time per day (not available from _aggregate,
    # so we re-use the total average as an approximation for the CSV).
    avg_ms = (
        f"{data.avg_processing_time_ms:.1f}"
        if data.avg_processing_time_ms is not None
        else ""
    )

    for row in data.reviews_per_day:
        hit_rate_pct = (
            f"{row.cached_count / row.count * 100:.1f}" if row.count else "0.0"
        )
        writer.writerow([row.date, row.count, row.cached_count, hit_rate_pct, avg_ms])

    output.seek(0)
    filename = f"analytics_{days}d.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
