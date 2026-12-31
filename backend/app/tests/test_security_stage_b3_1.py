"""Focused security tests for SarvaAI P1.4.6 Stage B3-1 (B3-1A, B3-1B, B3-1C)."""

from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric import ec, rsa
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient, MockTransport, Request as HttpxRequest, Response as HttpxResponse
import jwt
import pytest
from starlette.requests import Request

from app.config import Settings, get_settings
from app.main import create_app
from app.security import rate_limit
from app.security.audit import record_audit_event
from app.security.client_ip import extract_client_ip, parse_trusted_proxy_cidrs
from app.security.supabase_auth import SupabaseJWTVerifier, get_jwt_verifier

TEST_SECRET = "b31-test-hs256-secret-value-at-least-32-bytes!!"
PROJECT_URL = "https://example-project.supabase.co"


def _make_request(
    *,
    peer_host: str | None = "198.51.100.10",
    forwarded_for: str | None = None,
    user_id: str | None = None,
) -> Request:
    headers: list[tuple[bytes, bytes]] = []
    if forwarded_for is not None:
        headers.append((b"x-forwarded-for", forwarded_for.encode("latin-1")))
    scope: dict = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/test",
        "headers": headers,
        "client": (peer_host, 12345) if peer_host is not None else None,
    }
    req = Request(scope)
    if user_id is not None:
        req.state.user_id = user_id
    return req


def _hs256_token(sub: str, *, issuer: str = f"{PROJECT_URL}/auth/v1") -> str:
    return jwt.encode(
        {
            "sub": sub,
            "aud": "authenticated",
            "iss": issuer,
            "role": "authenticated",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=15),
        },
        TEST_SECRET,
        algorithm="HS256",
    )


def _reset_all_limiters() -> None:
    rate_limit.reset_rate_limit_state()
    rate_limit._global_limiter.reset()
    rate_limit._auth_limiter.reset()
    rate_limit._expensive_limiter.reset()
    rate_limit._agriculture_limiter.reset()


@pytest.fixture(autouse=True)
def _cleanup_b31():
    _reset_all_limiters()
    yield
    _reset_all_limiters()


# ---------------------------------------------------------------------------
# B3-1A — Production Supabase URL, auth config, RS256/ES256 iss & cache key
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "http://example-project.supabase.co",
        "ftp://example-project.supabase.co",
        "https://",
        "https://user:pass@example-project.supabase.co",
        "https://example-project.supabase.co?foo=bar",
        "https://example-project.supabase.co#frag",
        "https://example-project.supabase.co/extra/path",
        "https://example-project.supabase.co bad",
    ],
)
def test_b31a_prod_rejects_malformed_or_non_https_supabase_url(bad_url: str) -> None:
    settings = Settings(
        _env_file=None,
        environment="production",
        cors_origins="https://app.sarvaai.example",
        supabase_url=bad_url,
        supabase_jwt_secret=TEST_SECRET,
    )
    with patch("app.main.get_settings", return_value=settings):
        with pytest.raises(ValueError, match="SUPABASE_URL"):
            create_app()


def test_b31a_prod_accepts_custom_https_domain_and_rejects_incomplete_auth() -> None:
    custom = Settings(
        _env_file=None,
        environment="production",
        cors_origins="https://app.sarvaai.example",
        supabase_url="https://auth.sarvaai.example/",
        supabase_jwt_secret=TEST_SECRET,
        database_url="postgresql+asyncpg://test_user:Synthetic-Prod-Pass-1!@db.sarvaai.example:5432/sarvaai",
        database_sync_url="postgresql+psycopg://test_user:Synthetic-Prod-Pass-1!@db.sarvaai.example:5432/sarvaai",
    )
    with patch("app.main.get_settings", return_value=custom):
        app = create_app()
        assert app is not None

    with patch.object(
        Settings,
        "supabase_auth_configured",
        new_callable=lambda: property(lambda self: False),
    ):
        incomplete = Settings(
            _env_file=None,
            environment="production",
            cors_origins="https://app.sarvaai.example",
            supabase_url="https://auth.sarvaai.example",
            database_url="postgresql+asyncpg://test_user:Synthetic-Prod-Pass-1!@db.sarvaai.example:5432/sarvaai",
            database_sync_url="postgresql+psycopg://test_user:Synthetic-Prod-Pass-1!@db.sarvaai.example:5432/sarvaai",
        )
        with patch("app.main.get_settings", return_value=incomplete):
            with pytest.raises(ValueError, match="authentication verification"):
                create_app()


@pytest.mark.parametrize("alg", ["ES256", "RS256"])
def test_b31a_asymmetric_requires_and_validates_issuer(alg: str) -> None:
    if alg == "ES256":
        priv = ec.generate_private_key(ec.SECP256R1())
    else:
        priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub = priv.public_key()
    uid = str(uuid4())
    expected_iss = f"{PROJECT_URL}/auth/v1"

    missing_iss = jwt.encode(
        {
            "sub": uid,
            "aud": "authenticated",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=10),
        },
        priv,
        algorithm=alg,
        headers={"kid": "k1"},
    )
    wrong_iss = jwt.encode(
        {
            "sub": uid,
            "aud": "authenticated",
            "iss": "https://other.supabase.co/auth/v1",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=10),
        },
        priv,
        algorithm=alg,
        headers={"kid": "k1"},
    )
    valid_iss = jwt.encode(
        {
            "sub": uid,
            "aud": "authenticated",
            "iss": expected_iss,
            "exp": datetime.now(timezone.utc) + timedelta(minutes=10),
        },
        priv,
        algorithm=alg,
        headers={"kid": "k1"},
    )

    settings = Settings(
        _env_file=None,
        environment="test",
        supabase_url=PROJECT_URL,
        supabase_jwt_secret="",
    )
    verifier = SupabaseJWTVerifier(settings)
    with patch.object(verifier._jwks_client, "get_signing_key_from_jwt", return_value=SimpleNamespace(key=pub)):
        assert str(verifier.verify(valid_iss).id) == uid
        for bad in (missing_iss, wrong_iss):
            with pytest.raises(HTTPException) as exc_info:
                verifier.verify(bad)
            assert exc_info.value.status_code == 401


def test_b31a_verifier_cache_invalidates_when_supabase_url_changes() -> None:
    priv = ec.generate_private_key(ec.SECP256R1())
    pub = priv.public_key()
    explicit_jwks = "https://shared-jwks.example.test/.well-known/jwks.json"
    s1 = Settings(
        _env_file=None,
        environment="test",
        supabase_url="https://project-a.supabase.co",
        supabase_jwks_url=explicit_jwks,
        supabase_jwt_secret="",
    )
    s2 = Settings(
        _env_file=None,
        environment="test",
        supabase_url="https://project-b.supabase.co/",
        supabase_jwks_url=explicit_jwks,
        supabase_jwt_secret="",
    )
    v1 = get_jwt_verifier(s1)
    v2 = get_jwt_verifier(s2)
    assert v1 is not v2

    tok_a = jwt.encode(
        {
            "sub": str(uuid4()),
            "aud": "authenticated",
            "iss": "https://project-a.supabase.co/auth/v1",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=10),
        },
        priv,
        algorithm="ES256",
        headers={"kid": "k1"},
    )
    with patch.object(v2._jwks_client, "get_signing_key_from_jwt", return_value=SimpleNamespace(key=pub)):
        with pytest.raises(HTTPException) as exc_info:
            v2.verify(tok_a)
        assert exc_info.value.status_code == 401


# ---------------------------------------------------------------------------
# B3-1B — Two-layer rate limiting (pre-auth IP + post-auth user) & ordering
# ---------------------------------------------------------------------------


def test_b31b_expensive_rate_limit_setting_validation() -> None:
    default_s = Settings(_env_file=None)
    assert default_s.expensive_rate_limit_per_minute == 20
    assert Settings(_env_file=None, expensive_rate_limit_per_minute=1).expensive_rate_limit_per_minute == 1
    assert Settings(_env_file=None, expensive_rate_limit_per_minute=1000).expensive_rate_limit_per_minute == 1000
    with pytest.raises(ValueError):
        Settings(_env_file=None, expensive_rate_limit_per_minute=0)
    with pytest.raises(ValueError):
        Settings(_env_file=None, expensive_rate_limit_per_minute=1001)


async def test_b31b_invalid_jwt_flood_blocked_before_verifier_runs() -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        supabase_url=PROJECT_URL,
        supabase_jwt_secret=TEST_SECRET,
        rate_limit_per_minute=2,
        expensive_rate_limit_per_minute=10,
    )
    test_app = create_app()
    test_app.dependency_overrides[get_settings] = lambda: settings

    verify_calls = 0

    def _counting_verify(self, token: str):
        nonlocal verify_calls
        verify_calls += 1
        raise HTTPException(status_code=401, detail="Invalid token")

    with patch.object(SupabaseJWTVerifier, "verify", _counting_verify):
        async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
            r1 = await client.post("/api/v1/chat", json={"message": "hi"}, headers={"Authorization": "Bearer bad1"})
            r2 = await client.post("/api/v1/chat", json={"message": "hi"}, headers={"Authorization": "Bearer bad2"})
            r3 = await client.post("/api/v1/chat", json={"message": "hi"}, headers={"Authorization": "Bearer bad3"})

    assert r1.status_code == 401
    assert r2.status_code == 401
    assert r3.status_code == 429
    assert "retry-after" in r3.headers
    assert verify_calls == 2  # 3rd request blocked BEFORE JWT verification!


async def test_b31b_independent_ip_and_user_quotas_and_redis_key_separation() -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        supabase_url=PROJECT_URL,
        supabase_jwt_secret=TEST_SECRET,
        trust_proxy_headers=True,
        trusted_proxy_cidrs="127.0.0.1/32",
        rate_limit_per_minute=10,
        expensive_rate_limit_per_minute=2,
        redis_rest_url="https://mock-redis.example.test",
        redis_rest_token="mock-b31-token",
    )
    test_app = create_app()
    test_app.dependency_overrides[get_settings] = lambda: settings

    counts: dict[str, int] = {}
    recorded_keys: list[str] = []

    def _redis_handler(req: HttpxRequest) -> HttpxResponse:
        payload = json.loads(req.content.decode("utf-8"))
        redis_key = payload[3]
        max_req = int(payload[5])
        recorded_keys.append(redis_key)
        counts[redis_key] = counts.get(redis_key, 0) + 1
        if counts[redis_key] > max_req:
            return HttpxResponse(200, json={"result": [0, 30]})
        return HttpxResponse(200, json={"result": [1, 0]})

    uid_a = str(uuid4())
    uid_b = str(uuid4())
    tok_a = _hs256_token(uid_a)
    tok_b = _hs256_token(uid_b)

    async with AsyncClient(transport=MockTransport(_redis_handler)) as mock_redis:
        with patch("app.security.rate_limit.get_shared_async_client", return_value=mock_redis):
            async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
                # Same user rotating across 2 different client IPs shares ONE user quota (limit=2)
                a1 = await client.post(
                    "/api/v1/code/validate",
                    json={"language": "python", "code": "x = 1"},
                    headers={"Authorization": f"Bearer {tok_a}", "X-Forwarded-For": "198.51.100.1"},
                )
                assert a1.status_code == 200
                # Use expensive endpoint (/code/execute with empty sandbox -> 503 after RL passes)
                e1 = await client.post(
                    "/api/v1/code/execute",
                    json={"language": "python", "code": "x = 1"},
                    headers={"Authorization": f"Bearer {tok_a}", "X-Forwarded-For": "198.51.100.2"},
                )
                e2 = await client.post(
                    "/api/v1/code/execute",
                    json={"language": "python", "code": "x = 1"},
                    headers={"Authorization": f"Bearer {tok_a}", "X-Forwarded-For": "198.51.100.3"},
                )
                e3 = await client.post(
                    "/api/v1/code/execute",
                    json={"language": "python", "code": "x = 1"},
                    headers={"Authorization": f"Bearer {tok_a}", "X-Forwarded-For": "198.51.100.4"},
                )
                # User B behind the EXACT same IP as blocked User A has independent user quota!
                b1 = await client.post(
                    "/api/v1/code/execute",
                    json={"language": "python", "code": "x = 1"},
                    headers={"Authorization": f"Bearer {tok_b}", "X-Forwarded-For": "198.51.100.4"},
                )

    assert e1.status_code == 503  # sandbox unconfigured, RL passed
    assert e2.status_code == 503  # sandbox unconfigured, RL passed
    assert e3.status_code == 429  # blocked by User A's expensive quota across IPs!
    assert e3.headers["retry-after"] == "30"
    assert b1.status_code == 503  # User B unaffected by User A's 429!

    # Verify ordering & separation: Layer 1 IP runs before Layer 2 user on each call
    assert f"sarvaai:rl:api:ip:198.51.100.1" in recorded_keys
    assert f"sarvaai:rl:api:user:{uid_a}" in recorded_keys
    assert f"sarvaai:rl:expensive:user:{uid_a}" in recorded_keys
    assert f"sarvaai:rl:expensive:user:{uid_b}" in recorded_keys
    # Check exact order on the last User B request: IP before user
    idx_ip = max(i for i, k in enumerate(recorded_keys) if k == "sarvaai:rl:api:ip:198.51.100.4")
    idx_usr = max(i for i, k in enumerate(recorded_keys) if k == f"sarvaai:rl:expensive:user:{uid_b}")
    assert idx_ip < idx_usr


async def test_b31b_agriculture_keeps_single_ip_and_single_user_check() -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        supabase_url=PROJECT_URL,
        supabase_jwt_secret=TEST_SECRET,
        redis_rest_url="https://mock-redis.example.test",
        redis_rest_token="mock-b31-token",
    )
    test_app = create_app()
    test_app.dependency_overrides[get_settings] = lambda: settings

    recorded_keys: list[str] = []

    def _redis_handler(req: HttpxRequest) -> HttpxResponse:
        payload = json.loads(req.content.decode("utf-8"))
        recorded_keys.append(payload[3])
        return HttpxResponse(200, json={"result": [1, 0]})

    uid = str(uuid4())
    tok = _hs256_token(uid)
    async with AsyncClient(transport=MockTransport(_redis_handler)) as mock_redis:
        with patch("app.security.rate_limit.get_shared_async_client", return_value=mock_redis):
            async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
                # Whitespace-padded short question passes Pydantic min_length and hits handler's post-auth check
                resp = await client.post(
                    "/api/v1/agriculture/ask",
                    json={"question": "  hi  ", "language": "en"},
                    headers={"Authorization": f"Bearer {tok}"},
                )
    assert resp.status_code == 422
    assert recorded_keys == [
        "sarvaai:rl:api:ip:127.0.0.1",
        f"sarvaai:rl:agriculture:user:{uid}",
    ]


async def test_b31b_dedup_applies_only_to_user_scope_never_ip() -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        rate_limit_per_minute=1,
        expensive_rate_limit_per_minute=1,
    )
    req = _make_request(peer_host="198.51.100.77", user_id=str(uuid4()))

    # Repeated user-level check for SAME scope on SAME request is deduplicated (does NOT self-429)
    await rate_limit.async_enforce_rate_limit(req, settings, scope="expensive", key_mode="user")
    await rate_limit.async_enforce_rate_limit(req, settings, scope="expensive", key_mode="user")

    # IP-level checks are NEVER suppressed by deduplication — 2nd check MUST hit 429!
    await rate_limit.async_enforce_rate_limit(req, settings, scope="api", key_mode="ip")
    with pytest.raises(HTTPException) as exc_info:
        await rate_limit.async_enforce_rate_limit(req, settings, scope="api", key_mode="ip")
    assert exc_info.value.status_code == 429

    # Calling user mode without user_id must fail loudly rather than falling back to IP
    unauth_req = _make_request(peer_host="198.51.100.77", user_id=None)
    with pytest.raises(RuntimeError, match="user_id"):
        await rate_limit.async_enforce_rate_limit(unauth_req, settings, scope="api", key_mode="user")


async def test_b31b_prod_redis_outage_fails_closed_on_both_layers() -> None:
    prod_settings = Settings(
        _env_file=None,
        environment="production",
        cors_origins="https://app.sarvaai.example",
        supabase_url=PROJECT_URL,
        supabase_jwt_secret=TEST_SECRET,
        redis_rest_url="https://mock-redis.example.test",
        redis_rest_token="mock-b31-token",
        rate_limit_fail_closed_in_production=True,
    )
    req = _make_request(peer_host="198.51.100.9", user_id=str(uuid4()))

    def _err(_: HttpxRequest) -> HttpxResponse:
        return HttpxResponse(500, text="down")

    async with AsyncClient(transport=MockTransport(_err)) as mock_redis:
        for mode, scope in (("ip", "api"), ("user", "expensive")):
            with pytest.raises(HTTPException) as exc_info:
                await rate_limit.async_enforce_rate_limit(
                    req,
                    prod_settings,
                    scope=scope,
                    key_mode=mode,
                    async_client=mock_redis,
                )
            assert exc_info.value.status_code == 503
    assert len(rate_limit._global_limiter._buckets) == 0
    assert len(rate_limit._expensive_limiter._buckets) == 0


# ---------------------------------------------------------------------------
# B3-1C — Trusted proxy CIDR validation, right-to-left parsing & parity
# ---------------------------------------------------------------------------


def test_b31c_trusted_proxy_cidr_validation_and_defaults() -> None:
    s = Settings(_env_file=None)
    assert s.trust_proxy_headers is False
    assert s.trusted_proxy_cidrs == ""
    with pytest.raises(ValueError):
        Settings(_env_file=None, trusted_proxy_cidrs="not-a-cidr")
    assert len(parse_trusted_proxy_cidrs("203.0.113.10/32, 2001:db8::1/128")) == 2


async def test_b31c_client_ip_extraction_and_audit_parity() -> None:
    # 1. Default off -> ignore X-Forwarded-For
    req = _make_request(peer_host="198.51.100.1", forwarded_for="203.0.113.5")
    assert extract_client_ip(req) == "198.51.100.1"

    # 2. trust_proxy_headers=True with EMPTY CIDRs -> STILL ignore X-Forwarded-For
    assert extract_client_ip(req, trust_proxy_headers=True, trusted_proxy_cidrs="") == "198.51.100.1"

    # 3. Untrusted peer cannot spoof X-Forwarded-For even when CIDRs configured
    assert (
        extract_client_ip(
            req,
            trust_proxy_headers=True,
            trusted_proxy_cidrs="203.0.113.10/32",
        )
        == "198.51.100.1"
    )

    # 4. Trusted proxy chain right-to-left + spoofed leftmost entry ignored
    chain_req = _make_request(
        peer_host="203.0.113.11",
        forwarded_for="192.0.2.99, 198.51.100.42, 203.0.113.10",
    )
    resolved = extract_client_ip(
        chain_req,
        trust_proxy_headers=True,
        trusted_proxy_cidrs="203.0.113.10/32, 203.0.113.11/32",
    )
    assert resolved == "198.51.100.42"

    # 5. Malformed hop stops parsing safely without leaking arbitrary text
    malformed_req = _make_request(
        peer_host="203.0.113.10",
        forwarded_for="198.51.100.42, not-an-ip",
    )
    assert (
        extract_client_ip(
            malformed_req,
            trust_proxy_headers=True,
            trusted_proxy_cidrs="203.0.113.10/32",
        )
        == "203.0.113.10"
    )

    # 6. IPv6 normalization & CIDR match
    v6_req = _make_request(
        peer_host="2001:0db8:0000:0000::1",
        forwarded_for="2001:0db8:0000:0000::abcd",
    )
    assert (
        extract_client_ip(
            v6_req,
            trust_proxy_headers=True,
            trusted_proxy_cidrs="2001:db8::1/128",
        )
        == "2001:db8::abcd"
    )

    # 7. Audit logging and rate limiting resolve the EXACT same IP
    added: list = []
    mock_db = AsyncMock()
    mock_db.add = MagicMock(side_effect=added.append)
    await record_audit_event(
        mock_db,
        user_id=uuid4(),
        action="test.action",
        resource_type="test",
        request=chain_req,
        trust_proxy_headers=True,
        trusted_proxy_cidrs="203.0.113.10/32, 203.0.113.11/32",
    )
    rl_key = rate_limit._client_key(
        chain_req,
        "api",
        trust_proxy_headers=True,
        trusted_proxy_cidrs="203.0.113.10/32, 203.0.113.11/32",
        key_mode="ip",
    )
    assert added[0].ip_address == "198.51.100.42"
    assert rl_key == "api:ip:198.51.100.42"
