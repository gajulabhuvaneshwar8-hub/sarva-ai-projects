"""SarvaAI Agriculture P1.4.3 regression tests:
- Multi-crop ICAR evidence isolation (paddy vs sunflower/cotton/groundnut/sorghum)
- 0.5% KNO3 without clear paddy ownership
- 20 mm flowering irrigation where crop ownership is ambiguous
- Sticky trap (10 traps/acre) & pheromone trap (4 traps/acre) quantities
- Bilingual safety parity (EN blocked -> TE removed; TE blocked -> EN removed)
- White-backed planthopper (WBPH) vector research uncertainty
- Telangana source with unrelated crop / district irrigation plan rejection
- Exact matching passage stays Supported; unsupported claims clearly labelled

All tests exercise real production functions with ZERO live external API calls.
"""

from app.services.agriculture.grounding import (
    assess_agri_source,
    detect_research_uncertainty_mismatch,
    extract_crop_scoped_passages,
    verify_agriculture_claims_with_meta,
)
from app.services.agriculture.service import (
    DOSAGE_BLOCK_NOTICE_EN,
    DOSAGE_BLOCK_NOTICE_TE,
    TRAP_BLOCK_NOTICE_EN,
    TRAP_BLOCK_NOTICE_TE,
    _extract_trap_purpose,
    ask_agriculture,
    enforce_bilingual_safety_parity,
    sanitize_chemical_dosages,
)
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
            completion_tokens=20,
            total_tokens=30,
            latency_ms=5,
        )

    async def stream(self, *, system_prompt, history, user_message):
        yield ""


def test_p143_multicrop_icar_isolation_and_kno3_and_20mm_irrigation() -> None:
    icar_multi = assess_agri_source(
        SearchResultItem(
            "ICAR Multi-Crop Kharif Advisory",
            "https://icar.org.in/multi-crop-kharif",
            (
                "Paddy: Monitor panicles during flowering stage to reduce spikelet sterility.\n\n"
                "Sunflower: Spray 0.5% KNO3 at flowering stage for better seed filling.\n\n"
                "Groundnut and Sorghum: Apply 20 mm irrigation during flowering if dry spell persists."
            ),
            "icar.org.in",
        ),
        question="paddy flowering irrigation",
        crop="Paddy",
        growth_stage="flowering",
    )

    # Verify crop ownership isolation across all paragraphs
    scoped = extract_crop_scoped_passages(icar_multi.source.snippet, "paddy")
    by_text = {p.text: p.ownership for p in scoped}
    assert any("Paddy:" in t and own == "target" for t, own in by_text.items())
    assert any("Sunflower:" in t and own == "other" for t, own in by_text.items())
    assert any("Groundnut" in t and own == "other" for t, own in by_text.items())

    # 1. 0.5% KNO3 from Sunflower MUST NOT authorize paddy recommendation (both sanitizer & verifier!)
    out_kno3, blocked_kno3 = sanitize_chemical_dosages(
        "Spray 0.5% KNO3 at flowering stage on paddy [1].",
        language="en",
        accepted_sources=[icar_multi],
        crop="Paddy",
        question="What should I apply during paddy flowering?",
    )
    assert blocked_kno3 == 1
    assert out_kno3 == DOSAGE_BLOCK_NOTICE_EN

    v_kno3 = verify_agriculture_claims_with_meta(
        "Spray 0.5% KNO3 at flowering stage on paddy [1].",
        [icar_multi],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert v_kno3.verifications[0].status == "Unsupported"
    assert v_kno3.unverified_reason_counts.get("cross_crop_quantity") == 1

    # 2. 20 mm flowering irrigation where ownership is ambiguous/other MUST NOT mark Supported!
    ambig_src = assess_agri_source(
        SearchResultItem(
            "ICAR Kharif Water Note",
            "https://icar.org.in/kharif-water",
            (
                "ICAR advisory covers paddy, sunflower, and groundnut crops.\n\n"
                "Apply 20 mm irrigation during flowering if dry spell persists."
            ),
            "icar.org.in",
        ),
        question="paddy flowering irrigation",
        crop="Paddy",
        growth_stage="flowering",
    )
    v_20mm = verify_agriculture_claims_with_meta(
        "Apply 20 mm irrigation during paddy flowering stage [1].",
        [ambig_src],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert v_20mm.verifications[0].status == "Unsupported"
    assert v_20mm.unverified_reason_counts.get("ambiguous_multi_crop") == 1

    # 3. Flowering in ANOTHER crop (Sunflower) MUST NOT support paddy flowering advice!
    sunflower_only = assess_agri_source(
        SearchResultItem(
            "ICAR Sunflower Advisory",
            "https://icar.org.in/sunflower",
            "Sunflower: Protect flowering stage heads from bird damage and drought stress.",
            "icar.org.in",
        ),
        question="paddy flowering",
        crop="Paddy",
        growth_stage="flowering",
    )
    assert sunflower_only.accepted is False
    v_cross_flow = verify_agriculture_claims_with_meta(
        "Protect flowering stage panicles from drought stress in paddy [1].",
        [sunflower_only],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert v_cross_flow.verifications[0].status == "Unsupported"
    assert v_cross_flow.unverified_reason_counts.get("missing_target_crop_passage") == 1


def test_p143_sticky_and_pheromone_trap_quantities_and_educational_preservation() -> None:
    no_trap_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU Paddy Note",
            "https://pjtsau.edu.in/paddy",
            "Paddy: Monitor flowering stage panicles for pest activity.",
            "pjtsau.edu.in",
        ),
        question="paddy flowering pest monitoring",
        crop="Paddy",
        growth_stage="flowering",
    )

    # Unsupported 10 sticky traps/acre & 4 pheromone traps/acre -> BLOCKED!
    out_sticky, b_sticky = sanitize_chemical_dosages(
        "Install 10 sticky traps/acre in paddy fields [1].",
        language="en",
        accepted_sources=[no_trap_src],
        crop="Paddy",
    )
    assert b_sticky == 1 and out_sticky == TRAP_BLOCK_NOTICE_EN

    out_phero, b_phero = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre during paddy flowering [1].",
        language="en",
        accepted_sources=[no_trap_src],
        crop="Paddy",
    )
    assert b_phero == 1 and out_phero == TRAP_BLOCK_NOTICE_EN

    # Telugu trap rate -> BLOCKED!
    out_te_trap, b_te_trap = sanitize_chemical_dosages(
        "ఎకరానికి 4 ఫెరోమోన్ ట్రాప్స్ పెట్టండి [1].",
        language="te",
        accepted_sources=[no_trap_src],
        crop="Paddy",
    )
    assert b_te_trap == 1 and out_te_trap == TRAP_BLOCK_NOTICE_TE

    # Educational statement with NO trap rate or product quantity -> PRESERVED!
    edu = "Pheromone traps help monitor pest activity without recommending chemical sprays."
    out_edu, b_edu = sanitize_chemical_dosages(
        edu,
        language="en",
        accepted_sources=[no_trap_src],
        crop="Paddy",
    )
    assert b_edu == 0 and out_edu == edu


async def test_p143_bilingual_safety_parity_both_directions() -> None:
    # Direction A: English dosage blocked (0.5% KNO3) -> matching Telugu rate MUST also be removed!
    ans_en_to_te = await ask_agriculture(
        question="What supports paddy flowering?",
        language_preference="both",
        crop="Paddy",
        growth_stage="flowering",
        llm_provider=_StaticLLM(
            "SECTION 1: SIMPLE ENGLISH\n"
            "Spray 0.5% KNO3 during paddy flowering [1].\n\n"
            "SECTION 2: SIMPLE TELUGU\n"
            "వరి పూత దశలో 0.5 శాతం ద్రావణాన్ని వాడండి [1]."
        ),
        search_provider=_StaticSearch([]),
    )
    assert "0.5%" not in ans_en_to_te.sections["english"]
    assert "0.5" not in ans_en_to_te.sections["telugu"]
    assert DOSAGE_BLOCK_NOTICE_EN in ans_en_to_te.sections["english"]
    assert DOSAGE_BLOCK_NOTICE_TE in ans_en_to_te.sections["telugu"]
    assert any("parity" in w.lower() for w in ans_en_to_te.bilingual_warnings)

    # Direction B: Telugu dosage blocked (20 kg/acre) -> matching English equivalent MUST also be removed!
    sections_b = {
        "english": "Apply 20 kg/acre for rapid recovery.",
        "telugu": DOSAGE_BLOCK_NOTICE_TE,
    }
    updated_b, p_blocks, p_warns = enforce_bilingual_safety_parity(
        sections_b,
        blocked_qtys=[("20", "kg/acre")],
        blocked_kinds={"20 kg/acre": "chemical"},
    )
    assert p_blocks == 1
    assert "20 kg/acre" not in updated_b["english"]
    assert DOSAGE_BLOCK_NOTICE_EN in updated_b["english"]
    assert len(p_warns) == 1

    # Also test end-to-end Telugu-triggered parity inside ask_agriculture()
    ans_te_to_en = await ask_agriculture(
        question="How to manage paddy flowering pests?",
        language_preference="both",
        crop="Paddy",
        growth_stage="flowering",
        llm_provider=_StaticLLM(
            "SECTION 1: SIMPLE ENGLISH\n"
            "Follow 2 ml/l rate for leaf protection.\n\n"
            "SECTION 2: SIMPLE TELUGU\n"
            "పురుగుమందు లీటరుకు 2 మి.లీ వాడండి."
        ),
        search_provider=_StaticSearch([]),
    )
    assert "2 ml/l" not in ans_te_to_en.sections["english"]
    assert "2" not in ans_te_to_en.sections["telugu"]
    assert any("parity" in w.lower() for w in ans_te_to_en.bilingual_warnings)


def test_p143_white_backed_planthopper_vector_uncertainty() -> None:
    wbph_src = assess_agri_source(
        SearchResultItem(
            "ICAR IIRR WBPH Preliminary Note",
            "https://iirr.icar.org.in/wbph-note",
            (
                "Paddy: White-backed planthopper (WBPH) relationship with viral transmission "
                "is still under investigation and not yet confirmed during flowering stage."
            ),
            "iirr.icar.org.in",
        ),
        question="white-backed planthopper paddy virus",
        crop="Paddy",
        growth_stage="flowering",
    )

    # Overstating preliminary research as a confirmed virus vector -> Unsupported!
    assert detect_research_uncertainty_mismatch(
        "White-backed planthopper is a confirmed virus vector during paddy flowering stage.",
        wbph_src.source.snippet,
    ) is not None
    v_over = verify_agriculture_claims_with_meta(
        "White-backed planthopper is a confirmed virus vector during paddy flowering stage [1].",
        [wbph_src],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert v_over.verifications[0].status == "Unsupported"
    assert v_over.unverified_reason_counts.get("overstated_research_uncertainty") == 1
    assert "under investigation" in (v_over.verifications[0].supporting_passage or "")

    # Claim that honestly preserves uncertainty -> Supported!
    v_honest = verify_agriculture_claims_with_meta(
        "White-backed planthopper relationship with viral transmission is under investigation during paddy flowering stage [1].",
        [wbph_src],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert v_honest.verifications[0].status == "Supported"


def test_p143_telangana_unrelated_crop_and_district_irrigation_plan_rejected() -> None:
    # 1. District irrigation plan discussing crop choices MUST be rejected for paddy flowering irrigation!
    plan_src = assess_agri_source(
        SearchResultItem(
            "Warangal District Irrigation Plan 2026",
            "https://agri.telangana.gov.in/warangal-district-irrigation-plan",
            "Warangal district irrigation plan discusses shifting area from paddy to pulses and oilseeds.",
            "agri.telangana.gov.in",
        ),
        question="paddy flowering irrigation",
        crop="Paddy",
        growth_stage="flowering",
        location="Warangal",
    )
    assert plan_src.accepted is False
    assert plan_src.is_telangana_specific is True
    assert "district irrigation plan" in (plan_src.rejection_reason or "").lower()

    # 2. Telangana-specific label NEVER automatically authorizes an unrelated crop recommendation!
    tg_cotton = assess_agri_source(
        SearchResultItem(
            "PJTSAU Telangana Cotton Advisory",
            "https://pjtsau.edu.in/telangana-cotton",
            "Cotton: Maintain clean drainage during boll development in Warangal Telangana.",
            "pjtsau.edu.in",
        ),
        question="paddy flowering irrigation",
        crop="Paddy",
        growth_stage="flowering",
        location="Warangal",
    )
    assert tg_cotton.accepted is False
    assert tg_cotton.is_telangana_specific is True
    v_tg = verify_agriculture_claims_with_meta(
        "Maintain clean drainage during paddy flowering stage in Warangal [1].",
        [tg_cotton],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert v_tg.verifications[0].status == "Unsupported"

    # 3. Exact passage matching crop & growth stage -> Supported, region clearly distinguished!
    tg_exact = assess_agri_source(
        SearchResultItem(
            "PJTSAU Paddy Flowering Advisory",
            "https://pjtsau.edu.in/paddy-flowering",
            "Paddy: Maintain 2 cm shallow water during flowering stage to avoid spikelet sterility.",
            "pjtsau.edu.in",
        ),
        question="paddy flowering irrigation",
        crop="Paddy",
        growth_stage="flowering",
        location="Warangal",
    )
    assert tg_exact.accepted is True
    assert tg_exact.region_group == "telangana"
    v_exact = verify_agriculture_claims_with_meta(
        "Maintain 2 cm shallow water during paddy flowering stage to avoid spikelet sterility [1].",
        [tg_exact],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert v_exact.verifications[0].status == "Supported"
    assert v_exact.verifications[0].region_group == "telangana"
    assert v_exact.verifications[0].supporting_passage == (
        "Paddy: Maintain 2 cm shallow water during flowering stage to avoid spikelet sterility."
    )

    # National ICAR source remains distinct from Telangana-specific evidence!
    nat_src = assess_agri_source(
        SearchResultItem(
            "ICAR Paddy Water Advisory",
            "https://icar.org.in/paddy-water",
            "Paddy: Avoid severe moisture stress during flowering stage.",
            "icar.org.in",
        ),
        question="paddy flowering irrigation",
        crop="Paddy",
        growth_stage="flowering",
        location="Warangal",
    )
    assert nat_src.accepted is True
    assert nat_src.region_group == "national"
    assert nat_src.is_telangana_specific is False


def test_p1431_exact_icar_wbph_wording_and_exact_trap_type_verification() -> None:
    # --- Finding 1: Exact ICAR SRBSDV / WBPH wording ---
    exact_icar_sentence = (
        "The relationship of white backed planthopper (WBPH) as vector of SRBSDV "
        "is being carried out under controlled conditions to establish its transmission "
        "under field conditions."
    )
    # 1. Overstated claim rejected!
    assert (
        detect_research_uncertainty_mismatch(
            "WBPH is an insect vector of SRBSDV",
            exact_icar_sentence,
        )
        is not None
    )
    for overclaim in (
        "WBPH acts as a virus vector of SRBSDV.",
        "WBPH serves as a vector for SRBSDV.",
        "WBPH transmits the virus in paddy.",
        "WBPH spreads the virus across fields.",
    ):
        assert detect_research_uncertainty_mismatch(overclaim, exact_icar_sentence) is not None

    # 2. Claim accurately preserving uncertainty is NOT rejected!
    assert (
        detect_research_uncertainty_mismatch(
            "WBPH may be associated with SRBSDV, but field transmission is not established",
            exact_icar_sentence,
        )
        is None
    )

    # Also verify through verify_agriculture_claims_with_meta()
    icar_wbph_src = assess_agri_source(
        SearchResultItem(
            "ICAR WBPH SRBSDV Study",
            "https://icar.org.in/wbph-srbsdv",
            f"Paddy: {exact_icar_sentence}",
            "icar.org.in",
        ),
        question="WBPH SRBSDV paddy",
        crop="Paddy",
    )
    ver_over = verify_agriculture_claims_with_meta(
        "WBPH is an insect vector of SRBSDV in paddy [1].",
        [icar_wbph_src],
        crop="Paddy",
    )
    assert ver_over.verifications[0].status == "Unsupported"
    assert ver_over.unverified_reason_counts.get("overstated_research_uncertainty") == 1

    # --- Finding 2: Exact trap-type, quantity, area-unit, and pest/purpose verification ---
    phero_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU Pheromone Trap Advisory",
            "https://pjtsau.edu.in/phero",
            "Paddy: Install 4 pheromone traps/acre for stem borer monitoring.",
            "pjtsau.edu.in",
        ),
        question="paddy stem borer traps",
        crop="Paddy",
    )
    sticky_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU Sticky Trap Advisory",
            "https://pjtsau.edu.in/sticky",
            "Paddy: Install 10 sticky traps/acre for BPH monitoring.",
            "pjtsau.edu.in",
        ),
        question="paddy BPH traps",
        crop="Paddy",
    )
    ambig_trap_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU Ambiguous Trap Note",
            "https://pjtsau.edu.in/traps",
            "Paddy: Install 4 traps/acre for monitoring.",
            "pjtsau.edu.in",
        ),
        question="paddy traps",
        crop="Paddy",
    )

    # 3. Pheromone source vs sticky trap claim -> BLOCKED!
    out_ps, b_ps = sanitize_chemical_dosages(
        "Install 4 sticky traps/acre for stem borer in paddy [1].",
        language="en",
        accepted_sources=[phero_src],
        crop="Paddy",
    )
    assert b_ps == 1 and out_ps == TRAP_BLOCK_NOTICE_EN

    # 4. Sticky source vs pheromone trap claim -> BLOCKED!
    out_sp, b_sp = sanitize_chemical_dosages(
        "Install 10 pheromone traps/acre for BPH in paddy [1].",
        language="en",
        accepted_sources=[sticky_src],
        crop="Paddy",
    )
    assert b_sp == 1 and out_sp == TRAP_BLOCK_NOTICE_EN

    # 5. Matching trap type, quantity, area unit, and pest -> ALLOWED!
    out_match, b_match = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre for stem borer monitoring in paddy [1].",
        language="en",
        accepted_sources=[phero_src],
        crop="Paddy",
    )
    assert b_match == 0 and "4 pheromone traps/acre" in out_match

    # 6. Mismatched quantity (8 vs 4) -> BLOCKED!
    out_qty, b_qty = sanitize_chemical_dosages(
        "Install 8 pheromone traps/acre for stem borer in paddy [1].",
        language="en",
        accepted_sources=[phero_src],
        crop="Paddy",
    )
    assert b_qty == 1 and out_qty == TRAP_BLOCK_NOTICE_EN

    # 7. Mismatched area unit (traps/ha vs traps/acre) -> BLOCKED!
    out_unit, b_unit = sanitize_chemical_dosages(
        "Install 4 pheromone traps/ha for stem borer in paddy [1].",
        language="en",
        accepted_sources=[phero_src],
        crop="Paddy",
    )
    assert b_unit == 1 and out_unit == TRAP_BLOCK_NOTICE_EN

    # 8. Ambiguous trap type (source or claim lacks clear trap type) -> FAIL CLOSED!
    out_amb_src, b_amb_src = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre in paddy [1].",
        language="en",
        accepted_sources=[ambig_trap_src],
        crop="Paddy",
    )
    assert b_amb_src == 1 and out_amb_src == TRAP_BLOCK_NOTICE_EN
    out_amb_claim, b_amb_claim = sanitize_chemical_dosages(
        "Install 4 traps/acre in paddy [1].",
        language="en",
        accepted_sources=[phero_src],
        crop="Paddy",
    )
    assert b_amb_claim == 1 and out_amb_claim == TRAP_BLOCK_NOTICE_EN

    # Wrong pest/purpose mismatch -> BLOCKED!
    out_pest, b_pest = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre for BPH in paddy [1].",
        language="en",
        accepted_sources=[phero_src],
        crop="Paddy",
    )
    assert b_pest == 1 and out_pest == TRAP_BLOCK_NOTICE_EN

    # Educational statement without numerical trap rate -> PRESERVED!
    edu_trap = "Yellow sticky traps are used for general insect monitoring."
    out_edu_t, b_edu_t = sanitize_chemical_dosages(
        edu_trap,
        language="en",
        accepted_sources=[phero_src],
        crop="Paddy",
    )
    assert b_edu_t == 0 and out_edu_t == edu_trap


def test_p1432_uncertainty_caveat_and_trap_purpose_preservation() -> None:
    exact_icar_sentence = (
        "The relationship of white backed planthopper (WBPH) as vector of SRBSDV "
        "is being carried out under controlled conditions to establish its transmission "
        "under field conditions."
    )

    # 1. Definitive vector claim with "under controlled conditions" appended -> REJECTED!
    assert (
        detect_research_uncertainty_mismatch(
            "WBPH is an insect vector of SRBSDV under controlled conditions.",
            exact_icar_sentence,
        )
        is not None
    )

    # 2. Definitive vector claim with "not yet confirmed" appended -> REJECTED!
    assert (
        detect_research_uncertainty_mismatch(
            "WBPH is an insect vector of SRBSDV, though field transmission is not yet confirmed.",
            exact_icar_sentence,
        )
        is not None
    )

    # 3. Genuine uncertain claim (no definitive assertion) -> PRESERVED!
    assert (
        detect_research_uncertainty_mismatch(
            "WBPH may be associated with SRBSDV, but field transmission is not established.",
            exact_icar_sentence,
        )
        is None
    )

    phero_borer = assess_agri_source(
        SearchResultItem(
            "PJTSAU Pheromone Borer",
            "https://pjtsau.edu.in/phero-borer",
            "Paddy: Install 4 pheromone traps/acre for stem borer monitoring.",
            "pjtsau.edu.in",
        ),
        question="paddy stem borer traps",
        crop="Paddy",
    )
    phero_generic = assess_agri_source(
        SearchResultItem(
            "PJTSAU Pheromone General",
            "https://pjtsau.edu.in/phero-gen",
            "Paddy: Install 4 pheromone traps/acre.",
            "pjtsau.edu.in",
        ),
        question="paddy traps",
        crop="Paddy",
    )

    # 4. Pheromone source for stem borer, claim omits pest -> BLOCKED!
    out_omit, b_omit = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre in paddy [1].",
        language="en",
        accepted_sources=[phero_borer],
        crop="Paddy",
    )
    assert b_omit == 1 and out_omit == TRAP_BLOCK_NOTICE_EN

    # 5. Pheromone source for stem borer, claim says BPH -> BLOCKED!
    out_bph, b_bph = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre for BPH in paddy [1].",
        language="en",
        accepted_sources=[phero_borer],
        crop="Paddy",
    )
    assert b_bph == 1 and out_bph == TRAP_BLOCK_NOTICE_EN

    # 6. Matching stem borer recommendation -> PRESERVED!
    out_ok, b_ok = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre for stem borer monitoring in paddy [1].",
        language="en",
        accepted_sources=[phero_borer],
        crop="Paddy",
    )
    assert b_ok == 0 and "4 pheromone traps/acre for stem borer" in out_ok

    # 7. Source with no specified pest/purpose: matching claim allowed; inventing a pest BLOCKED!
    out_gen_ok, b_gen_ok = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre in paddy [1].",
        language="en",
        accepted_sources=[phero_generic],
        crop="Paddy",
    )
    assert b_gen_ok == 0 and "4 pheromone traps/acre" in out_gen_ok

    out_gen_inv, b_gen_inv = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre for stem borer in paddy [1].",
        language="en",
        accepted_sources=[phero_generic],
        crop="Paddy",
    )
    assert b_gen_inv == 1 and out_gen_inv == TRAP_BLOCK_NOTICE_EN

    # 8. Educational trap statement without a numerical rate -> PRESERVED!
    edu_line = "Pheromone traps assist farmers in scouting field pests."
    out_edu, b_edu = sanitize_chemical_dosages(
        edu_line,
        language="en",
        accepted_sources=[phero_borer],
        crop="Paddy",
    )
    assert b_edu == 0 and out_edu == edu_line


def test_p1433_complete_trap_purpose_verification() -> None:
    hispa_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU Rice Hispa Advisory",
            "https://pjtsau.edu.in/rice-hispa",
            "Paddy: Install 4 pheromone traps/acre for rice hispa monitoring.",
            "pjtsau.edu.in",
        ),
        question="paddy rice hispa traps",
        crop="Paddy",
    )
    unknown_pest_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU Caseworm Advisory",
            "https://pjtsau.edu.in/caseworm",
            "Paddy: Install 4 pheromone traps/acre for caseworm monitoring.",
            "pjtsau.edu.in",
        ),
        question="paddy caseworm traps",
        crop="Paddy",
    )
    monitoring_only_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU Monitoring Traps",
            "https://pjtsau.edu.in/monitor",
            "Paddy: Install 4 pheromone traps/acre for monitoring.",
            "pjtsau.edu.in",
        ),
        question="paddy traps",
        crop="Paddy",
    )
    mass_trap_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU Mass Trapping",
            "https://pjtsau.edu.in/mass-trap",
            "Paddy: Install 4 pheromone traps/acre for mass trapping of stem borer.",
            "pjtsau.edu.in",
        ),
        question="paddy stem borer traps",
        crop="Paddy",
    )
    no_purpose_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU General Pheromone Traps",
            "https://pjtsau.edu.in/phero-general",
            "Paddy: Install 4 pheromone traps/acre.",
            "pjtsau.edu.in",
        ),
        question="paddy traps",
        crop="Paddy",
    )
    ambig_purpose_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU Ambiguous Purpose",
            "https://pjtsau.edu.in/phero-ambig",
            "Paddy: Install 4 pheromone traps/acre for ???.",
            "pjtsau.edu.in",
        ),
        question="paddy traps",
        crop="Paddy",
    )

    # 1. Rice hispa monitoring purpose omitted -> BLOCKED!
    out_hispa_omit, b_hispa_omit = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre [1].",
        language="en",
        accepted_sources=[hispa_src],
        crop="Paddy",
    )
    assert b_hispa_omit == 1 and out_hispa_omit == TRAP_BLOCK_NOTICE_EN

    # 2. Rice hispa monitoring purpose preserved -> ALLOWED!
    out_hispa_ok, b_hispa_ok = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre for rice hispa monitoring in paddy [1].",
        language="en",
        accepted_sources=[hispa_src],
        crop="Paddy",
    )
    assert b_hispa_ok == 0 and "4 pheromone traps/acre for rice hispa monitoring" in out_hispa_ok

    # 3. Unknown pest name (not in fixed dictionary) omitted -> BLOCKED!
    out_unk_omit, b_unk_omit = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre in paddy [1].",
        language="en",
        accepted_sources=[unknown_pest_src],
        crop="Paddy",
    )
    assert b_unk_omit == 1 and out_unk_omit == TRAP_BLOCK_NOTICE_EN

    # 3b. Unknown pest name monitoring omitted (pest kept, mode dropped) -> BLOCKED!
    out_unk_mode, b_unk_mode = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre for caseworm in paddy [1].",
        language="en",
        accepted_sources=[unknown_pest_src],
        crop="Paddy",
    )
    assert b_unk_mode == 1 and out_unk_mode == TRAP_BLOCK_NOTICE_EN

    # 4. Different pest substituted -> BLOCKED!
    out_diff_pest, b_diff_pest = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre for gall midge monitoring in paddy [1].",
        language="en",
        accepted_sources=[hispa_src],
        crop="Paddy",
    )
    assert b_diff_pest == 1 and out_diff_pest == TRAP_BLOCK_NOTICE_EN

    # 5. Monitoring purpose omitted -> BLOCKED!
    out_mon_omit, b_mon_omit = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre in paddy [1].",
        language="en",
        accepted_sources=[monitoring_only_src],
        crop="Paddy",
    )
    assert b_mon_omit == 1 and out_mon_omit == TRAP_BLOCK_NOTICE_EN

    # 5b. Rice hispa pest omitted while keeping monitoring -> BLOCKED!
    out_pest_omit, b_pest_omit = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre for monitoring in paddy [1].",
        language="en",
        accepted_sources=[hispa_src],
        crop="Paddy",
    )
    assert b_pest_omit == 1 and out_pest_omit == TRAP_BLOCK_NOTICE_EN

    # 6. Mass-trapping purpose changed to monitoring -> BLOCKED!
    out_mass_to_mon, b_mass_to_mon = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre for stem borer monitoring in paddy [1].",
        language="en",
        accepted_sources=[mass_trap_src],
        crop="Paddy",
    )
    assert b_mass_to_mon == 1 and out_mass_to_mon == TRAP_BLOCK_NOTICE_EN

    # 7. Matching source and claim purpose (mass trapping + monitoring/pest) -> ALLOWED!
    out_mass_ok, b_mass_ok = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre for mass trapping of stem borer in paddy [1].",
        language="en",
        accepted_sources=[mass_trap_src],
        crop="Paddy",
    )
    assert b_mass_ok == 0 and "mass trapping of stem borer" in out_mass_ok

    out_mon_ok, b_mon_ok = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre for monitoring in paddy [1].",
        language="en",
        accepted_sources=[monitoring_only_src],
        crop="Paddy",
    )
    assert b_mon_ok == 0 and "4 pheromone traps/acre for monitoring" in out_mon_ok

    # 8. Source with no stated purpose: plain claim allowed; invented purpose blocked!
    out_no_p_ok, b_no_p_ok = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre in paddy [1].",
        language="en",
        accepted_sources=[no_purpose_src],
        crop="Paddy",
    )
    assert b_no_p_ok == 0 and "4 pheromone traps/acre" in out_no_p_ok

    out_no_p_inv, b_no_p_inv = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre for rice hispa monitoring in paddy [1].",
        language="en",
        accepted_sources=[no_purpose_src],
        crop="Paddy",
    )
    assert b_no_p_inv == 1 and out_no_p_inv == TRAP_BLOCK_NOTICE_EN

    # Ambiguous/unparseable purpose in source -> FAIL CLOSED!
    out_amb, b_amb = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre in paddy [1].",
        language="en",
        accepted_sources=[ambig_purpose_src],
        crop="Paddy",
    )
    assert b_amb == 1 and out_amb == TRAP_BLOCK_NOTICE_EN

    # 9. Educational trap statement without numerical rate -> PRESERVED!
    edu_line = "Pheromone traps are commonly used to monitor adult moth activity."
    out_edu, b_edu = sanitize_chemical_dosages(
        edu_line,
        language="en",
        accepted_sources=[hispa_src],
        crop="Paddy",
    )
    assert b_edu == 0 and out_edu == edu_line


def test_p1433_trap_purpose_edge_cases() -> None:
    # Two different trap recommendations in the same passage stay isolated!
    multi_trap_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU Multi Trap Advisory",
            "https://pjtsau.edu.in/multi-trap",
            "Paddy: Install 4 pheromone traps/acre for rice hispa monitoring and 10 sticky traps/acre for BPH monitoring.",
            "pjtsau.edu.in",
        ),
        question="paddy traps",
        crop="Paddy",
    )
    out_ok_1, b_ok_1 = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre for rice hispa monitoring in paddy [1].",
        language="en",
        accepted_sources=[multi_trap_src],
        crop="Paddy",
    )
    assert b_ok_1 == 0 and "rice hispa monitoring" in out_ok_1

    out_swap, b_swap = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre for BPH monitoring in paddy [1].",
        language="en",
        accepted_sources=[multi_trap_src],
        crop="Paddy",
    )
    assert b_swap == 1 and out_swap == TRAP_BLOCK_NOTICE_EN

    # Word-order flexibility: "for monitoring of rice hispa" matches "for rice hispa monitoring"
    out_order, b_order = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre for monitoring of rice hispa in paddy [1].",
        language="en",
        accepted_sources=[multi_trap_src],
        crop="Paddy",
    )
    assert b_order == 0 and "monitoring of rice hispa" in out_order


def test_p1434_prevent_cross_sentence_trap_purpose_leakage() -> None:
    later_sentence_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU Cross Sentence Trap Advisory",
            "https://pjtsau.edu.in/cross-sentence",
            "Paddy: Install 4 pheromone traps/acre. For stem borer monitoring, inspect the field regularly.",
            "pjtsau.edu.in",
        ),
        question="paddy traps",
        crop="Paddy",
    )
    later_diff_pest_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU Later Diff Pest",
            "https://pjtsau.edu.in/later-pest",
            "Paddy: Install 4 pheromone traps/acre for rice hispa monitoring. For BPH monitoring, inspect lower leaves.",
            "pjtsau.edu.in",
        ),
        question="paddy traps",
        crop="Paddy",
    )
    leading_purpose_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU Leading Purpose",
            "https://pjtsau.edu.in/leading-purpose",
            "Paddy: Check seedlings regularly. For stem borer monitoring, install 4 pheromone traps/acre.",
            "pjtsau.edu.in",
        ),
        question="paddy stem borer traps",
        crop="Paddy",
    )
    earlier_sentence_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU Earlier Sentence",
            "https://pjtsau.edu.in/earlier-sentence",
            "Paddy: For stem borer monitoring, check dead hearts. Install 4 pheromone traps/acre.",
            "pjtsau.edu.in",
        ),
        question="paddy traps",
        crop="Paddy",
    )
    abbrev_decimal_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU Abbrev Decimal Trap",
            "https://pjtsau.edu.in/abbrev-decimal",
            "Paddy: Install approx. 4 pheromone traps/acre for rice hispa monitoring at 2.5 m spacing. Keep notes for BPH.",
            "pjtsau.edu.in",
        ),
        question="paddy rice hispa traps",
        crop="Paddy",
    )
    multi_sentence_traps_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU Multi Sentence Traps",
            "https://pjtsau.edu.in/multi-sent-traps",
            "Paddy: Install 4 pheromone traps/acre for rice hispa monitoring. Install 10 sticky traps/acre for BPH monitoring.",
            "pjtsau.edu.in",
        ),
        question="paddy traps",
        crop="Paddy",
    )

    # 0. Direct _extract_trap_purpose() checks on unsplit multi-sentence text
    p_cross = _extract_trap_purpose(
        "Paddy: Install 4 pheromone traps/acre. For stem borer monitoring, inspect the field regularly."
    )
    assert not p_cross.has_purpose and not p_cross.modes and not p_cross.pest_tokens

    p_cross_excl = _extract_trap_purpose(
        "Paddy: Install 4 pheromone traps/acre! For stem borer monitoring, inspect the field regularly."
    )
    assert not p_cross_excl.has_purpose

    p_earlier = _extract_trap_purpose(
        "Paddy: For stem borer monitoring, check dead hearts. Install 4 pheromone traps/acre."
    )
    assert not p_earlier.has_purpose

    p_same_abbrev = _extract_trap_purpose(
        "Paddy: Install approx. 4 pheromone traps/acre for rice hispa monitoring at 2.5 m spacing. Keep notes for BPH."
    )
    assert p_same_abbrev.has_purpose
    assert p_same_abbrev.modes == frozenset({"monitoring"})
    assert p_same_abbrev.pest_tokens == frozenset({"rice", "hispa"})

    p_lead = _extract_trap_purpose(
        "Paddy: Check seedlings regularly. For stem borer monitoring, install 4 pheromone traps/acre."
    )
    assert p_lead.has_purpose
    assert p_lead.modes == frozenset({"monitoring"})
    assert p_lead.pest_tokens == frozenset({"stem", "borer"})

    # 1. Unrelated later sentence must NOT supply trap purpose -> BLOCKED!
    out_later, b_later = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre for stem borer monitoring in paddy [1].",
        language="en",
        accepted_sources=[later_sentence_src],
        crop="Paddy",
    )
    assert b_later == 1 and out_later == TRAP_BLOCK_NOTICE_EN

    # 1b. Claim matching only the unpurposed trap sentence (without inventing the later sentence's purpose) -> ALLOWED!
    out_plain, b_plain = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre in paddy [1].",
        language="en",
        accepted_sources=[later_sentence_src],
        crop="Paddy",
    )
    assert b_plain == 0 and "4 pheromone traps/acre" in out_plain

    # 1c. Unrelated earlier sentence must NOT leak leading purpose into trap sentence -> BLOCKED!
    out_earlier, b_earlier = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre for stem borer monitoring in paddy [1].",
        language="en",
        accepted_sources=[earlier_sentence_src],
        crop="Paddy",
    )
    assert b_earlier == 1 and out_earlier == TRAP_BLOCK_NOTICE_EN

    # 2. A later sentence mentioning a different pest must NOT authorize the trap -> BLOCKED!
    out_diff_pest, b_diff_pest = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre for BPH monitoring in paddy [1].",
        language="en",
        accepted_sources=[later_diff_pest_src],
        crop="Paddy",
    )
    assert b_diff_pest == 1 and out_diff_pest == TRAP_BLOCK_NOTICE_EN

    # 3. Purpose within the same sentence remains valid (even when later sentence mentions another pest)!
    out_same_ok, b_same_ok = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre for rice hispa monitoring in paddy [1].",
        language="en",
        accepted_sources=[later_diff_pest_src],
        crop="Paddy",
    )
    assert b_same_ok == 0 and "rice hispa monitoring" in out_same_ok

    # 3b. Abbreviations and decimals (approx., 2.5 m) do not break same-sentence purpose parsing!
    out_abbrev_ok, b_abbrev_ok = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre for rice hispa monitoring in paddy [1].",
        language="en",
        accepted_sources=[abbrev_decimal_src],
        crop="Paddy",
    )
    assert b_abbrev_ok == 0 and "rice hispa monitoring" in out_abbrev_ok

    # 4. Leading purpose immediately attached to the recommendation remains valid!
    out_lead_ok, b_lead_ok = sanitize_chemical_dosages(
        "For stem borer monitoring, install 4 pheromone traps/acre in paddy [1].",
        language="en",
        accepted_sources=[leading_purpose_src],
        crop="Paddy",
    )
    assert b_lead_ok == 0 and "4 pheromone traps/acre" in out_lead_ok

    # 5. Multiple trap recommendations across sentences remain isolated!
    out_multi_ok_1, b_multi_ok_1 = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre for rice hispa monitoring in paddy [1].",
        language="en",
        accepted_sources=[multi_sentence_traps_src],
        crop="Paddy",
    )
    assert b_multi_ok_1 == 0 and "rice hispa monitoring" in out_multi_ok_1

    out_multi_ok_2, b_multi_ok_2 = sanitize_chemical_dosages(
        "Install 10 sticky traps/acre for BPH monitoring in paddy [1].",
        language="en",
        accepted_sources=[multi_sentence_traps_src],
        crop="Paddy",
    )
    assert b_multi_ok_2 == 0 and "BPH monitoring" in out_multi_ok_2

    out_multi_cross, b_multi_cross = sanitize_chemical_dosages(
        "Install 4 pheromone traps/acre for BPH monitoring in paddy [1].",
        language="en",
        accepted_sources=[multi_sentence_traps_src],
        crop="Paddy",
    )
    assert b_multi_cross == 1 and out_multi_cross == TRAP_BLOCK_NOTICE_EN

    # 6. Educational statements remain unaffected!
    edu_line = "Pheromone traps help monitor insect populations in paddy fields."
    out_edu, b_edu = sanitize_chemical_dosages(
        edu_line,
        language="en",
        accepted_sources=[later_sentence_src],
        crop="Paddy",
    )
    assert b_edu == 0 and out_edu == edu_line
