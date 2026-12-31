"""Health and readiness endpoints."""

import asyncio
from datetime import datetime, timezone
import threading
import time

from fastapi import APIRouter, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.config import get_settings
from app.database import check_database_connection

router = APIRouter(tags=["Health"])

_READINESS_CACHE_TTL_SECONDS = 2.0
_DB_PROBE_TIMEOUT_SECONDS = 3.0
_readiness_lock = threading.Lock()
_readiness_cache: tuple[float, bool, str] | None = None
_readiness_probe_lock_loop: asyncio.AbstractEventLoop | None = None
_readiness_probe_lock: asyncio.Lock | None = None


def _get_readiness_probe_lock() -> asyncio.Lock:
    """Return a loop-bound asyncio.Lock to coalesce concurrent DB readiness probes."""
    global _readiness_probe_lock_loop, _readiness_probe_lock
    loop = asyncio.get_running_loop()
    with _readiness_lock:
        if _readiness_probe_lock is None or _readiness_probe_lock_loop is not loop:
            _readiness_probe_lock = asyncio.Lock()
            _readiness_probe_lock_loop = loop
        return _readiness_probe_lock


def reset_readiness_cache() -> None:
    """Clear the cached database readiness probe result and async lock (used in tests)."""
    global _readiness_cache, _readiness_probe_lock_loop, _readiness_probe_lock
    with _readiness_lock:
        _readiness_cache = None
        _readiness_probe_lock_loop = None
        _readiness_probe_lock = None


async def _get_cached_db_status() -> tuple[bool, str]:
    global _readiness_cache
    now = time.monotonic()
    with _readiness_lock:
        cached = _readiness_cache
    if cached is not None and (now - cached[0]) < _READINESS_CACHE_TTL_SECONDS:
        return cached[1], cached[2]

    # Single-flight coalescing prevents concurrent probes on cache expiry (thundering herd).
    async with _get_readiness_probe_lock():
        now = time.monotonic()
        with _readiness_lock:
            cached = _readiness_cache
        if cached is not None and (now - cached[0]) < _READINESS_CACHE_TTL_SECONDS:
            return cached[1], cached[2]

        db_ok, db_status = await check_database_connection(
            timeout_seconds=_DB_PROBE_TIMEOUT_SECONDS
        )
        with _readiness_lock:
            _readiness_cache = (time.monotonic(), db_ok, db_status)
        return db_ok, db_status


class HealthResponse(BaseModel):
    status: str
    app_name: str
    version: str
    environment: str
    timestamp: str


class ReadinessResponse(BaseModel):
    status: str
    app_name: str
    version: str
    environment: str
    database: str
    configured_providers: dict[str, bool]
    missing_credentials: list[str]
    timestamp: str


@router.get("/health", response_model=HealthResponse, summary="Liveness check")
async def health_check() -> HealthResponse:
    """Return service liveness status without touching external dependencies."""
    settings = get_settings()
    return HealthResponse(
        status="ok",
        app_name=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        timestamp=datetime.now(timezone.utc).isoformat(),
    )


@router.get("/health/ready", response_model=ReadinessResponse, summary="Readiness check")
async def readiness_check() -> JSONResponse:
    """Report bounded database readiness and non-sensitive provider configuration flags."""
    settings = get_settings()
    db_ok, db_status = await _get_cached_db_status()
    providers = settings.provider_status()
    redis_ready = (
        not settings.is_production
        or not settings.rate_limit_fail_closed_in_production
        or providers["redis_rate_limit"]
    )
    ready = db_ok and redis_ready
    payload = ReadinessResponse(
        status="ready" if ready else "degraded",
        app_name=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        database=db_status,
        configured_providers=providers,
        missing_credentials=[] if settings.is_production else settings.missing_credentials(),
        timestamp=datetime.now(timezone.utc).isoformat(),
    )
    return JSONResponse(
        status_code=status.HTTP_200_OK if ready else status.HTTP_503_SERVICE_UNAVAILABLE,
        content=payload.model_dump(),
    )
