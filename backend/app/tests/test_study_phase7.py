"""Phase 7 Study Assistant automated backend tests."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
import pytest
from httpx import AsyncClient

from app.api.chat import get_ai_orchestrator
from app.config import Settings, get_settings
from app.main import app
from app.security.rate_limit import _auth_limiter, _global_limiter
from app.services.ai.orchestrator import AIOrchestrator
from app.services.ai.providers import (
    LLMProvider,
    LLMResult,
    ProviderRequestError,
    ProviderTimeoutError,
)
from app.services.study.service import BTECH_FORMATS, MBA_FORMATS, validate_study_format

TEST_JWT_SECRET = "phase-7-study-test-secret-at-least-32-bytes!!"


def _settings(**overrides) -> Settings:
    defaults = {
        "_env_file": None,
        "environment": "test",
        "supabase_url": "https://example-project.supabase.co",
        "supabase_anon_key": "public-key",
        "supabase_jwt_secret": TEST_JWT_SECRET,
        "supabase_jwt_audience": "authenticated",
        "ai_provider": "gemini",
        "gemini_api_key": "",
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _token() -> str:
    return jwt.encode(
        {
            "sub": str(uuid4()),
            "aud": "authenticated",
            "iss": "https://example-project.supabase.co/auth/v1",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=20),
        },
        TEST_JWT_SECRET,
        algorithm="HS256",
    )


class _StubLLM(LLMProvider):
    provider_name = "gemini"
    model_name = "gemini-3.5-flash-lite"

    def __init__(self, configured: bool = True, error: Exception | None = None) -> None:
        self._configured = configured
        self._error = error
        self.last_user_message: str | None = None
        self.last_system_prompt: str | None = None

    def is_configured(self) -> bool:
        return self._configured

    async def generate(self, *, system_prompt, history, user_message) -> LLMResult:
        self.last_system_prompt = system_prompt
        self.last_user_message = user_message
        if self._error:
            raise self._error
        return LLMResult(
            text=(
                "SECTION 1: SIMPLE ENGLISH\n"
                "### Supervised Learning\n"
                "- Uses **labeled** training data.\n"
                "- Example: predicting house prices from past records.\n\n"
                "```python\n"
                "print('supervised')\n"
                "```\n\n"
                "SECTION 2: SIMPLE TELUGU\n"
                "### సూపర్వైజ్డ్ లెర్నింగ్\n"
                "- లేబుల్ చేసిన డేటాతో మోడల్ నేర్చుకుంటుంది.\n\n"
                "SECTION 3: ADDITIONAL INFORMATION\n"
                "- Always split data into training and test sets."
            ),
            provider="gemini",
            model="gemini-3.5-flash-lite",
            prompt_tokens=30,
            completion_tokens=90,
            total_tokens=120,
            latency_ms=85,
        )

    async def stream(self, *, system_prompt, history, user_message):
        yield ""


@pytest.fixture(autouse=True)
def _cleanup():
    _global_limiter.reset()
    _auth_limiter.reset()
    yield
    app.dependency_overrides.clear()
    _global_limiter.reset()
    _auth_limiter.reset()


def test_validate_study_format_checks_track_modes() -> None:
    assert validate_study_format("btech", "5-mark answer") == "5-Mark Answer"
    assert validate_study_format("mba", "SWOT Analysis") == "SWOT Analysis"
    with pytest.raises(ValueError, match="Unsupported output format"):
        validate_study_format("btech", "SWOT Analysis")
    with pytest.raises(ValueError, match="Unsupported output format"):
        validate_study_format("mba", "10-Mark Answer")


async def test_study_status_returns_formats_and_no_secrets(async_client: AsyncClient) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(gemini_api_key="")
    resp = await async_client.get("/api/v1/study/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["configured"] is False
    assert data["provider"] == "gemini"
    assert data["btech_formats"] == BTECH_FORMATS
    assert data["mba_formats"] == MBA_FORMATS
    assert "GEMINI_API_KEY" in data["missing_env_vars"]


async def test_study_generate_requires_auth_and_fails_closed_503(
    async_client: AsyncClient,
) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(gemini_api_key="")
    unauth = await async_client.post(
        "/api/v1/study/generate",
        json={
            "track": "btech",
            "output_format": "5-Mark Answer",
            "topic": "Explain supervised learning",
            "language_preference": "both",
        },
    )
    assert unauth.status_code == 401

    resp = await async_client.post(
        "/api/v1/study/generate",
        headers={"Authorization": f"Bearer {_token()}"},
        json={
            "track": "btech",
            "output_format": "5-Mark Answer",
            "topic": "Explain supervised learning",
            "language_preference": "both",
        },
    )
    assert resp.status_code == 503


async def test_study_generate_validates_empty_topic_and_bad_format(
    async_client: AsyncClient,
) -> None:
    stub = _StubLLM()
    app.dependency_overrides[get_settings] = lambda: _settings(gemini_api_key="configured")
    app.dependency_overrides[get_ai_orchestrator] = lambda: AIOrchestrator(stub)
    headers = {"Authorization": f"Bearer {_token()}"}

    empty_resp = await async_client.post(
        "/api/v1/study/generate",
        headers=headers,
        json={
            "track": "btech",
            "output_format": "2-Mark Answer",
            "topic": "   ",
            "language_preference": "both",
        },
    )
    assert empty_resp.status_code == 422

    bad_format = await async_client.post(
        "/api/v1/study/generate",
        headers=headers,
        json={
            "track": "btech",
            "output_format": "SWOT Analysis",
            "topic": "Explain supervised learning",
            "language_preference": "both",
        },
    )
    assert bad_format.status_code == 422


async def test_study_generate_returns_structured_bilingual_answer(
    async_client: AsyncClient,
) -> None:
    stub = _StubLLM()
    app.dependency_overrides[get_settings] = lambda: _settings(gemini_api_key="configured")
    app.dependency_overrides[get_ai_orchestrator] = lambda: AIOrchestrator(stub)

    resp = await async_client.post(
        "/api/v1/study/generate",
        headers={"Authorization": f"Bearer {_token()}"},
        json={
            "track": "btech",
            "output_format": "5-Mark Answer",
            "topic": "Explain supervised learning with an example",
            "subject": "Machine Learning",
            "semester_or_year": "3rd Year / Sem 5",
            "language_preference": "both",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["track"] == "btech"
    assert data["output_format"] == "5-Mark Answer"
    assert data["subject"] == "Machine Learning"
    assert data["semester_or_year"] == "3rd Year / Sem 5"
    assert data["provider"] == "gemini"
    assert data["model"] == "gemini-3.5-flash-lite"
    assert data["tokens_used"] == 120
    assert "### Supervised Learning" in data["sections"]["english"]
    assert "```python" in data["sections"]["english"]
    assert "సూపర్వైజ్డ్ లెర్నింగ్" in data["sections"]["telugu"]
    assert "training and test sets" in data["sections"]["additional"]
    assert stub.last_user_message is not None
    assert "Machine Learning" in stub.last_user_message
    assert "3rd Year / Sem 5" in stub.last_user_message
    assert stub.last_system_prompt is not None
    assert "study:btech" in stub.last_system_prompt


async def test_study_generate_maps_timeout_and_provider_error(
    async_client: AsyncClient,
) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(gemini_api_key="configured")
    headers = {"Authorization": f"Bearer {_token()}"}

    app.dependency_overrides[get_ai_orchestrator] = lambda: AIOrchestrator(
        _StubLLM(error=ProviderTimeoutError("AI request timed out."))
    )
    r504 = await async_client.post(
        "/api/v1/study/generate",
        headers=headers,
        json={
            "track": "mba",
            "output_format": "Case Study",
            "topic": "Analyze customer retention strategy",
            "language_preference": "en",
        },
    )
    assert r504.status_code == 504

    app.dependency_overrides[get_ai_orchestrator] = lambda: AIOrchestrator(
        _StubLLM(error=ProviderRequestError("Upstream failure."))
    )
    r502 = await async_client.post(
        "/api/v1/study/generate",
        headers=headers,
        json={
            "track": "mba",
            "output_format": "SWOT Analysis",
            "topic": "EV charging startup SWOT analysis",
            "language_preference": "en",
        },
    )
    assert r502.status_code == 502
