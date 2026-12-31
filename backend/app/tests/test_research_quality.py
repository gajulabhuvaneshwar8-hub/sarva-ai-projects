"""Tests for Web Research source-quality classification, ranking, evidence sufficiency,
unsupported statistics detection, and citation integrity."""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

import jwt
import pytest
from httpx import AsyncClient

from app.api.research import get_search_provider
from app.config import Settings, get_settings
from app.main import app
from app.security.rate_limit import _auth_limiter, _global_limiter
from app.services.ai.providers import LLMProvider, LLMResult
from app.services.research.providers import SearchProvider, SearchResultItem
from app.services.research.service import deduplicate_sources, retrieve_research_sources
from app.services.research.source_quality import (
    assess_evidence_sufficiency,
    classify_source,
    detect_conflicting_evidence,
    detect_outdated_warning,
    find_unsupported_statistics,
    rank_sources,
    summarize_evidence_breakdown,
)

TEST_JWT_SECRET = "research-quality-test-secret-32-bytes-min!"


def _settings(**overrides) -> Settings:
    defaults = {
        "environment": "test",
        "supabase_url": "https://example-project.supabase.co",
        "supabase_anon_key": "public-key",
        "supabase_jwt_secret": TEST_JWT_SECRET,
        "supabase_jwt_audience": "authenticated",
        "search_provider": "tavily",
        "search_api_key": "configured-search-key",
        "gemini_api_key": "configured-gemini-key",
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _token() -> str:
    return jwt.encode(
        {
            "sub": str(uuid4()),
            "aud": "authenticated",
            "iss": "https://example-project.supabase.co/auth/v1",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=20),
        },
        TEST_JWT_SECRET,
        algorithm="HS256",
    )


class _StubSearch(SearchProvider):
    provider_name = "tavily"

    def __init__(self, items: list[SearchResultItem]) -> None:
        self._items = items

    def is_configured(self) -> bool:
        return True

    async def search(self, query: str, max_results: int = 5):
        return self._items[:max_results]


class _StubLLM(LLMProvider):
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
            latency_ms=40,
        )

    async def stream(self, *, system_prompt, history, user_message):
        yield ""


@pytest.fixture(autouse=True)
def _cleanup():
    _global_limiter.reset()
    _auth_limiter.reset()
    yield
    app.dependency_overrides.clear()
    _global_limiter.reset()
    _auth_limiter.reset()


def test_source_quality_classification_and_ranking() -> None:
    # Authoritative tiers -> High
    assert classify_source("https://www.icar.org.in/advisory").quality_level == "High"
    assert classify_source("https://data.gov.in/resource/rainfall").quality_level == "High"
    assert classify_source("https://arxiv.org/abs/2501.00001").quality_level == "High"
    assert classify_source("https://cs.stanford.edu/research").quality_level == "High"
    assert classify_source("https://docs.python.org/3/library/").quality_level == "High"
    assert classify_source("https://www.reuters.com/world/india/").quality_level == "High"

    # Secondary reference / tech press -> Medium
    assert classify_source("https://en.wikipedia.org/wiki/Python").quality_level == "Medium"
    assert classify_source("https://techcrunch.com/2026/ai-report").quality_level == "Medium"

    # Unreliable UGC / blogs / unknown commercial -> Low
    assert classify_source("https://www.reddit.com/r/science/post").quality_level == "Low"
    assert classify_source("https://medium.com/@random/hot-take").quality_level == "Low"
    assert classify_source("https://random-blog-xyz.blogspot.com/post").quality_level == "Low"
    assert classify_source("https://unknown-site-12345.com/article").quality_level == "Low"

    # Verify stable ranking order High -> Medium -> Low
    raw = [
        SearchResultItem("Reddit", "https://reddit.com/r/test", "rumor", "reddit.com"),
        SearchResultItem("Wiki", "https://en.wikipedia.org/wiki/AI", "overview", "wikipedia.org"),
        SearchResultItem("Gov", "https://www.india.gov.in/topics", "official", "india.gov.in"),
        SearchResultItem("Unknown", "https://random-xyz.example/a", "unverified", "random-xyz.example"),
        SearchResultItem("Docs", "https://docs.python.org/3/", "docs", "docs.python.org"),
    ]
    ranked = rank_sources(raw)
    levels = [q.quality_level for _, q in ranked]
    assert levels == ["High", "High", "Medium", "Low", "Low"]
    assert ranked[0][0].title == "Gov"
    assert ranked[1][0].title == "Docs"


def test_evidence_sufficiency_flags_low_only_sources() -> None:
    low_only = rank_sources(
        [
            SearchResultItem("Forum", "https://reddit.com/r/foo", "unverified", "reddit.com"),
            SearchResultItem("Blog", "https://myblog.blogspot.com/p", "opinion", "myblog.blogspot.com"),
        ]
    )
    sufficient, warning = assess_evidence_sufficiency(low_only)
    assert sufficient is False
    assert warning is not None
    assert "insufficient" in warning.lower()


def test_unsupported_statistics_detection() -> None:
    sources = [
        SearchResultItem(
            title="Report",
            url="https://reuters.com/report",
            snippet="Inflation eased to 4.2% this quarter, with exports reaching $5 billion.",
            source="reuters.com",
        )
    ]
    answer_ok = "Fact: Inflation was 4.2% and exports reached $5 billion [1]."
    assert find_unsupported_statistics(answer_ok, sources) == []

    answer_bad = (
        "Inflation was 4.2% [1], while AI adoption allegedly jumped 87.3% "
        "and funding hit $12 billion."
    )
    flagged = find_unsupported_statistics(answer_bad, sources)
    assert "87.3%" in flagged
    assert "$12 billion" in flagged
    assert "4.2%" not in flagged


async def test_research_api_ranks_sources_flags_stats_and_preserves_bilingual_output(
    async_client: AsyncClient,
) -> None:
    items = [
        SearchResultItem("Forum post", "https://reddit.com/r/news/1", "Rumor only.", "reddit.com"),
        SearchResultItem(
            "ISRO Release",
            "https://www.isro.gov.in/mission",
            "Mission achieved 98.5% accuracy in test runs.",
            "isro.gov.in",
        ),
    ]
    llm_reply = (
        "SECTION 1: SIMPLE ENGLISH\n"
        "Fact: ISRO reported 98.5% accuracy [1] (https://www.isro.gov.in/mission). "
        "Estimate: unverified 99.9% claim. Bad link: https://fabricated.example/x.\n\n"
        "SECTION 2: SIMPLE TELUGU\n"
        "వాస్తవం: ISRO 98.5% ఖచ్చితత్వాన్ని నివేదించింది [1]."
    )

    app.dependency_overrides[get_settings] = lambda: _settings()
    app.dependency_overrides[get_search_provider] = lambda: _StubSearch(items)
    with patch("app.api.research.build_llm_provider", return_value=_StubLLM(llm_reply)):
        resp = await async_client.post(
            "/api/v1/research/search",
            headers={"Authorization": f"Bearer {_token()}"},
            json={"query": "ISRO test mission", "language_preference": "both"},
        )

    assert resp.status_code == 200
    data = resp.json()
    # High-quality ISRO source ranked first ahead of Reddit
    assert data["sources"][0]["domain"] == "isro.gov.in"
    assert data["sources"][0]["quality_level"] == "High"
    assert data["sources"][1]["domain"] == "reddit.com"
    assert data["sources"][1]["quality_level"] == "Low"
    assert data["evidence_sufficient"] is True
    assert "99.9%" in data["unsupported_statistics"]
    assert "98.5%" not in data["unsupported_statistics"]
    assert "https://fabricated.example/x" not in data["sections"]["english"]
    assert "https://www.isro.gov.in/mission" in data["sections"]["english"]
    assert "98.5%" in data["sections"]["telugu"]
    assert data["quality_disclaimer"]


def test_company_announcement_not_independent_and_gov_relevance_checked() -> None:
    company = classify_source(
        "https://openai.com/index/new-model-announcement",
        title="OpenAI announces new model benchmark",
        snippet="We achieved state of the art results in internal tests.",
        query="new model benchmark",
    )
    assert company.quality_level == "Medium"
    assert company.source_type == "Company Claim"
    assert company.is_primary is True
    assert company.is_independent is False

    # Irrelevant .gov page MUST NOT blindly receive High quality
    irrelevant_gov = classify_source(
        "https://example.gov/cafeteria-menu",
        title="Weekly Cafeteria Menu",
        snippet="Lunch menu includes soup, salad, and sandwiches for visitors.",
        query="quantum computing error correction",
    )
    assert irrelevant_gov.quality_level == "Medium"
    assert "relevance" in irrelevant_gov.quality_reason.lower()

    # Relevant .gov page retains High quality
    relevant_gov = classify_source(
        "https://nist.gov/quantum-error-correction",
        title="Quantum Computing Error Correction Research",
        snippet="NIST researchers published primary measurements on quantum error correction codes.",
        query="quantum computing error correction",
    )
    assert relevant_gov.quality_level == "High"
    assert relevant_gov.is_primary is True
    assert relevant_gov.is_independent is True


def test_conflicting_evidence_and_outdated_results() -> None:
    now = datetime(2026, 12, 26, tzinfo=timezone.utc)
    old_gov = classify_source(
        "https://rbi.org.in/report-2021",
        title="RBI Annual Report 2021 GDP",
        snippet="India GDP growth was 6.6% in the reported fiscal year.",
        published_at="2021-05-01",
        query="latest India GDP growth forecast 2026",
        now=now,
    )
    assert old_gov.is_outdated is True

    items = [
        SearchResultItem(
            "IMF Report",
            "https://www.imf.org/india-2025",
            "IMF projected India GDP growth at 6.4% in 2025.",
            "imf.org",
            published_at="2025-01-20",
        ),
        SearchResultItem(
            "World Bank Report",
            "https://www.worldbank.org/india-fy25",
            "World Bank estimated FY25 India GDP growth at 6.6%.",
            "worldbank.org",
            published_at="2025-02-10",
        ),
    ]
    ranked = rank_sources(items, query="India GDP growth 2025")
    conflicts = detect_conflicting_evidence(ranked)
    assert len(conflicts) == 1
    assert "6.4%" in conflicts[0] and "6.6%" in conflicts[0]

    # Only outdated authoritative source on current-events query -> flagged insufficient
    old_ranked = rank_sources(
        [
            SearchResultItem(
                "Old 2021 Report",
                "https://www.rbi.org.in/2021-report",
                "India GDP growth report from 2021.",
                "rbi.org.in",
                published_at="2021-03-01",
            )
        ],
        query="latest India GDP growth 2026",
    )
    suff, warn = assess_evidence_sufficiency(old_ranked, query="latest India GDP growth 2026")
    assert suff is False
    assert warn is not None and "outdated" in warn.lower()
    assert detect_outdated_warning(old_ranked, query="latest India GDP growth 2026") is not None


async def test_authoritative_fallback_and_url_deduplication() -> None:
    deduped = deduplicate_sources(
        [
            SearchResultItem("A", "https://www.rbi.org.in/report/?utm_source=x", "text", "rbi.org.in"),
            SearchResultItem("A dup", "https://rbi.org.in/report", "text dup", "rbi.org.in"),
        ]
    )
    assert len(deduped) == 1
    assert deduped[0].url == "https://www.rbi.org.in/report/?utm_source=x"

    # Initial search returns ONLY Low-quality sources -> automatic authoritative fallback triggers!
    class _FallbackStub(SearchProvider):
        provider_name = "tavily"

        def __init__(self) -> None:
            self.calls: list[tuple[str, list[str] | None]] = []

        def is_configured(self) -> bool:
            return True

        async def search(self, query: str, max_results: int = 5):
            return await self.search_with_options(query=query, max_results=max_results)

        async def search_with_options(
            self,
            query: str,
            max_results: int = 5,
            *,
            search_depth: str = "basic",
            include_domains: list[str] | None = None,
            exclude_domains: list[str] | None = None,
            topic: str | None = None,
            time_range: str | None = None,
        ):
            self.calls.append((query, include_domains))
            if include_domains:
                return [
                    SearchResultItem(
                        "IMF Official Outlook",
                        "https://www.imf.org/en/Publications/WEO",
                        "IMF India GDP growth outlook 6.5% for 2025.",
                        "imf.org",
                    )
                ]
            return [
                SearchResultItem(
                    "Random Blog",
                    "https://random-blog.blogspot.com/gdp",
                    "My guess on GDP.",
                    "random-blog.blogspot.com",
                )
            ]

    stub = _FallbackStub()
    res = await retrieve_research_sources(stub, "India GDP 2025", max_results=5)
    assert res.fallback_triggered is True
    assert len(stub.calls) == 2
    assert stub.calls[1][1] is not None
    ranked = rank_sources(res.sources, query="India GDP 2025")
    assert ranked[0][1].quality_level == "High"
    breakdown = summarize_evidence_breakdown(ranked)
    assert breakdown["high_primary"] == 1
    assert breakdown["low_unverified"] == 1


def test_company_claims_only_are_not_sufficient_independent_evidence() -> None:
    ranked = rank_sources(
        [
            SearchResultItem(
                "Vendor Blog",
                "https://openai.com/index/our-release",
                "Our release is the fastest ever according to our internal benchmark.",
                "openai.com",
            )
        ],
        query="fastest AI model release",
    )
    suff, warn = assess_evidence_sufficiency(ranked, query="fastest AI model release")
    assert suff is False
    assert warn is not None and "company" in warn.lower()
