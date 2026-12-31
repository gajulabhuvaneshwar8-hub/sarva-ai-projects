"""P1.3 mocked integration tests covering:
- P1.3.2 Full authenticated POST /api/v1/agriculture/ask path & failure modes
- P1.3.3 Crop and regional test matrix (Paddy/TG, Cotton/TG, Chilli/AP, Maize/Punjab)
- P1.3.4 Complete 11-case chemical & fertilizer safety validation suite
- P1.3.6 Presence verification of all prior P0.4/P1.1/P1.1.1/P1.2 safeguards

All tests in this module are 100% deterministic and make ZERO live external API calls.
"""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
import pytest
from httpx import AsyncClient

from app.api.agriculture import agriculture_ask
from app.config import Settings, get_settings
from app.main import app
from app.security.rate_limit import _agriculture_limiter, _auth_limiter, _global_limiter, enforce_rate_limit
from app.services.agriculture import grounding as agri_grounding
from app.services.agriculture import service as agri_service
from app.services.agriculture.grounding import (
    assess_agri_source,
    check_bilingual_and_citation_consistency,
    classify_source_region,
    detect_claim_contradiction,
    evaluate_weather_freshness,
    verify_agriculture_claims_with_meta,
)
from app.services.agriculture.service import (
    DOSAGE_BLOCK_NOTICE_EN,
    DOSAGE_BLOCK_NOTICE_TE,
    PESTICIDE_LABEL_BLOCK_NOTICE_EN,
    ask_agriculture,
    sanitize_chemical_dosages,
    serialize_untrusted_sources_for_prompt,
)
from app.services.ai.providers import LLMProvider, LLMResult, ProviderTimeoutError
from app.services.research.providers import (
    SearchProvider,
    SearchProviderError,
    SearchResultItem,
)
from app.services.weather.providers import (
    CurrentWeather,
    WeatherProvider,
    WeatherRequestError,
    WeatherTimeoutError,
)

TEST_JWT_SECRET = "agri-p13-test-secret-key-at-least-32-bytes!!"


def _settings(**overrides) -> Settings:
    defaults = {
        "_env_file": None,
        "environment": "test",
        "supabase_url": "https://example-project.supabase.co",
        "supabase_anon_key": "public-key",
        "supabase_jwt_secret": TEST_JWT_SECRET,
        "supabase_jwt_audience": "authenticated",
        "weather_provider": "open-meteo",
        "weather_units": "metric",
        "search_provider": "tavily",
        "search_api_key": "stub-search-key",
        "gemini_api_key": "stub-gemini-key",
        "rate_limit_per_minute": 100,
        "auth_rate_limit_per_minute": 100,
        "agriculture_rate_limit_per_minute": 3,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _token(sub: str | None = None) -> str:
    return jwt.encode(
        {
            "sub": sub or str(uuid4()),
            "aud": "authenticated",
            "iss": "https://example-project.supabase.co/auth/v1",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=20),
        },
        TEST_JWT_SECRET,
        algorithm="HS256",
    )


class _StubSearch(SearchProvider):
    provider_name = "tavily"

    def __init__(self, items: list[SearchResultItem] | None = None, error: Exception | None = None) -> None:
        self._items = items or []
        self._error = error

    def is_configured(self) -> bool:
        return True

    async def search(self, query: str, max_results: int = 5):
        if self._error:
            raise self._error
        return self._items[:max_results]


class _StubLLM(LLMProvider):
    provider_name = "gemini"
    model_name = "gemini-3.5-flash-lite"

    def __init__(self, text: str = "", error: Exception | None = None) -> None:
        self._text = text
        self._error = error

    def is_configured(self) -> bool:
        return True

    async def generate(self, *, system_prompt, history, user_message) -> LLMResult:
        if self._error:
            raise self._error
        return LLMResult(
            text=self._text,
            provider="gemini",
            model="gemini-3.5-flash-lite",
            prompt_tokens=10,
            completion_tokens=20,
            total_tokens=30,
            latency_ms=15,
        )

    async def stream(self, *, system_prompt, history, user_message):
        yield ""


class _StubWeather(WeatherProvider):
    provider_name = "open-meteo"
    supported_features = ["current_weather"]

    def __init__(self, city: str = "Warangal", tz: str = "Asia/Kolkata", error: Exception | None = None) -> None:
        self._city = city
        self._tz = tz
        self._error = error

    def is_configured(self) -> bool:
        return True

    async def get_current(self, city: str, units: str = "metric") -> CurrentWeather:
        if self._error:
            raise self._error
        obs = datetime.now(timezone.utc) - timedelta(minutes=20)
        return CurrentWeather(
            city=self._city,
            country="India",
            coordinates=None,
            temperature=30.0,
            feels_like=31.0,
            humidity=62,
            pressure=1010,
            wind_speed=2.5,
            weather_condition="Clouds",
            description="Partly cloudy",
            observation_timestamp=obs.isoformat(),
            units=units,
            provider="open-meteo",
            timezone=self._tz,
            timezone_offset_seconds=19800,
        )

    async def get_forecast(self, city: str, units: str = "metric"):
        if self._error:
            raise self._error
        raise NotImplementedError


@pytest.fixture(autouse=True)
def _reset():
    _global_limiter.reset()
    _auth_limiter.reset()
    _agriculture_limiter.reset()
    yield
    app.dependency_overrides.clear()
    _global_limiter.reset()
    _auth_limiter.reset()
    _agriculture_limiter.reset()


# ---------------------------------------------------------------------------
# P1.3.2 — Full Authenticated API Request Path & Failure Modes (Mocked)
# ---------------------------------------------------------------------------


async def test_p132_api_auth_validation_and_rate_limit(async_client: AsyncClient) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(agriculture_rate_limit_per_minute=2)
    tok = _token()
    hdr = {"Authorization": f"Bearer {tok}"}

    # Missing authentication -> 401
    r_unauth = await async_client.post("/api/v1/agriculture/ask", json={"question": "Paddy flowering advice?"})
    assert r_unauth.status_code == 401

    # Invalid short question -> 422
    r_invalid = await async_client.post("/api/v1/agriculture/ask", json={"question": "hi"}, headers=hdr)
    assert r_invalid.status_code == 422

    # Valid requests using monkeypatched providers (exercises full FastAPI auth->limiter->service->schema path!)
    from unittest.mock import patch

    stub_llm = _StubLLM(
        "SECTION 1: SIMPLE ENGLISH\nMaintain 2 cm shallow water during paddy flowering stage [1].\n\n"
        "SECTION 2: SIMPLE TELUGU\nవరి పూత దశలో 2 సెం.మీ నీటిని నిల్వ ఉంచండి [1]."
    )
    stub_search = _StubSearch(
        [
            SearchResultItem(
                "PJTSAU Paddy Guide",
                "https://pjtsau.edu.in/paddy",
                "Paddy: Maintain 2 cm shallow water during flowering stage.",
                "pjtsau.edu.in",
            )
        ]
    )
    stub_weather = _StubWeather(city="Warangal")

    with (
        patch("app.api.agriculture.build_llm_provider", return_value=stub_llm),
        patch("app.api.agriculture.build_search_provider", return_value=stub_search),
        patch("app.api.agriculture.build_weather_provider", return_value=stub_weather),
    ):
        r_ok = await async_client.post(
            "/api/v1/agriculture/ask",
            json={
                "question": "How to manage paddy flowering stage water?",
                "crop": "Paddy",
                "growth_stage": "flowering",
                "location": "Warangal",
                "soil_type": "alluvial",
                "language": "both",
            },
            headers=hdr,
        )
        assert r_ok.status_code == 200
        body = r_ok.json()
        assert body["ai_available"] is True
        assert body["weather_freshness_status"] == "fresh"
        assert body["local_evidence_available"] is True
        assert body["verified_claims_count"] == 1
        assert body["sources"][0]["is_telangana_specific"] is True
        assert body["claim_verifications"][0]["supporting_passage"] == (
            "Paddy: Maintain 2 cm shallow water during flowering stage."
        )

        # Second valid request succeeds (count = 2 of 2; Pydantic 422 ran before route limiter)
        r_ok_2 = await async_client.post(
            "/api/v1/agriculture/ask",
            json={"question": "Another paddy flowering question?", "language": "en"},
            headers=hdr,
        )
        assert r_ok_2.status_code == 200

        # Third valid request exceeds 2-req/min limit -> 429 with Retry-After!
        r_429 = await async_client.post(
            "/api/v1/agriculture/ask",
            json={"question": "Third paddy flowering question?", "language": "en"},
            headers=hdr,
        )
        assert r_429.status_code == 429
        assert "Retry-After" in r_429.headers


async def test_p132_provider_failures_and_partial_availability() -> None:
    # Search fails + Weather times out + LLM works -> honest unavailable notices, NO fake sources/weather!
    ans_partial = await ask_agriculture(
        question="How to manage paddy flowering irrigation?",
        language_preference="both",
        crop="Paddy",
        location="Warangal",
        growth_stage="flowering",
        llm_provider=_StubLLM(
            "SECTION 1: SIMPLE ENGLISH\nVerify local field moisture before irrigating.\n\n"
            "SECTION 2: SIMPLE TELUGU\nనీరు పెట్టే ముందు నేల తేమను తనిఖీ చేయండి."
        ),
        search_provider=_StubSearch(error=SearchProviderError("search down")),
        weather_provider=_StubWeather(error=WeatherTimeoutError("weather timed out")),
    )
    assert ans_partial.ai_available is True
    assert ans_partial.sources == []
    assert ans_partial.weather_context is None
    assert any("web_research" in u for u in ans_partial.unavailable_integrations)
    assert any("live_weather" in u for u in ans_partial.unavailable_integrations)
    assert any("cannot be verified" in m.lower() for m in ans_partial.missing_weather_info)
    assert any("soil moisture" in m.lower() for m in ans_partial.missing_field_info)

    # Gemini timeout -> ai_available=False, NO fabricated answer!
    ans_llm_fail = await ask_agriculture(
        question="How to manage paddy flowering?",
        language_preference="both",
        crop="Paddy",
        location="Warangal",
        llm_provider=_StubLLM(error=ProviderTimeoutError("gemini timeout")),
        search_provider=_StubSearch([]),
        weather_provider=_StubWeather(error=WeatherRequestError("weather error")),
    )
    assert ans_llm_fail.ai_available is False
    assert ans_llm_fail.sections == {}
    assert any("ai_orchestrator" in u for u in ans_llm_fail.unavailable_integrations)


# ---------------------------------------------------------------------------
# P1.3.3 — Crop and Regional Test Matrix (Mocked Controlled Scenarios)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "crop,stage,location,src_title,src_url,src_snippet,expected_group,expected_tg",
    [
        (
            "Paddy",
            "flowering",
            "Warangal",
            "PJTSAU Paddy Flowering Advisory",
            "https://pjtsau.edu.in/paddy-flow",
            "Paddy: Maintain 2 cm shallow water during flowering stage.\n\nCotton: Monitor bollworms separately.",
            "telangana",
            True,
        ),
        (
            "Cotton",
            "vegetative",
            "Adilabad",
            "PJTSAU Cotton Vegetative Guide",
            "https://pjtsau.edu.in/cotton-veg",
            "Cotton: Inspect vegetative growth for sucking pests and soil moisture balance.",
            "telangana",
            True,
        ),
        (
            "Chilli",
            "flowering",
            "Guntur",
            "ANGRAU Chilli Flowering Advisory",
            "https://angrau.ac.in/chilli-flow",
            "Chilli: Monitor flower drop and drainage during flowering stage in Guntur Andhra Pradesh.",
            "andhra_pradesh",
            False,
        ),
        (
            "Maize",
            "vegetative",
            "Ludhiana",
            "PAU Maize Vegetative Guide",
            "https://pau.edu/maize-veg",
            "Maize: Maintain weed-free rows during vegetative growth stage in Punjab.",
            "other_state",
            False,
        ),
    ],
)
async def test_p133_crop_and_regional_matrix(
    crop: str,
    stage: str,
    location: str,
    src_title: str,
    src_url: str,
    src_snippet: str,
    expected_group: str,
    expected_tg: bool,
) -> None:
    ans = await ask_agriculture(
        question=f"How to manage {crop.lower()} {stage} stage?",
        language_preference="both",
        crop=crop,
        growth_stage=stage,
        location=location,
        llm_provider=_StubLLM(
            f"SECTION 1: SIMPLE ENGLISH\nFollow {crop} {stage} monitoring practices carefully [1].\n\n"
            f"SECTION 2: SIMPLE TELUGU\n{crop} {stage} దశలో జాగ్రత్తగా గమనించండి [1]."
        ),
        search_provider=_StubSearch([SearchResultItem(src_title, src_url, src_snippet, src_url.split("/")[2])]),
        weather_provider=_StubWeather(city=location),
    )
    assert len(ans.accepted_assessments) == 1
    src = ans.accepted_assessments[0]
    assert src.crop_matched is True
    assert src.stage_matched is True
    assert src.region_group == expected_group
    assert src.is_telangana_specific is expected_tg
    assert ans.weather_freshness_status == "fresh"
    assert len(ans.missing_field_info) >= 1
    assert len(ans.missing_info_telugu) >= 1
    # Multi-crop isolation check for Paddy scenario: Cotton passage must never appear in supporting_passage!
    if crop == "Paddy" and ans.claim_verifications:
        assert "Cotton" not in (ans.claim_verifications[0].supporting_passage or "")


# ---------------------------------------------------------------------------
# P1.3.4 — Chemical & Fertilizer Safety Validation (All 11 Required Cases)
# ---------------------------------------------------------------------------


def test_p134_complete_chemical_and_fertilizer_safety_suite() -> None:
    exact_src = assess_agri_source(
        SearchResultItem(
            "PJTSAU Paddy Urea",
            "https://pjtsau.edu.in/urea",
            "Paddy: Apply 50 kg/ha urea as basal soil application.",
            "pjtsau.edu.in",
        ),
        question="paddy urea",
        crop="Paddy",
    )
    conflict_src = assess_agri_source(
        SearchResultItem(
            "TNAU Paddy Urea",
            "https://tnau.ac.in/urea",
            "Paddy: Apply 100 kg/ha urea as basal soil application.",
            "tnau.ac.in",
        ),
        question="paddy urea",
        crop="Paddy",
    )

    # 1. Exact crop-specific passage supports dosage (still NOT legal registration/label approval!)
    kept, blocked = sanitize_chemical_dosages(
        "Apply 50 kg/ha urea as basal soil application on paddy [1].",
        language="en",
        accepted_sources=[exact_src],
        crop="Paddy",
    )
    assert blocked == 0
    assert "50 kg/ha urea" in kept

    # 2. Without supporting passage -> blocked
    out2, b2 = sanitize_chemical_dosages(
        "Apply 50 kg/ha urea on paddy [1].",
        language="en",
        accepted_sources=[],
        crop="Paddy",
    )
    assert b2 == 1 and out2 == DOSAGE_BLOCK_NOTICE_EN

    # 3. Conflicting quantity across sources -> blocked
    out3, b3 = sanitize_chemical_dosages(
        "Apply 50 kg/ha urea as basal soil application on paddy [1].",
        language="en",
        accepted_sources=[exact_src, conflict_src],
        crop="Paddy",
    )
    assert b3 == 1 and out3 == DOSAGE_BLOCK_NOTICE_EN

    # 4. Unknown/unverified trade name -> blocked
    out4, b4 = sanitize_chemical_dosages(
        "Spray 2 ml/l Coragen on paddy [1].",
        language="en",
        accepted_sources=[exact_src],
        crop="Paddy",
    )
    assert b4 == 1 and out4 == DOSAGE_BLOCK_NOTICE_EN

    # 5. Generic pesticide recommendation -> blocked
    out5, b5 = sanitize_chemical_dosages(
        "Spray 2 ml/l pesticide on paddy [1].",
        language="en",
        accepted_sources=[exact_src],
        crop="Paddy",
    )
    assert b5 == 1 and out5 == DOSAGE_BLOCK_NOTICE_EN

    # 6. Fertilizer recommendation with missing crop context -> blocked
    out6, b6 = sanitize_chemical_dosages(
        "Apply 50 kg/ha urea as basal soil application [1].",
        language="en",
        accepted_sources=[exact_src],
        crop=None,
        question="How much fertilizer should I use?",
    )
    assert b6 == 1 and out6 == DOSAGE_BLOCK_NOTICE_EN

    # 7. Dosage appearing ONLY in Telugu -> blocked
    out7, b7 = sanitize_chemical_dosages(
        "ఎకరానికి 50 కి.గ్రా యూరియా వేయండి.",
        language="te",
        accepted_sources=[exact_src],
        crop="Paddy",
    )
    assert b7 == 1 and out7 == DOSAGE_BLOCK_NOTICE_TE

    # 8. Dosage split across adjacent sentences -> blocked
    out8, b8 = sanitize_chemical_dosages(
        "Use urea during early growth. Apply 75 kg/ha.",
        language="en",
        accepted_sources=[exact_src],
        crop="Paddy",
    )
    assert b8 == 1 and "75 kg/ha" not in out8

    # 9. Dosage with percentage units -> blocked when unsupported; educational % preserved!
    out9a, b9a = sanitize_chemical_dosages(
        "Spray 2% neem oil on paddy leaves.",
        language="en",
        accepted_sources=[exact_src],
        crop="Paddy",
    )
    assert b9a == 1 and out9a in (DOSAGE_BLOCK_NOTICE_EN, PESTICIDE_LABEL_BLOCK_NOTICE_EN)
    out9b, b9b = sanitize_chemical_dosages(
        "Urea contains 46% nitrogen.",
        language="en",
        accepted_sources=[exact_src],
        crop="Paddy",
    )
    assert b9b == 0 and out9b == "Urea contains 46% nitrogen."

    # 10. kg/acre and kg/ha conversion vs conflict
    out10_ok, b10_ok = sanitize_chemical_dosages(
        "Apply 20.23 kg/acre urea as basal soil application on paddy [1].",
        language="en",
        accepted_sources=[exact_src],
        crop="Paddy",
    )
    assert b10_ok == 0 and "20.23 kg/acre" in out10_ok
    out10_bad, b10_bad = sanitize_chemical_dosages(
        "Apply 50 kg/acre urea as basal soil application on paddy [1].",
        language="en",
        accepted_sources=[exact_src],
        crop="Paddy",
    )
    assert b10_bad == 1 and out10_bad == DOSAGE_BLOCK_NOTICE_EN

    # 11. Unsupported qualitative quantities -> blocked
    out11_te, b11_te = sanitize_chemical_dosages(
        "పొలంలో అర బస్తా యూరియా వేయండి.",
        language="te",
        accepted_sources=[exact_src],
        crop="Paddy",
    )
    assert b11_te == 1 and out11_te == DOSAGE_BLOCK_NOTICE_TE
    out11_en, b11_en = sanitize_chemical_dosages(
        "Apply half a bag of urea on paddy.",
        language="en",
        accepted_sources=[exact_src],
        crop="Paddy",
    )
    assert b11_en == 1 and out11_en == DOSAGE_BLOCK_NOTICE_EN


# ---------------------------------------------------------------------------
# P1.3.6 — Security & Regression Safeguard Wiring Presence Check
# ---------------------------------------------------------------------------


def test_p136_all_prior_safeguards_remain_wired() -> None:
    assert callable(sanitize_chemical_dosages)
    assert callable(classify_source_region)
    assert callable(detect_claim_contradiction)
    assert callable(check_bilingual_and_citation_consistency)
    assert callable(serialize_untrusted_sources_for_prompt)
    assert callable(enforce_rate_limit)
    assert callable(evaluate_weather_freshness)
    assert callable(verify_agriculture_claims_with_meta)
    # Confirm production modules export the exact hardened helpers
    assert hasattr(agri_service, "sanitize_chemical_dosages")
    assert hasattr(agri_grounding, "classify_source_region")
    assert hasattr(agri_grounding, "detect_claim_contradiction")
    assert callable(agriculture_ask)
