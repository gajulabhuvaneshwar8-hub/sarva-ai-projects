"""Protected Agriculture Assistant API endpoints (/api/v1/agriculture)."""

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.config import Settings, get_settings
from app.schemas.agriculture import (
    AgricultureAskRequest,
    AgricultureAskResponse,
    AgricultureClaimVerificationItem,
    AgricultureRejectedSourceItem,
    AgricultureSourceItem,
    AgricultureStatusResponse,
)
from app.schemas.weather import CoordinatesResponse, CurrentWeatherResponse
from app.security.rate_limit import (
    async_enforce_rate_limit,
    rate_limit_dependency,
)
from app.security.supabase_auth import AuthenticatedUser, get_current_user
from app.services.agriculture.service import ask_agriculture
from app.services.ai.providers import (
    ProviderNotConfiguredError,
    build_llm_provider,
    get_ai_status,
)
from app.services.research.providers import (
    SearchNotConfiguredError,
    build_search_provider,
    get_search_status,
)
from app.services.weather.providers import (
    WeatherNotConfiguredError,
    build_weather_provider,
    get_weather_status,
)

router = APIRouter(
    prefix="/agriculture",
    tags=["Agriculture"],
    dependencies=[Depends(rate_limit_dependency("api"))],
)


@router.get("/status", response_model=AgricultureStatusResponse)
async def agriculture_status(
    settings: Settings = Depends(get_settings),
) -> AgricultureStatusResponse:
    ai = get_ai_status(settings)
    search = get_search_status(settings)
    weather = get_weather_status(settings)
    missing = sorted(
        set(ai["missing_env_vars"] + search["missing_env_vars"] + weather["missing_env_vars"])
    )
    return AgricultureStatusResponse(
        ai_configured=ai["configured"],
        research_configured=search["configured"],
        weather_configured=weather["configured"],
        missing_env_vars=[] if settings.is_production else missing,
        search_provider=search["provider"],
        search_diagnostic=None if settings.is_production else search["diagnostic"],
    )


@router.post("/ask", response_model=AgricultureAskResponse)
async def agriculture_ask(
    request: Request,
    payload: AgricultureAskRequest,
    _auth_user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> AgricultureAskResponse:
    # Enforce dedicated per-user agriculture rate limit strictly AFTER JWT auth sets user_id.
    await async_enforce_rate_limit(request, settings, scope="agriculture", key_mode="user")

    question = payload.question.strip()
    if len(question) < 3:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Please enter a complete agriculture question.",
        )

    llm_provider = None
    try:
        candidate = build_llm_provider(settings)
        if candidate.is_configured():
            llm_provider = candidate
    except ProviderNotConfiguredError:
        llm_provider = None

    search_provider = None
    try:
        candidate_s = build_search_provider(settings)
        if candidate_s.is_configured():
            search_provider = candidate_s
    except SearchNotConfiguredError:
        search_provider = None

    weather_provider = None
    try:
        candidate_w = build_weather_provider(settings)
        if candidate_w.is_configured():
            weather_provider = candidate_w
    except WeatherNotConfiguredError:
        weather_provider = None

    answer = await ask_agriculture(
        question=question,
        language_preference=payload.language,
        crop=payload.crop.strip() if payload.crop else None,
        location=payload.location.strip() if payload.location else None,
        soil_type=payload.soil_type.strip() if payload.soil_type else None,
        growth_stage=payload.growth_stage.strip() if payload.growth_stage else None,
        llm_provider=llm_provider,
        search_provider=search_provider,
        weather_provider=weather_provider,
        weather_units=settings.weather_units,
    )

    weather_resp = None
    if answer.weather_context is not None:
        w = answer.weather_context
        weather_resp = CurrentWeatherResponse(
            city=w.city,
            country=w.country,
            coordinates=(
                CoordinatesResponse(lat=w.coordinates.lat, lon=w.coordinates.lon)
                if w.coordinates
                else None
            ),
            temperature=w.temperature,
            feels_like=w.feels_like,
            humidity=w.humidity,
            pressure=w.pressure,
            wind_speed=w.wind_speed,
            weather_condition=w.weather_condition,
            description=w.description,
            observation_timestamp=w.observation_timestamp,
            units=w.units,
            provider=w.provider,
            timezone=w.timezone,
            timezone_offset_seconds=w.timezone_offset_seconds,
        )

    claim_items = [
        AgricultureClaimVerificationItem(
            index=idx,
            claim=cv.claim,
            status=cv.status,  # type: ignore[arg-type]
            cited_indices=cv.cited_indices,
            reason=cv.reason,
            quantities_checked=cv.quantities_checked,
            supporting_source_title=cv.supporting_source_title,
            supporting_source_url=cv.supporting_source_url,
            supporting_passage=cv.supporting_passage,
            crop=cv.crop,
            growth_stage=cv.growth_stage,
            region_label=cv.region_label,
            region_group=cv.region_group,
        )
        for idx, cv in enumerate(answer.claim_verifications, start=1)
    ]

    supports_map: dict[int, list[int]] = {}
    for cv_item in claim_items:
        if cv_item.status in {"Supported", "Partially Supported"}:
            for src_idx in cv_item.cited_indices:
                supports_map.setdefault(src_idx, []).append(cv_item.index)

    sources = [
        AgricultureSourceItem(
            index=idx,
            title=a.source.title,
            url=a.source.url,
            snippet=a.source.snippet,
            source=a.source.source,
            domain=a.domain,
            source_tier=a.source_tier,
            quality_level=a.quality_level,  # type: ignore[arg-type]
            relevance_score=a.relevance_score,
            crop_matched=a.crop_matched,
            stage_matched=a.stage_matched,
            soil_matched=a.soil_matched,
            region_matched=a.region_matched,
            relevance_factors=a.relevance_factors,
            supports_claims=supports_map.get(idx, []),
            published_at=a.source.published_at,
            region_level=a.region_level,
            region_label=a.region_label,
            region_group=a.region_group,
            region_rank=a.region_rank,
            is_telangana_specific=a.is_telangana_specific,
            region_note=a.region_note,
        )
        for idx, a in enumerate(answer.accepted_assessments, start=1)
    ]

    rejected = [
        AgricultureRejectedSourceItem(
            title=a.source.title,
            url=a.source.url,
            domain=a.domain,
            source_tier=a.source_tier,
            rejection_reason=a.rejection_reason or "Excluded due to low relevance.",
        )
        for a in answer.rejected_assessments
    ]

    return AgricultureAskResponse(
        question=question,
        detected_language=answer.detected_language,
        high_risk_detected=answer.high_risk_detected,
        high_risk_warning=answer.high_risk_warning,
        disclaimer=answer.disclaimer,
        ai_available=answer.ai_available,
        sections=answer.sections,
        sources=sources,
        rejected_sources=rejected,
        claim_verifications=claim_items,
        total_claims_detected=answer.total_claims_detected,
        verified_claims_count=answer.verified_claims_count,
        unverified_claims_count=answer.unverified_claims_count,
        verification_incomplete=answer.verification_incomplete,
        incomplete_reason=answer.incomplete_reason,
        unverified_reason_counts=answer.unverified_reason_counts,
        bilingual_warnings=answer.bilingual_warnings,
        invalid_citations=answer.invalid_citations,
        telugu_verification_notice=answer.telugu_verification_notice,
        weather_context=weather_resp,
        weather_stale=answer.weather_stale,
        weather_freshness_status=answer.weather_freshness_status,  # type: ignore[arg-type]
        weather_observation_utc=answer.weather_observation_utc,
        weather_observation_ist=answer.weather_observation_ist,
        weather_freshness_note=answer.weather_freshness_note,
        rainfall_forecast_summary=answer.rainfall_forecast_summary,
        irrigation_detected=answer.irrigation_detected,
        missing_field_info=answer.missing_field_info,
        missing_weather_info=answer.missing_weather_info,
        missing_crop_info=answer.missing_crop_info,
        missing_soil_irrigation_info=answer.missing_soil_irrigation_info,
        missing_info_telugu=answer.missing_info_telugu,
        local_evidence_available=answer.local_evidence_available,
        local_evidence_notice=answer.local_evidence_notice,
        unavailable_integrations=answer.unavailable_integrations,
        model_name=answer.model_name,
    )
