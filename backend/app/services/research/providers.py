"""Modular web search provider abstraction with strict URL validation."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
import logging
import os
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import httpx

from app.config import Settings

logger = logging.getLogger(__name__)

_LEGACY_SEARCH_KEY_ALIASES = ("TAVILY_API_KEY", "SERPER_API_KEY")
_BACKEND_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


def _detect_legacy_search_aliases() -> list[str]:
    """Return legacy search key variable names that are non-empty (NEVER reads or returns values)."""
    found: set[str] = set()
    for alias in _LEGACY_SEARCH_KEY_ALIASES:
        if os.environ.get(alias, "").strip():
            found.add(alias)
    if _BACKEND_ENV_FILE.exists():
        try:
            for line in _BACKEND_ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#") or "=" not in stripped:
                    continue
                k, v = stripped.split("=", 1)
                key_upper = k.strip().upper()
                if key_upper in _LEGACY_SEARCH_KEY_ALIASES and v.strip().strip('"').strip("'"):
                    found.add(key_upper)
        except OSError:
            pass
    return sorted(found)


@dataclass(frozen=True)
class SearchResultItem:
    title: str
    url: str
    snippet: str
    source: str
    published_at: str | None = None


class SearchProviderError(Exception):
    """Base error for web search provider failures."""


class SearchNotConfiguredError(SearchProviderError):
    """Raised when SEARCH_API_KEY is missing."""


class SearchTimeoutError(SearchProviderError):
    """Raised when the search API times out."""


class SearchRequestError(SearchProviderError):
    """Raised when the search API returns an error or invalid payload."""


def validate_http_url(raw_url: str) -> str | None:
    """Allow only absolute http/https URLs with a valid hostname."""
    if not isinstance(raw_url, str):
        return None
    candidate = raw_url.strip()
    if not candidate:
        return None
    parsed = urlparse(candidate)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        return None
    return candidate


def _extract_source(url: str) -> str:
    host = urlparse(url).hostname or ""
    return host.removeprefix("www.")


_TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "utm_id",
    "fbclid",
    "gclid",
    "ref",
    "mc_cid",
    "mc_eid",
}


def normalize_url_for_dedup(raw_url: str) -> str:
    """Normalize a URL strictly for deduplication without altering the displayed original URL."""
    parsed = urlparse(raw_url.strip())
    host = (parsed.hostname or "").lower().removeprefix("www.")
    path = (parsed.path or "").rstrip("/")
    kept_params = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if k.lower() not in _TRACKING_PARAMS
    ]
    kept_params.sort()
    return urlunparse((parsed.scheme.lower(), host, path, "", urlencode(kept_params), ""))


class SearchProvider(ABC):
    provider_name: str

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True when required credentials are present."""

    @abstractmethod
    async def search(self, query: str, max_results: int = 5) -> list[SearchResultItem]:
        """Execute a live web search and return validated results."""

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
    ) -> list[SearchResultItem]:
        """Extended search interface; defaults to standard search() for simpler adapters."""
        return await self.search(query=query, max_results=max_results)


class TavilySearchProvider(SearchProvider):
    """Tavily Search API adapter (https://api.tavily.com/search)."""

    provider_name = "tavily"
    _ENDPOINT = "https://api.tavily.com/search"

    def __init__(self, api_key: str, timeout_seconds: float = 20.0) -> None:
        self._api_key = api_key.strip()
        self._timeout = timeout_seconds

    def is_configured(self) -> bool:
        return bool(self._api_key)

    async def search(self, query: str, max_results: int = 5) -> list[SearchResultItem]:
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
    ) -> list[SearchResultItem]:
        if not self.is_configured():
            raise SearchNotConfiguredError("SEARCH_API_KEY is not configured on the backend.")

        depth = search_depth if search_depth in {"basic", "advanced"} else "basic"
        payload: dict[str, object] = {
            "api_key": self._api_key,
            "query": query,
            "search_depth": depth,
            "max_results": max(1, min(max_results, 10)),
            "include_answer": False,
        }
        if include_domains:
            payload["include_domains"] = include_domains[:20]
        if exclude_domains and not include_domains:
            payload["exclude_domains"] = exclude_domains[:20]
        if topic in {"general", "news"}:
            payload["topic"] = topic
        if time_range in {"day", "week", "month", "year"}:
            payload["time_range"] = time_range

        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.post(self._ENDPOINT, json=payload)
        except httpx.TimeoutException as exc:
            raise SearchTimeoutError("Web search request timed out.") from exc
        except httpx.RequestError as exc:
            raise SearchRequestError("Unable to reach the Tavily search API.") from exc

        if response.status_code >= 400:
            logger.warning("Tavily API returned HTTP %s", response.status_code)
            raise SearchRequestError(
                f"Tavily search API rejected the request (HTTP {response.status_code})."
            )

        data = response.json()
        raw_results = data.get("results") or []
        items: list[SearchResultItem] = []
        for entry in raw_results:
            if not isinstance(entry, dict):
                continue
            valid_url = validate_http_url(entry.get("url", ""))
            if not valid_url:
                continue
            title = str(entry.get("title") or _extract_source(valid_url)).strip()[:240]
            snippet = str(entry.get("content") or "").strip()[:1200]
            published = entry.get("published_date")
            items.append(
                SearchResultItem(
                    title=title,
                    url=valid_url,
                    snippet=snippet,
                    source=_extract_source(valid_url),
                    published_at=str(published).strip() if published else None,
                )
            )
        return items


class SerperSearchProvider(SearchProvider):
    """Serper.dev Google Search API adapter (https://google.serper.dev/search)."""

    provider_name = "serper"
    _ENDPOINT = "https://google.serper.dev/search"

    def __init__(self, api_key: str, timeout_seconds: float = 20.0) -> None:
        self._api_key = api_key.strip()
        self._timeout = timeout_seconds

    def is_configured(self) -> bool:
        return bool(self._api_key)

    async def search(self, query: str, max_results: int = 5) -> list[SearchResultItem]:
        if not self.is_configured():
            raise SearchNotConfiguredError("SEARCH_API_KEY is not configured on the backend.")

        headers = {"X-API-KEY": self._api_key, "Content-Type": "application/json"}
        payload = {"q": query, "num": max(1, min(max_results, 10))}
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.post(self._ENDPOINT, json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            raise SearchTimeoutError("Web search request timed out.") from exc
        except httpx.RequestError as exc:
            raise SearchRequestError("Unable to reach the Serper search API.") from exc

        if response.status_code >= 400:
            logger.warning("Serper API returned HTTP %s", response.status_code)
            raise SearchRequestError(
                f"Serper search API rejected the request (HTTP {response.status_code})."
            )

        data = response.json()
        raw_results = data.get("organic") or []
        items: list[SearchResultItem] = []
        for entry in raw_results:
            if not isinstance(entry, dict):
                continue
            valid_url = validate_http_url(entry.get("link", ""))
            if not valid_url:
                continue
            title = str(entry.get("title") or _extract_source(valid_url)).strip()[:240]
            snippet = str(entry.get("snippet") or "").strip()[:1200]
            published = entry.get("date")
            items.append(
                SearchResultItem(
                    title=title,
                    url=valid_url,
                    snippet=snippet,
                    source=_extract_source(valid_url),
                    published_at=str(published).strip() if published else None,
                )
            )
        return items


def build_search_provider(settings: Settings) -> SearchProvider:
    """Build the configured web search provider."""
    provider = settings.search_provider.strip().lower()
    api_key = settings.search_api_key.get_secret_value()
    if provider == "tavily":
        return TavilySearchProvider(api_key=api_key)
    if provider == "serper":
        return SerperSearchProvider(api_key=api_key)
    raise SearchNotConfiguredError(
        f"Search provider '{settings.search_provider}' is not supported. "
        "Use SEARCH_PROVIDER=tavily or SEARCH_PROVIDER=serper."
    )


def get_search_status(settings: Settings) -> dict:
    """Return non-sensitive search provider configuration status and actionable diagnostics."""
    provider = settings.search_provider.strip().lower()
    supported = provider in {"tavily", "serper"}
    raw_key = settings.search_api_key.get_secret_value().strip()
    key_present = bool(raw_key)
    missing: list[str] = []
    if not supported:
        missing.append("SEARCH_PROVIDER (use 'tavily' or 'serper')")
    if not key_present:
        missing.append("SEARCH_API_KEY")

    legacy_aliases = _detect_legacy_search_aliases() if not key_present else []

    if not supported:
        diagnostic = (
            f"Unsupported SEARCH_PROVIDER='{provider}'. Set SEARCH_PROVIDER=tavily or "
            "SEARCH_PROVIDER=serper in backend/.env and restart the backend."
        )
    elif not key_present and legacy_aliases:
        alias_list = ", ".join(legacy_aliases)
        diagnostic = (
            f"SEARCH_API_KEY is empty in backend/.env, while legacy variable(s) ({alias_list}) "
            "were detected. Move the key into canonical SEARCH_API_KEY in backend/.env and restart the backend."
        )
    elif not key_present:
        diagnostic = (
            f"SEARCH_PROVIDER is set to '{provider}', but SEARCH_API_KEY is empty in backend/.env. "
            "Add your API key to SEARCH_API_KEY and restart the backend. Both Web Research and "
            "Agriculture Assistant share this configuration."
        )
    elif provider == "tavily" and not raw_key.startswith("tvly-"):
        diagnostic = (
            "SEARCH_API_KEY is configured, but does not start with the expected Tavily prefix ('tvly-'). "
            "Verify that the key in backend/.env belongs to Tavily."
        )
    else:
        diagnostic = f"Search provider '{provider}' is configured via SEARCH_API_KEY."

    return {
        "configured": supported and key_present,
        "provider": provider,
        "missing_env_vars": missing,
        "env_var_name": "SEARCH_API_KEY",
        "key_present": key_present,
        "provider_supported": supported,
        "legacy_alias_detected": legacy_aliases,
        "diagnostic": diagnostic,
    }
