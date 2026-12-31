"""SarvaAI P1.4.4 — Security & integration contract validation tests.

NOTE: These are deterministic offline tests using mocked/in-process Redis REST and JWT
keys. They do NOT replace live Upstash Redis, live Supabase test-account auth, or live
authenticated browser E2E testing.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException
import httpx
from httpx import AsyncClient
import jwt
import pytest

from app.config import Settings, get_settings
from app.database import get_db
from app.main import app
from app.security.rate_limit import (
    UpstashRestRateLimiter,
    _agriculture_limiter,
    _auth_limiter,
    _global_limiter,
    enforce_rate_limit,
    get_rate_limit_status,
    reset_rate_limit_state,
)
from app.security.supabase_auth import SupabaseJWTVerifier

TEST_JWT_SECRET = "p144-test-only-hs256-secret-minimum-32-bytes!"


class _InMemoryRedisRestMock:
    """Thread-safe simulator matching _ATOMIC_FIXED_WINDOW_LUA semantics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._clock = 1000.0
        self._store: dict[str, tuple[int, float]] = {}

    def advance(self, seconds: float) -> None:
        with self._lock:
            self._clock += seconds

    def post(self, _url: str, *, headers=None, json=None):
        assert headers and headers.get("Authorization", "").startswith("Bearer ")
        assert isinstance(json, list) and json[0] == "EVAL"
        key = str(json[3])
        window_s = int(json[4])
        limit = int(json[5])
        with self._lock:
            count, expires_at = self._store.get(key, (0, 0.0))
            if self._clock >= expires_at:
                count = 0
                expires_at = self._clock + window_s
            count += 1
            self._store[key] = (count, expires_at)
            ttl = max(1, int(expires_at - self._clock))
            if count > limit:
                return httpx.Response(200, json={"result": [0, ttl]})
            return httpx.Response(200, json={"result": [1, 0]})


@pytest.fixture(autouse=True)
def _clean_state():
    _global_limiter.reset()
    _auth_limiter.reset()
    _agriculture_limiter.reset()
    reset_rate_limit_state()
    yield
    app.dependency_overrides.clear()
    _global_limiter.reset()
    _auth_limiter.reset()
    _agriculture_limiter.reset()
    reset_rate_limit_state()


def _agri_settings(**overrides) -> Settings:
    defaults = {
        "_env_file": None,
        "environment": "test",
        "supabase_url": "https://example-project.supabase.co",
        "supabase_anon_key": "public-anon-placeholder",
        "supabase_jwt_secret": TEST_JWT_SECRET,
        "supabase_jwt_audience": "authenticated",
        "rate_limit_per_minute": 100,
        "auth_rate_limit_per_minute": 100,
        "agriculture_rate_limit_per_minute": 10,
        "trust_proxy_headers": False,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _mint_hs256(
    *,
    sub: str | None = None,
    aud: str = "authenticated",
    expires_delta: timedelta = timedelta(minutes=15),
    secret: str = TEST_JWT_SECRET,
) -> str:
    return jwt.encode(
        {
            "sub": sub or str(uuid4()),
            "aud": aud,
            "iss": "https://example-project.supabase.co/auth/v1",
            "role": "authenticated",
            "exp": datetime.now(timezone.utc) + expires_delta,
            "email": "tester@example.com",
        },
        secret,
        algorithm="HS256",
    )


def test_p144_redis_fixed_window_concurrency_and_expiry() -> None:
    sim = _InMemoryRedisRestMock()
    limiter = UpstashRestRateLimiter(
        "https://mock-redis.example.test",
        "mock-secret-token",
        window_seconds=10,
    )

    with patch("httpx.Client.post", side_effect=sim.post):
        # 12 concurrent requests against limit=3 -> EXACTLY 3 allowed, 9 blocked!
        with ThreadPoolExecutor(max_workers=12) as pool:
            outcomes = list(pool.map(lambda _: limiter.check("concurrent-key", max_requests=3), range(12)))
        allowed = [ok for ok, _ in outcomes if ok]
        blocked = [retry for ok, retry in outcomes if not ok]
        assert len(allowed) == 3
        assert len(blocked) == 9
        assert all(r >= 1 for r in blocked)

        # Still blocked before window expires
        ok_before, retry_before = limiter.check("concurrent-key", max_requests=3)
        assert not ok_before and retry_before >= 1

        # Advance past fixed window -> resets cleanly!
        sim.advance(10.1)
        ok_after, retry_after = limiter.check("concurrent-key", max_requests=3)
        assert ok_after and retry_after == 0


def test_p144_production_fail_closed_no_silent_in_memory_fallback() -> None:
    # 1. Production with Redis configured + timeout/unavailable -> HTTP 503 and local limiter UNTOUCHED.
    prod_redis = Settings(
        _env_file=None,
        environment="production",
        agriculture_rate_limit_per_minute=5,
        redis_rest_url="https://mock-redis.example.test",
        redis_rest_token="mock-secret-token",
        rate_limit_fail_closed_in_production=True,
    )
    fake_req = SimpleNamespace(
        state=SimpleNamespace(user_id="prod-user-1"),
        headers={},
        client=SimpleNamespace(host="127.0.0.1"),
    )

    for exc in (
        httpx.ReadTimeout("timed out"),
        httpx.ConnectError("unreachable"),
    ):
        with patch("httpx.Client.post", side_effect=exc):
            with pytest.raises(HTTPException) as err:
                enforce_rate_limit(fake_req, prod_redis, scope="agriculture")
        assert err.value.status_code == 503
        st = get_rate_limit_status(prod_redis)
        assert st["state"] == "degraded after Redis failure"
        assert st["mode"] == "fail-closed (503)"
        assert st["distributed"] is False
        assert "mock-secret-token" not in str(st)
    # Local limiter must NOT have recorded any request in fail-closed mode.
    assert len(_agriculture_limiter._buckets) == 0

    # 2. Production with Redis UNCONFIGURED -> ALSO fail closed with HTTP 503 (never silently local!).
    prod_unconf = Settings(
        _env_file=None,
        environment="production",
        agriculture_rate_limit_per_minute=5,
        rate_limit_fail_closed_in_production=True,
    )
    with pytest.raises(HTTPException) as unconf_err:
        enforce_rate_limit(fake_req, prod_unconf, scope="agriculture")
    assert unconf_err.value.status_code == 503
    assert len(_agriculture_limiter._buckets) == 0
    st_unconf = get_rate_limit_status(prod_unconf)
    assert st_unconf["state"] == "unconfigured"
    assert st_unconf["mode"] == "fail-closed (503)"
    assert st_unconf["distributed"] is False


def test_p144_es256_jwks_verification_matches_supabase_alg() -> None:
    private_key = ec.generate_private_key(ec.SECP256R1())
    public_key = private_key.public_key()
    uid = uuid4()
    issuer = "https://example-project.supabase.co/auth/v1"
    valid_token = jwt.encode(
        {
            "sub": str(uid),
            "aud": "authenticated",
            "iss": issuer,
            "role": "authenticated",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=10),
        },
        private_key,
        algorithm="ES256",
        headers={"kid": "test-es256-kid"},
    )
    expired_token = jwt.encode(
        {
            "sub": str(uid),
            "aud": "authenticated",
            "iss": issuer,
            "role": "authenticated",
            "exp": datetime.now(timezone.utc) - timedelta(minutes=1),
        },
        private_key,
        algorithm="ES256",
        headers={"kid": "test-es256-kid"},
    )
    settings = _agri_settings(supabase_jwt_secret="")
    verifier = SupabaseJWTVerifier(settings)
    fake_jwk = SimpleNamespace(key=public_key)
    with patch.object(verifier._jwks_client, "get_signing_key_from_jwt", return_value=fake_jwk):
        user = verifier.verify(valid_token)
        assert user.id == uid
        assert user.role == "authenticated"
        with pytest.raises(HTTPException) as exp_err:
            verifier.verify(expired_token)
        assert exp_err.value.status_code == 401


async def test_p144_agriculture_auth_and_identity_spoofing_blocked(async_client: AsyncClient) -> None:
    app.dependency_overrides[get_settings] = lambda: _agri_settings()

    # Missing, malformed, expired, wrong-aud, wrong-sig, alg=none -> 401
    bad_headers = [
        {},
        {"Authorization": "Bearer not-a-jwt"},
        {"Authorization": f"Bearer {_mint_hs256(expires_delta=timedelta(minutes=-5))}"},
        {"Authorization": f"Bearer {_mint_hs256(aud='anon')}"},
        {"Authorization": f"Bearer {_mint_hs256(secret='wrong-secret-value-at-least-32-bytes!!')}"},
        {
            "Authorization": "Bearer "
            + jwt.encode(
                {"sub": str(uuid4()), "aud": "authenticated", "exp": datetime.now(timezone.utc) + timedelta(minutes=5)},
                key=None,
                algorithm="none",
            )
        },
    ]
    for hdrs in bad_headers:
        resp = await async_client.post(
            "/api/v1/agriculture/ask",
            json={"question": "What helps monitor paddy flowering?", "language": "en"},
            headers=hdrs,
        )
        assert resp.status_code == 401

    # Attempted user_id / sub spoofing in request body -> 422 (extra="forbid")
    token = _mint_hs256()
    for spoof_field in ("user_id", "sub", "owner_id"):
        resp = await async_client.post(
            "/api/v1/agriculture/ask",
            json={
                "question": "What helps monitor paddy flowering?",
                "language": "en",
                spoof_field: str(uuid4()),
            },
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 422

    # Rate-limit key cannot be bypassed via spoofed X-Forwarded-For when trust_proxy_headers=False
    app.dependency_overrides[get_settings] = lambda: _agri_settings(
        agriculture_rate_limit_per_minute=2,
        trust_proxy_headers=False,
    )
    uid = str(uuid4())
    user_token = _mint_hs256(sub=uid)
    for fake_ip in ("1.1.1.1", "2.2.2.2"):
        r = await async_client.post(
            "/api/v1/agriculture/ask",
            json={"question": "What helps monitor paddy?", "language": "en"},
            headers={"Authorization": f"Bearer {user_token}", "X-Forwarded-For": fake_ip},
        )
        assert r.status_code == 200
    r_blocked = await async_client.post(
        "/api/v1/agriculture/ask",
        json={"question": "What helps monitor paddy?", "language": "en"},
        headers={"Authorization": f"Bearer {user_token}", "X-Forwarded-For": "3.3.3.3"},
    )
    assert r_blocked.status_code == 429


async def test_p144_cross_user_conversation_isolation(async_client: AsyncClient) -> None:
    app.dependency_overrides[get_settings] = lambda: _agri_settings()
    user_a = uuid4()
    other_conv_id = uuid4()
    token_a = _mint_hs256(sub=str(user_a))

    empty_result = MagicMock()
    empty_result.scalar_one_or_none.return_value = None
    mock_db = AsyncMock()
    mock_db.execute = AsyncMock(return_value=empty_result)

    async def _override_db():
        yield mock_db

    app.dependency_overrides[get_db] = _override_db

    # Requesting another user's conversation ID with User A's JWT must return 404.
    resp = await async_client.get(
        f"/api/v1/conversations/{other_conv_id}",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert resp.status_code == 404
    # Confirm query filtered by verified JWT user_id AND requested conversation_id.
    stmt = mock_db.execute.call_args.args[0]
    compiled = str(stmt)
    assert "conversations.user_id" in compiled
    assert "conversations.id" in compiled
