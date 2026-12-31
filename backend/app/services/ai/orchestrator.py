"""Centralized AI orchestration service for bilingual SarvaAI conversations."""

from collections.abc import AsyncIterator
from dataclasses import dataclass

from app.services.ai.language_service import (
    detect_input_language,
    format_sections_as_plain_text,
    parse_structured_sections,
)
from app.services.ai.prompt_manager import build_system_prompt, detect_domain
from app.services.ai.providers import ChatTurn, LLMProvider, ProviderNotConfiguredError


@dataclass(frozen=True)
class OrchestratedAnswer:
    detected_language: str
    detected_domain: str
    provider: str
    model: str
    plain_text: str
    sections: dict[str, str]
    tokens_used: int | None
    latency_ms: int


class AIOrchestrator:
    """Coordinates language detection, domain routing, prompting, and provider calls."""

    def __init__(self, provider: LLMProvider) -> None:
        self._provider = provider

    def ensure_ready(self) -> None:
        if not self._provider.is_configured():
            env_name = "GEMINI_API_KEY" if self._provider.provider_name == "gemini" else "OPENAI_API_KEY"
            raise ProviderNotConfiguredError(
                f"AI provider '{self._provider.provider_name}' is not configured. "
                f"Set {env_name} in backend/.env."
            )

    async def answer(
        self,
        *,
        message: str,
        history: list[ChatTurn],
        language_preference: str = "both",
        explicit_domain: str | None = None,
    ) -> OrchestratedAnswer:
        self.ensure_ready()
        detected_lang = detect_input_language(message)
        detected_domain = detect_domain(message, explicit_domain)
        system_prompt = build_system_prompt(language_preference, detected_domain)

        result = await self._provider.generate(
            system_prompt=system_prompt,
            history=history[-12:],
            user_message=message,
        )
        sections = parse_structured_sections(result.text, language_preference)
        plain = format_sections_as_plain_text(sections, fallback=result.text)

        return OrchestratedAnswer(
            detected_language=detected_lang,
            detected_domain=detected_domain,
            provider=result.provider,
            model=result.model,
            plain_text=plain,
            sections=sections,
            tokens_used=result.total_tokens,
            latency_ms=result.latency_ms,
        )

    def prepare_stream(
        self,
        *,
        message: str,
        history: list[ChatTurn],
        language_preference: str = "both",
        explicit_domain: str | None = None,
    ) -> tuple[str, str, AsyncIterator[str]]:
        self.ensure_ready()
        detected_lang = detect_input_language(message)
        detected_domain = detect_domain(message, explicit_domain)
        system_prompt = build_system_prompt(language_preference, detected_domain)
        stream_iter = self._provider.stream(
            system_prompt=system_prompt,
            history=history[-12:],
            user_message=message,
        )
        return detected_lang, detected_domain, stream_iter
