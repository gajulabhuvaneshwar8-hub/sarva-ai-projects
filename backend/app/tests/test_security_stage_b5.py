"""Focused tests for SarvaAI Stage B5 (B4-M5, B4-L3, B4-L4, B4-L5)."""

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from httpx import ASGITransport, AsyncClient
import jwt
import pytest

from app.api.health import reset_readiness_cache
from app.api.research import get_search_provider
from app.config import Settings, get_settings
from app.main import create_app
from app.security import rate_limit
from app.services.weather import providers as weather_providers

REPO_ROOT = Path(__file__).resolve().parents[3]
TEST_SECRET = "b5-test-hs256-secret-value-at-least-32-bytes!!"
PROJECT_URL = "https://example-project.supabase.co"


def _dev_settings(**overrides) -> Settings:
    defaults = {
        "_env_file": None,
        "environment": "development",
        "supabase_url": PROJECT_URL,
        "supabase_jwt_secret": TEST_SECRET,
        "gemini_api_key": "",
        "openai_api_key": "",
        "search_api_key": "",
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _auth_headers() -> dict[str, str]:
    token = jwt.encode(
        {
            "sub": str(uuid4()),
            "aud": "authenticated",
            "iss": f"{PROJECT_URL}/auth/v1",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=15),
        },
        TEST_SECRET,
        algorithm="HS256",
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def _cleanup():
    reset_readiness_cache()
    weather_providers.reset_weather_client_state()
    rate_limit.reset_rate_limit_state()
    rate_limit._global_limiter.reset()
    rate_limit._expensive_limiter.reset()
    yield
    reset_readiness_cache()
    weather_providers.reset_weather_client_state()
    rate_limit.reset_rate_limit_state()
    rate_limit._global_limiter.reset()
    rate_limit._expensive_limiter.reset()


def test_b5_requirements_split_runtime_and_dev() -> None:
    runtime = (REPO_ROOT / "backend" / "requirements.txt").read_text(encoding="utf-8")
    dev = (REPO_ROOT / "backend" / "requirements-dev.txt").read_text(encoding="utf-8")
    dockerfile = (REPO_ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")

    assert "pytest" not in runtime.lower()
    assert "-r requirements.txt" in dev
    assert "pytest>=" in dev
    assert "pytest-asyncio>=" in dev
    assert "requirements-dev.txt" not in dockerfile


async def test_b5_sanitized_503_responses_hide_env_paths() -> None:
    settings = _dev_settings()
    with patch("app.main.get_settings", return_value=settings):
        test_app = create_app()
    test_app.dependency_overrides[get_settings] = lambda: settings

    class _UnconfSearch:
        provider_name = "tavily"

        def is_configured(self) -> bool:
            return False

    test_app.dependency_overrides[get_search_provider] = lambda: _UnconfSearch()
    headers = _auth_headers()

    async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
        r_research = await client.post(
            "/api/v1/research/search",
            json={"query": "latest AI news"},
            headers=headers,
        )
        assert r_research.status_code == 503
        msg_research = r_research.json()["error"]["message"]
        assert "backend/.env" not in msg_research
        assert "SEARCH_API_KEY" not in msg_research

        r_doc_chat = await client.post(
            "/api/v1/documents/chat",
            json={"question": "Summarize this document"},
            headers=headers,
        )
        assert r_doc_chat.status_code == 503
        msg_doc = r_doc_chat.json()["error"]["message"]
        assert "backend/.env" not in msg_doc
        assert "GEMINI_API_KEY" not in msg_doc
        assert "OPENAI_API_KEY" not in msg_doc


async def test_b5_readiness_cache_single_flight_coalesces_concurrent_probes() -> None:
    dev = _dev_settings()
    with patch("app.main.get_settings", return_value=dev):
        test_app = create_app()

    probe_calls = 0

    async def _slow_probe(*, timeout_seconds: float = 3.0) -> tuple[bool, str]:
        nonlocal probe_calls
        probe_calls += 1
        await asyncio.sleep(0.05)
        return True, "connected"

    with patch("app.api.health.get_settings", return_value=dev), patch(
        "app.api.health.check_database_connection", side_effect=_slow_probe
    ):
        async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
            responses = await asyncio.gather(
                *(client.get("/api/v1/health/ready") for _ in range(10))
            )

    assert all(r.status_code == 200 for r in responses)
    assert probe_calls == 1


def test_b5_weather_shared_async_client_reuse_shutdown_and_loop_isolation() -> None:
    async def _use_and_close() -> tuple[int, int, bool, bool]:
        c1 = weather_providers.get_shared_weather_async_client(timeout_seconds=10.0)
        c2 = weather_providers.get_shared_weather_async_client(timeout_seconds=15.0)
        assert c1 is c2
        assert c1.follow_redirects is False
        assert c1.trust_env is True
        await weather_providers.async_close_weather_client()
        closed_first = c1.is_closed
        # Idempotent second close
        await weather_providers.async_close_weather_client()
        c3 = weather_providers.get_shared_weather_async_client()
        assert c3 is not c1 and not c3.is_closed
        await weather_providers.async_close_weather_client()
        return id(c1), id(c3), closed_first, c3.is_closed

    async def _leave_open():
        return weather_providers.get_shared_weather_async_client()

    id1, id3, closed1, closed3 = asyncio.run(_use_and_close())
    assert id1 != id3
    assert closed1 is True and closed3 is True

    # Cross-loop safety: leaving loop A client open, loop B must create a distinct open client
    c_loop_a = asyncio.run(_leave_open())

    async def _probe_loop_b() -> bool:
        c_loop_b = weather_providers.get_shared_weather_async_client()
        ok = c_loop_b is not c_loop_a and not c_loop_b.is_closed
        await weather_providers.async_close_weather_client()
        return ok

    assert asyncio.run(_probe_loop_b()) is True
