"""Application configuration using pydantic-settings."""

import logging
from enum import Enum
from functools import lru_cache
from typing import Optional

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)


class Environment(str, Enum):
    DEVELOPMENT = "development"
    TESTING = "testing"
    PRODUCTION = "production"


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # JWT authentication
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7

    # Application
    app_name: str = "AI Code Reviewer"
    app_version: str = "1.0.0"
    environment: Environment = Environment.DEVELOPMENT
    debug: bool = False
    secret_key: str = "change-me-in-production"

    # Server
    host: str = "0.0.0.0"
    port: int = 8000
    workers: int = 1

    # Database
    database_url: str = "sqlite:///./reviews.db"
    db_pool_size: int = 5
    db_max_overflow: int = 10
    db_pool_timeout: int = 30

    # Redis
    redis_url: str = "redis://localhost:6379"
    redis_ttl_seconds: int = 3600  # 1 hour cache TTL

    # Ollama
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "codellama"
    ollama_timeout_seconds: int = 120

    # GitHub integration
    github_token: Optional[str] = None
    github_webhook_secret: str = (
        ""  # set in production; empty = skip verification (dev)
    )
    github_max_files_per_pr: int = 10  # cap to avoid excessive Ollama calls per webhook

    # Optional integrations
    sentry_dsn: Optional[str] = None

    # Rate limiting
    review_rate_limit_per_minute: int = 10
    review_rate_limit_per_day: int = 100
    rate_limit_storage_uri: str = "memory://"  # override to redis://... in production
    rate_limit_enabled: bool = True

    # CORS
    allowed_origins: list[str] = ["http://localhost:5173", "http://localhost:3000"]

    @model_validator(mode="after")
    def _validate_production_secrets(self) -> "Settings":
        """Refuse to start in production with the default insecure secret key."""
        if (
            self.environment == Environment.PRODUCTION
            and self.secret_key == "change-me-in-production"
        ):
            raise ValueError(
                "SECRET_KEY must be set to a strong random value in production. "
                'Generate one with: python -c "import secrets; print(secrets.token_hex(32))"'
            )
        return self

    @property
    def is_development(self) -> bool:
        return self.environment == Environment.DEVELOPMENT

    @property
    def is_testing(self) -> bool:
        return self.environment == Environment.TESTING

    @property
    def is_production(self) -> bool:
        return self.environment == Environment.PRODUCTION

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings singleton."""
    settings = Settings()
    logger.info(
        "Loaded settings: env=%s debug=%s", settings.environment, settings.debug
    )
    return settings
