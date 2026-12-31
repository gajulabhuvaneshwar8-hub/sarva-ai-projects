"""Async SQLAlchemy database configuration and safe connectivity probing."""

import asyncio
import logging
from collections.abc import AsyncGenerator
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.config import get_settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """Base declarative class for all SarvaAI ORM models."""


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def _asyncpg_connect_args(database_url: str) -> dict:
    """Disable asyncpg prepared-statement caching for Supabase PgBouncer transaction mode."""
    if not database_url.startswith("postgresql+asyncpg"):
        return {}
    return {
        "statement_cache_size": 0,
        "prepared_statement_cache_size": 0,
        "prepared_statement_name_func": lambda: f"__asyncpg_{uuid4().hex}__",
    }


def get_engine() -> AsyncEngine:
    """Lazily create and return the async SQLAlchemy engine."""
    global _engine
    if _engine is None:
        settings = get_settings()
        _engine = create_async_engine(
            settings.database_url,
            echo=settings.debug,
            pool_pre_ping=True,
            future=True,
            connect_args=_asyncpg_connect_args(settings.database_url),
        )
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Lazily create and return the async session factory."""
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
        )
    return _session_factory


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding a scoped AsyncSession."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        try:
            yield session
        finally:
            await session.close()


async def check_database_connection(*, timeout_seconds: float = 3.0) -> tuple[bool, str]:
    """Probe PostgreSQL connectivity with a bounded timeout without raising startup failures."""

    async def _probe() -> None:
        engine = get_engine()
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    try:
        await asyncio.wait_for(_probe(), timeout=timeout_seconds)
        return True, "connected"
    except TimeoutError:
        logger.warning("Database connectivity check timed out after %.1fs", timeout_seconds)
        return False, "timeout"
    except Exception as exc:
        logger.warning("Database connectivity check failed: %s", type(exc).__name__)
        return False, "unavailable"


async def dispose_engine() -> None:
    """Dispose the active async database engine during graceful shutdown."""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None
