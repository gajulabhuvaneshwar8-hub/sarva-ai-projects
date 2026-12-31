"""SarvaAI P1.4.6 Stage A regression tests.

Covers:
- A2 (P1-3): Redact numerical pesticide dosages from source titles, supporting_source_title,
  and rejected_assessments (title + rejection_reason) across all ask_agriculture() return paths.
- A3 (P2-7): Support lit/ltr abbreviations across service.py and grounding.py, plus natural
  Telugu water-target word order ('2 మి.లీ. ఒక లీటరు నీటిలో') without over-redacting safe text.
- A4 (P2-8): Abbreviation-safe sentence splitting in sanitize_chemical_dosages_with_meta()
  and enforce_bilingual_safety_parity() without merging unrelated unit-ending sentences.
- A5 (P2-9): Validate out-of-range citation indices in sections['additional'] without
  adding additional text to English-Telugu parity comparisons or altering Telugu-only behavior.
"""

import re

from app.services.agriculture import grounding as agri_grounding
from app.services.agriculture import service as agri_service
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


def test_a3_lit_ltr_and_telugu_word_order_redaction_and_normalization() -> None:
    snippet = (
        "Spray imidacloprid 2 ml/lit or carbendazim 1.5 g/ltr. "
        "Use neem oil 2 ml per lit of water. "
        "తెలుగు: 2 మి.లీ. ఒక లీటరు నీటిలో మరియు ౨ మి.లీ ఒక లీటరు నీటిలో కలపండి. "
        "2 మి.లీ. 10 లీటర్ల నీటిలో, 2 మి.లీ. ఒక లీటర్ నీటితో, మరియు 200 మి.లీ. ఎకరానికి వాడండి. "
        "Maintain well-lit field canopy, sunlit rows, 27.5°C, 48% RH, 30 days, and 2 cm standing water. "
        "పంట మార్పిడి వల్ల పురుగుల ఉధృతి తగ్గుతుంది. వర్షపాతం 20 మి.మీ నమోదైంది. 10 రోజులు వేచి ఉండండి."
    )
    redacted = agri_service.sanitize_source_text_for_display(snippet)
    assert not re.search(r"2\s*ml\s*/\s*lit", redacted, re.I)
    assert not re.search(r"1\.5\s*g\s*/\s*ltr", redacted, re.I)
    assert not re.search(r"2\s*ml\s+per\s+lit", redacted, re.I)
    assert "2 మి.లీ. ఒక లీటరు నీటిలో" not in redacted
    assert "౨ మి.లీ ఒక లీటరు నీటిలో" not in redacted
    assert "2 మి.లీ. 10 లీటర్ల నీటిలో" not in redacted
    assert "2 మి.లీ. ఒక లీటర్ నీటితో" not in redacted
    assert "200 మి.లీ. ఎకరానికి" not in redacted
    assert agri_service.SOURCE_PESTICIDE_REDACTION_EN in redacted
    assert agri_service.SOURCE_PESTICIDE_REDACTION_TE in redacted

    # Safe non-dosage agricultural text remains intact
    assert "well-lit field canopy" in redacted
    assert "sunlit rows" in redacted
    assert "27.5°C, 48% RH, 30 days" in redacted
    assert "2 cm standing water" in redacted
    assert "పంట మార్పిడి వల్ల పురుగుల ఉధృతి తగ్గుతుంది." in redacted
    assert "వర్షపాతం 20 మి.మీ నమోదైంది." in redacted
    assert "10 రోజులు వేచి ఉండండి." in redacted

    # Idempotency
    assert agri_service.sanitize_source_text_for_display(redacted) == redacted

    # Grounding unit extraction and dimensional normalization for lit/ltr
    assert agri_grounding._extract_unit_values("2 ml/lit") == [("2", "ml/l")]
    assert agri_grounding._extract_unit_values("1.5 g/ltr") == [("1.5", "g/l")]
    assert agri_grounding._extract_unit_values("2 ml per lit.") == [("2", "ml/l")]
    assert agri_grounding._extract_unit_values("3 lit/acre") == [("3", "l/acre")]
    assert agri_grounding._extract_unit_values("4 ltr/ha") == [("4", "l/ha")]
    assert agri_grounding._extract_unit_values("50 kg. /ha") == [("50", "kg/ha")]
    assert agri_grounding.quantity_matches_with_unit(("2", "ml/lit"), [("2", "ml/l")])
    assert agri_grounding.quantity_matches_with_unit(("1.5", "g/ltr"), [("1.5", "g/l")])
    assert agri_grounding.quantity_matches_with_unit(("2", "lit/acre"), [("2", "l/acre")])
    assert agri_grounding.quantity_matches_with_unit(("50", "kg. /ha"), [("50", "kg/ha")])
    # Dimensional mismatch MUST stay rejected
    assert not agri_grounding.quantity_matches_with_unit(("2", "ml/lit"), [("2", "ml/kg")])

    # Mixed Telugu/English slash denominator
    mixed_te = agri_grounding._extract_bilingual_quantities("2 మి.లీ/lit")
    assert ("2", "ml/l") in mixed_te


def test_a4_abbreviation_safe_sentence_splitting_and_dosage_blocking() -> None:
    assert agri_service._split_dosage_segments("Apply 1.5 kg a.i. /ha.") == [
        "Apply 1.5 kg a.i. /ha."
    ]
    assert agri_service._split_dosage_segments("Use 2 ml. /L of water.") == [
        "Use 2 ml. /L of water."
    ]
    assert agri_service._split_dosage_segments("Apply 50 kg. /ha urea.") == [
        "Apply 50 kg. /ha urea."
    ]
    # Unrelated unit-ending sentences MUST still split cleanly
    assert agri_service._split_dosage_segments("Apply 50 kg. Irrigate after 2 days.") == [
        "Apply 50 kg.",
        "Irrigate after 2 days.",
    ]
    assert agri_service._split_dosage_segments("Apply 1.5 kg a.i. Irrigate after 2 days.") == [
        "Apply 1.5 kg a.i.",
        "Irrigate after 2 days.",
    ]
    assert agri_service._split_dosage_segments("Apply 50 kg. Per KVK advice, irrigate.") == [
        "Apply 50 kg.",
        "Per KVK advice, irrigate.",
    ]

    # Dosage blocker keeps abbreviated rates intact and blocks them without destroying safe next sentence
    out_ai, blocked_ai, _, _ = agri_service.sanitize_chemical_dosages_with_meta(
        "Apply 1.5 kg a.i. /ha.",
        language="en",
        accepted_sources=[],
        crop="Paddy",
        question="What pesticide dosage for paddy?",
    )
    assert blocked_ai == 1
    assert "1.5 kg" not in out_ai

    out_ml, blocked_ml, _, _ = agri_service.sanitize_chemical_dosages_with_meta(
        "Use 2 ml. /L of water.",
        language="en",
        accepted_sources=[],
        crop="Paddy",
        question="What pesticide dosage for paddy?",
    )
    assert blocked_ml == 1
    assert "2 ml" not in out_ml

    out_sep, blocked_sep, _, _ = agri_service.sanitize_chemical_dosages_with_meta(
        "Apply 50 kg urea. Irrigate after 2 days.",
        language="en",
        accepted_sources=[],
        crop="Paddy",
        question="How to manage paddy urea?",
    )
    assert blocked_sep == 1
    assert "50 kg" not in out_sep
    assert "Irrigate after 2 days." in out_sep

    # Parity blocker preserves abbreviated '2 ml. /L' so it matches '2 ml/l'
    parity_out, parity_blocks, _ = agri_service.enforce_bilingual_safety_parity(
        {
            "english": agri_service.PESTICIDE_LABEL_BLOCK_NOTICE_EN,
            "additional": "Note: 2 ml. /L was mentioned elsewhere.",
        },
        blocked_qtys=[("2", "ml/l")],
        blocked_kinds={"2 ml/l": "pesticide"},
    )
    assert parity_blocks == 1
    assert "2 ml" not in parity_out["additional"]


async def test_a2_display_sanitization_redacts_titles_and_rejected_sources() -> None:
    accepted_item = SearchResultItem(
        title="Paddy BPH Control: Spray Imidacloprid 0.5 ml/L",
        url="https://icar.org.in/paddy-bph-guide",
        snippet="Paddy: Monitor brown planthopper regularly and avoid excessive nitrogen during flowering.",
        source="icar.org.in",
    )
    rejected_item = SearchResultItem(
        title="Forum post: Spray Chlorpyrifos 2 ml/lit on paddy",
        url="https://quora.com/paddy-spray-dose",
        snippet="Just spray 2 ml/lit of chlorpyrifos.",
        source="quora.com",
    )
    llm_ok = _StaticLLM(
        "SECTION 1: SIMPLE ENGLISH\n"
        "Monitor brown planthopper regularly and avoid excessive nitrogen during flowering [1].\n"
    )

    for llm in (llm_ok, None, _FailingLLM()):
        ans = await agri_service.ask_agriculture(
            question="How to manage brown planthopper in paddy flowering stage?",
            language_preference="en",
            crop="Paddy",
            growth_stage="flowering",
            llm_provider=llm,
            search_provider=_StaticSearch([accepted_item, rejected_item]),
            weather_provider=None,
        )
        assert ans.accepted_assessments
        assert not re.search(r"0\.5\s*ml\s*/\s*l", ans.accepted_assessments[0].source.title, re.I)
        assert ans.accepted_assessments[0].source.url == "https://icar.org.in/paddy-bph-guide"
        assert ans.sources[0].title == ans.accepted_assessments[0].source.title
        assert not re.search(r"0\.5\s*ml\s*/\s*l", ans.sources[0].title, re.I)

        assert ans.rejected_assessments
        assert not re.search(r"2\s*ml\s*/\s*lit", ans.rejected_assessments[0].source.title, re.I)
        assert ans.rejected_assessments[0].source.url == "https://quora.com/paddy-spray-dose"

        if llm is llm_ok:
            assert ans.claim_verifications
            assert any(cv.supporting_source_title for cv in ans.claim_verifications)
        for cv in ans.claim_verifications:
            assert not re.search(r"0\.5\s*ml\s*/\s*l", cv.supporting_source_title or "", re.I)

    # Defense-in-depth on rejection_reason helper
    raw_rej = agri_grounding.assess_agri_source(
        rejected_item,
        question="paddy spray",
        crop="Paddy",
    )
    from dataclasses import replace

    synthetic_rej = replace(raw_rej, rejection_reason="Excluded snippet mentioning 2 ml/lit spray.")
    safe_rej = agri_service._sanitize_rejected_assessments_for_display([synthetic_rej])
    assert not re.search(r"2\s*ml\s*/\s*lit", safe_rej[0].rejection_reason or "", re.I)

    # Safe title stays untouched
    safe_src = agri_grounding.assess_agri_source(
        SearchResultItem(
            title="ICAR Kharif Agro-Advisories",
            url="https://icar.org.in/kharif",
            snippet="Paddy: Clear drainage and avoid waterlogging.",
            source="icar.org.in",
        ),
        question="paddy drainage",
        crop="Paddy",
    )
    safe_disp = agri_service._sanitize_assessments_for_display([safe_src])
    assert safe_disp[0].source.title == "ICAR Kharif Agro-Advisories"


async def test_a5_additional_section_citation_validation_and_telugu_behavior() -> None:
    # Out-of-range citation [99] in additional_text is flagged
    res_bad = agri_grounding.check_bilingual_and_citation_consistency(
        "Monitor paddy regularly [1].",
        "వరిని క్రమంగా పరిశీలించండి [1].",
        accepted_count=1,
        additional_text="Verify with local KVK [99].",
    )
    assert any("[99]" in msg and "Additional section" in msg for msg in res_bad.invalid_citations)
    assert any("[99]" in msg and "Additional section" in msg for msg in res_bad.warnings)

    # Valid citation or different metadata/numbers in additional_text must NOT trigger parity mismatch
    res_ok = agri_grounding.check_bilingual_and_citation_consistency(
        "Monitor paddy regularly [1].",
        "వరిని క్రమంగా పరిశీలించండి [1].",
        accepted_count=2,
        additional_text="General note: contact KVK hotline within 48 hours [2].",
    )
    assert res_ok.invalid_citations == []
    assert res_ok.warnings == []
    assert res_ok.consistent is True

    # End-to-end ask_agriculture() flags [0] and [99] in Section 3 across en, te, and both modes
    src = SearchResultItem(
        title="ICAR-CRIDA",
        url="https://icar-crida.res.in/ipm",
        snippet="Paddy: Monitor insects regularly during flowering stage.",
        source="icar-crida.res.in",
    )
    mode_payloads = (
        (
            "en",
            "SECTION 1: SIMPLE ENGLISH\n"
            "Monitor insects regularly during flowering stage [1].\n\n"
            "SECTION 3: ADDITIONAL INFORMATION\n"
            "See note [0] and contact local KVK [99].",
        ),
        (
            "te",
            "SECTION 2: SIMPLE TELUGU\n"
            "వరి పూత దశలో పురుగులను క్రమంగా పరిశీలించండి [1].\n\n"
            "SECTION 3: ADDITIONAL INFORMATION\n"
            "See note [0] and contact local KVK [99].",
        ),
        (
            "both",
            "SECTION 1: SIMPLE ENGLISH\n"
            "Monitor insects regularly during flowering stage [1].\n\n"
            "SECTION 2: SIMPLE TELUGU\n"
            "వరి పూత దశలో పురుగులను క్రమంగా పరిశీలించండి [1].\n\n"
            "SECTION 3: ADDITIONAL INFORMATION\n"
            "See note [0] and contact local KVK [99].",
        ),
    )
    for lang_mode, llm_text in mode_payloads:
        ans = await agri_service.ask_agriculture(
            question="How to monitor insects during paddy flowering stage?",
            language_preference=lang_mode,
            crop="Paddy",
            growth_stage="flowering",
            llm_provider=_StaticLLM(llm_text),
            search_provider=_StaticSearch([src]),
            weather_provider=None,
        )
        assert "additional" in ans.sections
        assert any(
            "[0, 99]" in msg and "Additional section" in msg for msg in ans.invalid_citations
        ), f"Expected [0, 99] flagged for mode={lang_mode}, got {ans.invalid_citations}"
        if lang_mode == "te":
            assert ans.total_claims_detected == 0
            assert ans.telugu_verification_notice is not None
