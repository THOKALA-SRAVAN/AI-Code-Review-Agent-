"""Pydantic request / response schemas for the AI Code Reviewer API."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, field_validator

# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------


class ReviewStatus(str, Enum):
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class IssueSeverity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


class IssueCategory(str, Enum):
    SECURITY = "security"
    PERFORMANCE = "performance"
    STYLE = "style"
    BUG = "bug"
    MAINTAINABILITY = "maintainability"
    COMPLEXITY = "complexity"
    DOCUMENTATION = "documentation"


# ---------------------------------------------------------------------------
# Request schemas
# ---------------------------------------------------------------------------


class CodeReviewRequest(BaseModel):
    """Payload for submitting code for review."""

    code: str = Field(..., min_length=1, description="Source code to review")
    language: str = Field(
        ...,
        min_length=1,
        max_length=50,
        description="Programming language (e.g. python, javascript)",
    )
    context: Optional[dict[str, str]] = Field(
        default=None,
        description="Optional metadata such as file name or PR description",
    )

    @field_validator("language")
    @classmethod
    def normalise_language(cls, v: str) -> str:
        return v.strip().lower()

    @field_validator("code")
    @classmethod
    def reject_blank_code(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("code must not be blank or whitespace-only")
        return v


# ---------------------------------------------------------------------------
# Issue schema (appears inside responses)
# ---------------------------------------------------------------------------


class IssueSchema(BaseModel):
    """A single code-quality issue identified by the review engine."""

    severity: IssueSeverity
    category: IssueCategory
    line: Optional[int] = Field(
        default=None, ge=1, description="1-based line number, if known"
    )
    message: str = Field(
        ..., min_length=1, description="Human-readable description of the issue"
    )
    suggestion: Optional[str] = Field(
        default=None, description="Actionable fix or improvement suggestion"
    )
    confidence: float = Field(
        ..., ge=0.0, le=1.0, description="Model confidence score between 0 and 1"
    )


# ---------------------------------------------------------------------------
# Response schemas
# ---------------------------------------------------------------------------


class ReviewResponse(BaseModel):
    """Complete result returned after a code review."""

    review_id: str = Field(..., description="UUID of the stored review record")
    status: ReviewStatus
    issues: list[IssueSchema] = Field(default_factory=list)
    summary: Optional[str] = Field(
        default=None, description="High-level narrative summary"
    )
    processing_time_ms: Optional[int] = Field(
        default=None, ge=0, description="Wall-clock time taken by the review pipeline"
    )
    cached: bool = Field(
        default=False, description="True when result was served from cache"
    )

    model_config = {"from_attributes": True}


class ReviewSummary(BaseModel):
    """Lightweight row used in history / list endpoints."""

    review_id: str
    language: str
    issue_count: int
    cached: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class HealthResponse(BaseModel):
    """Response schema for the /health endpoint."""

    status: str
    version: str
    environment: str
    database: str
    redis: str
    ollama: str


class ErrorResponse(BaseModel):
    """Standardised error envelope."""

    detail: str
    code: Optional[str] = None


# ---------------------------------------------------------------------------
# Auth schemas
# ---------------------------------------------------------------------------


class UserCreate(BaseModel):
    """Payload for creating a new user account."""

    username: str = Field(..., min_length=3, max_length=50)
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=8, max_length=100)

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        if "@" not in v or "." not in v.split("@")[-1]:
            raise ValueError("Invalid email address")
        return v.strip().lower()


class UserResponse(BaseModel):
    """Public user profile returned by register / me endpoints."""

    user_id: str = Field(alias="id")
    username: str
    email: str
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True, "populate_by_name": True}


class LoginRequest(BaseModel):
    """Credentials for the login endpoint."""

    username: str
    password: str


class TokenResponse(BaseModel):
    """JWT token pair returned after successful authentication."""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int = Field(..., description="Access token lifetime in seconds")


class RefreshRequest(BaseModel):
    """Payload for the token-refresh endpoint."""

    refresh_token: str


class ApiKeyResponse(BaseModel):
    """Returned once when an API key is generated; the raw key is never stored."""

    api_key: str
    message: str


# ---------------------------------------------------------------------------
# Analytics schemas
# ---------------------------------------------------------------------------


class DailyReviewCount(BaseModel):
    """Reviews submitted on a single calendar day."""

    date: str = Field(..., description="ISO-8601 date string, e.g. '2024-01-15'")
    count: int
    cached_count: int


class LanguageStat(BaseModel):
    """Review count for one programming language."""

    language: str
    count: int


class SeverityStat(BaseModel):
    """Issue count for one severity level."""

    severity: str
    count: int


class AnalyticsData(BaseModel):
    """Aggregated usage statistics for a rolling time window."""

    total_reviews: int
    total_issues: int
    avg_processing_time_ms: Optional[float] = None
    cache_hit_rate: float = Field(..., ge=0.0, le=1.0)
    reviews_per_day: list[DailyReviewCount]
    reviews_by_language: list[LanguageStat]
    issues_by_severity: list[SeverityStat]
    period_days: int


# ---------------------------------------------------------------------------
# Webhook schemas
# ---------------------------------------------------------------------------


class WebhookResponse(BaseModel):
    """Response returned by all webhook endpoints."""

    status: str = Field(
        ...,
        description="'accepted' when review is queued; 'skipped' when event is not actionable",
    )
    message: str = Field(..., description="Human-readable status detail")
