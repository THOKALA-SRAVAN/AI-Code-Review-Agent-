"""Prometheus metrics for the AI Code Reviewer."""

from prometheus_client import Counter, Histogram

reviews_total = Counter(
    "review_requests_total",
    "Total code review requests submitted",
    ["language", "cached"],
)

review_duration_ms = Histogram(
    "review_duration_milliseconds",
    "Wall-clock time to process a review, in milliseconds",
    ["language"],
    buckets=[10, 50, 100, 250, 500, 1000, 2500, 5000, 10000, 30000],
)

cache_hits_total = Counter(
    "review_cache_hits_total",
    "Total number of reviews served from cache",
)

cache_misses_total = Counter(
    "review_cache_misses_total",
    "Total number of reviews that required a full LLM pass",
)
