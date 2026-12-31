"""Focused automated tests for SarvaAI Astrology API and service."""

from datetime import datetime, timedelta, timezone
import json
from uuid import uuid4

import httpx
from httpx import AsyncClient
import jwt
import pytest

from app.api.astrology import get_astrology_provider
from app.config import Settings, get_settings
from app.main import app
from app.security.rate_limit import (
    _expensive_limiter,
    _global_limiter,
    reset_rate_limit_state,
)
from app.services.astrology.service import (
    AstrologyRequestError,
    AstrologyTimeoutError,
    GeminiAstrologyProvider,
)

TEST_JWT_SECRET = "astrology-test-secret-key-at-least-32-bytes!!"


def _settings(**overrides) -> Settings:
    defaults = {
        "_env_file": None,
        "environment": "test",
        "supabase_url": "https://example-project.supabase.co",
        "supabase_anon_key": "public-key",
        "supabase_jwt_secret": TEST_JWT_SECRET,
        "supabase_jwt_audience": "authenticated",
        "gemini_api_key": "",
        "ai_model": "gemini-3.5-flash-lite",
        "database_url": "postgresql+asyncpg://test_user:Synthetic-Prod-Pass-1!@db.sarvaai.example:5432/sarvaai",
        "database_sync_url": "postgresql+psycopg://test_user:Synthetic-Prod-Pass-1!@db.sarvaai.example:5432/sarvaai",
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _token(sub: str | None = None) -> str:
    return jwt.encode(
        {
            "sub": sub or str(uuid4()),
            "aud": "authenticated",
            "iss": "https://example-project.supabase.co/auth/v1",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=20),
        },
        TEST_JWT_SECRET,
        algorithm="HS256",
    )


@pytest.fixture(autouse=True)
def _cleanup():
    reset_rate_limit_state()
    _global_limiter.reset()
    _expensive_limiter.reset()
    yield
    app.dependency_overrides.clear()
    reset_rate_limit_state()
    _global_limiter.reset()
    _expensive_limiter.reset()


async def test_astrology_status_redacts_missing_env_vars_in_production(
    async_client: AsyncClient,
) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(environment="development")
    dev_resp = await async_client.get("/api/v1/astrology/status")
    assert dev_resp.status_code == 200
    dev_data = dev_resp.json()
    assert dev_data["configured"] is False
    assert dev_data["missing_env_vars"] == ["GEMINI_API_KEY"]
    assert len(dev_data["zodiac_signs"]) == 12

    app.dependency_overrides[get_settings] = lambda: _settings(
        environment="production",
        rate_limit_fail_closed_in_production=False,
    )
    prod_resp = await async_client.get("/api/v1/astrology/status")
    assert prod_resp.status_code == 200
    prod_data = prod_resp.json()
    assert prod_data["configured"] is False
    assert prod_data["missing_env_vars"] == []


async def test_astrology_reading_requires_auth(async_client: AsyncClient) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings()
    resp = await async_client.post(
        "/api/v1/astrology/reading",
        json={"mode": "daily_horoscope", "sign": "aries"},
    )
    assert resp.status_code == 401


async def test_astrology_reading_rejects_invalid_inputs(async_client: AsyncClient) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(gemini_api_key="synth-key")
    headers = {"Authorization": f"Bearer {_token()}"}

    # Invalid mode
    assert (
        await async_client.post(
            "/api/v1/astrology/reading",
            headers=headers,
            json={"mode": "invalid_mode", "sign": "aries"},
        )
    ).status_code == 422

    # Invalid language
    assert (
        await async_client.post(
            "/api/v1/astrology/reading",
            headers=headers,
            json={"mode": "daily_horoscope", "sign": "aries", "language_preference": "fr"},
        )
    ).status_code == 422

    # Invalid zodiac sign
    assert (
        await async_client.post(
            "/api/v1/astrology/reading",
            headers=headers,
            json={"mode": "daily_horoscope", "sign": "ophiuchus"},
        )
    ).status_code == 422

    # Missing partner_sign for compatibility
    assert (
        await async_client.post(
            "/api/v1/astrology/reading",
            headers=headers,
            json={"mode": "compatibility", "sign": "aries"},
        )
    ).status_code == 422

    # Invalid birth date format
    assert (
        await async_client.post(
            "/api/v1/astrology/reading",
            headers=headers,
            json={"mode": "birth_chart", "birth_date": "15-08-1998"},
        )
    ).status_code == 422

    # Invalid birth time format
    assert (
        await async_client.post(
            "/api/v1/astrology/reading",
            headers=headers,
            json={"mode": "birth_chart", "birth_date": "1998-08-15", "birth_time": "25:99"},
        )
    ).status_code == 422

    # Too-short ask question
    assert (
        await async_client.post(
            "/api/v1/astrology/reading",
            headers=headers,
            json={"mode": "ask", "question": "hi"},
        )
    ).status_code == 422


async def test_astrology_sanitized_503_when_unconfigured(async_client: AsyncClient) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(gemini_api_key="")
    headers = {"Authorization": f"Bearer {_token()}"}
    resp = await async_client.post(
        "/api/v1/astrology/reading",
        headers=headers,
        json={"mode": "daily_horoscope", "sign": "leo"},
    )
    assert resp.status_code == 503
    msg = resp.json()["error"]["message"]
    assert "backend/.env" not in msg
    assert "GEMINI_API_KEY" not in msg
    assert msg == "Astrology service is not configured on the server."


async def test_astrology_mocked_gemini_bilingual_modes_and_header_auth(
    async_client: AsyncClient,
) -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        assert "key=" not in str(request.url)
        assert request.headers.get("x-goog-api-key") == "synth-astro-key"
        json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": (
                                        "SECTION 1: SIMPLE ENGLISH\n"
                                        "Today invites calm focus and thoughtful communication.\n\n"
                                        "SECTION 2: SIMPLE TELUGU\n"
                                        "ఈ రోజు ప్రశాంతమైన దృష్టి మరియు మంచి సంభాషణకు అనుకూలం.\n\n"
                                        "SECTION 3: ADDITIONAL INFORMATION\n"
                                        "Rashi refers to the Moon sign in Vedic traditions."
                                    )
                                }
                            ]
                        }
                    }
                ],
                "usageMetadata": {"totalTokenCount": 48},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as mock_client:
        provider = GeminiAstrologyProvider(
            api_key="synth-astro-key",
            model="gemini-3.5-flash-lite",
            timeout_seconds=10.0,
            max_retries=0,
            async_client=mock_client,
        )
        app.dependency_overrides[get_settings] = lambda: _settings(gemini_api_key="synth-astro-key")
        app.dependency_overrides[get_astrology_provider] = lambda: provider
        headers = {"Authorization": f"Bearer {_token()}"}

        # Both mode — daily horoscope
        daily = await async_client.post(
            "/api/v1/astrology/reading",
            headers=headers,
            json={"mode": "daily_horoscope", "sign": "aries", "language_preference": "both"},
        )
        assert daily.status_code == 200
        body = daily.json()
        assert "Aries" in body["subject_label"]
        assert "calm focus" in body["sections"]["english"]
        assert "ప్రశాంతమైన" in body["sections"]["telugu"]
        assert "Moon sign" in body["sections"]["additional"]
        assert "not scientifically proven" in body["disclaimer"]
        assert body["tokens_used"] == 48

        # English-only mode isolates Telugu (birth_chart)
        chart = await async_client.post(
            "/api/v1/astrology/reading",
            headers=headers,
            json={
                "mode": "birth_chart",
                "language_preference": "en",
                "name": "Asha",
                "birth_date": "1999-05-14",
                "birth_time": "08:30",
                "birth_place": "Hyderabad",
            },
        )
        assert chart.status_code == 200
        assert chart.json()["sections"]["english"] is not None
        assert chart.json()["sections"]["telugu"] is None

        # Telugu-only mode isolates English (compatibility)
        compat = await async_client.post(
            "/api/v1/astrology/reading",
            headers=headers,
            json={
                "mode": "compatibility",
                "sign": "taurus",
                "partner_sign": "virgo",
                "language_preference": "te",
            },
        )
        assert compat.status_code == 200
        assert compat.json()["sections"]["telugu"] is not None
        assert compat.json()["sections"]["english"] is None

        # Ask mode
        ask = await async_client.post(
            "/api/v1/astrology/reading",
            headers=headers,
            json={
                "mode": "ask",
                "question": "What is a Panchangam?",
                "language_preference": "both",
            },
        )
        assert ask.status_code == 200


async def test_astrology_maps_timeout_and_provider_error(async_client: AsyncClient) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(gemini_api_key="synth-key")
    headers = {"Authorization": f"Bearer {_token()}"}

    class _TimeoutProvider(GeminiAstrologyProvider):
        async def generate(self, **kwargs):
            raise AstrologyTimeoutError("Astrology reading request timed out.")

    app.dependency_overrides[get_astrology_provider] = lambda: _TimeoutProvider(
        api_key="synth-key", model="gemini-3.5-flash-lite"
    )
    timeout_resp = await async_client.post(
        "/api/v1/astrology/reading",
        headers=headers,
        json={"mode": "daily_horoscope", "sign": "pisces"},
    )
    assert timeout_resp.status_code == 504

    class _ErrorProvider(GeminiAstrologyProvider):
        async def generate(self, **kwargs):
            raise AstrologyRequestError("Astrology provider authentication failed (HTTP 401).")

    app.dependency_overrides[get_astrology_provider] = lambda: _ErrorProvider(
        api_key="synth-key", model="gemini-3.5-flash-lite"
    )
    err_resp = await async_client.post(
        "/api/v1/astrology/reading",
        headers=headers,
        json={"mode": "daily_horoscope", "sign": "pisces"},
    )
    assert err_resp.status_code == 502
    assert "backend/.env" not in err_resp.json()["error"]["message"]


async def test_astrology_enforces_expensive_user_rate_limit(async_client: AsyncClient) -> None:
    def _ok_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": "SECTION 1: SIMPLE ENGLISH\nOk."}]}}
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(_ok_handler)) as mock_client:
        provider = GeminiAstrologyProvider(
            api_key="synth-key",
            model="gemini-3.5-flash-lite",
            max_retries=0,
            async_client=mock_client,
        )
        app.dependency_overrides[get_settings] = lambda: _settings(
            gemini_api_key="synth-key",
            expensive_rate_limit_per_minute=1,
        )
        app.dependency_overrides[get_astrology_provider] = lambda: provider
        headers = {"Authorization": f"Bearer {_token('33333333-3333-3333-3333-333333333333')}"}

        r1 = await async_client.post(
            "/api/v1/astrology/reading",
            headers=headers,
            json={"mode": "daily_horoscope", "sign": "aries"},
        )
        r2 = await async_client.post(
            "/api/v1/astrology/reading",
            headers=headers,
            json={"mode": "daily_horoscope", "sign": "taurus"},
        )
        assert r1.status_code == 200
        assert r2.status_code == 429
        assert "retry-after" in r2.headers
