"""Alembic migration environment.

Reads DATABASE_URL from the environment (or falls back to the value in
``alembic.ini``).  Supports both *offline* (SQL dump) and *online* (live DB
connection) migration modes.

Usage:
    alembic upgrade head          # apply all pending migrations
    alembic downgrade -1          # roll back one revision
    alembic revision --autogenerate -m "add foo column"
"""

from __future__ import annotations

import os
from logging.config import fileConfig
from typing import Any

from alembic import context
from sqlalchemy import engine_from_config, pool

# Import all models so their metadata is registered before Alembic inspects it.
# The ``Base`` import triggers the DeclarativeBase, and the ``models`` import
# ensures every table is attached to ``Base.metadata``.
from app.database import Base
from app import models as _models  # noqa: F401 — side-effect import

# Alembic Config provides access to alembic.ini values.
config = context.config

# Configure Python logging from alembic.ini when running from the CLI.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# The metadata object Alembic compares against the live schema.
target_metadata = Base.metadata


# ---------------------------------------------------------------------------
# Database URL resolution
# ---------------------------------------------------------------------------


def _get_database_url() -> str:
    """Return the database URL, preferring the DATABASE_URL env var."""
    url = os.environ.get("DATABASE_URL")
    if url:
        # SQLAlchemy 1.4+ requires postgresql:// not postgres://
        if url.startswith("postgres://"):
            url = url.replace("postgres://", "postgresql://", 1)
        return url
    # Fall back to sqlalchemy.url in alembic.ini (useful for local autogenerate)
    return config.get_main_option("sqlalchemy.url") or "sqlite:///./reviews.db"


# ---------------------------------------------------------------------------
# Offline mode — generates SQL without a live DB connection
# ---------------------------------------------------------------------------


def run_migrations_offline() -> None:
    """Emit migration SQL to stdout without connecting to the database.

    Useful for generating a SQL script to apply manually or via a CI pipeline.
    """
    url = _get_database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        # Include the schema name in CREATE TABLE statements for PostgreSQL.
        include_schemas=False,
    )
    with context.begin_transaction():
        context.run_migrations()


# ---------------------------------------------------------------------------
# Online mode — connects to the live database and applies migrations
# ---------------------------------------------------------------------------


def run_migrations_online() -> None:
    """Apply migrations against a live database connection."""
    url = _get_database_url()

    # Override sqlalchemy.url from alembic.ini with the resolved URL.
    configuration: dict[str, Any] = config.get_section(config.config_ini_section) or {}
    configuration["sqlalchemy.url"] = url

    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            # Compare server defaults and column types for more complete autogenerate.
            compare_type=True,
            compare_server_default=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
