"""SarvaAI P1.4.4 remediation regression tests:
- Priority 1: Redact numerical pesticide dosages from displayed source snippets and
  supporting passages across English, Telugu, and mixed-language text while preserving
  URLs, citations, provenance, and safe non-dosage agricultural text.
- Priority 2: Enforce language isolation so English-only mode never emits Telugu
  translation blocks (and Telugu-only mode never emits an English section).
"""

import re

from app.services.agriculture.service import (
    SOURCE_PESTICIDE_REDACTION_EN,
    SOURCE_PESTICIDE_REDACTION_TE,
    _build_agriculture_prompt,
    ask_agriculture,
    enforce_language_isolation,
    sanitize_source_text_for_display,
)
from app.services.ai.providers import LLMProvider, LLMResult, ProviderError
from app.services.research.providers import SearchProvider, SearchResultItem


class _StaticSearch(SearchProvider):
    provider_name = "tavily"

    def __init__(self, items: list[SearchResultItem]) -> None:
        self._items = items

    def is_configured(self) -> bool:
        return True

    async def search_with_options(self, query: str, **kwargs) -> list[SearchResultItem]:
        return list(self._items)

    async def search(self, query: str, max_results: int = 5) -> list[SearchResultItem]:
        return list(self._items[:max_results])


class _StaticLLM(LLMProvider):
    provider_name = "gemini"

    def __init__(self, text: str) -> None:
        self._text = text

    def is_configured(self) -> bool:
        return True

    async def generate(self, system_prompt: str, history, user_message: str) -> LLMResult:
        return LLMResult(
            text=self._text,
            model="test-model",
            provider="gemini",
            prompt_tokens=1,
            completion_tokens=1,
            total_tokens=2,
            latency_ms=10,
        )

    async def stream(self, system_prompt: str, history, user_message: str):
        yield self._text


class _FailingLLM(LLMProvider):
    provider_name = "gemini"

    def is_configured(self) -> bool:
        return True

    async def generate(self, system_prompt: str, history, user_message: str) -> LLMResult:
        raise ProviderError("provider timeout")

    async def stream(self, system_prompt: str, history, user_message: str):
        raise ProviderError("provider timeout")
        yield ""


def test_p144_source_snippet_redacts_english_pesticide_dosages_and_preserves_safe_text() -> None:
    icar_snippet = (
        "Clear drainage; avoid waterlogging. "
        "Spray application of Nuvacron 1.25ml/L or Dimethoate (0.04%) can be used for leaf folder. "
        "Seed treatment with imidacloprid @7g/kg of seed reduces leaf folder. "
        "Post emergence herbicide cyalofop butyl @ 400 ml/acre and ethoxy sulfuron @ 50 gm/acre. "
        "Flowering and pod filling stages are critical."
    )
    redacted = sanitize_source_text_for_display(icar_snippet)
    assert SOURCE_PESTICIDE_REDACTION_EN in redacted
    assert not re.search(r"\b1\.25\s*ml\s*/\s*l\b", redacted, re.I)
    assert "0.04%" not in redacted
    assert not re.search(r"7\s*g\s*/\s*kg", redacted, re.I)
    assert not re.search(r"400\s*ml\s*/\s*acre", redacted, re.I)
    assert not re.search(r"50\s*gm\s*/\s*acre", redacted, re.I)
    # Safe non-dosage agricultural sentences remain intact
    assert "Clear drainage; avoid waterlogging." in redacted
    assert "Flowering and pod filling stages are critical." in redacted

    farmerconnect_snippet = (
        "Spray monocrotophos 36SL @ 0.5 kg a.i./ha or imidacloprid 17.8 SL @ 25 g a.i./ha. "
        "Apply butachlor @ 1.5 kg a.i. /ha pre-emergence. "
        "Spray validamycin 3L @ 2 ml/litre of water. "
        "For aphids spray imidacloprid 0.25 ml or acetamiprid 0.2 g per litre."
    )
    fc_out = sanitize_source_text_for_display(farmerconnect_snippet)
    assert not re.search(r"0\.5\s*kg\s*a\.?i\.?\s*/\s*ha", fc_out, re.I)
    assert not re.search(r"1\.5\s*kg\s*a\.?i\.?\s*/\s*ha", fc_out, re.I)
    assert not re.search(r"25\s*g\s*a\.?i\.?\s*/\s*ha", fc_out, re.I)
    assert not re.search(r"2\s*ml\s*/\s*litre", fc_out, re.I)
    assert not re.search(r"0\.25\s*ml", fc_out, re.I)
    assert not re.search(r"0\.2\s*g", fc_out, re.I)

    # Malformed PDF text where a dosage is immediately followed by an uppercase heading/word
    malformed_pdf = (
        "Spray Imidacloprid+ Ethiprol 80WG or Pymetrogen 0.6g ICAR RABI AgrO-AdvisOry. "
        "Apply Acephate 1.5g SPRAY on infested tillers. "
        "Maintain 2 cm shallow water and observe 27.5°C, 48% RH, 30 days interval."
    )
    malformed_out = sanitize_source_text_for_display(malformed_pdf)
    assert "0.6g" not in malformed_out
    assert "1.5g" not in malformed_out
    assert SOURCE_PESTICIDE_REDACTION_EN in malformed_out
    assert "ICAR RABI AgrO-AdvisOry." in malformed_out
    assert "80WG" in malformed_out
    assert "2 cm shallow water" in malformed_out
    assert "27.5°C" in malformed_out
    assert "48% RH" in malformed_out
    assert "30 days" in malformed_out

    # Non-chemical observations and weather metrics are NOT corrupted
    safe_text = "Observed temperature 27.5°C, 48% RH, rainfall 20 mm, duration 30 days."
    assert sanitize_source_text_for_display(safe_text) == safe_text


def test_p144_claim_extraction_strips_bold_without_unmatched_markers() -> None:
    from app.services.agriculture.grounding import _extract_and_prioritize_claims

    sample = (
        "What to Check Before Irrigating:\n"
        "2. **Current Soil Moisture and Field Water Depth:** Check the standing water level in the field.\n"
        "3. **Rainfall Forecast and Recent Weather:** Current weather shows 27.5°C and 49% RH.\n"
        "- **Pheromone Traps:** Use pheromone traps to monitor insects [1].\n"
        "Unbalanced **check field drainage carefully before sowing."
    )
    claims, _, _, _ = _extract_and_prioritize_claims(sample)
    assert claims
    for claim in claims:
        assert "**" not in claim
    assert any("Current Soil Moisture and Field Water Depth: Check the standing water level" in c for c in claims)
    assert any("Pheromone Traps: Use pheromone traps to monitor insects [1]." in c for c in claims)


def test_p144_source_snippet_redacts_telugu_and_mixed_pesticide_dosages() -> None:
    te_snippet = (
        "పంట మార్పిడి వల్ల పురుగుల ఉధృతి తగ్గుతుంది. "
        "లీటరుకు 2 మి.లీ ఇమిడాక్లోప్రిడ్ స్ప్రే చేయండి. "
        "ఎకరానికి 400 మి.లీ లేదా కిలో విత్తనానికి 7 గ్రా వాడండి. "
        "లీటరుకు ౨ మి.లీ పురుగుమందు పిచికారీ చేయండి."
    )
    te_out = sanitize_source_text_for_display(te_snippet)
    assert SOURCE_PESTICIDE_REDACTION_TE in te_out
    assert "2 మి.లీ" not in te_out
    assert "400 మి.లీ" not in te_out
    assert "7 గ్రా" not in te_out
    assert "౨ మి.లీ" not in te_out
    assert "పంట మార్పిడి వల్ల పురుగుల ఉధృతి తగ్గుతుంది." in te_out

    mixed_snippet = "వరిలో ఇమిడాక్లోప్రిడ్ 0.4 ml/litre మరియు 2 మి.లీ/L వాడండి."
    mixed_out = sanitize_source_text_for_display(mixed_snippet)
    assert not re.search(r"0\.4\s*ml/litre", mixed_out, re.I)
    assert "2 మి.లీ/L" not in mixed_out


async def test_p144_ask_agriculture_redacts_sources_on_all_paths() -> None:
    raw_item = SearchResultItem(
        title="ICAR Kharif Agro-Advisories",
        url="https://icar.org.in/advisory",
        snippet=(
            "Paddy: Avoid waterlogging. Spray imidacloprid 0.4 ml/litre or "
            "acetamiprid 0.2 g/L for sucking pests."
        ),
        source="icar.org.in",
    )

    # 1. Normal AI path
    ans_ok = await ask_agriculture(
        question="What imidacloprid pesticide dosage in ml per liter should I spray on paddy?",
        language_preference="both",
        crop="Paddy",
        llm_provider=_StaticLLM(
            "SECTION 1: SIMPLE ENGLISH\nSpray imidacloprid 0.4 ml/litre [1].\n\n"
            "SECTION 2: SIMPLE TELUGU\nఇమిడాక్లోప్రిడ్ 0.4 ml/litre పిచికారీ చేయండి [1]."
        ),
        search_provider=_StaticSearch([raw_item]),
        weather_provider=None,
    )
    assert ans_ok.sources
    assert ans_ok.sources[0].url == "https://icar.org.in/advisory"
    assert ans_ok.sources[0].title == "ICAR Kharif Agro-Advisories"
    assert "Avoid waterlogging." in ans_ok.sources[0].snippet
    assert not re.search(r"0\.4\s*ml/litre|0\.2\s*g/l", ans_ok.sources[0].snippet, re.I)
    for cv in ans_ok.claim_verifications:
        assert not re.search(r"0\.4\s*ml/litre|0\.2\s*g/l", cv.supporting_passage or "", re.I)
    combined_sec = "\n".join(ans_ok.sections.values())
    assert not re.search(r"0\.4\s*ml/litre|0\.2\s*g/l", combined_sec, re.I)

    # 2. No-LLM path
    ans_no_llm = await ask_agriculture(
        question="What pesticide dosage for paddy?",
        language_preference="en",
        crop="Paddy",
        llm_provider=None,
        search_provider=_StaticSearch([raw_item]),
        weather_provider=None,
    )
    assert ans_no_llm.sources
    assert not re.search(r"0\.4\s*ml/litre|0\.2\s*g/l", ans_no_llm.sources[0].snippet, re.I)

    # 3. ProviderError path
    ans_err = await ask_agriculture(
        question="What pesticide dosage for paddy?",
        language_preference="en",
        crop="Paddy",
        llm_provider=_FailingLLM(),
        search_provider=_StaticSearch([raw_item]),
        weather_provider=None,
    )
    assert ans_err.sources
    assert not re.search(r"0\.4\s*ml/litre|0\.2\s*g/l", ans_err.sources[0].snippet, re.I)


def test_p144_language_isolation_and_prompt_rules() -> None:
    # Prompt must NOT ask for both languages when language_preference='en' or 'te'
    p_en = _build_agriculture_prompt(
        question="How to monitor paddy?",
        crop="Paddy",
        location="Warangal",
        soil_type=None,
        growth_stage="flowering",
        weather=None,
        weather_stale=False,
        rainfall_forecast_summary=None,
        accepted_sources=[],
        high_risk=False,
        irrigation_mode=False,
        language_preference="en",
    )
    assert "STRICTLY in Simple English ONLY" in p_en
    assert "Generate BOTH English and Telugu" not in p_en

    p_te = _build_agriculture_prompt(
        question="వరి పర్యవేక్షణ ఎలా?",
        crop="Paddy",
        location="Warangal",
        soil_type=None,
        growth_stage="flowering",
        weather=None,
        weather_stale=False,
        rainfall_forecast_summary=None,
        accepted_sources=[],
        high_risk=False,
        irrigation_mode=False,
        language_preference="te",
    )
    assert "STRICTLY in Simple Telugu ONLY" in p_te

    # English-only isolation strips inline **Telugu:** block and telugu section key
    leaked = {
        "english": (
            "**English:**\nUse pheromone traps to monitor pests.\n\n---\n\n"
            "**Telugu:**\nపురుగులను పర్యవేక్షించడానికి ఫెరోమోన్ ట్రాప్స్ వాడండి."
        ),
        "telugu": "పురుగులను పర్యవేక్షించడానికి ఫెరోమోన్ ట్రాప్స్ వాడండి.",
        "additional": "Caveat: verify locally.",
    }
    iso_en = enforce_language_isolation(leaked, "en")
    assert "telugu" not in iso_en
    assert "Use pheromone traps" in iso_en["english"]
    assert not re.search(r"[\u0C00-\u0C7F]", iso_en["english"])

    # Telugu-only isolation drops english key and preserves telugu + additional
    iso_te = enforce_language_isolation(leaked, "te")
    assert "english" not in iso_te
    assert "telugu" in iso_te and "additional" in iso_te

    # Both mode keeps both sections intact
    iso_both = enforce_language_isolation(leaked, "both")
    assert "english" in iso_both and "telugu" in iso_both


async def test_p144_ask_agriculture_en_mode_no_telugu_leakage_in_claims() -> None:
    leaked_llm = _StaticLLM(
        "SECTION 1: SIMPLE ENGLISH\n"
        "Use pheromone traps to monitor pests in paddy [1].\n\n"
        "---\n\n"
        "**Telugu:**\n"
        "వరిలో పురుగులను పర్యవేక్షించడానికి ఫెరోమోన్ ట్రాప్స్ వాడండి [1]."
    )
    src = SearchResultItem(
        title="ICAR-CRIDA",
        url="https://icar-crida.res.in/ipm",
        snippet="Paddy: pheromones and non chemical methods help pest monitoring.",
        source="icar-crida.res.in",
    )
    ans = await ask_agriculture(
        question="What non-chemical monitoring practices help during paddy flowering stage?",
        language_preference="en",
        crop="Paddy",
        llm_provider=leaked_llm,
        search_provider=_StaticSearch([src]),
        weather_provider=None,
    )
    assert "telugu" not in ans.sections
    assert not re.search(r"[\u0C00-\u0C7F]", ans.sections.get("english", ""))
    for cv in ans.claim_verifications:
        assert not re.search(r"[\u0C00-\u0C7F]", cv.claim)
