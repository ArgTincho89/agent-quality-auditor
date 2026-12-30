"""Database configuration and explicit SQLAlchemy session lifecycle."""

import os
from collections.abc import Callable

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

DEFAULT_DATABASE_URL = "sqlite:///./aqa.db"


def get_database_url() -> str:
    """Return the configured URL, defaulting to a developer-friendly SQLite file."""
    return os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)


def build_engine(database_url: str | None = None) -> Engine:
    """Build an engine without creating or migrating any database schema."""
    return create_engine(database_url or get_database_url(), pool_pre_ping=True)


def create_session_factory(engine: Engine | None = None) -> Callable[[], Session]:
    """Create a session factory; callers own and close each session."""
    configured_engine = engine or build_engine()
    return sessionmaker(bind=configured_engine, expire_on_commit=False)
