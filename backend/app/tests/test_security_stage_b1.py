"""Focused security regression tests for SarvaAI P1.4.6 Stage B-1 (B4, B5, B9)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

from httpx import ASGITransport, AsyncClient
import pytest
from starlette.requests import Request

from app.config import Settings
from app.main import create_app
from app.security.audit import record_audit_event


def _make_request(*, client_host: str = "198.51.100.10", forwarded_for: str | None = None) -> Request:
    headers: list[tuple[bytes, bytes]] = []
    if forwarded_for is not None:
        headers.append((b"x-forwarded-for", forwarded_for.encode("latin-1")))
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/auth/me",
        "headers": headers,
        "client": (client_host, 12345),
    }
    return Request(scope)


async def test_b4_audit_ignores_spoofed_forwarded_for_when_proxy_untrusted() -> None:
    added: list = []
    mock_db = AsyncMock()
    mock_db.add = MagicMock(side_effect=added.append)

    req = _make_request(client_host="198.51.100.10", forwarded_for="203.0.113.99, 10.0.0.1")
    with patch(
        "app.security.audit.get_settings",
        return_value=SimpleNamespace(
            trust_proxy_headers=False,
            trusted_proxy_cidrs="",
        ),
    ):
        await record_audit_event(
            mock_db,
            user_id=uuid4(),
            action="profile_updated",
            resource_type="user_profile",
            request=req,
        )
    assert len(added) == 1
    assert added[0].ip_address == "198.51.100.10"


async def test_b4_audit_uses_forwarded_for_when_proxy_trusted() -> None:
    added: list = []
    mock_db = AsyncMock()
    mock_db.add = MagicMock(side_effect=added.append)

    req = _make_request(client_host="10.0.0.1", forwarded_for="203.0.113.55, 10.0.0.1")
    with patch(
        "app.security.audit.get_settings",
        return_value=SimpleNamespace(
            trust_proxy_headers=True,
            trusted_proxy_cidrs="10.0.0.1/32",
        ),
    ):
        await record_audit_event(
            mock_db,
            user_id=uuid4(),
            action="profile_updated",
            resource_type="user_profile",
            request=req,
        )
    assert len(added) == 1
    assert added[0].ip_address == "203.0.113.55"

    # Explicit override also remains supported without breaking callers
    added.clear()
    await record_audit_event(
        mock_db,
        user_id=uuid4(),
        action="profile_updated",
        resource_type="user_profile",
        request=req,
        trust_proxy_headers=False,
    )
    assert added[0].ip_address == "10.0.0.1"


async def test_b5_request_id_validation_and_dev_headers() -> None:
    dev_settings = Settings(
        environment="development",
        cors_origins="http://localhost:5173",
    )
    with patch("app.main.get_settings", return_value=dev_settings):
        dev_app = create_app()
    async with AsyncClient(transport=ASGITransport(app=dev_app), base_url="http://test") as client:
        ok = await client.get("/api/v1/health", headers={"X-Request-ID": "req_123.abc-456"})
        assert ok.status_code == 200
        assert ok.headers["x-request-id"] == "req_123.abc-456"
        assert "strict-transport-security" not in ok.headers
        assert ok.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"

        bad_chars = await client.get("/api/v1/health", headers={"X-Request-ID": "bad id!<script>"})
        assert bad_chars.headers["x-request-id"] != "bad id!<script>"
        UUID(bad_chars.headers["x-request-id"])

        oversized = "a" * 65
        too_long = await client.get("/api/v1/health", headers={"X-Request-ID": oversized})
        assert too_long.headers["x-request-id"] != oversized
        UUID(too_long.headers["x-request-id"])

        # Dev docs and OpenAPI remain usable without restrictive API CSP
        for doc_path in ("/docs", "/redoc", "/api/v1/openapi.json"):
            doc_resp = await client.get(doc_path)
            assert doc_resp.status_code == 200, f"Expected 200 for {doc_path}"
            assert "content-security-policy" not in doc_resp.headers, f"Unexpected CSP on {doc_path}"

        # Unknown route with invalid X-Request-ID returns matching regenerated UUID in header & JSON error
        not_found = await client.get("/api/v1/does-not-exist", headers={"X-Request-ID": "bad!<id>"})
        assert not_found.status_code == 404
        header_rid = not_found.headers["x-request-id"]
        assert header_rid != "bad!<id>"
        UUID(header_rid)
        assert not_found.json()["error"]["request_id"] == header_rid


async def test_b5_production_hsts_cors_guard_and_preflight() -> None:
    bad_prod = Settings(environment="production", cors_origins="*")
    with patch("app.main.get_settings", return_value=bad_prod):
        with pytest.raises(ValueError, match="Wildcard '\\*' CORS"):
            create_app()

    good_prod = Settings(
        _env_file=None,
        environment="production",
        cors_origins="https://app.sarvaai.example",
        supabase_url="https://example-project.supabase.co",
        supabase_jwt_secret="stage-b1-prod-test-secret-32-bytes!!",
        database_url="postgresql+asyncpg://test_user:Synthetic-Prod-Pass-1!@db.sarvaai.example:5432/sarvaai",
        database_sync_url="postgresql+psycopg://test_user:Synthetic-Prod-Pass-1!@db.sarvaai.example:5432/sarvaai",
    )
    with patch("app.main.get_settings", return_value=good_prod):
        prod_app = create_app()
    async with AsyncClient(transport=ASGITransport(app=prod_app), base_url="https://api.test") as client:
        resp = await client.get("/api/v1/health")
        assert resp.status_code == 200
        assert resp.headers["strict-transport-security"] == "max-age=31536000; includeSubDomains"
        assert resp.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"

        preflight = await client.options(
            "/api/v1/health",
            headers={
                "Origin": "https://app.sarvaai.example",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers.get("access-control-allow-origin") == "https://app.sarvaai.example"


def test_b9_log_redaction_removes_complete_synthetic_credentials() -> None:
    import logging
    from app.utils.logging import JsonFormatter, SecretRedactionFilter

    flt = SecretRedactionFilter()
    formatter = JsonFormatter()

    cases = [
        ("Authorization: Bearer fake.jwt.signature", ["Bearer", "fake.jwt.signature"]),
        ("Upstream header had Bearer fake.jwt.signature failed", ["Bearer", "fake.jwt.signature"]),
        ("Google error AIzaFakeSyntheticKey123456789 rejected", ["AIzaFakeSyntheticKey123456789"]),
        ("Tavily error tvly-fake-synthetic-key rejected", ["tvly-fake-synthetic-key"]),
        ("api_key=synth_key_99 password=synth_pw_88 secret=synth_sec_77", ["synth_key_99", "synth_pw_88", "synth_sec_77"]),
    ]
    for msg, forbidden_tokens in cases:
        rec = logging.LogRecord("test", logging.WARNING, __file__, 1, msg, (), None)
        assert flt.filter(rec) is True
        formatted = formatter.format(rec)
        for tok in forbidden_tokens:
            assert tok not in formatted, f"'{tok}' leaked in: {formatted}"
        assert "[REDACTED]" in formatted

    normal = logging.LogRecord("test", logging.INFO, __file__, 1, "Request completed in 42 ms", (), None)
    assert flt.filter(normal) is True
    assert normal.getMessage() == "Request completed in 42 ms"


def test_b9_log_redaction_covers_basic_auth_and_exception_tracebacks() -> None:
    import json
    import logging
    import sys
    from app.utils.logging import JsonFormatter, SecretRedactionFilter

    flt = SecretRedactionFilter()
    formatter = JsonFormatter()

    # Basic and Bearer Authorization header redaction (scheme + credential removed)
    for msg, forbidden in (
        ("Authorization: Basic dXNlcjpzZWNyZXQ=", ["Basic", "dXNlcjpzZWNyZXQ="]),
        ("authorization=basic dXNlcjpzZWNyZXQ=", ["basic", "dXNlcjpzZWNyZXQ="]),
        ("Authorization: Bearer fake.jwt.signature", ["Bearer", "fake.jwt.signature"]),
    ):
        rec = logging.LogRecord("test", logging.WARNING, __file__, 1, msg, (), None)
        assert flt.filter(rec) is True
        formatted = formatter.format(rec)
        for tok in forbidden:
            assert tok not in formatted, f"'{tok}' leaked in: {formatted}"
        assert "[REDACTED]" in formatted

    # Exception traceback containing synthetic Bearer token
    try:
        raise RuntimeError("Upstream rejected Bearer fake.jwt.signature during call")
    except RuntimeError:
        exc_bearer = sys.exc_info()
    rec_bearer = logging.LogRecord("test", logging.ERROR, __file__, 1, "Request failed", (), exc_bearer)
    assert flt.filter(rec_bearer) is True
    out_bearer = formatter.format(rec_bearer)
    payload_bearer = json.loads(out_bearer)
    assert "fake.jwt.signature" not in out_bearer
    assert "Bearer" not in payload_bearer["exception"]
    assert "RuntimeError" in payload_bearer["exception"]
    assert "Traceback" in payload_bearer["exception"]
    assert "[REDACTED]" in payload_bearer["exception"]

    # Exception traceback containing synthetic AIza key
    try:
        raise ValueError("Invalid key AIzaFakeSyntheticKey123456789 supplied")
    except ValueError:
        exc_aiza = sys.exc_info()
    rec_aiza = logging.LogRecord("test", logging.ERROR, __file__, 1, "Provider error", (), exc_aiza)
    assert flt.filter(rec_aiza) is True
    out_aiza = formatter.format(rec_aiza)
    payload_aiza = json.loads(out_aiza)
    assert "AIzaFakeSyntheticKey123456789" not in out_aiza
    assert "ValueError" in payload_aiza["exception"]
    assert "Traceback" in payload_aiza["exception"]
    assert "[REDACTED]" in payload_aiza["exception"]


async def test_b21_async_redis_rate_limiter_concurrent_non_blocking_and_429() -> None:
    import asyncio
    import json
    import time
    import httpx
    from fastapi import HTTPException
    from app.security.rate_limit import (
        _agriculture_limiter,
        async_close_rate_limit_client,
        async_enforce_rate_limit,
        get_rate_limit_status,
        reset_rate_limit_state,
    )

    reset_rate_limit_state()
    _agriculture_limiter.reset()
    counter = 0
    counter_lock = asyncio.Lock()

    async def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal counter
        assert request.headers.get("Authorization") == "Bearer mock-b2-token"
        await asyncio.sleep(0.05)
        async with counter_lock:
            counter += 1
            if counter <= 3:
                return httpx.Response(200, json={"result": [1, 0]})
            return httpx.Response(200, json={"result": [0, 37]})

    settings = Settings(
        _env_file=None,
        environment="test",
        agriculture_rate_limit_per_minute=3,
        redis_rest_url="https://mock-redis.example.test",
        redis_rest_token="mock-b2-token",
    )
    fake_req = SimpleNamespace(
        state=SimpleNamespace(user_id="b2-conc-user"),
        headers={},
        client=SimpleNamespace(host="127.0.0.1"),
    )

    try:
        async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as mock_client:
            start = time.monotonic()
            results = await asyncio.gather(
                *(
                    async_enforce_rate_limit(
                        fake_req,
                        settings,
                        scope="agriculture",
                        async_client=mock_client,
                    )
                    for _ in range(10)
                ),
                return_exceptions=True,
            )
            elapsed = time.monotonic() - start

        allowed = [r for r in results if r is None]
        blocked = [r for r in results if isinstance(r, HTTPException)]
        assert len(allowed) == 3
        assert len(blocked) == 7
        assert all(exc.status_code == 429 and exc.headers["Retry-After"] == "37" for exc in blocked)
        # Serial execution would take >= 0.50s; concurrent event loop stays well below that.
        assert elapsed < 0.35, f"Expected concurrent execution, took {elapsed:.3f}s"

        st = get_rate_limit_status(settings)
        assert st["state"] == "configured and operational"
        assert st["distributed"] is True
        assert "mock-b2-token" not in json.dumps(st)
    finally:
        await async_close_rate_limit_client()
        reset_rate_limit_state()
        _agriculture_limiter.reset()


def test_b21_shared_async_client_pooling_shutdown_and_loop_isolation() -> None:
    import asyncio
    from app.security import rate_limit

    rate_limit.reset_rate_limit_state()
    assert rate_limit._shared_async_client is None

    async def _use_and_close() -> tuple[object, object, bool, bool]:
        c1 = rate_limit.get_shared_async_client(timeout_seconds=1.5)
        c2 = rate_limit.get_shared_async_client(timeout_seconds=2.5)
        assert c1 is c2
        assert c1.trust_env is True
        assert c1.follow_redirects is False
        limits = c1._transport._pool._max_connections
        keepalive = c1._transport._pool._max_keepalive_connections
        expiry = c1._transport._pool._keepalive_expiry
        assert (limits, keepalive, expiry) == (50, 20, 30.0)

        await rate_limit.async_close_rate_limit_client()
        closed_after_first = c1.is_closed
        # Idempotent second close must not raise
        await rate_limit.async_close_rate_limit_client()

        c3 = rate_limit.get_shared_async_client(timeout_seconds=2.0)
        assert c3 is not c1
        assert not c3.is_closed
        await rate_limit.async_close_rate_limit_client()
        return c1, c3, closed_after_first, c3.is_closed

    async def _probe_loop() -> tuple[object, object]:
        c = rate_limit.get_shared_async_client()
        assert not c.is_closed
        loop = asyncio.get_running_loop()
        await rate_limit.async_close_rate_limit_client()
        return c, loop

    try:
        c1, c3, closed1, closed3 = asyncio.run(_use_and_close())
        assert c1 is not c3
        assert closed1 is True and closed3 is True

        # Second separate event loop must get a fresh open client with zero loop errors
        client_a, loop_a = asyncio.run(_probe_loop())
        client_b, loop_b = asyncio.run(_probe_loop())
        assert client_a is not client_b
        assert loop_a is not loop_b
    finally:
        rate_limit.reset_rate_limit_state()


async def test_b21_async_redis_fail_closed_dev_fallback_and_router_path() -> None:
    import httpx
    from fastapi import HTTPException
    from app.config import get_settings
    from app.security.rate_limit import (
        _agriculture_limiter,
        _auth_limiter,
        async_close_rate_limit_client,
        async_enforce_rate_limit,
        get_rate_limit_status,
        reset_rate_limit_state,
    )

    reset_rate_limit_state()
    _agriculture_limiter.reset()
    _auth_limiter.reset()

    prod_settings = Settings(
        _env_file=None,
        environment="production",
        agriculture_rate_limit_per_minute=2,
        redis_rest_url="https://secret-b2.example.test",
        redis_rest_token="secret-b2-token",
        rate_limit_fail_closed_in_production=True,
    )
    fake_req = SimpleNamespace(
        state=SimpleNamespace(user_id="b2-prod-user"),
        headers={},
        client=SimpleNamespace(host="127.0.0.1"),
    )

    def _timeout_handler(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("simulated timeout")

    def _error_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="server error")

    def _bad_json_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"bad": True})

    try:
        for handler in (_timeout_handler, _error_handler, _bad_json_handler):
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
                with pytest.raises(HTTPException) as exc_info:
                    await async_enforce_rate_limit(
                        fake_req,
                        prod_settings,
                        scope="agriculture",
                        async_client=mock_client,
                    )
            assert exc_info.value.status_code == 503
            assert "secret-b2-token" not in str(exc_info.value.detail)
            assert "secret-b2.example.test" not in str(exc_info.value.detail)
            st = get_rate_limit_status(prod_settings)
            assert st["state"] == "degraded after Redis failure"
            assert st["distributed"] is False
            assert "secret-b2-token" not in str(st)
        assert len(_agriculture_limiter._buckets) == 0

        # Dev fallback still enforces local limit on Redis outage
        dev_settings = Settings(
            _env_file=None,
            environment="test",
            agriculture_rate_limit_per_minute=1,
            redis_rest_url="https://secret-b2.example.test",
            redis_rest_token="secret-b2-token",
        )
        async with httpx.AsyncClient(transport=httpx.MockTransport(_error_handler)) as mock_client:
            await async_enforce_rate_limit(fake_req, dev_settings, scope="agriculture", async_client=mock_client)
            with pytest.raises(HTTPException) as fb_exc:
                await async_enforce_rate_limit(fake_req, dev_settings, scope="agriculture", async_client=mock_client)
        assert fb_exc.value.status_code == 429

        # Router-level rate_limit_dependency uses async shared client path
        auth_settings = Settings(
            _env_file=None,
            environment="test",
            auth_rate_limit_per_minute=1,
            redis_rest_url="https://secret-b2.example.test",
            redis_rest_token="secret-b2-token",
        )
        test_app = create_app()
        test_app.dependency_overrides[get_settings] = lambda: auth_settings
        calls = 0

        def _router_handler(_: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return httpx.Response(200, json={"result": [1, 0] if calls == 1 else [0, 19]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(_router_handler)) as shared_mock:
            with patch("app.security.rate_limit.get_shared_async_client", return_value=shared_mock):
                async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as api_client:
                    r1 = await api_client.get("/api/v1/auth/status")
                    r2 = await api_client.get("/api/v1/auth/status")
        assert r1.status_code == 200
        assert r2.status_code == 429
        assert r2.headers["retry-after"] == "19"
        assert calls == 2
    finally:
        await async_close_rate_limit_client()
        reset_rate_limit_state()
        _agriculture_limiter.reset()
        _auth_limiter.reset()


def test_b22_sliding_window_eviction_and_noop_state_update() -> None:
    import time
    from app.security import rate_limit

    limiter = rate_limit.SlidingWindowRateLimiter(max_requests=2, window_seconds=0.05)
    assert limiter.check("stale-user") == (True, 0)
    assert "stale-user" in limiter._buckets
    time.sleep(0.08)
    assert limiter.check("fresh-user") == (True, 0)
    assert "stale-user" not in limiter._buckets
    assert "fresh-user" in limiter._buckets

    rate_limit.reset_rate_limit_state()
    rate_limit._set_redis_state("configured and operational", verified=True, error=None)
    # Repeat identical update — state remains intact
    rate_limit._set_redis_state("configured and operational", verified=True, error=None)
    assert rate_limit._redis_backend_state == "configured and operational"
    assert rate_limit._redis_verified_operational is True
    assert rate_limit._redis_last_error is None
    rate_limit.reset_rate_limit_state()


async def test_b23_code_execute_generic_503_and_status_diagnostics() -> None:
    from datetime import datetime, timedelta, timezone
    import jwt
    from app.api.code import get_sandbox_client
    from app.config import get_settings
    from app.services.code_sandbox.client import SandboxClient, SandboxNotConfiguredError

    secret = "b23-test-secret-key-at-least-32-bytes!!!"
    token = jwt.encode(
        {
            "sub": str(uuid4()),
            "aud": "authenticated",
            "iss": "https://example-project.supabase.co/auth/v1",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=10),
        },
        secret,
        algorithm="HS256",
    )
    missing_token_settings = Settings(
        _env_file=None,
        environment="test",
        supabase_url="https://example-project.supabase.co",
        supabase_jwt_secret=secret,
        supabase_jwt_audience="authenticated",
        sandbox_service_url="http://sandbox.internal:8080",
        sandbox_auth_token="",
    )
    test_app = create_app()
    test_app.dependency_overrides[get_settings] = lambda: missing_token_settings

    async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
        st = await client.get("/api/v1/code/status")
        assert st.status_code == 200
        assert st.json()["configured"] is False
        assert "SANDBOX_AUTH_TOKEN" in st.json()["missing_env_vars"]
        assert "SANDBOX_SERVICE_URL" not in st.json()["missing_env_vars"]

        exec_resp = await client.post(
            "/api/v1/code/execute",
            headers={"Authorization": f"Bearer {token}"},
            json={"language": "python", "code": "print(1)"},
        )
        assert exec_resp.status_code == 503
        assert exec_resp.json()["error"]["message"] == "Code sandbox service is not configured."

        class _RaisesNotConfigured(SandboxClient):
            def is_configured(self) -> bool:
                return True

            async def execute(self, *, language, code, timeout_seconds=None):
                raise SandboxNotConfiguredError("Set SANDBOX_SERVICE_URL in backend/.env.")

        test_app.dependency_overrides[get_sandbox_client] = lambda: _RaisesNotConfigured(missing_token_settings)
        exec_resp2 = await client.post(
            "/api/v1/code/execute",
            headers={"Authorization": f"Bearer {token}"},
            json={"language": "python", "code": "print(1)"},
        )
        assert exec_resp2.status_code == 503
        assert exec_resp2.json()["error"]["message"] == "Code sandbox service is not configured."
