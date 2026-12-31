"""Protected Traditional Astrology API endpoints (/api/v1/astrology)."""

from fastapi import APIRouter, Depends, HTTPException, status

from app.config import Settings, get_settings
from app.schemas.astrology import (
    AstrologyReadingRequest,
    AstrologyReadingResponse,
    AstrologySections,
    AstrologyStatusResponse,
)
from app.security.rate_limit import (
    rate_limit_dependency,
    user_rate_limit_dependency,
)
from app.security.supabase_auth import AuthenticatedUser, get_current_user
from app.services.astrology.service import (
    AstrologyNotConfiguredError,
    AstrologyRequestError,
    AstrologyTimeoutError,
    AstrologyValidationError,
    GeminiAstrologyProvider,
    build_astrology_provider,
    generate_astrology_reading,
    get_astrology_status,
)

router = APIRouter(
    prefix="/astrology",
    tags=["Astrology"],
    dependencies=[Depends(rate_limit_dependency("api"))],
)


def get_astrology_provider(
    settings: Settings = Depends(get_settings),
) -> GeminiAstrologyProvider:
    try:
        return build_astrology_provider(settings)
    except AstrologyRequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Astrology service is not configured on the server.",
        ) from exc


@router.get("/status", response_model=AstrologyStatusResponse)
async def astrology_status(
    settings: Settings = Depends(get_settings),
) -> AstrologyStatusResponse:
    """Return non-sensitive astrology service readiness status."""
    return AstrologyStatusResponse(**get_astrology_status(settings))


@router.post(
    "/reading",
    response_model=AstrologyReadingResponse,
    dependencies=[Depends(user_rate_limit_dependency("expensive"))],
)
async def astrology_reading(
    payload: AstrologyReadingRequest,
    _auth_user: AuthenticatedUser = Depends(get_current_user),
    provider: GeminiAstrologyProvider = Depends(get_astrology_provider),
) -> AstrologyReadingResponse:
    """Generate a bilingual traditional astrology reflection or educational answer."""
    try:
        result = await generate_astrology_reading(
            provider=provider,
            mode=payload.mode,
            language_preference=payload.language_preference,
            sign=payload.sign,
            partner_sign=payload.partner_sign,
            name=payload.name,
            birth_date=payload.birth_date,
            birth_time=payload.birth_time,
            birth_place=payload.birth_place,
            question=payload.question,
        )
    except AstrologyValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except AstrologyNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Astrology service is not configured on the server.",
        ) from exc
    except AstrologyTimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=str(exc),
        ) from exc
    except AstrologyRequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    return AstrologyReadingResponse(
        mode=result.mode,  # type: ignore[arg-type]
        language_preference=result.language_preference,  # type: ignore[arg-type]
        subject_label=result.subject_label,
        disclaimer=result.disclaimer,
        sections=AstrologySections(
            english=result.sections.get("english"),
            telugu=result.sections.get("telugu"),
            additional=result.sections.get("additional"),
        ),
        plain_text=result.plain_text,
        provider=result.provider,
        model=result.model,
        tokens_used=result.tokens_used,
        latency_ms=result.latency_ms,
    )
