"""Deterministic source-quality classification, evidence validation, and conflict checks.

NOTE: Heuristic classification reflects typical editorial/institutional authority,
primary-vs-secondary role, direct relevance, and date recency — it NEVER certifies
that an individual claim is true and NEVER fabricates author credentials or dates.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import re
from urllib.parse import urlparse

from app.services.research.providers import SearchResultItem

QUALITY_DISCLAIMER = (
    "Source quality labels (High / Medium / Low) are heuristic signals based on domain reputation, "
    "source type (primary vs secondary vs company claim), direct relevance, and date recency. "
    "A search result is not automatically verified; always check primary sources."
)

# Domains excluded by default from initial broad web searches (social/UGC noise).
LOW_TRUST_EXCLUDE_DOMAINS: list[str] = [
    "reddit.com",
    "quora.com",
    "linkedin.com",
    "medium.com",
    "substack.com",
    "facebook.com",
    "instagram.com",
    "tiktok.com",
    "x.com",
    "twitter.com",
    "pinterest.com",
    "tumblr.com",
]

# Authoritative primary/gov/academic/research/news domains used for fallback targeted search.
AUTHORITATIVE_SEARCH_DOMAINS: list[str] = [
    "reuters.com",
    "apnews.com",
    "bbc.com",
    "thehindu.com",
    "indianexpress.com",
    "livemint.com",
    "nature.com",
    "science.org",
    "arxiv.org",
    "ncbi.nlm.nih.gov",
    "who.int",
    "worldbank.org",
    "imf.org",
    "oecd.org",
    "un.org",
    "rbi.org.in",
    "icar.org.in",
    "gov.in",
    "gov",
    "edu",
]

_HIGH_NEWS_DOMAINS = {
    "reuters.com",
    "apnews.com",
    "bbc.com",
    "bbc.co.uk",
    "npr.org",
    "pbs.org",
    "thehindu.com",
    "indianexpress.com",
    "livemint.com",
    "economictimes.indiatimes.com",
    "ft.com",
    "economist.com",
    "nytimes.com",
    "washingtonpost.com",
    "wsj.com",
    "bloomberg.com",
    "cnbc.com",
    "theguardian.com",
    "dw.com",
    "france24.com",
    "aljazeera.com",
}

_HIGH_RESEARCH_DOMAINS = {
    "arxiv.org",
    "doi.org",
    "nature.com",
    "science.org",
    "sciencedirect.com",
    "springer.com",
    "link.springer.com",
    "ieee.org",
    "ieeexplore.ieee.org",
    "dl.acm.org",
    "acm.org",
    "pubmed.ncbi.nlm.nih.gov",
    "pmc.ncbi.nlm.nih.gov",
    "ncbi.nlm.nih.gov",
    "semanticscholar.org",
    "nber.org",
    "thelancet.com",
    "nejm.org",
    "bmj.com",
    "cell.com",
    "pnas.org",
    "who.int",
    "un.org",
    "worldbank.org",
    "imf.org",
    "oecd.org",
    "fao.org",
    "icar.org.in",
    "rbi.org.in",
    "bis.org",
    "adb.org",
    "wto.org",
    "iea.org",
    "ipcc.ch",
    "unctad.org",
    "unicef.org",
    "unesco.org",
    "pewresearch.org",
}

_HIGH_OFFICIAL_DOCS_DOMAINS = {
    "docs.python.org",
    "python.org",
    "developer.mozilla.org",
    "react.dev",
    "fastapi.tiangolo.com",
    "ai.google.dev",
    "developers.google.com",
    "cloud.google.com",
    "platform.openai.com",
    "docs.anthropic.com",
    "learn.microsoft.com",
    "docs.aws.amazon.com",
    "kubernetes.io",
    "postgresql.org",
    "tailwindcss.com",
    "vitejs.dev",
    "typescriptlang.org",
    "w3.org",
    "ietf.org",
    "rfc-editor.org",
}

# Company domains whose non-docs pages are primary company announcements/claims (NOT independent verification).
_COMPANY_DOMAINS = {
    "openai.com",
    "anthropic.com",
    "blog.google",
    "about.google",
    "deepmind.google",
    "supabase.com",
    "microsoft.com",
    "blogs.microsoft.com",
    "news.microsoft.com",
    "aws.amazon.com",
    "aboutamazon.com",
    "apple.com",
    "about.fb.com",
    "ai.meta.com",
    "nvidia.com",
    "nvidianews.nvidia.com",
    "ibm.com",
    "tesla.com",
}

_MEDIUM_DOMAINS = {
    "wikipedia.org",
    "en.wikipedia.org",
    "britannica.com",
    "techcrunch.com",
    "theverge.com",
    "arstechnica.com",
    "wired.com",
    "zdnet.com",
    "stackoverflow.com",
    "github.com",
    "huggingface.co",
    "kaggle.com",
    "geeksforgeeks.org",
    "realpython.com",
    "researchgate.net",
    "investopedia.com",
    "healthline.com",
    "webmd.com",
    "mayoclinic.org",
    "forbes.com",
    "businessinsider.com",
    "ndtv.com",
    "hindustantimes.com",
    "timesofindia.indiatimes.com",
    "moneycontrol.com",
    "sciencedaily.com",
    "phys.org",
    "statista.com",
    "tradingeconomics.com",
}

_LOW_DOMAINS = {
    "reddit.com",
    "old.reddit.com",
    "quora.com",
    "medium.com",
    "substack.com",
    "x.com",
    "twitter.com",
    "facebook.com",
    "instagram.com",
    "tiktok.com",
    "youtube.com",
    "youtu.be",
    "pinterest.com",
    "linkedin.com",
    "tumblr.com",
    "threads.net",
    "bit.ly",
    "tinyurl.com",
}

_LOW_SUBDOMAIN_SUFFIXES = (
    ".blogspot.com",
    ".wordpress.com",
    ".wixsite.com",
    ".weebly.com",
    ".github.io",
    ".netlify.app",
    ".vercel.app",
)

_GOV_SUFFIXES = (".gov", ".gov.in", ".nic.in", ".gov.uk", ".gov.au", ".gov.ca", ".europa.eu")
_EDU_SUFFIXES = (".edu", ".edu.in", ".ac.in", ".ac.uk", ".ac.jp", ".edu.au")

_COMPANY_ANNOUNCEMENT_PATHS = (
    "/news",
    "/blog",
    "/press",
    "/announcement",
    "/index/",
    "/releases",
    "/newsroom",
)

_STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "that",
    "this",
    "from",
    "are",
    "was",
    "were",
    "have",
    "has",
    "had",
    "what",
    "when",
    "where",
    "who",
    "why",
    "how",
    "about",
    "into",
    "over",
    "after",
    "under",
    "between",
    "latest",
    "current",
    "official",
    "report",
    "data",
}

_CURRENT_EVENTS_RE = re.compile(
    r"\b(latest|today|yesterday|this week|this month|this year|current|recent|recently|"
    r"news|update|updates|announced|announcement|forecast|outlook|breaking|"
    r"202[4-9]|203\d|fy\s*2[4-9])\b",
    re.IGNORECASE,
)

_BROAD_QUERY_RE = re.compile(
    r"\b(compare|comparison|overview|impact|analysis|causes|effects|trends|"
    r"pros and cons|policy|evidence|research|statistics|history|landscape|global)\b",
    re.IGNORECASE,
)

_AUTHOR_RE = re.compile(
    r"\b(?:By|Author|Written by)\s+([A-Z][a-z]+(?:\s+[A-Z]\.?)?\s+[A-Z][a-z]+)",
)

_STAT_RE = re.compile(
    r"(?:"
    r"\b\d{1,3}(?:\.\d+)?\s*%"  # percentages e.g. 42%, 87.3%
    r"|"
    r"(?:\$|₹|€|£)\s*\d+(?:,\d{3})*(?:\.\d+)?\s*(?:thousand|million|billion|trillion|crore|lakh|k|m|b|t)?\b"
    r"|"
    r"\b\d+(?:,\d{3})*(?:\.\d+)?\s*(?:million|billion|trillion|crore|lakh)\b"
    r")",
    re.IGNORECASE,
)

_PERCENT_RE = re.compile(r"\b(\d{1,2}(?:\.\d+)?)\s*%")

_DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M:%SZ",
    "%Y/%m/%d",
    "%B %d, %Y",
    "%b %d, %Y",
    "%d %B %Y",
    "%d %b %Y",
)


@dataclass(frozen=True)
class SourceQuality:
    domain: str
    quality_level: str  # "High" | "Medium" | "Low"
    quality_category: str
    quality_reason: str
    score: int  # 3=High, 2=Medium, 1=Low
    source_type: str = "Unverified Web Source"
    is_primary: bool = False
    is_independent: bool = True
    relevance_score: float = 0.0
    is_outdated: bool = False
    author_detected: str | None = None
    quality_factors: list[str] = field(default_factory=list)


def _matches_domain(host: str, domain_set: set[str]) -> bool:
    if host in domain_set:
        return True
    return any(host.endswith(f".{d}") for d in domain_set)


def extract_domain(url: str) -> str:
    host = (urlparse(url).hostname or "").lower().strip(".")
    return host.removeprefix("www.")


def is_current_events_query(query: str) -> bool:
    """Return True when the query asks about recent, current, or time-sensitive topics."""
    return bool(_CURRENT_EVENTS_RE.search(query or ""))


def is_broad_research_query(query: str) -> bool:
    """Return True when a multi-faceted query benefits from a second authoritative search."""
    q = (query or "").strip()
    words = [w for w in re.findall(r"[a-zA-Z0-9]+", q) if len(w) > 2]
    return len(words) >= 6 or bool(_BROAD_QUERY_RE.search(q))


def parse_published_date(raw: str | None) -> datetime | None:
    """Safely parse a real publication date string; returns None if missing/unparseable."""
    if not raw:
        return None
    text = raw.strip()
    if not text:
        return None
    iso_candidate = text.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(iso_candidate)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        pass
    for fmt in _DATE_FORMATS:
        try:
            dt = datetime.strptime(text[:30], fmt)
            return dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    year_match = re.search(r"\b(19\d{2}|20\d{2})\b", text)
    if year_match:
        return datetime(int(year_match.group(1)), 1, 1, tzinfo=timezone.utc)
    return None


def compute_relevance_score(query: str | None, title: str, snippet: str, url: str) -> float:
    """Compute honest lexical overlap (0.0..1.0) between query keywords and source text."""
    if not query or not query.strip():
        return 1.0
    q_tokens = {
        tok
        for tok in re.findall(r"[a-z0-9]+", query.lower())
        if len(tok) >= 3 and tok not in _STOPWORDS
    }
    if not q_tokens:
        return 1.0
    corpus = f"{title} {snippet} {urlparse(url).path}".lower()
    matched = sum(1 for tok in q_tokens if tok in corpus)
    return round(matched / len(q_tokens), 2)


def _detect_author(snippet: str) -> str | None:
    if not snippet:
        return None
    match = _AUTHOR_RE.search(snippet)
    return match.group(1).strip() if match else None


def classify_source(
    url: str,
    *,
    title: str = "",
    snippet: str = "",
    published_at: str | None = None,
    query: str | None = None,
    now: datetime | None = None,
) -> SourceQuality:
    """Classify a source URL into High, Medium, or Low using transparent multi-factor signals."""
    domain = extract_domain(url)
    path = (urlparse(url).path or "").lower()
    relevance = compute_relevance_score(query, title, snippet, url)
    author = _detect_author(snippet)
    factors: list[str] = []

    current_time = now or datetime.now(timezone.utc)
    parsed_date = parse_published_date(published_at)
    is_outdated = False
    if query and is_current_events_query(query) and parsed_date is not None:
        age_days = (current_time - parsed_date).days
        if age_days > 730:
            is_outdated = True

    if not domain:
        return SourceQuality(
            domain="unknown",
            quality_level="Low",
            quality_category="Unverified",
            quality_reason="Missing or invalid hostname.",
            score=1,
            source_type="Unverified Web Source",
            is_primary=False,
            is_independent=False,
            relevance_score=0.0,
            quality_factors=["Missing or invalid URL hostname"],
        )

    level = "Low"
    category = "Unverified Web Source"
    source_type = "Unverified Web Source"
    reason = "Unclassified domain — not established as authoritative."
    score = 1
    is_primary = False
    is_independent = True

    # 1. Low-trust UGC / social / free blog hosts first (overrides e.g. *.github.io)
    if _matches_domain(domain, _LOW_DOMAINS) or any(
        domain.endswith(s) for s in _LOW_SUBDOMAIN_SUFFIXES
    ):
        level = "Low"
        category = "Community / Blog / Social"
        source_type = "Community / Blog / Social"
        reason = "User-generated or unreviewed platform; verify independently."
        score = 1
        is_independent = False
        factors.append("Social, forum, or self-published platform")

    # 2. Company websites / announcements — distinguish docs from promotional claims!
    elif _matches_domain(domain, _COMPANY_DOMAINS) and "/docs" not in path and not domain.startswith("docs."):
        if any(seg in path for seg in _COMPANY_ANNOUNCEMENT_PATHS):
            level = "Medium"
            category = "Company Announcement"
            source_type = "Company Claim"
            reason = (
                "Official company announcement/blog (primary claim, not independent verification). "
                "Cross-check key claims with independent reporting or studies."
            )
            score = 2
            is_primary = True
            is_independent = False
            factors.append("Official company page — self-published claim, not independent verification")
        else:
            level = "Medium"
            category = "Company Page"
            source_type = "Company Claim"
            reason = "Company website (non-documentation page); not independent verification."
            score = 2
            is_primary = True
            is_independent = False
            factors.append("Commercial company website (non-docs)")

    # 3. Official government domains (check relevance when query/content provided!)
    elif any(domain.endswith(s) for s in _GOV_SUFFIXES):
        level = "High"
        category = "Official Government"
        source_type = "Primary Official"
        reason = "Official government or intergovernmental domain (primary source)."
        score = 3
        is_primary = True
        factors.append("Official government domain (primary source)")

    # 4. University / Academic domains (check relevance when query/content provided!)
    elif any(domain.endswith(s) for s in _EDU_SUFFIXES):
        level = "High"
        category = "University / Academic"
        source_type = "Peer-Reviewed / Research"
        reason = "Recognized academic or university domain."
        score = 3
        is_primary = True
        factors.append("University or academic institution domain")

    # 5. Peer-reviewed research, preprint archives, international bodies
    elif _matches_domain(domain, _HIGH_RESEARCH_DOMAINS):
        level = "High"
        category = "Research / Institutional"
        source_type = "Peer-Reviewed / Research"
        reason = "Peer-reviewed journal, preprint archive, or recognized research/international institution."
        score = 3
        is_primary = True
        factors.append("Recognized research, journal, or multilateral institution")

    # 6. Official technical / standards documentation
    elif _matches_domain(domain, _HIGH_OFFICIAL_DOCS_DOMAINS) or (
        domain.startswith("docs.") and len(domain.split(".")) >= 3
    ):
        level = "High"
        category = "Official Documentation"
        source_type = "Official Documentation"
        reason = "Official technical or standards documentation."
        score = 3
        is_primary = True
        factors.append("Official technical/standards documentation")

    # 7. Established news organizations (secondary editorial reporting)
    elif _matches_domain(domain, _HIGH_NEWS_DOMAINS):
        level = "High"
        category = "Established News"
        source_type = "Secondary Reporting"
        reason = "Established news organization with editorial standards (secondary reporting)."
        score = 3
        is_primary = False
        factors.append("Established news outlet with editorial review (secondary reporting)")

    # 8. Secondary reference / tech press
    elif _matches_domain(domain, _MEDIUM_DOMAINS):
        level = "Medium"
        category = "Reference / Media"
        source_type = "Reference" if "wiki" in domain or "britannica" in domain else "Secondary Reporting"
        reason = "Established secondary publication or reference; cross-check key claims against primary sources."
        score = 2
        is_primary = False
        factors.append("Secondary publication or reference site")

    # 9. Unlisted .org domain
    elif domain.endswith(".org"):
        level = "Medium"
        category = "Organization"
        source_type = "Secondary Reporting"
        reason = "Unlisted .org domain; confirm institutional credibility before citing."
        score = 2
        is_primary = False
        factors.append("Unlisted .org domain (requires credibility check)")

    else:
        factors.append("Domain not in authoritative allowlist")

    # Do NOT blindly trust .gov / .edu / High sources with poor direct relevance or empty content!
    if query and level == "High" and (title or snippet):
        if relevance < 0.25:
            level = "Medium"
            score = 2
            reason = (
                f"{category} domain, but low direct relevance to the query "
                f"(keyword overlap {int(relevance * 100)}%). Verify content directly."
            )
            factors.append(f"Demoted High → Medium due to low direct relevance ({int(relevance * 100)}%)")
        elif len(snippet.strip()) < 25:
            level = "Medium"
            score = 2
            reason = f"{category} domain, but insufficient excerpt text to verify relevance."
            factors.append("Demoted High → Medium due to sparse excerpt text")

    if author:
        factors.append(f"Author detected in excerpt: {author}")
    if parsed_date is not None:
        if is_outdated:
            factors.append(
                f"Published {parsed_date.year} — may be outdated for a current-events query"
            )
            reason = f"{reason} Note: source appears older ({parsed_date.year}) for a current-events query."
        else:
            factors.append(f"Publication date present: {parsed_date.strftime('%Y-%m-%d')}")
    else:
        factors.append("Publication date not provided by search result")

    if query and (title or snippet):
        factors.append(f"Direct query overlap: {int(relevance * 100)}%")

    return SourceQuality(
        domain=domain,
        quality_level=level,
        quality_category=category,
        quality_reason=reason,
        score=score,
        source_type=source_type,
        is_primary=is_primary,
        is_independent=is_independent,
        relevance_score=relevance,
        is_outdated=is_outdated,
        author_detected=author,
        quality_factors=factors,
    )


def rank_sources(
    items: list[SearchResultItem],
    *,
    query: str | None = None,
) -> list[tuple[SearchResultItem, SourceQuality]]:
    """Classify and stably sort sources High -> Medium -> Low, primary & recent first within tier."""
    annotated = [
        (
            item,
            classify_source(
                item.url,
                title=item.title,
                snippet=item.snippet,
                published_at=item.published_at,
                query=query,
            ),
        )
        for item in items
    ]
    current_mode = bool(query and is_current_events_query(query))

    def _sort_key(pair: tuple[SearchResultItem, SourceQuality]) -> tuple:
        item, qual = pair
        parsed_dt = parse_published_date(item.published_at)
        date_ts = parsed_dt.timestamp() if parsed_dt else 0.0
        freshness_rank = 0 if (not current_mode or not qual.is_outdated) else 1
        return (
            -qual.score,
            freshness_rank,
            0 if qual.is_primary else 1,
            -qual.relevance_score,
            -date_ts if current_mode else 0.0,
        )

    return sorted(annotated, key=_sort_key)


def summarize_evidence_breakdown(
    ranked: list[tuple[SearchResultItem, SourceQuality]],
) -> dict[str, int]:
    """Separate retrieved sources by role so primary/independent evidence is never blurred."""
    breakdown = {
        "retrieved_total": len(ranked),
        "high_primary": 0,
        "high_secondary": 0,
        "company_claims": 0,
        "medium_secondary": 0,
        "low_unverified": 0,
        "outdated_count": 0,
    }
    for _, q in ranked:
        if q.is_outdated:
            breakdown["outdated_count"] += 1
        if q.source_type == "Company Claim":
            breakdown["company_claims"] += 1
        elif q.quality_level == "High" and q.is_primary:
            breakdown["high_primary"] += 1
        elif q.quality_level == "High":
            breakdown["high_secondary"] += 1
        elif q.quality_level == "Medium":
            breakdown["medium_secondary"] += 1
        else:
            breakdown["low_unverified"] += 1
    return breakdown


def assess_evidence_sufficiency(
    ranked: list[tuple[SearchResultItem, SourceQuality]],
    *,
    query: str | None = None,
) -> tuple[bool, str | None]:
    """Determine whether reliable INDEPENDENT evidence (High or Medium, not just UGC/self-claims) exists."""
    if not ranked:
        return False, "Reliable evidence is insufficient: no search results were returned."

    independent_reliable = [
        q for _, q in ranked if q.quality_level in {"High", "Medium"} and q.is_independent
    ]
    company_claims = [q for _, q in ranked if q.source_type == "Company Claim"]

    if not independent_reliable:
        if company_claims:
            return (
                False,
                "Reliable independent evidence is insufficient: only self-published company claims "
                "were returned (no independent government, academic, research, or news verification).",
            )
        return (
            False,
            "Reliable evidence is insufficient: only Low-quality or unverified sources were returned. "
            "Do not treat these claims as verified facts.",
        )

    if query and is_current_events_query(query):
        fresh_reliable = [q for q in independent_reliable if not q.is_outdated]
        if not fresh_reliable:
            return (
                False,
                "Reliable current evidence is insufficient: all authoritative sources returned appear "
                "outdated for this time-sensitive query. Treat older figures as background context only.",
            )

    return True, None


def detect_outdated_warning(
    ranked: list[tuple[SearchResultItem, SourceQuality]],
    *,
    query: str | None = None,
) -> str | None:
    if not query or not is_current_events_query(query):
        return None
    outdated = [(s, q) for s, q in ranked if q.is_outdated]
    if not outdated:
        return None
    return (
        f"{len(outdated)} source(s) appear older (>2 years) for this current-events query. "
        "Older research is retained for background context only; verify recent developments."
    )


def detect_conflicting_evidence(
    ranked: list[tuple[SearchResultItem, SourceQuality]],
) -> list[str]:
    """Detect conflicting numeric percentage claims across distinct authoritative/medium sources."""
    pct_sources: list[tuple[int, str, str]] = []
    for idx, (src, qual) in enumerate(ranked, start=1):
        if qual.quality_level == "Low":
            continue
        found = sorted({f"{m.group(1)}%" for m in _PERCENT_RE.finditer(src.snippet)})
        if found:
            pct_sources.append((idx, qual.domain, ", ".join(found)))

    unique_sets = {vals for _, _, vals in pct_sources}
    if len(pct_sources) >= 2 and len(unique_sets) >= 2:
        # Compare individual percentages — only flag when distinct percentages appear across sources
        all_pcts = set()
        for _, _, vals in pct_sources:
            all_pcts.update(v.strip() for v in vals.split(","))
        if len(all_pcts) >= 2:
            summary = "; ".join(f"[{idx}] {dom}: {vals}" for idx, dom, vals in pct_sources[:4])
            return [
                f"Sources cite differing percentage figures ({summary}). Check timeframe, "
                "methodology, and population before treating any single number as definitive."
            ]
    return []


def _normalize_stat(stat: str) -> str:
    return re.sub(r"[\s,]+", "", stat.lower())


def find_unsupported_statistics(
    answer_text: str,
    sources: list[SearchResultItem],
) -> list[str]:
    """Flag numeric statistics (%, currency, large quantities) absent from retrieved snippets."""
    if not answer_text:
        return []

    source_corpus = " ".join(f"{s.title} {s.snippet}" for s in sources)
    source_stats = {_normalize_stat(m.group(0)) for m in _STAT_RE.finditer(source_corpus)}
    source_numbers = set(re.findall(r"\d+(?:\.\d+)?", source_corpus.replace(",", "")))

    flagged: list[str] = []
    seen: set[str] = set()
    for match in _STAT_RE.finditer(answer_text):
        raw = match.group(0).strip()
        norm = _normalize_stat(raw)
        if norm in seen:
            continue
        seen.add(norm)
        if norm in source_stats:
            continue
        num_match = re.search(r"\d+(?:\.\d+)?", norm)
        if num_match and num_match.group(0) in source_numbers and "%" in norm:
            if norm not in source_stats:
                flagged.append(raw)
            continue
        flagged.append(raw)
    return flagged
