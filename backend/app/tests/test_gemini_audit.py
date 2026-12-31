"""Deterministic unit tests auditing Gemini REST integration (zero live/paid calls)."""

from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.services.ai.providers import (
    DEFAULT_GEMINI_MODEL,
    ChatTurn,
    GeminiProvider,
    ProviderNotConfiguredError,
    ProviderRequestError,
    ProviderTimeoutError,
)

REPO_ROOT = Path(__file__).resolve().parents[3]


async def test_gemini_generate_success_payload_and_headers() -> None:
    secret_key = "unit-test-gemini-key-never-leak"
    provider = GeminiProvider(api_key=secret_key, model="", timeout_seconds=15, max_retries=0)
    assert provider.model_name == DEFAULT_GEMINI_MODEL == "gemini-3.5-flash-lite"

    captured: dict = {}

    async def _fake_post(self, url, json=None, headers=None):
        captured["url"] = url
        captured["json"] = json
        captured["headers"] = headers
        return httpx.Response(
            status_code=200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": "Hello from Gemini."}]}}
                ],
                "usageMetadata": {
                    "promptTokenCount": 12,
                    "candidatesTokenCount": 8,
                    "totalTokenCount": 20,
                },
            },
        )

    with patch.object(httpx.AsyncClient, "post", new=_fake_post):
        result = await provider.generate(
            system_prompt="Be concise.",
            history=[
                ChatTurn(role="user", content="Hi"),
                ChatTurn(role="assistant", content="Hello!"),
            ],
            user_message="Say hello",
        )

    assert result.text == "Hello from Gemini."
    assert result.model == "gemini-3.5-flash-lite"
    assert result.prompt_tokens == 12
    assert result.completion_tokens == 8
    assert result.total_tokens == 20

    # Verify REST endpoint, API-key header (never in URL), and Gemini 3.5+ schema compliance
    assert captured["url"] == (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        "gemini-3.5-flash-lite:generateContent"
    )
    assert secret_key not in captured["url"]
    assert captured["headers"]["x-goog-api-key"] == secret_key
    assert "systemInstruction" in captured["json"]
    assert "system_instruction" not in captured["json"]
    assert "generationConfig" not in captured["json"]  # no deprecated temperature/top_p/top_k
    assert captured["json"]["contents"][-1]["role"] == "user"


def test_gemini_model_override_normalization_and_validation() -> None:
    p = GeminiProvider(api_key="test-key", model="models/gemini-3.6-flash")
    assert p.model_name == "gemini-3.6-flash"

    with pytest.raises(ProviderRequestError, match="Invalid AI_MODEL"):
        GeminiProvider(api_key="test-key", model="../bad?key=1")


async def test_gemini_missing_key_raises_not_configured() -> None:
    provider = GeminiProvider(api_key="", model="gemini-3.5-flash-lite")
    with pytest.raises(ProviderNotConfiguredError, match="GEMINI_API_KEY"):
        await provider.generate(system_prompt="sys", history=[], user_message="hi")


async def test_gemini_invalid_model_404_not_retried() -> None:
    secret_key = "unit-test-gemini-key-404"
    provider = GeminiProvider(api_key=secret_key, model="nonexistent-model-xyz", max_retries=2)
    mock_post = AsyncMock(
        return_value=httpx.Response(404, json={"error": {"message": "Model not found"}})
    )
    with patch.object(httpx.AsyncClient, "post", new=mock_post):
        with pytest.raises(ProviderRequestError) as exc_info:
            await provider.generate(system_prompt="sys", history=[], user_message="hi")
    assert mock_post.await_count == 1
    assert "nonexistent-model-xyz" in str(exc_info.value)
    assert "AI_MODEL" in str(exc_info.value)
    assert secret_key not in str(exc_info.value)


@pytest.mark.parametrize("status_code", [401, 403])
async def test_gemini_auth_failure_not_retried_and_no_secret_leak(status_code: int) -> None:
    secret_key = "unit-test-gemini-auth-secret"
    provider = GeminiProvider(api_key=secret_key, model="gemini-3.5-flash-lite", max_retries=2)
    mock_post = AsyncMock(
        return_value=httpx.Response(status_code, json={"error": {"message": "API key invalid"}})
    )
    with patch.object(httpx.AsyncClient, "post", new=mock_post):
        with pytest.raises(ProviderRequestError) as exc_info:
            await provider.generate(system_prompt="sys", history=[], user_message="hi")
    assert mock_post.await_count == 1
    assert "authentication failed" in str(exc_info.value).lower()
    assert secret_key not in str(exc_info.value)


async def test_gemini_rate_limit_429_retries_then_succeeds_or_fails() -> None:
    provider = GeminiProvider(api_key="test-key", model="gemini-3.5-flash-lite", max_retries=2)
    ok_resp = httpx.Response(
        200,
        json={"candidates": [{"content": {"parts": [{"text": "Recovered"}]}}]},
    )
    rate_resp = httpx.Response(429, headers={"Retry-After": "0.1"}, json={"error": {}})

    mock_post_recover = AsyncMock(side_effect=[rate_resp, ok_resp])
    with (
        patch.object(httpx.AsyncClient, "post", new=mock_post_recover),
        patch("app.services.ai.providers.asyncio.sleep", new=AsyncMock()) as mock_sleep,
    ):
        res = await provider.generate(system_prompt="sys", history=[], user_message="hi")
    assert res.text == "Recovered"
    assert mock_post_recover.await_count == 2
    mock_sleep.assert_awaited_once_with(0.1)

    mock_post_exhaust = AsyncMock(return_value=rate_resp)
    with (
        patch.object(httpx.AsyncClient, "post", new=mock_post_exhaust),
        patch("app.services.ai.providers.asyncio.sleep", new=AsyncMock()),
    ):
        with pytest.raises(ProviderRequestError, match="rate limit exceeded"):
            await provider.generate(system_prompt="sys", history=[], user_message="hi")
    assert mock_post_exhaust.await_count == 3


async def test_gemini_timeout_retries_and_raises_timeout_error() -> None:
    provider = GeminiProvider(api_key="test-key", model="gemini-3.5-flash-lite", max_retries=1)
    mock_post = AsyncMock(side_effect=httpx.TimeoutException("timed out"))
    with (
        patch.object(httpx.AsyncClient, "post", new=mock_post),
        patch("app.services.ai.providers.asyncio.sleep", new=AsyncMock()),
    ):
        with pytest.raises(ProviderTimeoutError, match="timed out"):
            await provider.generate(system_prompt="sys", history=[], user_message="hi")
    assert mock_post.await_count == 2


async def test_gemini_stream_success_and_error_classification() -> None:
    provider = GeminiProvider(api_key="stream-secret-key", model="gemini-3.5-flash-lite")

    class _FakeStreamResp:
        def __init__(self, status_code: int, lines: list[str]) -> None:
            self.status_code = status_code
            self._lines = lines

        async def aiter_lines(self):
            for line in self._lines:
                yield line

    @asynccontextmanager
    async def _fake_stream_ok(self, method, url, json=None, headers=None):
        assert headers["x-goog-api-key"] == "stream-secret-key"
        assert "stream-secret-key" not in url
        assert "alt=sse" in url
        assert "generationConfig" not in json
        yield _FakeStreamResp(
            200,
            [
                'data: {"candidates":[{"content":{"parts":[{"text":"Hello "}]}}]}',
                'data: {"candidates":[{"content":{"parts":[{"text":"world"}]}}]}',
                "data: [DONE]",
            ],
        )

    with patch.object(httpx.AsyncClient, "stream", new=_fake_stream_ok):
        chunks = [c async for c in provider.stream(system_prompt="s", history=[], user_message="u")]
    assert "".join(chunks) == "Hello world"

    @asynccontextmanager
    async def _fake_stream_404(self, method, url, json=None, headers=None):
        yield _FakeStreamResp(404, [])

    with patch.object(httpx.AsyncClient, "stream", new=_fake_stream_404):
        with pytest.raises(ProviderRequestError, match="not found or is unsupported"):
            _ = [c async for c in provider.stream(system_prompt="s", history=[], user_message="u")]


def test_frontend_never_contains_gemini_secrets_or_endpoints() -> None:
    src_dir = REPO_ROOT / "frontend" / "src"
    forbidden = ["GEMINI_API_KEY", "generativelanguage.googleapis.com", "x-goog-api-key"]
    for file_path in src_dir.rglob("*"):
        if file_path.suffix not in {".ts", ".tsx", ".js", ".jsx"}:
            continue
        text = file_path.read_text(encoding="utf-8")
        for token in forbidden:
            assert token not in text, f"Forbidden '{token}' found in {file_path}"
