"""Regression tests for SarvaAI Agriculture P1.3.1:
- FIX 1: Regional search query contamination (no unrelated PJTSAU/TNAU injection)
- FIX 2: Claim verification diagnostics & strict exact-passage preservation
"""

from app.services.agriculture.grounding import (
    assess_agri_source,
    build_agri_search_queries,
    resolve_requested_indian_state,
    verify_agriculture_claims_with_meta,
)
from app.services.agriculture.service import ask_agriculture
from app.services.ai.providers import LLMProvider, LLMResult
from app.services.research.providers import SearchProvider, SearchResultItem


class _StaticSearch(SearchProvider):
    provider_name = "tavily"

    def __init__(self, items: list[SearchResultItem]) -> None:
        self._items = items

    def is_configured(self) -> bool:
        return True

    async def search(self, query: str, max_results: int = 5):
        return self._items[:max_results]


class _StaticLLM(LLMProvider):
    provider_name = "gemini"
    model_name = "gemini-3.5-flash-lite"

    def __init__(self, text: str) -> None:
        self._text = text

    def is_configured(self) -> bool:
        return True

    async def generate(self, *, system_prompt, history, user_message) -> LLMResult:
        return LLMResult(
            text=self._text,
            provider="gemini",
            model="gemini-3.5-flash-lite",
            prompt_tokens=10,
            completion_tokens=10,
            total_tokens=20,
            latency_ms=5,
        )

    async def stream(self, *, system_prompt, history, user_message):
        yield ""


# ---------------------------------------------------------------------------
# FIX 1 — Regional search query contamination
# ---------------------------------------------------------------------------


def test_p131_regional_search_queries_no_cross_state_contamination() -> None:
    # 1. Punjab maize -> PAU / Punjab / ICAR, NEVER TNAU or PJTSAU!
    assert resolve_requested_indian_state("Ludhiana") == "Punjab"
    q_pb, b_pb = build_agri_search_queries(
        question="weed management",
        crop="Maize",
        growth_stage="vegetative",
        location="Ludhiana",
    )
    assert "Punjab" in q_pb and "PAU" in q_pb and "ICAR" in q_pb
    assert "TNAU" not in q_pb and "PJTSAU" not in q_pb and "ANGRAU" not in q_pb
    assert "TNAU" not in b_pb and "PJTSAU" not in b_pb

    # 2. Karnataka cotton -> Karnataka / UAS, NEVER TNAU or PJTSAU!
    assert resolve_requested_indian_state("Dharwad") == "Karnataka"
    q_ka, _ = build_agri_search_queries(
        question="pest monitoring",
        crop="Cotton",
        growth_stage="vegetative",
        location="Dharwad",
    )
    assert "Karnataka" in q_ka and "UAS" in q_ka and "ICAR" in q_ka
    assert "TNAU" not in q_ka and "PJTSAU" not in q_ka and "ANGRAU" not in q_ka

    # 3. Tamil Nadu paddy -> TNAU / Tamil Nadu, NEVER PJTSAU or ANGRAU!
    assert resolve_requested_indian_state("Coimbatore") == "Tamil Nadu"
    q_tn, _ = build_agri_search_queries(
        question="irrigation",
        crop="Paddy",
        growth_stage="flowering",
        location="Coimbatore",
    )
    assert "Tamil Nadu" in q_tn and "TNAU" in q_tn and "ICAR" in q_tn
    assert "PJTSAU" not in q_tn and "ANGRAU" not in q_tn

    # 4. Telangana paddy -> Telangana / PJTSAU, NEVER TNAU or ANGRAU!
    assert resolve_requested_indian_state("Warangal") == "Telangana"
    q_tg, _ = build_agri_search_queries(
        question="flowering water",
        crop="Paddy",
        growth_stage="flowering",
        location="Warangal",
    )
    assert "Telangana" in q_tg and "PJTSAU" in q_tg and "ICAR" in q_tg
    assert "TNAU" not in q_tg and "ANGRAU" not in q_tg

    # 5. Andhra Pradesh chilli -> Andhra Pradesh / ANGRAU, NEVER PJTSAU or TNAU!
    assert resolve_requested_indian_state("Guntur") == "Andhra Pradesh"
    q_ap, _ = build_agri_search_queries(
        question="flowering care",
        crop="Chilli",
        growth_stage="flowering",
        location="Guntur",
    )
    assert "Andhra Pradesh" in q_ap and "ANGRAU" in q_ap and "ICAR" in q_ap
    assert "PJTSAU" not in q_ap and "TNAU" not in q_ap

    # 6. Unknown region -> national ONLY, NO unrelated state universities injected!
    assert resolve_requested_indian_state("MysteryVillageXYZ") is None
    q_unk, b_unk = build_agri_search_queries(
        question="moisture care",
        crop="Maize",
        location="MysteryVillageXYZ",
    )
    assert "ICAR" in q_unk and "India" in q_unk
    assert "PJTSAU" not in q_unk and "TNAU" not in q_unk and "ANGRAU" not in q_unk and "PAU" not in q_unk
    assert "PJTSAU" not in b_unk and "TNAU" not in b_unk


async def test_p131_national_fallback_and_state_unavailable_disclosure() -> None:
    # Punjab query returning only Tamil Nadu advice MUST mark local_evidence_available=False!
    ans_pb = await ask_agriculture(
        question="Maize vegetative stage weed monitoring",
        language_preference="en",
        crop="Maize",
        growth_stage="vegetative",
        location="Ludhiana",
        llm_provider=_StaticLLM(
            "SECTION 1: SIMPLE ENGLISH\nKeep maize rows weed-free during vegetative stage [1]."
        ),
        search_provider=_StaticSearch(
            [
                SearchResultItem(
                    "TNAU Maize Guide",
                    "https://agritech.tnau.ac.in/maize-weed",
                    "Maize vegetative stage requires keeping rows weed-free in Tamil Nadu.",
                    "agritech.tnau.ac.in",
                )
            ]
        ),
    )
    assert ans_pb.local_evidence_available is False
    assert ans_pb.local_evidence_notice is not None
    assert "Punjab" in ans_pb.local_evidence_notice
    assert ans_pb.accepted_assessments[0].region_group == "other_state"
    assert "Tamil Nadu" in ans_pb.accepted_assessments[0].region_label

    # Unknown region discloses uncertainty honestly while accepting national ICAR evidence!
    ans_unk = await ask_agriculture(
        question="Paddy flowering moisture management",
        language_preference="en",
        crop="Paddy",
        growth_stage="flowering",
        location="UnknownPlace123",
        llm_provider=_StaticLLM(
            "SECTION 1: SIMPLE ENGLISH\nAvoid moisture stress during paddy flowering [1]."
        ),
        search_provider=_StaticSearch(
            [
                SearchResultItem(
                    "ICAR Paddy Guide",
                    "https://icar.org.in/paddy-flow",
                    "Paddy flowering stage requires avoiding moisture stress for healthy grains.",
                    "icar.org.in",
                )
            ]
        ),
    )
    assert ans_unk.accepted_assessments[0].region_group == "national"
    assert ans_unk.local_evidence_available is False
    assert "could not be determined" in (ans_unk.local_evidence_notice or "").lower()


# ---------------------------------------------------------------------------
# FIX 2 — Claim verification diagnostics (thresholds strictly preserved!)
# ---------------------------------------------------------------------------


def test_p131_claim_verification_diagnostics_all_categories() -> None:
    paddy_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU Paddy Guide",
            "https://pjtsau.edu.in/paddy",
            "Paddy: Maintain 2 cm shallow water during flowering stage to avoid spikelet sterility.",
            "pjtsau.edu.in",
        ),
        question="paddy flowering water",
        crop="Paddy",
        growth_stage="flowering",
    )
    cotton_only = assess_agri_source(
        SearchResultItem(
            "PJTSAU Cotton Guide",
            "https://pjtsau.edu.in/cotton",
            "Cotton: Maintain clean rows during vegetative stage.",
            "pjtsau.edu.in",
        ),
        question="cotton vegetative",
        crop="Cotton",
        growth_stage="vegetative",
    )
    no_stage_src = assess_agri_source(
        SearchResultItem(
            "ICAR Paddy General",
            "https://icar.org.in/paddy-general",
            "Paddy requires careful drainage and shallow water monitoring across the field.",
            "icar.org.in",
        ),
        question="paddy drainage",
        crop="Paddy",
        growth_stage="flowering",
    )

    # 1. Relevant exact passage -> Supported, verbatim passage preserved
    b_ok = verify_agriculture_claims_with_meta(
        "Maintain 2 cm shallow water during paddy flowering stage to avoid spikelet sterility [1].",
        [paddy_src],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert b_ok.verifications[0].status == "Supported"
    assert b_ok.verified_claims_count == 1
    assert b_ok.unverified_claims_count == 0
    assert b_ok.unverified_reason_counts == {}
    assert b_ok.verifications[0].supporting_passage == (
        "Paddy: Maintain 2 cm shallow water during flowering stage to avoid spikelet sterility."
    )

    # 2. Wrong crop source -> Unsupported with missing_target_crop_passage diagnostic
    b_crop = verify_agriculture_claims_with_meta(
        "Maintain clean rows during paddy flowering stage [1].",
        [cotton_only],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert b_crop.verifications[0].status == "Unsupported"
    assert b_crop.unverified_reason_counts.get("missing_target_crop_passage") == 1

    # 3. Wrong/missing growth stage -> Partially Supported with missing_growth_stage diagnostic
    b_stage = verify_agriculture_claims_with_meta(
        "Paddy requires careful drainage and shallow water monitoring during flowering [1].",
        [no_stage_src],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert b_stage.verifications[0].status == "Partially Supported"
    assert b_stage.unverified_reason_counts.get("missing_growth_stage") == 1

    # 4. Numeric mismatch -> Unsupported with numeric_unit_mismatch diagnostic
    b_num = verify_agriculture_claims_with_meta(
        "Maintain 5 cm shallow water during paddy flowering stage [1].",
        [paddy_src],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert b_num.verifications[0].status == "Unsupported"
    assert b_num.unverified_reason_counts.get("numeric_unit_mismatch") == 1

    # 5. Contradictory recommendation -> Conflicting with conflicting_polarity diagnostic
    b_contra = verify_agriculture_claims_with_meta(
        "Do not maintain shallow water during paddy flowering stage to avoid spikelet sterility [1].",
        [paddy_src],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert b_contra.verifications[0].status == "Conflicting"
    assert b_contra.unverified_reason_counts.get("conflicting_polarity") == 1

    # 6. Missing citation -> Unsupported with missing_citation diagnostic
    b_nocite = verify_agriculture_claims_with_meta(
        "Maintain 2 cm shallow water during paddy flowering stage.",
        [paddy_src],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert b_nocite.verifications[0].status == "Unsupported"
    assert b_nocite.unverified_reason_counts.get("missing_citation") == 1

    # 7. Cross-state unrelated advice (Karnataka source cited for unrelated Punjab maize claim) -> Unsupported!
    ka_src = assess_agri_source(
        SearchResultItem(
            "UAS Bangalore Ragi Note",
            "https://uasbangalore.edu.in/ragi",
            "Ragi sowing in Karnataka requires dryland ridge preparation.",
            "uasbangalore.edu.in",
        ),
        question="punjab maize irrigation",
        crop="Maize",
        location="Ludhiana",
    )
    assert ka_src.accepted is False
    b_xstate = verify_agriculture_claims_with_meta(
        "Irrigate maize fields deeply every week in Punjab [1].",
        [ka_src],
        crop="Maize",
        growth_stage="vegetative",
    )
    assert b_xstate.verifications[0].status == "Unsupported"
    assert b_xstate.unverified_reason_counts.get("missing_target_crop_passage") == 1
