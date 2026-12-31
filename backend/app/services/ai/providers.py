"""Modular LLM provider abstraction for SarvaAI (Gemini & OpenAI via httpx)."""

from abc import ABC, abstractmethod
import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
import json
import logging
import re
import time
from typing import Literal

import httpx

from app.config import Settings

logger = logging.getLogger(__name__)

# Verified stable default per Gemini Developer API docs (July 2026 release;
# official replacement for deprecated gemini-2.5-flash). Overridable via AI_MODEL.
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"

_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
_GEMINI_MODEL_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def _normalize_gemini_model_id(raw_model: str) -> str:
    """Normalize and validate a Gemini model identifier."""
    candidate = (raw_model or "").strip()
    if candidate.startswith("models/"):
        candidate = candidate[len("models/") :]
    model_id = candidate or DEFAULT_GEMINI_MODEL
    if not _GEMINI_MODEL_ID_RE.match(model_id):
        raise ProviderRequestError(
            "Invalid AI_MODEL format for Gemini. Expected a model ID such as 'gemini-3.5-flash-lite'."
        )
    return model_id


def _retry_delay_seconds(response: httpx.Response | None, attempt: int) -> float:
    """Compute bounded retry backoff, honoring numeric Retry-After headers when present."""
    if response is not None:
        header = response.headers.get("Retry-After")
        if header:
            try:
                return max(0.1, min(float(header.strip()), 5.0))
            except ValueError:
                pass
    return 0.5 * (2**attempt)


def _classify_gemini_error(status_code: int, model_name: str, *, streaming: bool = False) -> str:
    """Return a clear, non-sensitive error message for Gemini HTTP error responses."""
    context = "streaming request" if streaming else "request"
    if status_code in {401, 403}:
        return f"Gemini API authentication failed (HTTP {status_code}; check GEMINI_API_KEY in backend/.env)."
    if status_code == 404:
        return (
            f"Gemini model '{model_name}' was not found or is unsupported "
            f"(HTTP {status_code}; check AI_MODEL in backend/.env)."
        )
    if status_code == 429:
        return f"Gemini API rate limit exceeded (HTTP {status_code}). Please wait and try again."
    if status_code == 400:
        return f"Gemini API rejected the {context} format or parameter (HTTP 400)."
    return f"Gemini API rejected the {context} (HTTP {status_code})."


@dataclass(frozen=True)
class ChatTurn:
    role: Literal["user", "assistant"]
    content: str


@dataclass(frozen=True)
class LLMResult:
    text: str
    provider: str
    model: str
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    latency_ms: int


class ProviderError(Exception):
    """Base exception for AI provider failures."""


class ProviderNotConfiguredError(ProviderError):
    """Raised when the configured AI provider lacks required backend credentials."""


class ProviderTimeoutError(ProviderError):
    """Raised when an AI provider request exceeds configured timeout."""


class ProviderRequestError(ProviderError):
    """Raised when an AI provider returns an error or invalid payload."""


class LLMProvider(ABC):
    provider_name: str
    model_name: str

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True when required credentials are present."""

    @abstractmethod
    async def generate(
        self,
        *,
        system_prompt: str,
        history: list[ChatTurn],
        user_message: str,
    ) -> LLMResult:
        """Generate a complete assistant response."""

    @abstractmethod
    async def stream(
        self,
        *,
        system_prompt: str,
        history: list[ChatTurn],
        user_message: str,
    ) -> AsyncIterator[str]:
        """Yield response text chunks as they arrive from the provider."""


class GeminiProvider(LLMProvider):
    """Google Gemini REST API adapter (uses x-goog-api-key header, never URL keys)."""

    provider_name = "gemini"
    _BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"

    def __init__(
        self,
        api_key: str,
        model: str,
        timeout_seconds: float = 45.0,
        max_retries: int = 2,
    ) -> None:
        self._api_key = api_key.strip()
        self.model_name = _normalize_gemini_model_id(model)
        self._timeout = timeout_seconds
        self._max_retries = max_retries

    def is_configured(self) -> bool:
        return bool(self._api_key)

    def _build_payload(
        self,
        system_prompt: str,
        history: list[ChatTurn],
        user_message: str,
    ) -> dict:
        contents = [
            {
                "role": "model" if turn.role == "assistant" else "user",
                "parts": [{"text": turn.content}],
            }
            for turn in history
        ]
        # Always end on a user turn (Gemini 3.5+ rejects prefilled trailing model turns).
        contents.append({"role": "user", "parts": [{"text": user_message}]})
        # Omit deprecated sampling params (temperature, top_p, top_k) per Gemini 3.5+ docs.
        return {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
        }

    def _headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "x-goog-api-key": self._api_key,
        }

    async def generate(
        self,
        *,
        system_prompt: str,
        history: list[ChatTurn],
        user_message: str,
    ) -> LLMResult:
        if not self.is_configured():
            raise ProviderNotConfiguredError("GEMINI_API_KEY is not configured on the backend.")

        url = f"{self._BASE_URL}/{self.model_name}:generateContent"
        payload = self._build_payload(system_prompt, history, user_message)
        start = time.perf_counter()

        last_exc: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.post(url, json=payload, headers=self._headers())
            except httpx.TimeoutException as exc:
                last_exc = exc
                if attempt < self._max_retries:
                    await asyncio.sleep(_retry_delay_seconds(None, attempt))
                    continue
                raise ProviderTimeoutError("Gemini API request timed out.") from exc
            except httpx.RequestError as exc:
                last_exc = exc
                if attempt < self._max_retries:
                    await asyncio.sleep(_retry_delay_seconds(None, attempt))
                    continue
                raise ProviderRequestError("Unable to reach the Gemini API.") from exc

            if response.status_code in _RETRYABLE_STATUS_CODES and attempt < self._max_retries:
                await asyncio.sleep(_retry_delay_seconds(response, attempt))
                continue

            if response.status_code >= 400:
                logger.warning("Gemini API returned HTTP %s", response.status_code)
                raise ProviderRequestError(
                    _classify_gemini_error(response.status_code, self.model_name)
                )

            data = response.json()
            candidates = data.get("candidates") or []
            if not candidates:
                raise ProviderRequestError("Gemini API returned no response candidates.")
            parts = candidates[0].get("content", {}).get("parts") or []
            text = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
            if not text:
                raise ProviderRequestError("Gemini API returned an empty response.")

            usage = data.get("usageMetadata") or {}
            latency_ms = int((time.perf_counter() - start) * 1000)
            return LLMResult(
                text=text,
                provider=self.provider_name,
                model=self.model_name,
                prompt_tokens=usage.get("promptTokenCount"),
                completion_tokens=usage.get("candidatesTokenCount"),
                total_tokens=usage.get("totalTokenCount"),
                latency_ms=latency_ms,
            )

        raise ProviderRequestError("Gemini API request failed after retries.") from last_exc

    async def stream(
        self,
        *,
        system_prompt: str,
        history: list[ChatTurn],
        user_message: str,
    ) -> AsyncIterator[str]:
        if not self.is_configured():
            raise ProviderNotConfiguredError("GEMINI_API_KEY is not configured on the backend.")

        url = f"{self._BASE_URL}/{self.model_name}:streamGenerateContent?alt=sse"
        payload = self._build_payload(system_prompt, history, user_message)

        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                async with client.stream("POST", url, json=payload, headers=self._headers()) as resp:
                    if resp.status_code >= 400:
                        logger.warning("Gemini streaming returned HTTP %s", resp.status_code)
                        raise ProviderRequestError(
                            _classify_gemini_error(
                                resp.status_code, self.model_name, streaming=True
                            )
                        )
                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        raw = line[5:].strip()
                        if not raw or raw == "[DONE]":
                            continue
                        try:
                            chunk = json.loads(raw)
                        except json.JSONDecodeError:
                            continue
                        candidates = chunk.get("candidates") or []
                        if not candidates:
                            continue
                        parts = candidates[0].get("content", {}).get("parts") or []
                        delta = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
                        if delta:
                            yield delta
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Gemini streaming request timed out.") from exc
        except httpx.RequestError as exc:
            raise ProviderRequestError("Unable to reach the Gemini API.") from exc


class OpenAIProvider(LLMProvider):
    """OpenAI Chat Completions REST API adapter."""

    provider_name = "openai"
    _ENDPOINT = "https://api.openai.com/v1/chat/completions"

    def __init__(
        self,
        api_key: str,
        model: str,
        timeout_seconds: float = 45.0,
        max_retries: int = 2,
    ) -> None:
        self._api_key = api_key.strip()
        self.model_name = model.strip() or DEFAULT_OPENAI_MODEL
        self._timeout = timeout_seconds
        self._max_retries = max_retries

    def is_configured(self) -> bool:
        return bool(self._api_key)

    def _build_messages(
        self,
        system_prompt: str,
        history: list[ChatTurn],
        user_message: str,
    ) -> list[dict[str, str]]:
        messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
        for turn in history:
            messages.append({"role": turn.role, "content": turn.content})
        messages.append({"role": "user", "content": user_message})
        return messages

    def _headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._api_key}",
        }

    async def generate(
        self,
        *,
        system_prompt: str,
        history: list[ChatTurn],
        user_message: str,
    ) -> LLMResult:
        if not self.is_configured():
            raise ProviderNotConfiguredError("OPENAI_API_KEY is not configured on the backend.")

        payload = {
            "model": self.model_name,
            "messages": self._build_messages(system_prompt, history, user_message),
            "temperature": 0.4,
        }
        start = time.perf_counter()

        last_exc: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.post(
                        self._ENDPOINT, json=payload, headers=self._headers()
                    )
            except httpx.TimeoutException as exc:
                last_exc = exc
                if attempt < self._max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                raise ProviderTimeoutError("OpenAI API request timed out.") from exc
            except httpx.RequestError as exc:
                last_exc = exc
                if attempt < self._max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                raise ProviderRequestError("Unable to reach the OpenAI API.") from exc

            if response.status_code in _RETRYABLE_STATUS_CODES and attempt < self._max_retries:
                await asyncio.sleep(0.5 * (2**attempt))
                continue

            if response.status_code >= 400:
                logger.warning("OpenAI API returned HTTP %s", response.status_code)
                raise ProviderRequestError(
                    f"OpenAI API rejected the request (HTTP {response.status_code})."
                )

            data = response.json()
            choices = data.get("choices") or []
            if not choices:
                raise ProviderRequestError("OpenAI API returned no response choices.")
            text = (choices[0].get("message", {}).get("content") or "").strip()
            if not text:
                raise ProviderRequestError("OpenAI API returned an empty response.")

            usage = data.get("usage") or {}
            latency_ms = int((time.perf_counter() - start) * 1000)
            return LLMResult(
                text=text,
                provider=self.provider_name,
                model=data.get("model") or self.model_name,
                prompt_tokens=usage.get("prompt_tokens"),
                completion_tokens=usage.get("completion_tokens"),
                total_tokens=usage.get("total_tokens"),
                latency_ms=latency_ms,
            )

        raise ProviderRequestError("OpenAI API request failed after retries.") from last_exc

    async def stream(
        self,
        *,
        system_prompt: str,
        history: list[ChatTurn],
        user_message: str,
    ) -> AsyncIterator[str]:
        if not self.is_configured():
            raise ProviderNotConfiguredError("OPENAI_API_KEY is not configured on the backend.")

        payload = {
            "model": self.model_name,
            "messages": self._build_messages(system_prompt, history, user_message),
            "temperature": 0.4,
            "stream": True,
        }
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                async with client.stream(
                    "POST", self._ENDPOINT, json=payload, headers=self._headers()
                ) as resp:
                    if resp.status_code >= 400:
                        logger.warning("OpenAI streaming returned HTTP %s", resp.status_code)
                        raise ProviderRequestError(
                            f"OpenAI API rejected the streaming request (HTTP {resp.status_code})."
                        )
                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        raw = line[5:].strip()
                        if not raw or raw == "[DONE]":
                            break
                        try:
                            chunk = json.loads(raw)
                        except json.JSONDecodeError:
                            continue
                        choices = chunk.get("choices") or []
                        if not choices:
                            continue
                        delta = choices[0].get("delta", {}).get("content") or ""
                        if delta:
                            yield delta
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("OpenAI streaming request timed out.") from exc
        except httpx.RequestError as exc:
            raise ProviderRequestError("Unable to reach the OpenAI API.") from exc


def build_llm_provider(settings: Settings) -> LLMProvider:
    """Build the configured LLM provider adapter from application settings."""
    provider = settings.ai_provider.lower()
    if provider == "gemini":
        return GeminiProvider(
            api_key=settings.gemini_api_key.get_secret_value(),
            model=settings.ai_model or DEFAULT_GEMINI_MODEL,
            timeout_seconds=settings.ai_request_timeout_seconds,
            max_retries=settings.ai_max_retries,
        )
    if provider == "openai":
        return OpenAIProvider(
            api_key=settings.openai_api_key.get_secret_value(),
            model=settings.ai_model or DEFAULT_OPENAI_MODEL,
            timeout_seconds=settings.ai_request_timeout_seconds,
            max_retries=settings.ai_max_retries,
        )
    raise ProviderNotConfiguredError(
        f"AI provider '{settings.ai_provider}' adapter is not implemented yet. "
        "Set AI_PROVIDER=gemini or AI_PROVIDER=openai in backend/.env."
    )


def get_ai_status(settings: Settings) -> dict:
    """Return non-sensitive AI provider configuration flags."""
    gemini_ready = bool(settings.gemini_api_key.get_secret_value().strip())
    openai_ready = bool(settings.openai_api_key.get_secret_value().strip())
    active = settings.ai_provider.lower()
    if active == "gemini":
        configured = gemini_ready
        model = settings.ai_model or DEFAULT_GEMINI_MODEL
        missing = [] if gemini_ready else ["GEMINI_API_KEY"]
    elif active == "openai":
        configured = openai_ready
        model = settings.ai_model or DEFAULT_OPENAI_MODEL
        missing = [] if openai_ready else ["OPENAI_API_KEY"]
    else:
        configured = False
        model = settings.ai_model or ""
        missing = ["AI_PROVIDER (use 'gemini' or 'openai')"]

    return {
        "configured": configured,
        "provider": active,
        "model": model,
        "available_providers": {
            "gemini": gemini_ready,
            "openai": openai_ready,
        },
        "missing_env_vars": missing,
    }
