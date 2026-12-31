"""Stage A (Phase 4) automated tests for real AI chat orchestration, streaming,
bilingual parsing, auth enforcement, isolation, and missing-key/error handling."""

from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
from httpx import AsyncClient

import app.models  # noqa: F401
from app.api.chat import get_ai_orchestrator
from app.config import Settings, get_settings
from app.database import get_db
from app.main import app
from app.models.entities import Conversation, Message, UserProfile
from app.security.rate_limit import _auth_limiter, _global_limiter
from app.services.ai.language_service import (
    detect_input_language,
    parse_structured_sections,
)
from app.services.ai.orchestrator import AIOrchestrator
from app.services.ai.prompt_manager import build_system_prompt, detect_domain
from app.services.ai.providers import (
    GeminiProvider,
    LLMProvider,
    LLMResult,
    ProviderRequestError,
    ProviderTimeoutError,
)

TEST_JWT_SECRET = "stage-a-test-secret-key-at-least-32-bytes!!"


def _settings(**overrides) -> Settings:
    defaults = {
        "environment": "test",
        "supabase_url": "https://example-project.supabase.co",
        "supabase_anon_key": "public-key",
        "supabase_jwt_secret": TEST_JWT_SECRET,
        "supabase_jwt_audience": "authenticated",
        "ai_provider": "gemini",
        "gemini_api_key": "",
        "openai_api_key": "",
        "rate_limit_per_minute": 100,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _token(sub: UUID) -> str:
    return jwt.encode(
        {
            "sub": str(sub),
            "email": "tester@example.com",
            "aud": "authenticated",
            "iss": "https://example-project.supabase.co/auth/v1",
            "role": "authenticated",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=30),
        },
        TEST_JWT_SECRET,
        algorithm="HS256",
    )


class _StubLLMProvider(LLMProvider):
    provider_name = "gemini"
    model_name = "gemini-3.5-flash-lite"

    def __init__(
        self,
        response_text: str = (
            "SECTION 1: SIMPLE ENGLISH\nA stack follows LIFO.\n\n"
            "SECTION 2: SIMPLE TELUGU\nస్టాక్ LIFO నియమాన్ని పాటిస్తుంది.\n\n"
            "SECTION 3: ADDITIONAL INFORMATION\n```python\nstack = []\nstack.append(1)\n```"
        ),
        error: Exception | None = None,
    ) -> None:
        self._response_text = response_text
        self._error = error

    def is_configured(self) -> bool:
        return True

    async def generate(self, *, system_prompt, history, user_message) -> LLMResult:
        if self._error:
            raise self._error
        return LLMResult(
            text=self._response_text,
            provider=self.provider_name,
            model=self.model_name,
            prompt_tokens=20,
            completion_tokens=40,
            total_tokens=60,
            latency_ms=123,
        )

    async def stream(self, *, system_prompt, history, user_message) -> AsyncIterator[str]:
        if self._error:
            raise self._error
        mid = len(self._response_text) // 2
        yield self._response_text[:mid]
        yield self._response_text[mid:]


class _FakeAsyncDB:
    def __init__(self, user_id: UUID, existing_conv: Conversation | None = None) -> None:
        self.user_id = user_id
        self.existing_conv = existing_conv
        self.added: list = []
        now = datetime.now(timezone.utc)
        self.profile = UserProfile(
            id=user_id,
            email="tester@example.com",
            full_name="Tester",
            preferred_language="both",
            theme_mode="light",
            created_at=now,
            updated_at=now,
        )

    async def execute(self, stmt):
        sql = str(stmt.compile())
        res = MagicMock()
        if "FROM user_profiles" in sql:
            res.scalar_one_or_none.return_value = self.profile
        elif "FROM conversations" in sql:
            params = stmt.compile().params
            requested_users = [v for k, v in params.items() if "user_id" in k and isinstance(v, UUID)]
            if self.existing_conv and self.existing_conv.user_id in requested_users:
                res.scalar_one_or_none.return_value = self.existing_conv
            else:
                res.scalar_one_or_none.return_value = None
        else:
            res.scalars.return_value.all.return_value = []
        return res

    def add(self, obj) -> None:
        now = datetime.now(timezone.utc)
        if getattr(obj, "id", None) is None:
            obj.id = uuid4()
        if getattr(obj, "created_at", None) is None:
            obj.created_at = now
        if hasattr(obj, "updated_at") and getattr(obj, "updated_at", None) is None:
            obj.updated_at = now
        self.added.append(obj)

    async def commit(self) -> None:
        return None

    async def refresh(self, _obj) -> None:
        return None


@pytest.fixture(autouse=True)
def _cleanup():
    _global_limiter.reset()
    _auth_limiter.reset()
    yield
    app.dependency_overrides.clear()
    _global_limiter.reset()
    _auth_limiter.reset()


def test_language_detection_domain_and_bilingual_parser() -> None:
    assert detect_input_language("Explain DBMS normalization") == "en"
    assert detect_input_language("పైథాన్ గురించి వివరించండి") == "te"
    assert detect_input_language("Explain DBMS తెలుగులో") == "mixed"

    assert detect_domain("Debug this Python function") == "coding"
    assert detect_domain("Give 5-mark answer for DBMS 3NF") == "study"
    assert detect_domain("Best Kharif crop for black soil") == "agriculture"
    assert detect_domain("What is the weather forecast?") == "weather"

    raw = (
        "SECTION 1: SIMPLE ENGLISH\nHello world.\n\n"
        "SECTION 2: SIMPLE TELUGU\nనమస్కారం ప్రపంచం.\n\n"
        "SECTION 3: ADDITIONAL INFORMATION\n```python\nprint('hi')\n```"
    )
    sections = parse_structured_sections(raw, "both")
    assert sections["english"] == "Hello world."
    assert sections["telugu"] == "నమస్కారం ప్రపంచం."
    assert "print('hi')" in sections["additional"]

    te_prompt = build_system_prompt("te", "coding")
    assert "NEVER translate code or URLs" in te_prompt
    assert "SIMPLE TELUGU" in te_prompt


async def test_chat_status_never_exposes_api_keys(async_client: AsyncClient) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(gemini_api_key="AIza-secret-never-print")
    resp = await async_client.get("/api/v1/chat/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["configured"] is True
    assert data["provider"] == "gemini"
    assert "AIza-secret-never-print" not in resp.text


async def test_chat_rejects_unauthenticated_requests(async_client: AsyncClient) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(gemini_api_key="dummy-key")
    resp = await async_client.post("/api/v1/chat", json={"message": "Hello"})
    assert resp.status_code == 401
    stream_resp = await async_client.post("/api/v1/chat/stream", json={"message": "Hello"})
    assert stream_resp.status_code == 401


async def test_chat_returns_503_when_provider_key_missing(async_client: AsyncClient) -> None:
    uid = uuid4()
    app.dependency_overrides[get_settings] = lambda: _settings(gemini_api_key="")
    resp = await async_client.post(
        "/api/v1/chat",
        headers={"Authorization": f"Bearer {_token(uid)}"},
        json={"message": "What is a stack?"},
    )
    assert resp.status_code == 503
    assert "GEMINI_API_KEY" in resp.json()["error"]["message"]


async def test_chat_generates_bilingual_response_and_persists_messages(
    async_client: AsyncClient,
) -> None:
    uid = uuid4()
    fake_db = _FakeAsyncDB(uid)

    async def _db():
        yield fake_db

    app.dependency_overrides[get_settings] = lambda: _settings(gemini_api_key="configured-test-key")
    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_ai_orchestrator] = lambda: AIOrchestrator(_StubLLMProvider())

    resp = await async_client.post(
        "/api/v1/chat",
        headers={"Authorization": f"Bearer {_token(uid)}"},
        json={"message": "Explain stack in Python", "language_preference": "both"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["detected_domain"] == "coding"
    assert data["detected_language"] == "en"
    assert data["assistant_message"]["sections_json"]["english"] == "A stack follows LIFO."
    assert "LIFO" in data["assistant_message"]["sections_json"]["telugu"]
    assert "stack.append(1)" in data["assistant_message"]["sections_json"]["additional"]
    assert data["assistant_message"]["tokens_used"] == 60
    assert any(isinstance(x, Conversation) for x in fake_db.added)
    assert sum(1 for x in fake_db.added if isinstance(x, Message)) == 2


async def test_chat_enforces_user_isolation_on_conversation_id(
    async_client: AsyncClient,
) -> None:
    owner_a = uuid4()
    attacker_b = uuid4()
    conv_a = Conversation(
        id=uuid4(),
        user_id=owner_a,
        title="Owner A chat",
        domain="general",
        language_preference="both",
        is_archived=False,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    fake_db = _FakeAsyncDB(attacker_b, existing_conv=conv_a)

    async def _db():
        yield fake_db

    app.dependency_overrides[get_settings] = lambda: _settings(gemini_api_key="configured-test-key")
    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_ai_orchestrator] = lambda: AIOrchestrator(_StubLLMProvider())

    resp = await async_client.post(
        "/api/v1/chat",
        headers={"Authorization": f"Bearer {_token(attacker_b)}"},
        json={"message": "Hijack?", "conversation_id": str(conv_a.id)},
    )
    assert resp.status_code == 404


async def test_chat_maps_provider_timeout_and_error(async_client: AsyncClient) -> None:
    uid = uuid4()
    fake_db = _FakeAsyncDB(uid)

    async def _db():
        yield fake_db

    app.dependency_overrides[get_settings] = lambda: _settings(gemini_api_key="configured-test-key")
    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_ai_orchestrator] = lambda: AIOrchestrator(
        _StubLLMProvider(error=ProviderTimeoutError("Gemini API request timed out."))
    )
    r_timeout = await async_client.post(
        "/api/v1/chat",
        headers={"Authorization": f"Bearer {_token(uid)}"},
        json={"message": "Hello"},
    )
    assert r_timeout.status_code == 504

    app.dependency_overrides[get_ai_orchestrator] = lambda: AIOrchestrator(
        _StubLLMProvider(error=ProviderRequestError("Gemini API rejected the request (HTTP 500)."))
    )
    r_err = await async_client.post(
        "/api/v1/chat",
        headers={"Authorization": f"Bearer {_token(uid)}"},
        json={"message": "Hello"},
    )
    assert r_err.status_code == 502


async def test_chat_stream_emits_sse_events_and_persists_assistant_message(
    async_client: AsyncClient,
) -> None:
    uid = uuid4()
    fake_db = _FakeAsyncDB(uid)

    async def _db():
        yield fake_db

    app.dependency_overrides[get_settings] = lambda: _settings(gemini_api_key="configured-test-key")
    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_ai_orchestrator] = lambda: AIOrchestrator(_StubLLMProvider())

    resp = await async_client.post(
        "/api/v1/chat/stream",
        headers={"Authorization": f"Bearer {_token(uid)}"},
        json={"message": "Explain stack", "language_preference": "both"},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    body = resp.text
    assert "event: start" in body
    assert "event: delta" in body
    assert "event: done" in body
    assert sum(1 for x in fake_db.added if isinstance(x, Message)) == 2


async def test_gemini_provider_handles_http_error_without_leaking_key() -> None:
    secret_key = "AIza-unit-test-secret-do-not-leak"
    provider = GeminiProvider(api_key=secret_key, model="gemini-3.5-flash-lite", max_retries=0)
    mock_resp = httpx.Response(status_code=403, json={"error": {"message": "API key invalid"}})
    with patch("httpx.AsyncClient.post", new=AsyncMock(return_value=mock_resp)):
        with pytest.raises(ProviderRequestError) as exc_info:
            await provider.generate(system_prompt="sys", history=[], user_message="hi")
    assert secret_key not in str(exc_info.value)
    assert "403" in str(exc_info.value)
