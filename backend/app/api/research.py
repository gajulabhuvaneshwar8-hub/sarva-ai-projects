"""Protected Web Research API endpoints (/api/v1/research)."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status

from app.config import Settings, get_settings
from app.schemas.research import (
    ResearchSearchRequest,
    ResearchSearchResponse,
    ResearchStatusResponse,
    SearchSourceItem,
)
from app.security.rate_limit import (
    rate_limit_dependency,
    user_rate_limit_dependency,
)
from app.security.supabase_auth import AuthenticatedUser, get_current_user
from app.services.ai.providers import ProviderNotConfiguredError, build_llm_provider
from app.services.research.providers import (
    SearchNotConfiguredError,
    SearchProvider,
    SearchRequestError,
    SearchTimeoutError,
    build_search_provider,
    get_search_status,
)
from app.services.research.service import retrieve_research_sources, synthesize_research

router = APIRouter(prefix="/research", tags=["Web Research"])


def get_search_provider(settings: Settings = Depends(get_settings)) -> SearchProvider:
    try:
        return build_search_provider(settings)
    except SearchNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@router.get(
    "/status",
    response_model=ResearchStatusResponse,
    summary="Non-sensitive web search provider status",
    dependencies=[Depends(rate_limit_dependency("api"))],
)
async def research_status(settings: Settings = Depends(get_settings)) -> ResearchStatusResponse:
    data = get_search_status(settings)
    if settings.is_production:
        data = {**data, "missing_env_vars": []}
    return ResearchStatusResponse(**data)


@router.post(
    "/search",
    response_model=ResearchSearchResponse,
    summary="Search the live web and synthesize a citation-grounded bilingual answer",
    dependencies=[
        Depends(rate_limit_dependency("api")),
        Depends(user_rate_limit_dependency("expensive")),
    ],
)
async def research_search(
    payload: ResearchSearchRequest,
    _auth_user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    search_provider: SearchProvider = Depends(get_search_provider),
) -> ResearchSearchResponse:
    if not search_provider.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Web search service is not configured.",
        )

    query = payload.query.strip()
    try:
        retrieval = await retrieve_research_sources(
            search_provider=search_provider,
            query=query,
            max_results=payload.max_results,
        )
    except SearchNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except SearchTimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=str(exc),
        ) from exc
    except SearchRequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    llm_provider = None
    if payload.synthesize:
        try:
            candidate = build_llm_provider(settings)
            if candidate.is_configured():
                llm_provider = candidate
        except ProviderNotConfiguredError:
            llm_provider = None

    grounded = await synthesize_research(
        query=query,
        sources=retrieval.sources,
        language_preference=payload.language_preference,
        llm_provider=llm_provider,
    )

    source_models = [
        SearchSourceItem(
            index=idx,
            title=s.title,
            url=s.url,
            snippet=s.snippet,
            source=s.source,
            domain=qual.domain,
            quality_level=qual.quality_level,  # type: ignore[arg-type]
            quality_category=qual.quality_category,
            quality_reason=qual.quality_reason,
            source_type=qual.source_type,
            is_primary=qual.is_primary,
            is_independent=qual.is_independent,
            relevance_score=qual.relevance_score,
            is_outdated=qual.is_outdated,
            author_detected=qual.author_detected,
            quality_factors=qual.quality_factors,
            published_at=s.published_at,
        )
        for idx, (s, qual) in enumerate(grounded.ranked_sources, start=1)
    ]

    return ResearchSearchResponse(
        query=query,
        provider=search_provider.provider_name,
        retrieved_at=datetime.now(timezone.utc).isoformat(),
        synthesis_available=grounded.synthesis_available,
        synthesis_note=grounded.synthesis_note,
        evidence_sufficient=grounded.evidence_sufficient,
        evidence_warning=grounded.evidence_warning,
        unsupported_statistics=grounded.unsupported_statistics,
        quality_disclaimer=grounded.quality_disclaimer,
        sections=grounded.sections,
        sources=source_models,
        model_name=grounded.model_name,
        queries_executed=retrieval.queries_executed,
        fallback_triggered=retrieval.fallback_triggered,
        current_events_mode=retrieval.current_events_mode,
        evidence_breakdown=grounded.evidence_breakdown,
        conflicting_evidence=grounded.conflicting_evidence,
        outdated_warning=grounded.outdated_warning,
    )
