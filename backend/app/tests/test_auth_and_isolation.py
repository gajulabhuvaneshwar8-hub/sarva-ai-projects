"""Phase 3 tests: Supabase JWT verification, fail-closed auth, rate limiting,
schema validation, Alembic migration integrity, and user data isolation."""

from datetime import datetime, timedelta, timezone
import importlib.util
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

from cryptography.hazmat.primitives.asymmetric import ec
import jwt
import pytest
from httpx import AsyncClient
from sqlalchemy.exc import IntegrityError

import app.models  # noqa: F401
from app.config import Settings, get_settings
from app.database import Base, get_db
from app.main import app
from app.models.entities import Conversation, UserProfile
from app.security.rate_limit import SlidingWindowRateLimiter, _auth_limiter, _global_limiter
from app.security.supabase_auth import AuthenticatedUser, SupabaseJWTVerifier, ensure_user_profile

TEST_JWT_SECRET = "test-only-hs256-secret-value-at-least-32-bytes!"


def _make_settings(**overrides) -> Settings:
    defaults = {
        "environment": "test",
        "supabase_url": "https://example-project.supabase.co",
        "supabase_anon_key": "public-anon-key-placeholder",
        "supabase_jwt_secret": TEST_JWT_SECRET,
        "supabase_jwt_audience": "authenticated",
        "rate_limit_per_minute": 100,
        "auth_rate_limit_per_minute": 100,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _mint_hs256_token(
    *,
    sub: str | None = None,
    email: str = "user@example.com",
    audience: str = "authenticated",
    expires_delta: timedelta = timedelta(minutes=30),
    secret: str = TEST_JWT_SECRET,
    extra_claims: dict | None = None,
) -> str:
    payload = {
        "sub": sub if sub is not None else str(uuid4()),
        "email": email,
        "aud": audience,
        "iss": "https://example-project.supabase.co/auth/v1",
        "role": "authenticated",
        "exp": datetime.now(timezone.utc) + expires_delta,
        "user_metadata": {"full_name": "SarvaAI Tester"},
    }
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, secret, algorithm="HS256")


@pytest.fixture(autouse=True)
def _reset_limiters_and_overrides():
    _global_limiter.reset()
    _auth_limiter.reset()
    yield
    app.dependency_overrides.clear()
    _global_limiter.reset()
    _auth_limiter.reset()


async def test_auth_status_endpoint_is_non_sensitive(async_client: AsyncClient) -> None:
    app.dependency_overrides[get_settings] = lambda: _make_settings()
    response = await async_client.get("/api/v1/auth/status")
    assert response.status_code == 200
    data = response.json()
    assert data == {
        "supabase_auth_configured": True,
        "jwt_secret_configured": True,
        "jwks_configured": True,
        "audience": "authenticated",
    }
    assert TEST_JWT_SECRET not in response.text


async def test_protected_routes_fail_closed_when_auth_unconfigured(
    async_client: AsyncClient,
) -> None:
    app.dependency_overrides[get_settings] = lambda: _make_settings(
        supabase_url="",
        supabase_anon_key="",
        supabase_jwt_secret="",
        supabase_jwks_url="",
    )
    for path in ["/api/v1/auth/me", "/api/v1/conversations", "/api/v1/documents", "/api/v1/saved-answers"]:
        resp = await async_client.get(path)
        assert resp.status_code == 503


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Basic abc123"},
        {"Authorization": "Bearer not-a-jwt"},
    ],
)
async def test_protected_routes_reject_missing_or_malformed_token(
    async_client: AsyncClient, headers: dict[str, str]
) -> None:
    app.dependency_overrides[get_settings] = lambda: _make_settings()
    resp = await async_client.get("/api/v1/conversations", headers=headers)
    assert resp.status_code == 401


async def test_jwt_rejects_expired_wrong_aud_bad_sig_and_non_uuid_sub(
    async_client: AsyncClient,
) -> None:
    app.dependency_overrides[get_settings] = lambda: _make_settings()

    expired = _mint_hs256_token(expires_delta=timedelta(minutes=-5))
    wrong_aud = _mint_hs256_token(audience="anon")
    bad_sig = _mint_hs256_token(secret="wrong-secret-key-value-32-bytes-minimum!")
    bad_sub = _mint_hs256_token(sub="not-a-uuid")
    alg_none = jwt.encode(
        {
            "sub": str(uuid4()),
            "aud": "authenticated",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=10),
        },
        key=None,
        algorithm="none",
    )

    for token in [expired, wrong_aud, bad_sig, bad_sub, alg_none]:
        resp = await async_client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 401


async def test_valid_jwt_returns_profile_and_rejects_forbidden_extra_fields(
    async_client: AsyncClient,
) -> None:
    user_id = uuid4()
    now = datetime.now(timezone.utc)
    fake_profile = UserProfile(
        id=user_id,
        email="alice@example.com",
        full_name="Alice",
        preferred_language="both",
        theme_mode="light",
        avatar_url=None,
        created_at=now,
        updated_at=now,
    )

    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = fake_profile
    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    app.dependency_overrides[get_settings] = lambda: _make_settings()

    async def _fake_db():
        yield mock_db

    app.dependency_overrides[get_db] = _fake_db
    token = _mint_hs256_token(sub=str(user_id), email="alice@example.com")

    me_resp = await async_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.json()["id"] == str(user_id)
    assert me_resp.json()["email"] == "alice@example.com"

    # Extra fields like id/role must be rejected by Pydantic (extra="forbid")
    bad_patch = await async_client.patch(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
        json={"full_name": "Alice", "role": "admin"},
    )
    assert bad_patch.status_code == 422


async def test_conversation_lookup_enforces_user_id_isolation(
    async_client: AsyncClient,
) -> None:
    user_a = uuid4()
    user_b = uuid4()
    conv_id = uuid4()
    now = datetime.now(timezone.utc)

    # Tiny owner-aware DB fake that inspects the compiled SQL parameters for user_id
    conv_owned_by_a = Conversation(
        id=conv_id,
        user_id=user_a,
        title="Private notes",
        domain="general",
        language_preference="both",
        is_archived=False,
        created_at=now,
        updated_at=now,
        messages=[],
    )

    class _OwnerCheckingDB:
        async def execute(self, statement):
            compiled = statement.compile()
            sql_text = str(compiled)
            assert "conversations.user_id" in sql_text
            params = compiled.params
            # Enforce exact match on both conversation id and owning user_id
            requested_users = [
                v for k, v in params.items() if "user_id" in k and isinstance(v, UUID)
            ]
            res = MagicMock()
            if conv_owned_by_a.user_id in requested_users:
                res.scalar_one_or_none.return_value = conv_owned_by_a
            else:
                res.scalar_one_or_none.return_value = None
            return res

        async def delete(self, _obj):
            raise AssertionError("Cross-user delete must never occur")

    app.dependency_overrides[get_settings] = lambda: _make_settings()

    async def _fake_db():
        yield _OwnerCheckingDB()

    app.dependency_overrides[get_db] = _fake_db

    token_a = _mint_hs256_token(sub=str(user_a), email="a@example.com")
    token_b = _mint_hs256_token(sub=str(user_b), email="b@example.com")

    resp_a = await async_client.get(
        f"/api/v1/conversations/{conv_id}",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert resp_a.status_code == 200
    assert resp_a.json()["id"] == str(conv_id)

    resp_b_get = await async_client.get(
        f"/api/v1/conversations/{conv_id}",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert resp_b_get.status_code == 404

    resp_b_del = await async_client.delete(
        f"/api/v1/conversations/{conv_id}",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert resp_b_del.status_code == 404


async def test_rate_limiter_enforces_429_with_retry_after(
    async_client: AsyncClient,
) -> None:
    app.dependency_overrides[get_settings] = lambda: _make_settings(
        auth_rate_limit_per_minute=2
    )
    r1 = await async_client.get("/api/v1/auth/status")
    r2 = await async_client.get("/api/v1/auth/status")
    r3 = await async_client.get("/api/v1/auth/status")
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r3.status_code == 429
    assert "retry-after" in r3.headers

    limiter = SlidingWindowRateLimiter(max_requests=1, window_seconds=60)
    assert limiter.check("k")[0] is True
    assert limiter.check("k")[0] is False


def test_orm_metadata_and_alembic_migration_integrity() -> None:
    expected_tables = {
        "user_profiles",
        "conversations",
        "messages",
        "uploaded_documents",
        "document_chunks",
        "saved_answers",
        "audit_logs",
    }
    assert expected_tables.issubset(set(Base.metadata.tables.keys()))
    assert "embedding" in Base.metadata.tables["document_chunks"].columns

    migration_path = (
        Path(__file__).resolve().parents[2]
        / "alembic"
        / "versions"
        / "0001_initial_supabase_schema.py"
    )
    assert migration_path.exists()
    content = migration_path.read_text(encoding="utf-8")
    assert "CREATE EXTENSION IF NOT EXISTS vector" in content
    assert "ENABLE ROW LEVEL SECURITY" in content

    spec = importlib.util.spec_from_file_location("migration_0001", migration_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert callable(module.upgrade)
    assert callable(module.downgrade)


def test_es256_jwks_verification_and_issuer_check() -> None:
    private_key = ec.generate_private_key(ec.SECP256R1())
    public_key = private_key.public_key()
    wrong_key = ec.generate_private_key(ec.SECP256R1())
    user_id = str(uuid4())
    project_url = "https://example-project.supabase.co"
    settings = _make_settings(supabase_url=project_url, supabase_jwt_secret="")

    valid_token = jwt.encode(
        {
            "sub": user_id,
            "email": "es256@example.com",
            "aud": "authenticated",
            "iss": f"{project_url}/auth/v1",
            "role": "authenticated",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=15),
        },
        private_key,
        algorithm="ES256",
        headers={"kid": "test-kid-1"},
    )
    wrong_issuer_token = jwt.encode(
        {
            "sub": user_id,
            "aud": "authenticated",
            "iss": "https://other-project.supabase.co/auth/v1",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=15),
        },
        private_key,
        algorithm="ES256",
        headers={"kid": "test-kid-1"},
    )
    wrong_sig_token = jwt.encode(
        {
            "sub": user_id,
            "aud": "authenticated",
            "iss": f"{project_url}/auth/v1",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=15),
        },
        wrong_key,
        algorithm="ES256",
        headers={"kid": "test-kid-1"},
    )

    verifier = SupabaseJWTVerifier(settings)
    fake_signing_key = MagicMock()
    fake_signing_key.key = public_key
    with patch.object(verifier._jwks_client, "get_signing_key_from_jwt", return_value=fake_signing_key):
        user = verifier.verify(valid_token)
        assert str(user.id) == user_id
        assert user.email == "es256@example.com"

        for bad_token in [wrong_issuer_token, wrong_sig_token]:
            with pytest.raises(Exception) as exc_info:
                verifier.verify(bad_token)
            assert getattr(exc_info.value, "status_code", None) == 401


async def test_ensure_user_profile_handles_duplicate_insert_safely() -> None:
    user_id = uuid4()
    now = datetime.now(timezone.utc)
    existing = UserProfile(
        id=user_id,
        email="race@example.com",
        full_name="Original Name",
        preferred_language="both",
        theme_mode="light",
        avatar_url=None,
        created_at=now,
        updated_at=now,
    )
    first_lookup = MagicMock()
    first_lookup.scalar_one_or_none.return_value = None
    second_lookup = MagicMock()
    second_lookup.scalar_one_or_none.return_value = existing

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_db.execute.side_effect = [first_lookup, second_lookup]
    mock_db.commit.side_effect = IntegrityError("dup", {}, Exception("duplicate key"))

    auth_user = AuthenticatedUser(
        id=user_id,
        email="race@example.com",
        role="authenticated",
        full_name="New Name Should Not Overwrite",
        claims={},
    )
    result = await ensure_user_profile(mock_db, auth_user)
    assert result.id == user_id
    assert result.full_name == "Original Name"
    mock_db.rollback.assert_awaited_once()


async def test_hs256_issuer_validation(async_client: AsyncClient) -> None:
    user_id = str(uuid4())
    project_url = "https://example-project.supabase.co"
    app.dependency_overrides[get_settings] = lambda: _make_settings(supabase_url=project_url)

    valid = _mint_hs256_token(sub=user_id)
    wrong_iss = _mint_hs256_token(
        sub=user_id,
        extra_claims={"iss": "https://other-project.supabase.co/auth/v1"},
    )
    missing_iss = jwt.encode(
        {
            "sub": user_id,
            "aud": "authenticated",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=15),
        },
        TEST_JWT_SECRET,
        algorithm="HS256",
    )

    verifier = SupabaseJWTVerifier(_make_settings(supabase_url=project_url))
    assert str(verifier.verify(valid).id) == user_id

    for bad_token in (wrong_iss, missing_iss):
        resp = await async_client.get(
            "/api/v1/conversations",
            headers={"Authorization": f"Bearer {bad_token}"},
        )
        assert resp.status_code == 401

    # When supabase_url is intentionally empty, preserve HS256 secret-only compatibility
    no_url_verifier = SupabaseJWTVerifier(
        _make_settings(supabase_url="", supabase_jwks_url="")
    )
    assert str(no_url_verifier.verify(missing_iss).id) == user_id
