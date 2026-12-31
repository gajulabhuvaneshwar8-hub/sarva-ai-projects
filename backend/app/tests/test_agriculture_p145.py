"""SarvaAI P1.4.5 regression tests:
- Task A: Dead legacy safety helpers removed while unconditional pesticide blocking &
  ICAR uncertainty protection remain intact.
- Task C: Inline citation discipline enforced in _build_agriculture_prompt().
- Task E: Honest Telugu-only verification disclosure (English-only stays clean).
- Task B: Opt-in two-account isolation script reports NOT TESTED / BLOCKED cleanly
  without printing credentials or touching records.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

from app.services.agriculture import grounding as agri_grounding
from app.services.agriculture import service as agri_service
from app.services.ai.providers import LLMProvider, LLMResult
from app.services.research.providers import SearchProvider, SearchResultItem

_REPO_ROOT = Path(__file__).resolve().parents[3]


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


def test_p145_dead_safety_helpers_removed_and_blocks_remain_intact() -> None:
    assert not hasattr(agri_service, "_is_official_label_source")
    assert not hasattr(agri_service, "_OFFICIAL_PESTICIDE_LABEL_DOMAINS")
    assert not hasattr(agri_service, "_LABEL_EVIDENCE_RE")
    assert not hasattr(agri_grounding, "_CLAIM_PRESERVES_UNCERTAINTY_RE")

    # Unconditional pesticide dosage blocking remains enforced even for ppqs.gov.in label claims
    ppqs_src = agri_grounding.assess_agri_source(
        SearchResultItem(
            "PPQS Label",
            "https://ppqs.gov.in/label-test",
            "Paddy: Official CIB&RC registered label claim for stem borer: spray chlorpyrifos 20% EC at 2 ml/L foliar spray.",
            "ppqs.gov.in",
        ),
        question="paddy stem borer chlorpyrifos dosage",
        crop="Paddy",
    )
    out, blocked = agri_service.sanitize_chemical_dosages(
        "Spray chlorpyrifos 20% EC at 2 ml/L on paddy for stem borer [1].",
        language="en",
        accepted_sources=[ppqs_src],
        crop="Paddy",
        question="paddy stem borer chlorpyrifos dosage",
    )
    assert blocked == 1
    assert out == agri_service.PESTICIDE_LABEL_BLOCK_NOTICE_EN

    # ICAR uncertainty check remains strict
    exact_icar = (
        "The relationship of white backed planthopper (WBPH) as vector of SRBSDV "
        "is being carried out under controlled conditions to establish its transmission "
        "under field conditions."
    )
    assert (
        agri_grounding.detect_research_uncertainty_mismatch(
            "WBPH is an insect vector of SRBSDV under controlled conditions.",
            exact_icar,
        )
        is not None
    )


def test_p145_prompt_requires_per_claim_inline_citations() -> None:
    prompt = agri_service._build_agriculture_prompt(
        question="What non-chemical monitoring practices help during paddy flowering stage?",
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
    assert "EVERY factual sentence or bullet item" in prompt
    assert "do NOT rely on a single citation at the end of a paragraph" in prompt
    assert "do NOT invent citations for general caveats or weather readings" in prompt


async def test_p145_telugu_only_verification_disclosure() -> None:
    # Unit level: Telugu-only returns explicit notice; English-only stays None
    te_res = agri_grounding.check_bilingual_and_citation_consistency(
        "",
        "పూత దశలో వరి పంటను క్రమంగా పరిశీలించండి [1].",
        accepted_count=1,
    )
    assert te_res.unverified_notice is not None
    assert "Telugu-only response" in te_res.unverified_notice
    assert "English prose only" in te_res.unverified_notice

    en_res = agri_grounding.check_bilingual_and_citation_consistency(
        "Inspect paddy leaves regularly during flowering [1].",
        "",
        accepted_count=1,
    )
    assert en_res.unverified_notice is None

    # End-to-end ask_agriculture in Telugu-only mode surfaces the honest notice
    src = SearchResultItem(
        title="ICAR-CRIDA",
        url="https://icar-crida.res.in/ipm",
        snippet="Paddy: pheromones and non chemical monitoring help during flowering.",
        source="icar-crida.res.in",
    )
    ans_te = await agri_service.ask_agriculture(
        question="వరి పూత దశలో రసాయనేతర పర్యవేక్షణ పద్ధతులు ఏమిటి?",
        language_preference="te",
        crop="Paddy",
        growth_stage="flowering",
        llm_provider=_StaticLLM(
            "SECTION 2: SIMPLE TELUGU\n"
            "వరి పూత దశలో ఫెరోమోన్ ట్రాప్స్ ద్వారా పర్యవేక్షణ చేయండి [1]."
        ),
        search_provider=_StaticSearch([src]),
        weather_provider=None,
    )
    assert ans_te.total_claims_detected == 0
    assert ans_te.telugu_verification_notice is not None
    assert "Telugu-only response" in ans_te.telugu_verification_notice


def test_p145_two_account_script_opt_in_and_blocked_states() -> None:
    script = _REPO_ROOT / "backend" / "scripts" / "validate_two_account_isolation_e2e.py"
    python_exe = sys.executable

    # 1. Without opt-in flag -> NOT TESTED (exit 2)
    env_off = {k: v for k, v in os.environ.items() if not k.startswith("SARVAAI_")}
    res_off = subprocess.run(
        [python_exe, str(script)],
        env=env_off,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res_off.returncode == 2
    payload_off = json.loads(res_off.stdout)
    assert payload_off["status"] == "NOT TESTED"

    # 2. With opt-in flag but missing Account A/B env vars -> BLOCKED (exit 0)
    env_blocked = dict(env_off)
    env_blocked["SARVAAI_RUN_LIVE_TWO_ACCOUNT_E2E"] = "1"
    res_blk = subprocess.run(
        [python_exe, str(script)],
        env=env_blocked,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res_blk.returncode == 0
    payload_blk = json.loads(res_blk.stdout)
    assert payload_blk["status"] == "BLOCKED"
    assert "SARVAAI_TEST_A_EMAIL" in payload_blk["missing_env_vars"]
    assert "SARVAAI_TEST_B_EMAIL" in payload_blk["missing_env_vars"]
