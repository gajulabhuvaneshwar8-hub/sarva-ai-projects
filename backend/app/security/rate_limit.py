"""Thread-safe rate limiting with optional Redis/Upstash REST shared fixed-window backend.

Algorithms (accurately documented):
- In-memory local fallback (`SlidingWindowRateLimiter`): thread-safe sliding-window log per key.
- Redis/Upstash REST shared backend (`UpstashRestRateLimiter`): atomic **fixed-window** counter
  with TTL via Redis Lua (`INCR` + `EXPIRE`).

Explicit backend states:
- `"unconfigured"` — REDIS_REST_URL / REDIS_REST_TOKEN absent (process-local fallback active).
- `"configured and operational"` — Redis check succeeded at least once and last check succeeded.
- `"degraded after Redis failure"` — Redis credentials exist, last Redis operation failed.
- `"process-local fallback"` — explicitly serving requests via the process-local limiter.

Safety guarantees:
- Never reports `distributed=True` merely because URL/token exist in environment variables.
- Never logs Redis URLs, tokens, or credentials.
- In production (`ENVIRONMENT=production` and `RATE_LIMIT_FAIL_CLOSED_IN_PRODUCTION=True`),
  Redis failure fails closed with HTTP 503 rather than silently pretending distributed protection.
"""

import asyncio
from collections import deque
import logging
import threading
import time
from typing import Callable, Literal

from fastapi import Depends, HTTPException, Request, status
import httpx

from app.config import Settings, get_settings
from app.security.client_ip import extract_client_ip

logger = logging.getLogger(__name__)

# Atomic Redis Lua FIXED-WINDOW counter with TTL returning {allowed (1/0), retry_after_seconds}.
_ATOMIC_FIXED_WINDOW_LUA = """
local current = redis.call('INCR', KEYS[1])
if current == 1 then
  redis.call('EXPIRE', KEYS[1], tonumber(ARGV[1]))
end
local ttl = redis.call('TTL', KEYS[1])
if ttl < 1 then
  ttl = tonumber(ARGV[1])
end
if current > tonumber(ARGV[2]) then
  return {0, ttl}
end
return {1, 0}
"""

_state_lock = threading.Lock()
_redis_backend_state: str = "unconfigured"  # "unconfigured" | "configured and operational" | "degraded after Redis failure" | "process-local fallback"
_redis_last_error: str | None = None
_redis_verified_operational: bool = False

_REDIS_POOL_LIMITS = httpx.Limits(
    max_connections=50,
    max_keepalive_connections=20,
    keepalive_expiry=30.0,
)
_client_lock = threading.Lock()
_shared_async_client_loop: asyncio.AbstractEventLoop | None = None
_shared_async_client: httpx.AsyncClient | None = None


def get_shared_async_client(*, timeout_seconds: float = 2.0) -> httpx.AsyncClient:
    """Return a lazily created AsyncClient bound strictly to the current running event loop."""
    global _shared_async_client_loop, _shared_async_client
    loop = asyncio.get_running_loop()
    with _client_lock:
        if (
            _shared_async_client is not None
            and _shared_async_client_loop is loop
            and not _shared_async_client.is_closed
        ):
            return _shared_async_client
        client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds),
            limits=_REDIS_POOL_LIMITS,
            follow_redirects=False,
            trust_env=True,
        )
        _shared_async_client_loop = loop
        _shared_async_client = client
        return client


async def async_close_rate_limit_client() -> None:
    """Safely and idempotently close the shared AsyncClient owned by the current event loop."""
    global _shared_async_client_loop, _shared_async_client
    running_loop = asyncio.get_running_loop()
    with _client_lock:
        client = _shared_async_client
        owner_loop = _shared_async_client_loop
        _shared_async_client = None
        _shared_async_client_loop = None
    if (
        client is not None
        and owner_loop is running_loop
        and not owner_loop.is_closed()
        and not client.is_closed
    ):
        await client.aclose()


def reset_rate_limit_state() -> None:
    """Reset runtime limiter health state and drop any cached async client reference (used in tests)."""
    global _redis_backend_state, _redis_last_error, _redis_verified_operational
    global _shared_async_client_loop, _shared_async_client
    with _state_lock:
        _redis_backend_state = "unconfigured"
        _redis_last_error = None
        _redis_verified_operational = False
    with _client_lock:
        _shared_async_client_loop = None
        _shared_async_client = None


def _set_redis_state(state: str, *, verified: bool, error: str | None = None) -> None:
    global _redis_backend_state, _redis_last_error, _redis_verified_operational
    with _state_lock:
        if (
            _redis_backend_state == state
            and _redis_verified_operational == verified
            and _redis_last_error == error
        ):
            return
        _redis_backend_state = state
        _redis_verified_operational = verified
        _redis_last_error = error


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window log rate limiter (process-local only)."""

    def __init__(self, max_requests: int, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._buckets: dict[str, deque[float]] = {}
        self._last_prune: float = time.monotonic()
        self._lock = threading.Lock()

    def _prune_expired_locked(self, cutoff: float) -> None:
        expired_keys = [
            key
            for key, bucket in self._buckets.items()
            if not bucket or bucket[-1] <= cutoff
        ]
        for key in expired_keys:
            del self._buckets[key]

    def check(self, key: str, *, max_requests: int | None = None) -> tuple[bool, int]:
        """Atomically check and record a request. Returns (allowed, retry_after_seconds)."""
        effective_limit = self.max_requests if max_requests is None else max_requests
        with self._lock:
            now = time.monotonic()
            cutoff = now - self.window_seconds
            if now - self._last_prune >= max(float(self.window_seconds), 0.05):
                self._prune_expired_locked(cutoff)
                self._last_prune = now

            bucket = self._buckets.get(key)
            if bucket is not None:
                while bucket and bucket[0] <= cutoff:
                    bucket.popleft()
                if not bucket:
                    del self._buckets[key]
                    bucket = None

            if bucket is not None and len(bucket) >= effective_limit:
                retry_after = max(1, int(self.window_seconds - (now - bucket[0])) + 1)
                return False, retry_after

            if bucket is None:
                bucket = deque()
                self._buckets[key] = bucket
            bucket.append(now)
            return True, 0

    def reset(self) -> None:
        """Clear recorded windows (used in tests)."""
        with self._lock:
            self._buckets.clear()
            self._last_prune = time.monotonic()


class UpstashRestRateLimiter:
    """Shared atomic Redis/Upstash REST **fixed-window** rate limiter using httpx."""

    algorithm = "fixed_window_ttl"

    def __init__(
        self,
        rest_url: str,
        rest_token: str,
        *,
        window_seconds: int = 60,
        timeout_seconds: float = 2.0,
        async_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._rest_url = rest_url.rstrip("/")
        self._rest_token = rest_token
        self.window_seconds = window_seconds
        self._timeout_seconds = timeout_seconds
        self._async_client = async_client

    def is_configured(self) -> bool:
        return bool(self._rest_url and self._rest_token)

    def _build_eval_payload(self, key: str, *, max_requests: int) -> list[str]:
        redis_key = f"sarvaai:rl:{key}"
        return [
            "EVAL",
            _ATOMIC_FIXED_WINDOW_LUA,
            "1",
            redis_key,
            str(self.window_seconds),
            str(max_requests),
        ]

    @staticmethod
    def _parse_eval_response(resp: httpx.Response) -> tuple[bool, int]:
        if resp.status_code >= 400:
            raise RuntimeError(f"Redis rate-limit backend returned HTTP {resp.status_code}.")

        try:
            data = resp.json()
            result = data.get("result") if isinstance(data, dict) else None
            if not isinstance(result, list) or len(result) < 2:
                raise ValueError("Invalid eval result shape")
            allowed = int(result[0]) == 1
            retry_after = int(result[1])
            return allowed, max(0, retry_after)
        except (ValueError, TypeError) as exc:
            raise RuntimeError("Redis rate-limit backend returned an invalid payload.") from exc

    def check(self, key: str, *, max_requests: int) -> tuple[bool, int]:
        """Execute atomic Redis Lua fixed-window check synchronously. Raises RuntimeError on failure."""
        payload = self._build_eval_payload(key, max_requests=max_requests)
        try:
            with httpx.Client(timeout=self._timeout_seconds) as client:
                resp = client.post(
                    self._rest_url,
                    headers={"Authorization": f"Bearer {self._rest_token}"},
                    json=payload,
                )
        except httpx.RequestError as exc:
            # Never log URL or credentials!
            raise RuntimeError(f"Redis rate-limit backend unreachable ({type(exc).__name__}).") from exc

        return self._parse_eval_response(resp)

    async def async_check(self, key: str, *, max_requests: int) -> tuple[bool, int]:
        """Execute atomic Redis Lua fixed-window check asynchronously using a pooled client."""
        payload = self._build_eval_payload(key, max_requests=max_requests)
        client = (
            self._async_client
            if self._async_client is not None
            else get_shared_async_client(timeout_seconds=self._timeout_seconds)
        )
        timeout = httpx.Timeout(
            connect=self._timeout_seconds,
            read=self._timeout_seconds,
            write=self._timeout_seconds,
            pool=self._timeout_seconds,
        )
        try:
            resp = await client.post(
                self._rest_url,
                headers={"Authorization": f"Bearer {self._rest_token}"},
                json=payload,
                timeout=timeout,
            )
        except httpx.RequestError as exc:
            # Never log URL or credentials!
            raise RuntimeError(f"Redis rate-limit backend unreachable ({type(exc).__name__}).") from exc

        return self._parse_eval_response(resp)


_global_limiter = SlidingWindowRateLimiter(max_requests=60, window_seconds=60)
_auth_limiter = SlidingWindowRateLimiter(max_requests=20, window_seconds=60)
_expensive_limiter = SlidingWindowRateLimiter(max_requests=20, window_seconds=60)
_agriculture_limiter = SlidingWindowRateLimiter(max_requests=10, window_seconds=60)


def get_rate_limit_status(settings: Settings) -> dict:
    """Return honest non-sensitive rate-limiter backend status (never exposing URLs or tokens)."""
    url = settings.redis_rest_url.get_secret_value().strip()
    token = settings.redis_rest_token.get_secret_value().strip()
    configured = bool(url and token)

    with _state_lock:
        current_state = _redis_backend_state
        verified = _redis_verified_operational
        last_error = _redis_last_error

    if not configured:
        fail_closed = settings.is_production and settings.rate_limit_fail_closed_in_production
        return {
            "state": "unconfigured",
            "mode": "fail-closed (503)" if fail_closed else "process-local fallback",
            "algorithm": "sliding_window_local",
            "distributed": False,
            "agriculture_rate_limit_per_minute": settings.agriculture_rate_limit_per_minute,
            "last_error": None,
            "warning": (
                "Shared Redis/Upstash rate limiting is unconfigured; production requests fail closed "
                "with HTTP 503."
                if fail_closed
                else "Shared Redis/Upstash rate limiting is unconfigured; using process-local fallback "
                "(NOT distributed across multiple workers or replicas)."
            ),
        }

    if current_state == "degraded after Redis failure":
        return {
            "state": "degraded after Redis failure",
            "mode": (
                "fail-closed (503)"
                if (settings.is_production and settings.rate_limit_fail_closed_in_production)
                else "process-local fallback"
            ),
            "algorithm": "sliding_window_local",
            "distributed": False,
            "agriculture_rate_limit_per_minute": settings.agriculture_rate_limit_per_minute,
            "last_error": last_error,
            "warning": (
                "Redis rate-limit backend failed; distributed protection is currently DEGRADED."
            ),
        }

    if current_state == "configured and operational" and verified:
        return {
            "state": "configured and operational",
            "mode": "redis_shared",
            "algorithm": "fixed_window_ttl",
            "distributed": True,
            "agriculture_rate_limit_per_minute": settings.agriculture_rate_limit_per_minute,
            "last_error": None,
            "warning": None,
        }

    # Credentials exist, but NO Redis operation has succeeded yet — NEVER claim distributed=True!
    return {
        "state": "process-local fallback",
        "mode": "configured_unverified",
        "algorithm": "fixed_window_ttl",
        "distributed": False,
        "agriculture_rate_limit_per_minute": settings.agriculture_rate_limit_per_minute,
        "last_error": None,
        "warning": (
            "Redis credentials are configured but have not yet passed a live operational check; "
            "distributed protection is NOT yet verified."
        ),
    }


def _client_key(
    request: Request,
    scope: str,
    *,
    trust_proxy_headers: bool = False,
    trusted_proxy_cidrs: str = "",
    key_mode: Literal["auto", "ip", "user"] = "auto",
) -> str:
    """Derive a stable rate-limit key without blindly trusting spoofable proxy headers."""
    user_id = getattr(request.state, "user_id", None)
    if key_mode == "user":
        if not user_id:
            raise RuntimeError("User-scoped rate limiting requires an authenticated user_id.")
        return f"{scope}:user:{user_id}"
    if key_mode == "auto" and user_id:
        return f"{scope}:user:{user_id}"
    ip = extract_client_ip(
        request,
        trust_proxy_headers=trust_proxy_headers,
        trusted_proxy_cidrs=trusted_proxy_cidrs,
    )
    return f"{scope}:ip:{ip}"


def _resolve_limiter_and_limit(scope: str, settings: Settings) -> tuple[SlidingWindowRateLimiter, int]:
    if scope == "auth":
        return _auth_limiter, settings.auth_rate_limit_per_minute
    if scope == "expensive":
        return _expensive_limiter, settings.expensive_rate_limit_per_minute
    if scope == "agriculture":
        return _agriculture_limiter, settings.agriculture_rate_limit_per_minute
    return _global_limiter, settings.rate_limit_per_minute


def _handle_redis_failure(
    exc: RuntimeError,
    *,
    limiter: SlidingWindowRateLimiter,
    key: str,
    limit: int,
    settings: Settings,
) -> tuple[bool, int]:
    _set_redis_state("degraded after Redis failure", verified=False, error=str(exc))
    logger.warning("Shared rate limiter degraded after Redis failure: %s", exc)
    if settings.is_production and settings.rate_limit_fail_closed_in_production:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Rate limiting service is temporarily unavailable. Please retry shortly.",
        ) from exc
    return limiter.check(key, max_requests=limit)


def _handle_unconfigured(
    *,
    limiter: SlidingWindowRateLimiter,
    key: str,
    limit: int,
    settings: Settings,
) -> tuple[bool, int]:
    _set_redis_state("unconfigured", verified=False, error=None)
    if settings.is_production and settings.rate_limit_fail_closed_in_production:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Shared rate limiting service is not configured for production.",
        )
    return limiter.check(key, max_requests=limit)


def _raise_if_blocked(allowed: bool, retry_after: int, *, scope: str) -> None:
    if not allowed:
        detail = (
            "Agriculture assistant rate limit exceeded. Please wait before submitting another question."
            if scope == "agriculture"
            else "Rate limit exceeded. Please wait before retrying."
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=detail,
            headers={"Retry-After": str(max(1, retry_after))},
        )


def _mark_user_scope_checked(request: Request, scope: str) -> bool:
    """Record a user-level scope check on this request; returns False if already checked.

    Only ever called for `key_mode == "user"`. Never suppresses IP-level checks.
    """
    checked: set[str] | None = getattr(request.state, "_user_rl_checked", None)
    if checked is None:
        checked = set()
        request.state._user_rl_checked = checked
    if scope in checked:
        return False
    checked.add(scope)
    return True


def enforce_rate_limit(
    request: Request,
    settings: Settings,
    scope: str = "api",
    *,
    key_mode: Literal["auto", "ip", "user"] = "auto",
) -> None:
    """Enforce scoped rate limit synchronously via Redis fixed-window, else fail closed (prod) or local fallback."""
    limiter, limit = _resolve_limiter_and_limit(scope, settings)
    key = _client_key(
        request,
        scope,
        trust_proxy_headers=settings.trust_proxy_headers,
        trusted_proxy_cidrs=settings.trusted_proxy_cidrs,
        key_mode=key_mode,
    )
    if key_mode == "user" and not _mark_user_scope_checked(request, scope):
        return

    rest_url = settings.redis_rest_url.get_secret_value().strip()
    rest_token = settings.redis_rest_token.get_secret_value().strip()
    if rest_url and rest_token:
        shared_limiter = UpstashRestRateLimiter(
            rest_url=rest_url,
            rest_token=rest_token,
            window_seconds=limiter.window_seconds,
            timeout_seconds=settings.redis_rate_limit_timeout_seconds,
        )
        try:
            allowed, retry_after = shared_limiter.check(key, max_requests=limit)
            _set_redis_state("configured and operational", verified=True, error=None)
        except RuntimeError as exc:
            allowed, retry_after = _handle_redis_failure(
                exc, limiter=limiter, key=key, limit=limit, settings=settings
            )
    else:
        allowed, retry_after = _handle_unconfigured(
            limiter=limiter, key=key, limit=limit, settings=settings
        )

    _raise_if_blocked(allowed, retry_after, scope=scope)


async def async_enforce_rate_limit(
    request: Request,
    settings: Settings,
    scope: str = "api",
    *,
    key_mode: Literal["auto", "ip", "user"] = "auto",
    async_client: httpx.AsyncClient | None = None,
) -> None:
    """Enforce scoped rate limit asynchronously via pooled Redis client, else fail closed (prod) or local fallback."""
    limiter, limit = _resolve_limiter_and_limit(scope, settings)
    key = _client_key(
        request,
        scope,
        trust_proxy_headers=settings.trust_proxy_headers,
        trusted_proxy_cidrs=settings.trusted_proxy_cidrs,
        key_mode=key_mode,
    )
    if key_mode == "user" and not _mark_user_scope_checked(request, scope):
        return

    rest_url = settings.redis_rest_url.get_secret_value().strip()
    rest_token = settings.redis_rest_token.get_secret_value().strip()
    if rest_url and rest_token:
        shared_limiter = UpstashRestRateLimiter(
            rest_url=rest_url,
            rest_token=rest_token,
            window_seconds=limiter.window_seconds,
            timeout_seconds=settings.redis_rate_limit_timeout_seconds,
            async_client=async_client,
        )
        try:
            allowed, retry_after = await shared_limiter.async_check(key, max_requests=limit)
            _set_redis_state("configured and operational", verified=True, error=None)
        except RuntimeError as exc:
            allowed, retry_after = _handle_redis_failure(
                exc, limiter=limiter, key=key, limit=limit, settings=settings
            )
    else:
        allowed, retry_after = _handle_unconfigured(
            limiter=limiter, key=key, limit=limit, settings=settings
        )

    _raise_if_blocked(allowed, retry_after, scope=scope)


def rate_limit_dependency(scope: str = "api") -> Callable:
    """Return a pre-auth FastAPI dependency enforcing IP-scoped per-minute rate limits."""

    async def _enforce(
        request: Request,
        settings: Settings = Depends(get_settings),
    ) -> None:
        await async_enforce_rate_limit(request, settings, scope=scope, key_mode="ip")

    return _enforce


def user_rate_limit_dependency(scope: str = "api") -> Callable:
    """Return a post-auth FastAPI dependency enforcing user-scoped per-minute rate limits.

    Runs strictly after `get_current_user` (which FastAPI caches per request so JWT
    verification executes once). Deduplicates identical user-level scopes within a
    single request without ever suppressing IP-level checks.
    """
    from app.security.supabase_auth import AuthenticatedUser, get_current_user

    async def _enforce_user(
        request: Request,
        _auth_user: AuthenticatedUser = Depends(get_current_user),
        settings: Settings = Depends(get_settings),
    ) -> None:
        await async_enforce_rate_limit(request, settings, scope=scope, key_mode="user")

    return _enforce_user
