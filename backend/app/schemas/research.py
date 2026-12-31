"""Pydantic schemas for Web Research endpoints with source-quality metadata."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ResearchStatusResponse(BaseModel):
    configured: bool
    provider: str
    missing_env_vars: list[str]
    env_var_name: str = "SEARCH_API_KEY"
    key_present: bool = False
    provider_supported: bool = True
    legacy_alias_detected: list[str] = Field(default_factory=list)
    diagnostic: str | None = None


class ResearchSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(..., min_length=2, max_length=500)
    max_results: int = Field(default=5, ge=1, le=10)
    language_preference: Literal["both", "en", "te"] = "both"
    synthesize: bool = True


class SearchSourceItem(BaseModel):
    index: int
    title: str
    url: str
    snippet: str
    source: str
    domain: str = ""
    quality_level: Literal["High", "Medium", "Low"] = "Low"
    quality_category: str = "Unverified Web Source"
    quality_reason: str = ""
    source_type: str = "Unverified Web Source"
    is_primary: bool = False
    is_independent: bool = True
    relevance_score: float = 0.0
    is_outdated: bool = False
    author_detected: str | None = None
    quality_factors: list[str] = Field(default_factory=list)
    published_at: str | None = None


class ResearchSearchResponse(BaseModel):
    query: str
    provider: str
    retrieved_at: str
    synthesis_available: bool
    synthesis_note: str | None = None
    evidence_sufficient: bool = True
    evidence_warning: str | None = None
    unsupported_statistics: list[str] = Field(default_factory=list)
    quality_disclaimer: str = ""
    sections: dict[str, str]
    sources: list[SearchSourceItem]
    model_name: str | None = None
    queries_executed: list[str] = Field(default_factory=list)
    fallback_triggered: bool = False
    current_events_mode: bool = False
    evidence_breakdown: dict[str, int] = Field(default_factory=dict)
    conflicting_evidence: list[str] = Field(default_factory=list)
    outdated_warning: str | None = None
