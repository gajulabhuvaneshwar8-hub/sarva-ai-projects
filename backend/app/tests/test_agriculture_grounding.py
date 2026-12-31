"""Automated tests for Agriculture Assistant strict source grounding, claim verification,
irrigation accuracy guards, weather staleness, and bilingual consistency."""

from datetime import datetime, timedelta, timezone

import pytest

from app.services.agriculture.grounding import (
    _split_claims,
    assess_agri_source,
    check_bilingual_consistency,
    check_weather_staleness,
    classify_source_region,
    detect_claim_contradiction,
    extract_crop_scoped_passages,
    find_dimension_conflicts,
    is_irrigation_query,
    quantity_matches_with_unit,
    verify_agriculture_claims,
)
from app.services.agriculture.service import (
    DOSAGE_BLOCK_NOTICE_EN,
    DOSAGE_BLOCK_NOTICE_TE,
    PESTICIDE_LABEL_BLOCK_NOTICE_EN,
    PESTICIDE_LABEL_BLOCK_NOTICE_TE,
    ask_agriculture,
    sanitize_chemical_dosages,
)
from app.services.ai.providers import LLMProvider, LLMResult
from app.services.research.providers import SearchProvider, SearchResultItem
from app.services.weather.providers import CurrentWeather, WeatherProvider, WeatherTimeoutError


class _StaticSearch(SearchProvider):
    provider_name = "tavily"

    def __init__(self, items: list[SearchResultItem]) -> None:
        self._items = items

    def is_configured(self) -> bool:
        return True

    async def search(self, query: str, max_results: int = 5):
        return self._items[:max_results]


class _StaleWeather(WeatherProvider):
    provider_name = "open-meteo"
    supported_features = ["current_weather"]

    def __init__(self, ts: str, *, fail_forecast: bool = False) -> None:
        self._ts = ts
        self._fail_forecast = fail_forecast

    def is_configured(self) -> bool:
        return True

    async def get_current(self, city: str, units: str = "metric") -> CurrentWeather:
        return CurrentWeather(
            city=city,
            country="IN",
            coordinates=None,
            temperature=25.0,
            feels_like=26.0,
            humidity=78,
            pressure=1012,
            wind_speed=2.5,
            weather_condition="Clouds",
            description="Overcast",
            observation_timestamp=self._ts,
            units=units,
            provider="open-meteo",
        )

    async def get_forecast(self, city: str, units: str = "metric"):
        if self._fail_forecast:
            raise WeatherTimeoutError("Forecast timed out")
        raise NotImplementedError


class _StubAgriLLM(LLMProvider):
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
            prompt_tokens=20,
            completion_tokens=40,
            total_tokens=60,
            latency_ms=10,
        )

    async def stream(self, *, system_prompt, history, user_message):
        yield ""


def test_irrelevant_and_official_but_irrelevant_sources_rejected() -> None:
    # 1. Quora / blog rejected even if text mentions paddy flowering
    quora = assess_agri_source(
        SearchResultItem(
            "Paddy flowering irrigation",
            "https://www.quora.com/How-to-irrigate-paddy-during-flowering",
            "Water paddy flowering stage every 3 days.",
            "quora.com",
        ),
        question="How to manage irrigation during paddy flowering?",
        crop="Paddy",
        growth_stage="flowering",
    )
    assert quora.accepted is False
    assert quora.source_tier == "Low-Quality / Unverified"

    # 2. Official domain, but administrative tender notice -> REJECTED!
    tender = assess_agri_source(
        SearchResultItem(
            "Tender Notice for Supply of Equipment",
            "https://icar.org.in/tenders/2026-irrigation-pump",
            "Bids invited for irrigation pumps before January.",
            "icar.org.in",
        ),
        question="How to manage irrigation during paddy flowering?",
        crop="Paddy",
        growth_stage="flowering",
    )
    assert tender.accepted is False
    assert "administrative" in (tender.rejection_reason or "").lower()

    # 3. Official domain, but unrelated crop advisory (cotton instead of paddy) -> REJECTED!
    wrong_crop = assess_agri_source(
        SearchResultItem(
            "Cotton Irrigation Schedule",
            "https://pjtsau.edu.in/cotton-irrigation-guide",
            "Cotton boll development requires drip irrigation management in black soil.",
            "pjtsau.edu.in",
        ),
        question="How to manage irrigation during paddy flowering?",
        crop="Paddy",
        growth_stage="flowering",
    )
    assert wrong_crop.accepted is False
    assert "cotton" in (wrong_crop.rejection_reason or "").lower()

    # 4. Official relevant paddy flowering advisory -> ACCEPTED!
    good = assess_agri_source(
        SearchResultItem(
            "PJTSAU Paddy Flowering Water Management",
            "https://pjtsau.edu.in/paddy-flowering-water",
            "During paddy flowering stage in Telangana, avoid moisture stress and maintain shallow standing water of 2 cm.",
            "pjtsau.edu.in",
        ),
        question="How to manage irrigation during paddy flowering?",
        crop="Paddy",
        growth_stage="flowering",
        location="Warangal",
    )
    assert good.accepted is True
    assert good.source_tier == "Official Government / University / Research"
    assert good.crop_matched is True
    assert good.stage_matched is True
    assert good.region_matched is True


def test_claim_verification_supported_partial_unsupported_and_conflicting() -> None:
    s1 = assess_agri_source(
        SearchResultItem(
            "PJTSAU Paddy Guide",
            "https://pjtsau.edu.in/paddy-water",
            "Maintain 2 cm standing water during paddy flowering stage to prevent spikelet sterility.",
            "pjtsau.edu.in",
        ),
        question="paddy flowering irrigation",
        crop="Paddy",
        growth_stage="flowering",
    )
    s2 = assess_agri_source(
        SearchResultItem(
            "TNAU Rice Guide",
            "https://agritech.tnau.ac.in/rice-water",
            "For rice flowering stage, avoid moisture stress in general field conditions.",
            "agritech.tnau.ac.in",
        ),
        question="paddy flowering irrigation",
        crop="Paddy",
        growth_stage="flowering",
    )

    # Supported + Unsupported numeric recommendation + Uncited
    text = (
        "Maintain 2 cm standing water during paddy flowering stage to prevent spikelet sterility [1]. "
        "Apply 45 kg/ha potash every 3 days during paddy flowering [1]. "
        "Irrigate fields immediately regardless of soil moisture."
    )
    ver = verify_agriculture_claims(text, [s1, s2], crop="Paddy", growth_stage="flowering")
    statuses = [v.status for v in ver]
    assert "Supported" in statuses
    assert statuses.count("Unsupported") >= 2

    # Crop matches but growth stage absent -> Partially Supported
    no_stage = assess_agri_source(
        SearchResultItem(
            "ICAR Paddy General Guide",
            "https://icar.org.in/paddy-general",
            "Paddy requires careful irrigation and drainage management to avoid moisture stress.",
            "icar.org.in",
        ),
        question="paddy flowering irrigation",
        crop="Paddy",
        growth_stage="flowering",
    )
    part_ver = verify_agriculture_claims(
        "Manage paddy irrigation and drainage carefully to avoid moisture stress [1].",
        [no_stage],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert part_ver[0].status == "Partially Supported"

    # Conflicting source values (2 cm vs 5 cm)
    conflict_s2 = assess_agri_source(
        SearchResultItem(
            "TNAU Rice Water Depth",
            "https://agritech.tnau.ac.in/rice-depth",
            "Maintain 5 cm standing water during rice flowering stage.",
            "agritech.tnau.ac.in",
        ),
        question="paddy flowering irrigation",
        crop="Paddy",
        growth_stage="flowering",
    )
    conf_ver = verify_agriculture_claims(
        "Maintain 2 cm standing water during paddy flowering stage [1].",
        [s1, conflict_s2],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert conf_ver[0].status == "Conflicting"


def test_bilingual_consistency_and_weather_staleness() -> None:
    warnings = check_bilingual_consistency(
        "Maintain 2 cm standing water [1].",
        "నీటి లోతును 5 cm నిర్వహించండి మరియు 10 days వేచి ఉండండి [1].",
    )
    assert len(warnings) == 2
    assert any("5" in w and "10" in w for w in warnings)
    assert any("2" in w for w in warnings)

    assert check_bilingual_consistency(
        "Maintain 2 cm standing water [1].",
        "పూత దశలో 2 cm నిలబడే నీటిని నిర్వహించండి [1].",
    ) == []

    stale_ts = (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat()
    fresh_ts = (datetime.now(timezone.utc) - timedelta(minutes=20)).isoformat()
    assert check_weather_staleness(stale_ts) is True
    assert check_weather_staleness(fresh_ts) is False
    assert is_irrigation_query("When should I irrigate paddy during flowering?") is True


async def test_ask_agriculture_missing_evidence_and_stale_weather() -> None:
    stale_ts = (datetime.now(timezone.utc) - timedelta(hours=6)).isoformat()
    llm_text = (
        "SECTION 1: SIMPLE ENGLISH\n"
        "Maintain 5 cm standing water every 3 days during paddy flowering.\n\n"
        "SECTION 2: SIMPLE TELUGU\n"
        "వరి పూత దశలో ప్రతి 4 days కి 7 cm నీటిని ఉంచండి."
    )
    ans = await ask_agriculture(
        question="Should I irrigate paddy during flowering given cloudy weather?",
        language_preference="both",
        crop="Paddy",
        location="Hyderabad",
        growth_stage="flowering",
        llm_provider=_StubAgriLLM(llm_text),
        search_provider=_StaticSearch(
            [
                SearchResultItem(
                    "Random Blog",
                    "https://quora.com/paddy-tips",
                    "Water paddy every 3 days.",
                    "quora.com",
                )
            ]
        ),
        weather_provider=_StaleWeather(stale_ts, fail_forecast=True),
    )
    assert ans.irrigation_detected is True
    assert ans.weather_stale is True
    assert ans.rainfall_forecast_summary is None
    assert len(ans.accepted_assessments) == 0
    assert len(ans.rejected_assessments) == 1
    assert any("freshness" in u for u in ans.unavailable_integrations)
    assert any("rainfall_forecast" in u for u in ans.unavailable_integrations)
    assert len(ans.claim_verifications) >= 1
    assert all(c.status == "Unsupported" for c in ans.claim_verifications)
    assert len(ans.bilingual_warnings) >= 1
    assert len(ans.missing_field_info) >= 1


def test_p0_strict_numeric_and_unit_verification() -> None:
    # 1. '2 days' MUST NEVER support '2 kg/ha', '2 ml/l', or '2 cm'
    days_src = assess_agri_source(
        SearchResultItem(
            "Paddy Irrigation Interval",
            "https://pjtsau.edu.in/paddy-interval",
            "Irrigate paddy during flowering stage after 2 days if field cracks appear.",
            "pjtsau.edu.in",
        ),
        question="paddy flowering",
        crop="Paddy",
        growth_stage="flowering",
    )
    bad_claims = (
        "Apply 2 kg/ha urea during paddy flowering stage [1]. "
        "Spray 2 ml/l chlorpyrifos during paddy flowering stage [1]. "
        "Maintain 2 cm standing water during paddy flowering stage [1]."
    )
    ver = verify_agriculture_claims(bad_claims, [days_src], crop="Paddy", growth_stage="flowering")
    assert len(ver) == 3
    assert all(v.status == "Unsupported" for v in ver)

    # 2. '2%' MUST NEVER support '2 ml/l'
    pct_src = assess_agri_source(
        SearchResultItem(
            "Paddy Stress Note",
            "https://tnau.ac.in/paddy-stress",
            "Yield loss can reach 2% during paddy flowering stress.",
            "tnau.ac.in",
        ),
        question="paddy flowering",
        crop="Paddy",
        growth_stage="flowering",
    )
    pct_ver = verify_agriculture_claims(
        "Spray 2 ml/l carbendazim during paddy flowering stage [1].",
        [pct_src],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert pct_ver[0].status == "Unsupported"

    # 3. Exact matching quantity + unit (and dimensionally valid conversions) CAN be supported
    assert quantity_matches_with_unit(("2", "cm"), [("20", "mm")]) is True
    assert quantity_matches_with_unit(("1", "t/ha"), [("10", "quintal/ha")]) is True
    assert quantity_matches_with_unit(("500", "g/ha"), [("0.5", "kg/ha")]) is True
    assert quantity_matches_with_unit(("2", "kg/ha"), [("2", "day")]) is False
    assert quantity_matches_with_unit(("2", "ml/l"), [("2", "%")]) is False

    exact_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU Paddy Flowering Water",
            "https://pjtsau.edu.in/paddy-water-exact",
            "Maintain 20 mm standing water depth during paddy flowering stage to prevent spikelet sterility.",
            "pjtsau.edu.in",
        ),
        question="paddy flowering water depth",
        crop="Paddy",
        growth_stage="flowering",
    )
    exact_ver = verify_agriculture_claims(
        "Maintain 2 cm standing water depth during paddy flowering stage [1].",
        [exact_src],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert exact_ver[0].status == "Supported"

    # Verify trailing word boundaries prevent unit substring collisions (e.g. '2 moisture' != '2 m')
    assert quantity_matches_with_unit(("2", "m"), [("2", "moisture")]) is False

    # Verify substring crop collisions ('rice' inside 'price', 'tur' inside 'moisture')
    fake_rice = assess_agri_source(
        SearchResultItem(
            "Market Price Bulletin",
            "https://agmarknet.gov.in/market-prices",
            "Vegetable market price rose sharply in regional trade service centers.",
            "agmarknet.gov.in",
        ),
        question="paddy irrigation",
        crop="Paddy",
    )
    assert fake_rice.crop_matched is False
    assert fake_rice.accepted is False


def test_p0_multi_crop_passage_isolation_and_ambiguous_ownership() -> None:
    multi_doc = SearchResultItem(
        "State Kharif Advisory Bulletin",
        "https://pjtsau.edu.in/kharif-bulletin",
        (
            "Paddy: Maintain shallow standing water of 2 cm during flowering stage.\n"
            "Cotton: Apply 50 kg/ha urea and spray 2 ml/l chlorpyrifos during boll formation."
        ),
        "pjtsau.edu.in",
    )
    paddy_assessed = assess_agri_source(
        multi_doc, question="paddy flowering dosage", crop="Paddy", growth_stage="flowering"
    )
    cotton_assessed = assess_agri_source(
        multi_doc, question="cotton boll formation dosage", crop="Cotton", growth_stage="fruiting"
    )

    # 4a. Cotton paragraph MUST NEVER validate Paddy dosage
    paddy_ver = verify_agriculture_claims(
        "Apply 50 kg/ha urea during paddy flowering stage [1].",
        [paddy_assessed],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert paddy_ver[0].status == "Unsupported"
    assert "another crop section" in paddy_ver[0].reason.lower()

    # 4b. Paddy paragraph MUST NEVER validate Cotton water depth
    cotton_ver = verify_agriculture_claims(
        "Maintain 2 cm standing water during cotton boll formation [1].",
        [cotton_assessed],
        crop="Cotton",
        growth_stage="fruiting",
    )
    assert cotton_ver[0].status == "Unsupported"
    assert "another crop section" in cotton_ver[0].reason.lower()

    # 4c. Same doc DOES validate Paddy's own 2 cm standing water
    paddy_ok = verify_agriculture_claims(
        "Maintain 2 cm standing water during paddy flowering stage [1].",
        [paddy_assessed],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert paddy_ok[0].status == "Supported"

    # 5. Ambiguous mixed-crop sentence NEVER returns Supported
    ambig_doc = SearchResultItem(
        "Mixed Crop Note",
        "https://icar.org.in/mixed-crop-note",
        "For paddy and cotton flowering management, apply 30 kg/ha potash.",
        "icar.org.in",
    )
    ambig_assessed = assess_agri_source(
        ambig_doc, question="paddy flowering potash", crop="Paddy", growth_stage="flowering"
    )
    passages = extract_crop_scoped_passages(ambig_doc.snippet, "paddy")
    assert all(p.ownership == "ambiguous" for p in passages)
    ambig_ver = verify_agriculture_claims(
        "Apply 30 kg/ha potash for paddy flowering [1].",
        [ambig_assessed],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert ambig_ver[0].status == "Unsupported"
    assert "ambiguous" in ambig_ver[0].reason.lower()


def test_p0_post_generation_chemical_and_fertilizer_dosage_blocker() -> None:
    paddy_no_dosage = assess_agri_source(
        SearchResultItem(
            "PJTSAU Paddy Guide",
            "https://pjtsau.edu.in/paddy-guide",
            "During paddy flowering, avoid moisture stress. Consult KVK before chemical sprays.",
            "pjtsau.edu.in",
        ),
        question="paddy flowering",
        crop="Paddy",
        growth_stage="flowering",
    )

    # 6. Unsupported urea dosage is blocked (and no alternative dosage invented!)
    en_urea, blocked_urea = sanitize_chemical_dosages(
        "Urea supplies nitrogen for leaf growth. Apply 120 kg/ha urea tomorrow [1].",
        language="en",
        accepted_sources=[paddy_no_dosage],
        crop="Paddy",
    )
    assert blocked_urea == 1
    assert "120 kg/ha" not in en_urea
    assert DOSAGE_BLOCK_NOTICE_EN in en_urea
    # 9. Educational chemical explanation WITHOUT dosage remains available!
    assert "Urea supplies nitrogen for leaf growth." in en_urea

    # 7. Unsupported pesticide dosage is blocked (even if prompt claimed it was verified!)
    en_pest, blocked_pest = sanitize_chemical_dosages(
        "Carbendazim is a systemic fungicide used in disease management. "
        "Verified dose: spray 2 g/l carbendazim on paddy flowering [1].",
        language="en",
        accepted_sources=[paddy_no_dosage],
        crop="Paddy",
    )
    assert blocked_pest == 1
    assert "2 g/l" not in en_pest
    assert "Carbendazim is a systemic fungicide used in disease management." in en_pest
    assert "KVK" in en_pest and "label" in en_pest.lower()

    # 8. Unsupported Telugu pesticide dosage is blocked while educational Telugu stays!
    te_text, blocked_te = sanitize_chemical_dosages(
        "యూరియా నత్రజనిని అందిస్తుంది. పూత దశలో పురుగుమందు 2 ml/l పిచికారీ చేయండి.",
        language="te",
        accepted_sources=[paddy_no_dosage],
        crop="Paddy",
    )
    assert blocked_te == 1
    assert "2 ml/l" not in te_text
    assert DOSAGE_BLOCK_NOTICE_TE in te_text or PESTICIDE_LABEL_BLOCK_NOTICE_TE in te_text
    assert "యూరియా నత్రజనిని అందిస్తుంది." in te_text

    # 10. Multi-crop isolation also applies inside chemical dosage blocker — no alternative dosage invented
    multi_src = assess_agri_source(
        SearchResultItem(
            "Kharif Advisory",
            "https://pjtsau.edu.in/kharif",
            "Paddy: Avoid moisture stress.\nCotton: Apply 50 kg/ha urea at squaring.",
            "pjtsau.edu.in",
        ),
        question="paddy urea",
        crop="Paddy",
    )
    blocked_cross, cnt_cross = sanitize_chemical_dosages(
        "Apply 50 kg/ha urea to paddy [1].",
        language="en",
        accepted_sources=[multi_src],
        crop="Paddy",
    )
    assert cnt_cross == 1
    assert "50 kg/ha" not in blocked_cross
    # Confirm notice invents NO numeric alternative dosage!
    assert not any(ch.isdigit() for ch in blocked_cross)

    # Exact target-crop + active + dosage + unit IS permitted with citation preserved
    verified_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU Paddy Nutrition",
            "https://pjtsau.edu.in/paddy-nutrition",
            "Paddy: Apply 50 kg/ha urea during active tillering.",
            "pjtsau.edu.in",
        ),
        question="paddy urea tillering",
        crop="Paddy",
        growth_stage="vegetative",
    )
    kept_text, kept_blocked = sanitize_chemical_dosages(
        "Apply 50 kg/ha urea during active tillering [1].",
        language="en",
        accepted_sources=[verified_src],
        crop="Paddy",
    )
    assert kept_blocked == 0
    assert "50 kg/ha urea" in kept_text
    assert "[1]" in kept_text


async def test_p0_ask_agriculture_blocks_dosages_in_both_languages_end_to_end() -> None:
    llm_reply = (
        "SECTION 1: SIMPLE ENGLISH\n"
        "Urea supplies nitrogen to plants. Apply 80 kg/ha urea and spray 2 ml/l chlorpyrifos [1].\n\n"
        "SECTION 2: SIMPLE TELUGU\n"
        "యూరియా మొక్కలకు నత్రజనిని అందిస్తుంది. ఎకరానికి 50 kg/acre యూరియా మరియు పురుగుమందు 2 మి.లీ/లీటరు వాడండి [1]."
    )
    ans = await ask_agriculture(
        question="How should I manage nitrogen and pests in paddy flowering?",
        language_preference="both",
        crop="Paddy",
        growth_stage="flowering",
        llm_provider=_StubAgriLLM(llm_reply),
        search_provider=_StaticSearch(
            [
                SearchResultItem(
                    "PJTSAU Paddy Advisory",
                    "https://pjtsau.edu.in/paddy-adv",
                    "Paddy flowering requires avoiding moisture stress and consulting KVK.",
                    "pjtsau.edu.in",
                )
            ]
        ),
    )
    assert ans.high_risk_detected is True
    assert "80 kg/ha" not in ans.sections["english"]
    assert "2 ml/l" not in ans.sections["english"]
    assert "50 kg/acre" not in ans.sections["telugu"]
    assert "2 మి.లీ" not in ans.sections["telugu"]
    assert "Urea supplies nitrogen to plants." in ans.sections["english"]
    assert "యూరియా మొక్కలకు నత్రజనిని అందిస్తుంది." in ans.sections["telugu"]


def test_p02_heading_inheritance_markdown_numbered_and_title_bleed() -> None:
    # 1. Paddy heading followed by a dosage paragraph (single newline AND blank line after bare heading)
    ex_a = "Paddy:\nApply the recommended fertilizer during flowering at 25 kg/ha."
    passages_a = extract_crop_scoped_passages(ex_a, "paddy")
    assert [p.ownership for p in passages_a] == ["target", "target"]

    # 2. Cotton heading followed by a dosage paragraph -> explicitly 'other', CANNOT support Paddy
    ex_b = (
        "Paddy:\nApply fertilizer during flowering.\n\n"
        "Cotton:\nApply urea at 45 kg/ha."
    )
    passages_b = extract_crop_scoped_passages(ex_b, "paddy")
    assert passages_b[0].ownership == "target"
    assert passages_b[1].ownership == "target"
    assert passages_b[2].ownership == "other"
    assert passages_b[3].ownership == "other"
    b_src = assess_agri_source(
        SearchResultItem("Bulletin", "https://pjtsau.edu.in/b", ex_b, "pjtsau.edu.in"),
        question="paddy flowering",
        crop="Paddy",
        growth_stage="flowering",
    )
    ver_b = verify_agriculture_claims(
        "Apply urea at 45 kg/ha during paddy flowering [1].",
        [b_src],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert ver_b[0].status == "Unsupported"

    # 3. Paddy and Cotton ambiguous heading -> body inherits 'ambiguous', never 'target'
    ex_c = "Paddy and Cotton:\nApply urea at 45 kg/ha."
    passages_c = extract_crop_scoped_passages(ex_c, "paddy")
    assert all(p.ownership == "ambiguous" for p in passages_c)

    # 4. Markdown, numbered, and parenthetical unrecognized headings reset previous crop inheritance
    md_doc = (
        "## Paddy\n"
        "Monitor soil moisture carefully.\n"
        "## Sunflower\n"
        "Apply 30 kg/ha boron.\n"
        "2. Sesame (Rabi):\n"
        "Apply 20 kg/ha sulphur."
    )
    passages_md = extract_crop_scoped_passages(md_doc, "paddy")
    assert passages_md[0].ownership == "target"
    assert passages_md[1].ownership == "target"
    assert passages_md[2].ownership != "target"
    assert passages_md[3].ownership != "target"
    assert passages_md[4].ownership != "target"
    assert passages_md[5].ownership != "target"

    # 5. Title-to-snippet contamination: title says 'Paddy' but snippet does NOT mention paddy
    title_only_src = assess_agri_source(
        SearchResultItem(
            "Paddy Cultivation Portal",
            "https://pjtsau.edu.in/paddy-portal",
            "Apply 50 kg/ha urea as soil application during flowering stage.",
            "pjtsau.edu.in",
        ),
        question="paddy flowering urea",
        crop="Paddy",
        growth_stage="flowering",
    )
    blocked_title, cnt_title = sanitize_chemical_dosages(
        "Apply 50 kg/ha urea as soil application [1].",
        language="en",
        accepted_sources=[title_only_src],
        crop="Paddy",
        question="paddy flowering urea",
    )
    assert cnt_title == 1
    assert "50 kg/ha" not in blocked_title
    ver_title = verify_agriculture_claims(
        "Apply 50 kg/ha urea as soil application [1].",
        [title_only_src],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert ver_title[0].status == "Unsupported"


def test_p02_blank_crop_application_method_partial_cite_and_conflicts() -> None:
    # 6. Blank crop input with ambiguous multi-crop source -> blocked!
    multi_src = assess_agri_source(
        SearchResultItem(
            "Kharif Advisory",
            "https://pjtsau.edu.in/kharif",
            "Paddy: Avoid moisture stress.\nCotton: Apply 50 kg/ha urea as soil application.",
            "pjtsau.edu.in",
        ),
        question="how much urea",
        crop=None,
    )
    out_blank, cnt_blank = sanitize_chemical_dosages(
        "Apply 50 kg/ha urea as soil application [1].",
        language="en",
        accepted_sources=[multi_src],
        crop=None,
        question="how much urea",
    )
    assert cnt_blank == 1
    assert "50 kg/ha" not in out_blank

    # 7. Soil application evidence MUST NOT authorize foliar spray recommendation
    soil_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU Paddy Soil Guide",
            "https://pjtsau.edu.in/paddy-soil",
            "Paddy: Apply 50 kg/ha urea as basal soil application at transplanting.",
            "pjtsau.edu.in",
        ),
        question="paddy urea spray",
        crop="Paddy",
    )
    out_method, cnt_method = sanitize_chemical_dosages(
        "Spray 50 kg/ha urea as foliar spray on paddy [1].",
        language="en",
        accepted_sources=[soil_src],
        crop="Paddy",
        question="paddy urea foliar spray",
    )
    assert cnt_method == 1
    assert "50 kg/ha" not in out_method

    # 8. Exact crop, chemical, dosage AND application context match -> ALLOWED!
    kept_soil, cnt_kept = sanitize_chemical_dosages(
        "Apply 50 kg/ha urea as basal soil application on paddy [1].",
        language="en",
        accepted_sources=[soil_src],
        crop="Paddy",
        question="paddy urea basal soil application",
    )
    assert cnt_kept == 0
    assert "50 kg/ha urea" in kept_soil
    assert "[1]" in kept_soil

    # 14. Partial citation support: [1] matches, [2] does NOT -> fail closed!
    non_supporting_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU Paddy Water",
            "https://pjtsau.edu.in/paddy-water",
            "Paddy: Maintain shallow standing water during flowering stage.",
            "pjtsau.edu.in",
        ),
        question="paddy urea",
        crop="Paddy",
    )
    out_partial, cnt_partial = sanitize_chemical_dosages(
        "Apply 50 kg/ha urea as basal soil application on paddy [1] [2].",
        language="en",
        accepted_sources=[soil_src, non_supporting_src],
        crop="Paddy",
        question="paddy urea",
    )
    assert cnt_partial == 1
    assert "[2]" not in out_partial

    # 15. Conflicting dosage values across sources (50 kg/ha vs 80 kg/ha) -> fail closed!
    conflict_src = assess_agri_source(
        SearchResultItem(
            "TNAU Paddy Nutrition",
            "https://tnau.ac.in/paddy-nut",
            "Paddy: Apply 80 kg/ha urea as basal soil application.",
            "tnau.ac.in",
        ),
        question="paddy urea",
        crop="Paddy",
    )
    out_conflict, cnt_conflict = sanitize_chemical_dosages(
        "Apply 50 kg/ha urea as basal soil application on paddy [1].",
        language="en",
        accepted_sources=[soil_src, conflict_src],
        crop="Paddy",
        question="paddy urea",
    )
    assert cnt_conflict == 1
    assert "50 kg/ha" not in out_conflict


def test_p02_missing_terms_simple_units_split_sentences_and_telugu_postpositions() -> None:
    empty_sources: list = []

    # 9. Newly added chemical terms & simple dosage units (not just /acre, /ha, /l)
    risky_lines = [
        "Apply 50 kg/ha fertilizer on paddy.",
        "Spray 20 ml chlorpyrifos in 10 L water.",
        "Apply 100 g urea per plant.",
        "Spray 2% neem oil on cotton leaves.",
        "Apply 50 kg urea per acre.",
        "Apply 2 g/l thiophanate-methyl for leaf spot.",
        "Apply 1 kg/ha atrazine as pre-emergence.",
        "Apply 1.5 l/ha pendimethalin.",
        "Apply 250 ml/ha bispyribac.",
        "Apply 5 g/l 19-19-19 foliar spray.",
        "Apply 1 kg/ha 2,4-D.",
        "Apply 2 g/l copper hydroxide.",
        "Apply 3 g/l sulphur.",
    ]
    for line in risky_lines:
        sanitized, blocked = sanitize_chemical_dosages(
            line, language="en", accepted_sources=empty_sources, crop="Paddy"
        )
        assert blocked == 1, f"Expected block for: {line}"
        assert sanitized in (DOSAGE_BLOCK_NOTICE_EN, PESTICIDE_LABEL_BLOCK_NOTICE_EN)

    # 10. Dosage split across adjacent sentences AND adjacent bullet lines
    split_sent, cnt_split = sanitize_chemical_dosages(
        "Use urea. Apply 50 kg/ha.",
        language="en",
        accepted_sources=empty_sources,
        crop="Paddy",
    )
    assert cnt_split == 1
    assert "50 kg/ha" not in split_sent
    assert "Use urea." in split_sent

    split_bullet, cnt_bullet = sanitize_chemical_dosages(
        "Use urea.\n- Apply 50 kg/ha.",
        language="en",
        accepted_sources=empty_sources,
        crop="Paddy",
    )
    assert cnt_bullet == 1
    assert "50 kg/ha" not in split_bullet

    # 11. Telugu postpositional dosage expressions
    te_postpositions = [
        "లీటరుకు 2 ml పురుగుమందు వాడండి.",
        "ఎకరానికి 50 kg యూరియా వేయండి.",
        "హెక్టారుకు 100 kg ఎరువు వేయండి.",
    ]
    for line in te_postpositions:
        out, cnt = sanitize_chemical_dosages(
            line, language="te", accepted_sources=empty_sources, crop="Paddy"
        )
        assert cnt == 1, f"Expected Telugu postposition block for: {line}"
        assert out in (DOSAGE_BLOCK_NOTICE_TE, PESTICIDE_LABEL_BLOCK_NOTICE_TE)

    # 12. Telugu digits & mixed English/Telugu quantities (even when language='en'!)
    out_digits, cnt_digits = sanitize_chemical_dosages(
        "లీటరుకు ౨ ml మందు పిచికారీ చేయండి.",
        language="en",
        accepted_sources=empty_sources,
        crop="Paddy",
    )
    assert cnt_digits == 1
    assert out_digits in (DOSAGE_BLOCK_NOTICE_TE, PESTICIDE_LABEL_BLOCK_NOTICE_TE)

    # 16. Educational explanations WITHOUT application dosage remain untouched
    edu_en = (
        "Urea provides nitrogen for leaf growth. "
        "Pendimethalin is a pre-emergence herbicide used under weed management. "
        "Consult KVK for exact fertilizer dosage."
    )
    out_edu_en, cnt_edu_en = sanitize_chemical_dosages(
        edu_en, language="en", accepted_sources=empty_sources, crop="Paddy"
    )
    assert cnt_edu_en == 0
    assert out_edu_en == edu_en

    edu_te = "యూరియా మొక్కలకు నత్రజనిని అందిస్తుంది. మోతాదు కోసం స్థానిక KVK ను సంప్రదించండి."
    out_edu_te, cnt_edu_te = sanitize_chemical_dosages(
        edu_te, language="te", accepted_sources=empty_sources, crop="Paddy"
    )
    assert cnt_edu_te == 0
    assert out_edu_te == edu_te


async def test_p02_telugu_dosage_in_additional_section_is_blocked() -> None:
    # 13. Telugu dosage inside SECTION 3: ADDITIONAL INFORMATION must be blocked regardless of language='en'
    llm_reply = (
        "SECTION 1: SIMPLE ENGLISH\n"
        "Monitor paddy leaves closely for disease symptoms.\n\n"
        "SECTION 3: ADDITIONAL INFORMATION\n"
        "లీటరుకు 2 ml పురుగుమందు పిచికారీ చేయండి."
    )
    ans = await ask_agriculture(
        question="How to monitor paddy disease?",
        language_preference="en",
        crop="Paddy",
        llm_provider=_StubAgriLLM(llm_reply),
        search_provider=_StaticSearch([]),
    )
    assert ans.high_risk_detected is True
    assert "2 ml" not in ans.sections["additional"]
    assert (
        DOSAGE_BLOCK_NOTICE_EN in ans.sections["additional"]
        or PESTICIDE_LABEL_BLOCK_NOTICE_EN in ans.sections["additional"]
    )
    assert "Monitor paddy leaves closely" in ans.sections["english"]


def test_p03_chemical_to_quantity_binding_and_swapped_dosages() -> None:
    dual_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU Paddy Nutrition",
            "https://pjtsau.edu.in/paddy-npk",
            "Paddy: Apply 20 kg/ha urea and 50 kg/ha potash.",
            "pjtsau.edu.in",
        ),
        question="paddy urea potash",
        crop="Paddy",
    )

    # 1. Correct individual and combined chemical->dosage associations ALLOWED
    for ok_line in (
        "Apply 20 kg/ha urea on paddy [1].",
        "Apply 50 kg/ha potash on paddy [1].",
        "Apply 20 kg/ha urea and 50 kg/ha potash on paddy [1].",
    ):
        out, blocked = sanitize_chemical_dosages(
            ok_line, language="en", accepted_sources=[dual_src], crop="Paddy"
        )
        assert blocked == 0, f"Expected allowed: {ok_line}"
        assert "[1]" in out

    # 2. Swapped urea and potash quantities MUST BE BLOCKED
    for bad_line in (
        "Apply 50 kg/ha urea on paddy [1].",
        "Apply 20 kg/ha potash on paddy [1].",
        "Apply 50 kg/ha urea and 20 kg/ha potash on paddy [1].",
    ):
        out, blocked = sanitize_chemical_dosages(
            bad_line, language="en", accepted_sources=[dual_src], crop="Paddy"
        )
        assert blocked == 1, f"Expected blocked swap: {bad_line}"
        assert "50 kg/ha" not in out and "20 kg/ha" not in out
        assert not any(ch.isdigit() for ch in out)  # 12. No replacement dosage invented

    # 3. Multiple chemical recommendations in one paragraph (distinct sentences)
    para_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU Paddy Schedule",
            "https://pjtsau.edu.in/paddy-sched",
            "Paddy: Apply 20 kg/ha urea at basal stage. Apply 25 kg/ha zinc sulphate at soil application.",
            "pjtsau.edu.in",
        ),
        question="paddy schedule",
        crop="Paddy",
    )
    bad_para, cnt_para = sanitize_chemical_dosages(
        "Apply 25 kg/ha urea at basal stage [1]. Apply 20 kg/ha zinc sulphate at soil application [1].",
        language="en",
        accepted_sources=[para_src],
        crop="Paddy",
    )
    assert cnt_para == 2
    assert "25 kg/ha" not in bad_para and "20 kg/ha" not in bad_para


def test_p03_cross_unit_conflicts_and_no_false_conflicts_on_unrelated_metrics() -> None:
    # 4a. Equivalent cross-unit conflict: 50 kg/ha urea vs 0.1 t/ha urea (100 kg/ha) -> CONFLICT
    u1 = assess_agri_source(
        SearchResultItem("S1", "https://pjtsau.edu.in/u1", "Paddy: Apply 50 kg/ha urea.", "pjtsau.edu.in"),
        question="paddy urea",
        crop="Paddy",
    )
    u2 = assess_agri_source(
        SearchResultItem("S2", "https://tnau.ac.in/u2", "Paddy: Apply 0.1 t/ha urea.", "tnau.ac.in"),
        question="paddy urea",
        crop="Paddy",
    )
    conflicts_urea = find_dimension_conflicts([u1, u2], target_crop="paddy")
    assert ("urea", "mass_per_area") in conflicts_urea
    blocked_u, cnt_u = sanitize_chemical_dosages(
        "Apply 50 kg/ha urea on paddy [1].",
        language="en",
        accepted_sources=[u1, u2],
        crop="Paddy",
    )
    assert cnt_u == 1
    assert "50 kg/ha" not in blocked_u

    # 4b. Equivalent cross-unit conflict: 2 cm standing water vs 50 mm standing water -> CONFLICT
    w1 = assess_agri_source(
        SearchResultItem("W1", "https://pjtsau.edu.in/w1", "Paddy: Maintain 2 cm standing water.", "pjtsau.edu.in"),
        question="paddy water",
        crop="Paddy",
    )
    w2 = assess_agri_source(
        SearchResultItem("W2", "https://tnau.ac.in/w2", "Paddy: Maintain 50 mm standing water.", "tnau.ac.in"),
        question="paddy water",
        crop="Paddy",
    )
    conflicts_water = find_dimension_conflicts([w1, w2], target_crop="paddy")
    assert ("standing_water", "length") in conflicts_water

    # 4c. Equal cross-unit values (2 cm == 20 mm) -> NOT a conflict!
    w_eq = assess_agri_source(
        SearchResultItem("W3", "https://tnau.ac.in/w3", "Paddy: Maintain 20 mm standing water.", "tnau.ac.in"),
        question="paddy water",
        crop="Paddy",
    )
    assert find_dimension_conflicts([w1, w_eq], target_crop="paddy") == {}

    # 5. Unrelated metrics sharing the same unit MUST NOT create false conflicts
    z_src = assess_agri_source(
        SearchResultItem("Z1", "https://tnau.ac.in/z1", "Paddy: Apply 25 kg/ha zinc.", "tnau.ac.in"),
        question="paddy nutrition",
        crop="Paddy",
    )
    assert find_dimension_conflicts([u1, z_src], target_crop="paddy") == {}
    # Because there is NO conflict between urea and zinc, 50 kg/ha urea remains permitted!
    ok_u, ok_cnt = sanitize_chemical_dosages(
        "Apply 50 kg/ha urea on paddy [1].",
        language="en",
        accepted_sources=[u1, z_src],
        crop="Paddy",
    )
    assert ok_cnt == 0
    assert "50 kg/ha urea" in ok_u

    panicle_src = assess_agri_source(
        SearchResultItem("P1", "https://icar.org.in/p1", "Paddy: Panicle length averages 5 cm.", "icar.org.in"),
        question="paddy morphology",
        crop="Paddy",
    )
    assert find_dimension_conflicts([w1, panicle_src], target_crop="paddy") == {}


def test_p03_brands_spelled_out_qualitative_telugu_multisentece_and_educational() -> None:
    empty: list = []

    # 6. Trade-name dosage instructions blocked when active identity is unverified
    for brand_line in (
        "Spray 2 ml/l Confidor on cotton.",
        "Apply 150 ml/acre Coragen for stem borer.",
        "Spray 1 ml/l Amistar during flowering.",
        "Mix 2 g/l Ridomil in water.",
        "Use 5 ml/l Roundup on weeds.",
    ):
        out, cnt = sanitize_chemical_dosages(
            brand_line, language="en", accepted_sources=empty, crop="Paddy"
        )
        assert cnt == 1, f"Expected brand block for: {brand_line}"
        assert out in (DOSAGE_BLOCK_NOTICE_EN, PESTICIDE_LABEL_BLOCK_NOTICE_EN)

    # 7. Spelled-out English quantities detected and blocked
    for spelled_line in (
        "Apply fifty kg per hectare of urea.",
        "Spray two ml per liter of carbendazim.",
        "Use half a bag of urea during tillering.",
        "Apply twenty-five grams per liter zinc sulphate.",
    ):
        out, cnt = sanitize_chemical_dosages(
            spelled_line, language="en", accepted_sources=empty, crop="Paddy"
        )
        assert cnt == 1, f"Expected spelled-out block for: {spelled_line}"
        assert out in (DOSAGE_BLOCK_NOTICE_EN, PESTICIDE_LABEL_BLOCK_NOTICE_EN)

    # 8. Qualitative Telugu quantities detected and blocked (no invented numeric equivalent)
    for qual_te in (
        "అర బస్తా యూరియా వేయండి.",
        "ఒక ప్యాకెట్ పురుగుమందు వాడండి.",
        "సగం సీసా మందు పిచికారీ చేయండి.",
    ):
        out, cnt = sanitize_chemical_dosages(
            qual_te, language="te", accepted_sources=empty, crop="Paddy"
        )
        assert cnt == 1, f"Expected qualitative Telugu block for: {qual_te}"
        assert out in (DOSAGE_BLOCK_NOTICE_TE, PESTICIDE_LABEL_BLOCK_NOTICE_TE)
        assert not any(ch.isdigit() for ch in out)

    # 9. Multi-sentence dosage association (>1 sentence apart inside same paragraph)
    multi_sent = (
        "Use urea for vegetative growth. "
        "Apply after draining excess water during active stage. "
        "Apply 50 kg/ha."
    )
    out_ms, cnt_ms = sanitize_chemical_dosages(
        multi_sent, language="en", accepted_sources=empty, crop="Paddy"
    )
    assert cnt_ms == 1
    assert "50 kg/ha" not in out_ms
    assert "Use urea for vegetative growth." in out_ms

    # 10. Mixed-language dosage detection (English language mode)
    out_mix, cnt_mix = sanitize_chemical_dosages(
        "Spray 2 ml/l పురుగుమందు during flowering.",
        language="en",
        accepted_sources=empty,
        crop="Paddy",
    )
    assert cnt_mix == 1
    assert out_mix in (DOSAGE_BLOCK_NOTICE_TE, PESTICIDE_LABEL_BLOCK_NOTICE_TE)

    # 11. Useful educational explanations WITHOUT application rate preserved intact
    edu_text = (
        "Urea supplies nitrogen to crops. "
        "Excessive fertilizer use can contribute to runoff. "
        "Farmers should follow registered product labels."
    )
    out_edu, cnt_edu = sanitize_chemical_dosages(
        edu_text, language="en", accepted_sources=empty, crop="Paddy"
    )
    assert cnt_edu == 0
    assert out_edu == edu_text


def test_p04_generic_categories_blocked_and_specific_actives_allowed() -> None:
    generic_src = assess_agri_source(
        SearchResultItem(
            "Generic Note",
            "https://pjtsau.edu.in/gen",
            "Paddy: Apply 50 kg/ha fertilizer at basal stage. Spray 2 ml/l pesticide during flowering.",
            "pjtsau.edu.in",
        ),
        question="paddy dosage",
        crop="Paddy",
    )
    for line in (
        "Apply 50 kg/ha fertilizer at basal stage on paddy [1].",
        "Spray 2 ml/l pesticide during flowering on paddy [1].",
        "Spray 2 ml/l insecticide on paddy [1].",
        "Spray 2 ml/l fungicide on paddy [1].",
        "Apply 50 kg/ha herbicide on paddy [1].",
    ):
        out, blocked = sanitize_chemical_dosages(
            line, language="en", accepted_sources=[generic_src], crop="Paddy"
        )
        assert blocked == 1, f"Generic category must be blocked: {line}"
        assert out in (DOSAGE_BLOCK_NOTICE_EN, PESTICIDE_LABEL_BLOCK_NOTICE_EN)

    # Specific recognized chemical identity WITH exact source support still works!
    specific_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU Paddy Urea",
            "https://pjtsau.edu.in/urea",
            "Paddy: Apply 50 kg/ha urea as basal soil application.",
            "pjtsau.edu.in",
        ),
        question="paddy urea",
        crop="Paddy",
    )
    kept, cnt = sanitize_chemical_dosages(
        "Apply 50 kg/ha urea fertilizer as basal soil application on paddy [1].",
        language="en",
        accepted_sources=[specific_src],
        crop="Paddy",
    )
    assert cnt == 0
    assert "50 kg/ha urea fertilizer" in kept
    assert "[1]" in kept


def test_p04_same_source_conflicts_and_identical_quantities() -> None:
    # Contradictory quantities inside the SAME source -> MUST BE FLAGGED & BLOCKED!
    contradictory = assess_agri_source(
        SearchResultItem(
            "Contradictory Advisory",
            "https://pjtsau.edu.in/contradict",
            "Paddy: Apply 50 kg/ha urea.\nPaddy: Apply 100 kg/ha urea.",
            "pjtsau.edu.in",
        ),
        question="paddy urea",
        crop="Paddy",
    )
    conflicts = find_dimension_conflicts([contradictory], target_crop="paddy")
    assert ("urea", "mass_per_area") in conflicts
    out_block, cnt_block = sanitize_chemical_dosages(
        "Apply 50 kg/ha urea on paddy [1].",
        language="en",
        accepted_sources=[contradictory],
        crop="Paddy",
    )
    assert cnt_block == 1
    assert "50 kg/ha" not in out_block

    # Identical quantities repeated inside the SAME source -> NOT a conflict!
    consistent = assess_agri_source(
        SearchResultItem(
            "Consistent Advisory",
            "https://pjtsau.edu.in/consistent",
            "Paddy: Apply 50 kg/ha urea.\nPaddy: Repeat reminder of 50 kg/ha urea.",
            "pjtsau.edu.in",
        ),
        question="paddy urea",
        crop="Paddy",
    )
    assert find_dimension_conflicts([consistent], target_crop="paddy") == {}
    out_ok, cnt_ok = sanitize_chemical_dosages(
        "Apply 50 kg/ha urea on paddy [1].",
        language="en",
        accepted_sources=[consistent],
        crop="Paddy",
    )
    assert cnt_ok == 0
    assert "50 kg/ha urea" in out_ok

    # Unrelated subjects inside the SAME source sharing a unit -> NOT a false conflict!
    unrelated = assess_agri_source(
        SearchResultItem(
            "Multi Nutrient",
            "https://pjtsau.edu.in/nutrients",
            "Paddy: Apply 50 kg/ha urea.\nPaddy: Apply 25 kg/ha zinc.",
            "pjtsau.edu.in",
        ),
        question="paddy nutrition",
        crop="Paddy",
    )
    assert find_dimension_conflicts([unrelated], target_crop="paddy") == {}


def test_p04_percentage_dosages_and_educational_percentages() -> None:
    empty: list = []
    # Unsupported numeric percentage dosages MUST be blocked
    for pct_line in (
        "Spray 2% neem oil on paddy leaves.",
        "Spray 2 % neem oil on cotton.",
        "Apply 2% urea as foliar spray.",
    ):
        out, blocked = sanitize_chemical_dosages(
            pct_line, language="en", accepted_sources=empty, crop="Paddy"
        )
        assert blocked == 1, f"Expected percentage dosage block: {pct_line}"
        assert out in (DOSAGE_BLOCK_NOTICE_EN, PESTICIDE_LABEL_BLOCK_NOTICE_EN)

    # Educational percentage statements MUST be preserved!
    for edu_pct in (
        "Urea contains 46% nitrogen.",
        "DAP contains 18% nitrogen and 46% phosphorus.",
        "Muriate of potash contains 60% potash.",
        "Yield loss can reach 20% under severe stress.",
        "Soil moisture fell by 15% during dry weather.",
    ):
        out, blocked = sanitize_chemical_dosages(
            edu_pct, language="en", accepted_sources=empty, crop="Paddy"
        )
        assert blocked == 0, f"Educational percentage should be preserved: {edu_pct}"
        assert out == edu_pct


def test_p04_kg_acre_and_kg_ha_conversion_and_conflict_checks() -> None:
    # 50 kg/acre ≈ 123.55 kg/ha (dimensionally valid conversion!)
    assert quantity_matches_with_unit(("50", "kg/acre"), [("123.55", "kg/ha")]) is True
    assert quantity_matches_with_unit(("50", "kg/acre"), [("50", "kg/ha")]) is False
    # Never mix mass_per_area with mass, volume, or concentration
    assert quantity_matches_with_unit(("50", "kg/acre"), [("50", "kg")]) is False
    assert quantity_matches_with_unit(("50", "kg/acre"), [("50", "ml/acre")]) is False
    assert quantity_matches_with_unit(("50", "kg/ha"), [("50", "ml/l")]) is False

    # Conflicting kg/acre vs kg/ha values for same chemical -> CONFLICT!
    a1 = assess_agri_source(
        SearchResultItem("A1", "https://pjtsau.edu.in/a1", "Paddy: Apply 50 kg/acre urea.", "pjtsau.edu.in"),
        question="paddy urea",
        crop="Paddy",
    )
    a2 = assess_agri_source(
        SearchResultItem("A2", "https://tnau.ac.in/a2", "Paddy: Apply 50 kg/ha urea.", "tnau.ac.in"),
        question="paddy urea",
        crop="Paddy",
    )
    conflicts = find_dimension_conflicts([a1, a2], target_crop="paddy")
    assert ("urea", "mass_per_area") in conflicts

    # Equivalent kg/acre vs kg/ha values -> NOT a conflict!
    a_eq = assess_agri_source(
        SearchResultItem("A3", "https://tnau.ac.in/a3", "Paddy: Apply 123.55 kg/ha urea.", "tnau.ac.in"),
        question="paddy urea",
        crop="Paddy",
    )
    assert find_dimension_conflicts([a1, a_eq], target_crop="paddy") == {}


def test_p11_telangana_regional_ranking_for_paddy_cotton_chilli_maize() -> None:
    # 1. Telangana-specific sources for Paddy, Cotton, Chilli, Maize
    tg_official = assess_agri_source(
        SearchResultItem(
            "Telangana Agri Dept Paddy Advisory",
            "https://agri.telangana.gov.in/paddy-flowering",
            "Paddy flowering in Warangal Telangana requires maintaining 2 cm shallow water to avoid stress.",
            "agri.telangana.gov.in",
        ),
        question="paddy flowering irrigation",
        crop="Paddy",
        growth_stage="flowering",
        location="Warangal",
    )
    assert tg_official.is_telangana_specific is True
    assert tg_official.region_group == "telangana"
    assert tg_official.region_rank == 8
    assert tg_official.region_matched is True

    tg_cotton = assess_agri_source(
        SearchResultItem(
            "PJTSAU Cotton Boll Management",
            "https://pjtsau.edu.in/cotton-boll",
            "Cotton boll formation in Telangana black soil requires careful moisture monitoring.",
            "pjtsau.edu.in",
        ),
        question="cotton boll formation black soil",
        crop="Cotton",
        growth_stage="fruiting",
        soil_type="black",
        location="Adilabad",
    )
    assert tg_cotton.accepted is True
    assert tg_cotton.is_telangana_specific is True
    assert tg_cotton.region_rank == 7
    assert tg_cotton.crop_matched is True
    assert tg_cotton.stage_matched is True
    assert tg_cotton.soil_matched is True

    tg_chilli = assess_agri_source(
        SearchResultItem(
            "SKLTSHU Chilli Flowering Guide",
            "https://skltshu.ac.in/chilli-flowering",
            "Chilli (మిర్చి) flowering in Khammam Telangana requires drainage and flower-drop monitoring.",
            "skltshu.ac.in",
        ),
        question="chilli flowering management",
        crop="Chilli",
        growth_stage="flowering",
        location="Khammam",
    )
    assert tg_chilli.accepted is True
    assert tg_chilli.is_telangana_specific is True
    assert tg_chilli.crop_matched is True
    assert tg_chilli.stage_matched is True

    tg_maize = assess_agri_source(
        SearchResultItem(
            "PJTSAU Maize Tasseling Advisory",
            "https://pjtsau.edu.in/maize-tasseling",
            "Maize tasseling and silking stages in Karimnagar require avoiding soil moisture stress.",
            "pjtsau.edu.in",
        ),
        question="maize tasseling irrigation",
        crop="Maize",
        growth_stage="flowering",
        location="Karimnagar",
    )
    assert tg_maize.accepted is True
    assert tg_maize.is_telangana_specific is True
    assert tg_maize.crop_matched is True
    assert tg_maize.stage_matched is True

    # 2. Andhra Pradesh source on Telangana query -> clearly AP, NOT Telangana!
    ap_src = assess_agri_source(
        SearchResultItem(
            "ANGRAU Paddy Flowering Note",
            "https://angrau.ac.in/paddy-flowering",
            "Paddy flowering in Guntur Andhra Pradesh needs shallow water management.",
            "angrau.ac.in",
        ),
        question="paddy flowering irrigation",
        crop="Paddy",
        growth_stage="flowering",
        location="Warangal",
    )
    assert ap_src.accepted is True
    assert ap_src.region_group == "andhra_pradesh"
    assert ap_src.is_telangana_specific is False
    assert ap_src.region_matched is False
    assert ap_src.region_rank == 6

    # 3. Karnataka / Tamil Nadu sources on Telangana query -> other_state, NOT Telangana!
    ka_src = assess_agri_source(
        SearchResultItem(
            "IMD District Bulletin Dakshina Kannada",
            "https://imdagrimet.gov.in/Services/DistrictBulletin.php?state=Karnataka&district=Dakshina+Kannada",
            "Paddy flowering irrigation advisory for coastal Karnataka fields.",
            "imdagrimet.gov.in",
        ),
        question="paddy flowering irrigation",
        crop="Paddy",
        growth_stage="flowering",
        location="Warangal",
    )
    tn_src = assess_agri_source(
        SearchResultItem(
            "TNAU Paddy Flowering Advisory",
            "https://agritech.tnau.ac.in/paddy-flowering",
            "Paddy flowering management in Tamil Nadu requires avoiding water stress.",
            "agritech.tnau.ac.in",
        ),
        question="paddy flowering irrigation",
        crop="Paddy",
        growth_stage="flowering",
        location="Warangal",
    )
    assert ka_src.region_group == "other_state"
    assert "Karnataka" in ka_src.region_label
    assert ka_src.is_telangana_specific is False
    assert ka_src.region_matched is False
    assert tn_src.region_group == "other_state"
    assert "Tamil Nadu" in tn_src.region_label
    assert tn_src.is_telangana_specific is False
    assert tn_src.region_matched is False

    # 4. National ICAR evidence on Telangana query -> ACCEPTED (never rejected!)
    icar_src = assess_agri_source(
        SearchResultItem(
            "ICAR Paddy Water Management",
            "https://icar.org.in/paddy-water",
            "Paddy flowering stage requires avoiding moisture stress for healthy grain set.",
            "icar.org.in",
        ),
        question="paddy flowering irrigation",
        crop="Paddy",
        growth_stage="flowering",
        location="Warangal",
    )
    assert icar_src.accepted is True
    assert icar_src.region_group == "national"
    assert icar_src.is_telangana_specific is False
    assert icar_src.region_rank == 4

    # Verify explicit 8-level regional rank order: TG official > TG uni > AP > other state > national > intl
    intl_reg = classify_source_region("https://knowledgebank.irri.org/rice-water", tier_score=4)
    assert tg_official.region_rank > tg_cotton.region_rank > ap_src.region_rank > tn_src.region_rank > icar_src.region_rank > intl_reg[3]


async def test_p11_local_evidence_unavailable_notice_for_telangana_query() -> None:
    ans = await ask_agriculture(
        question="How to manage paddy flowering irrigation?",
        language_preference="both",
        crop="Paddy",
        location="Warangal",
        growth_stage="flowering",
        llm_provider=_StubAgriLLM(
            "SECTION 1: SIMPLE ENGLISH\nAvoid moisture stress during paddy flowering [1].\n\n"
            "SECTION 2: SIMPLE TELUGU\nవరి పూత దశలో తేమ ఒత్తిడిని నివారించండి [1]."
        ),
        search_provider=_StaticSearch(
            [
                SearchResultItem(
                    "TNAU Paddy Advisory",
                    "https://agritech.tnau.ac.in/paddy-water",
                    "Paddy flowering requires avoiding moisture stress carefully.",
                    "agritech.tnau.ac.in",
                )
            ]
        ),
    )
    assert ans.local_evidence_available is False
    assert ans.local_evidence_notice is not None
    assert "Telangana-specific" in ans.local_evidence_notice


def test_p11_exact_supporting_passage_and_no_scattered_keyword_support() -> None:
    # 1. Multi-crop document with unrelated crop paragraph -> exact supporting passage belongs ONLY to target crop
    multi_src = assess_agri_source(
        SearchResultItem(
            "Multi-Crop Bulletin",
            "https://pjtsau.edu.in/multi-bulletin",
            (
                "Paddy: Maintain 2 cm shallow water during flowering stage to avoid spikelet sterility.\n\n"
                "Cotton: Spray monitoring traps during boll development."
            ),
            "pjtsau.edu.in",
        ),
        question="paddy flowering water",
        crop="Paddy",
        growth_stage="flowering",
    )
    ver_multi = verify_agriculture_claims(
        "Maintain 2 cm shallow water during paddy flowering stage to avoid spikelet sterility [1].",
        [multi_src],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert ver_multi[0].status == "Supported"
    assert ver_multi[0].supporting_passage == (
        "Paddy: Maintain 2 cm shallow water during flowering stage to avoid spikelet sterility."
    )
    assert ver_multi[0].supporting_source_url == "https://pjtsau.edu.in/multi-bulletin"
    assert ver_multi[0].region_group == "telangana"
    assert ver_multi[0].crop == "paddy"
    assert ver_multi[0].growth_stage == "flowering"
    assert "Cotton" not in (ver_multi[0].supporting_passage or "")

    # 2. Correct crop but wrong/missing growth stage -> Partially Supported
    wrong_stage = assess_agri_source(
        SearchResultItem(
            "PJTSAU Paddy Nursery",
            "https://pjtsau.edu.in/paddy-nursery",
            "Paddy nursery beds require draining excess water after heavy rain to protect seedlings.",
            "pjtsau.edu.in",
        ),
        question="paddy flowering drainage",
        crop="Paddy",
        growth_stage="flowering",
    )
    ver_stage = verify_agriculture_claims(
        "Paddy fields require draining excess water to protect plants during flowering [1].",
        [wrong_stage],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert ver_stage[0].status == "Partially Supported"
    assert ver_stage[0].supporting_passage is not None

    # 3. Keywords scattered across separate sentences with NO single supporting passage -> NOT Supported!
    scattered = assess_agri_source(
        SearchResultItem(
            "Scattered Note",
            "https://icar.org.in/scattered",
            (
                "Paddy is widely grown in kharif across India.\n\n"
                "Drainage canals prevent flooding damage near rural roads.\n\n"
                "Avoid severe drought during critical flowering stages in cereals."
            ),
            "icar.org.in",
        ),
        question="paddy flowering drainage",
        crop="Paddy",
        growth_stage="flowering",
    )
    ver_scat = verify_agriculture_claims(
        "Paddy flowering drainage canals prevent severe drought flooding damage in kharif [1].",
        [scattered],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert ver_scat[0].status != "Supported"

    # 4. Supporting passage contains a DIFFERENT quantity -> Unsupported with NO fabricated passage!
    diff_qty = assess_agri_source(
        SearchResultItem(
            "PJTSAU Paddy Water Depth",
            "https://pjtsau.edu.in/paddy-depth",
            "Paddy: Maintain 5 cm standing water during flowering stage.",
            "pjtsau.edu.in",
        ),
        question="paddy flowering water",
        crop="Paddy",
        growth_stage="flowering",
    )
    ver_diff = verify_agriculture_claims(
        "Maintain 2 cm standing water during paddy flowering stage [1].",
        [diff_qty],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert ver_diff[0].status == "Unsupported"
    assert ver_diff[0].supporting_passage is None

    # 5. Completely unsupported claim remains Unsupported with supporting_passage=None
    ver_unsup = verify_agriculture_claims(
        "Irrigate every midnight with chilled spring water regardless of rain [1].",
        [diff_qty],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert ver_unsup[0].status == "Unsupported"
    assert ver_unsup[0].supporting_passage is None


def test_p111_no_false_telangana_classification() -> None:
    # 1. ICAR national advisory with incidental Warangal mention -> MUST remain national, accepted!
    icar_incidental = assess_agri_source(
        SearchResultItem(
            "ICAR National Paddy Water Advisory",
            "https://icar.org.in/national-paddy-water",
            "General national guidance for kharif paddy flowering across India, including regions like Warangal, Karimnagar, and Adilabad.",
            "icar.org.in",
        ),
        question="paddy flowering irrigation",
        crop="Paddy",
        growth_stage="flowering",
        location="Warangal",
    )
    assert icar_incidental.accepted is True
    assert icar_incidental.region_group == "national"
    assert icar_incidental.is_telangana_specific is False
    assert icar_incidental.region_rank == 4
    assert icar_incidental.region_matched is False

    # 2. ICAR advisory explicitly scoped to Telangana -> Telangana-specific!
    icar_tg = assess_agri_source(
        SearchResultItem(
            "ICAR Paddy Flowering Advisory for Telangana",
            "https://icar.org.in/telangana-paddy-advisory",
            "Paddy flowering irrigation guidance specifically prepared for Telangana state farmers.",
            "icar.org.in",
        ),
        question="paddy flowering irrigation",
        crop="Paddy",
        growth_stage="flowering",
        location="Warangal",
    )
    assert icar_tg.accepted is True
    assert icar_tg.region_group == "telangana"
    assert icar_tg.is_telangana_specific is True
    assert icar_tg.region_matched is True

    # Also verify incidental mention of "including Telangana" in a national snippet does NOT promote!
    icar_incidental_state = assess_agri_source(
        SearchResultItem(
            "ICAR National Paddy Handbook",
            "https://icar.org.in/paddy-handbook",
            "National paddy flowering recommendations apply across states including Telangana, Odisha, and Bihar.",
            "icar.org.in",
        ),
        question="paddy flowering irrigation",
        crop="Paddy",
        growth_stage="flowering",
        location="Warangal",
    )
    assert icar_incidental_state.accepted is True
    assert icar_incidental_state.region_group == "national"
    assert icar_incidental_state.is_telangana_specific is False

    # 3. Andhra Pradesh source mentioning a Telangana district incidentally -> AP, NOT Telangana!
    ap_incidental = assess_agri_source(
        SearchResultItem(
            "ANGRAU Paddy Advisory mentioning Warangal",
            "https://angrau.ac.in/paddy-advisory",
            "Andhra Pradesh paddy flowering irrigation guidance; rainfall patterns compared with Khammam and Warangal.",
            "angrau.ac.in",
        ),
        question="paddy flowering irrigation",
        crop="Paddy",
        growth_stage="flowering",
        location="Warangal",
    )
    assert ap_incidental.region_group == "andhra_pradesh"
    assert ap_incidental.is_telangana_specific is False
    assert ap_incidental.region_matched is False

    # 4. Karnataka source mentioning a Telangana district incidentally -> Other State, NOT Telangana!
    ka_incidental = assess_agri_source(
        SearchResultItem(
            "UAS Bangalore Paddy Guide (compared with Adilabad)",
            "https://uasbangalore.edu.in/paddy-guide",
            "Karnataka paddy flowering advisory noting similar temperatures observed in Warangal and Adilabad.",
            "uasbangalore.edu.in",
        ),
        question="paddy flowering irrigation",
        crop="Paddy",
        growth_stage="flowering",
        location="Warangal",
    )
    assert ka_incidental.region_group == "other_state"
    assert "Karnataka" in ka_incidental.region_label
    assert ka_incidental.is_telangana_specific is False
    assert ka_incidental.region_matched is False

    # 5. Genuine Telangana KVK district advisory -> Telangana-specific!
    kvk_tg = assess_agri_source(
        SearchResultItem(
            "KVK Warangal Paddy Flowering Advisory",
            "https://kvk.icar.gov.in/warangal/advisory",
            "Paddy flowering advisory for farmers in Warangal district to maintain shallow moisture.",
            "kvk.icar.gov.in",
        ),
        question="paddy flowering irrigation",
        crop="Paddy",
        growth_stage="flowering",
        location="Warangal",
    )
    assert kvk_tg.accepted is True
    assert kvk_tg.region_group == "telangana"
    assert kvk_tg.is_telangana_specific is True
    assert kvk_tg.region_rank == 7
    assert kvk_tg.region_matched is True


def test_p111_claim_contradiction_and_polarity_verification() -> None:
    # 1. Source says avoid irrigation; claim recommends irrigation -> Conflicting (NEVER Supported!)
    s_avoid_irr = assess_agri_source(
        SearchResultItem(
            "PJTSAU Heavy Rain Paddy Advisory",
            "https://pjtsau.edu.in/heavy-rain-paddy",
            "Paddy: Avoid irrigation during heavy rainfall flowering stage to prevent root rot.",
            "pjtsau.edu.in",
        ),
        question="paddy flowering irrigation heavy rainfall",
        crop="Paddy",
        growth_stage="flowering",
    )
    ver_irr = verify_agriculture_claims(
        "Recommend irrigation during heavy rainfall flowering stage to prevent root rot in paddy [1].",
        [s_avoid_irr],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert ver_irr[0].status == "Conflicting"
    assert ver_irr[0].supporting_passage == (
        "Paddy: Avoid irrigation during heavy rainfall flowering stage to prevent root rot."
    )

    # 2. Source says apply fertilizer; claim says do not apply fertilizer -> Conflicting!
    s_apply_fert = assess_agri_source(
        SearchResultItem(
            "PJTSAU Paddy Nutrient Note",
            "https://pjtsau.edu.in/paddy-nutrient",
            "Paddy: Apply recommended fertilizer during active flowering stage for healthy panicles.",
            "pjtsau.edu.in",
        ),
        question="paddy flowering fertilizer",
        crop="Paddy",
        growth_stage="flowering",
    )
    ver_fert = verify_agriculture_claims(
        "Do not apply recommended fertilizer during active paddy flowering stage [1].",
        [s_apply_fert],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert ver_fert[0].status == "Conflicting"
    assert ver_fert[0].supporting_passage == (
        "Paddy: Apply recommended fertilizer during active flowering stage for healthy panicles."
    )

    # 3. Source says increase irrigation; claim says decrease irrigation -> Conflicting!
    s_inc_irr = assess_agri_source(
        SearchResultItem(
            "ICAR Paddy Panicle Note",
            "https://icar.org.in/paddy-panicle",
            "Paddy: Increase irrigation frequency during flowering panicle initiation under dry weather.",
            "icar.org.in",
        ),
        question="paddy flowering irrigation frequency",
        crop="Paddy",
        growth_stage="flowering",
    )
    ver_dir = verify_agriculture_claims(
        "Decrease irrigation frequency during flowering panicle initiation under dry weather in paddy [1].",
        [s_inc_irr],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert ver_dir[0].status == "Conflicting"
    assert ver_dir[0].supporting_passage == (
        "Paddy: Increase irrigation frequency during flowering panicle initiation under dry weather."
    )

    # 4. Source says disease prevention; claim says treatment causes disease -> Conflicting!
    s_prev = assess_agri_source(
        SearchResultItem(
            "PJTSAU Paddy Blast Note",
            "https://pjtsau.edu.in/paddy-blast",
            "Paddy: Proper fungicide treatment prevents fungal blast disease during flowering stage.",
            "pjtsau.edu.in",
        ),
        question="paddy flowering blast disease treatment",
        crop="Paddy",
        growth_stage="flowering",
    )
    ver_out = verify_agriculture_claims(
        "Proper fungicide treatment causes fungal blast disease during paddy flowering stage [1].",
        [s_prev],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert ver_out[0].status == "Conflicting"
    assert ver_out[0].supporting_passage == (
        "Paddy: Proper fungicide treatment prevents fungal blast disease during flowering stage."
    )

    # Extra polarity pairs: required vs not required, presence vs absence
    assert detect_claim_contradiction(
        "Supplemental irrigation is not required during paddy flowering.",
        "Supplemental irrigation is required during paddy flowering.",
    ) is not None
    assert detect_claim_contradiction(
        "Blast disease symptoms are present on paddy leaves.",
        "Blast disease symptoms are absent from paddy leaves.",
    ) is not None

    # 5. Genuinely matching positive recommendation remains Supported!
    s_pos = assess_agri_source(
        SearchResultItem(
            "PJTSAU Paddy Shallow Water",
            "https://pjtsau.edu.in/paddy-shallow",
            "Paddy: Maintain 2 cm shallow water during flowering stage to avoid spikelet sterility.",
            "pjtsau.edu.in",
        ),
        question="paddy flowering irrigation",
        crop="Paddy",
        growth_stage="flowering",
    )
    ver_pos = verify_agriculture_claims(
        "Maintain 2 cm shallow water during paddy flowering stage to avoid spikelet sterility [1].",
        [s_pos],
        crop="Paddy",
        growth_stage="flowering",
    )
    assert ver_pos[0].status == "Supported"
    assert ver_pos[0].supporting_passage == (
        "Paddy: Maintain 2 cm shallow water during flowering stage to avoid spikelet sterility."
    )

    # 6. Pure educational text is NOT misclassified as an actionable recommendation!
    edu_sentences = (
        "Urea supplies nitrogen to support plant growth. "
        "Excessive fertilizer use can contribute to nutrient runoff. "
        "Clay soils hold moisture longer than sandy soils. "
        "Photosynthesis converts sunlight into chemical energy inside green leaves."
    )
    assert _split_claims(edu_sentences) == []
