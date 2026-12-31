"""Protected Study Assistant API endpoints (/api/v1/study)."""

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.chat import get_ai_orchestrator
from app.config import Settings, get_settings
from app.schemas.study import (
    StudyGenerateRequest,
    StudyGenerateResponse,
    StudyStatusResponse,
)
from app.security.rate_limit import (
    rate_limit_dependency,
    user_rate_limit_dependency,
)
from app.security.supabase_auth import AuthenticatedUser, get_current_user
from app.services.ai.orchestrator import AIOrchestrator
from app.services.ai.providers import (
    ProviderNotConfiguredError,
    ProviderRequestError,
    ProviderTimeoutError,
    get_ai_status,
)
from app.services.study.service import (
    BTECH_FORMATS,
    MBA_FORMATS,
    generate_study_answer,
)

router = APIRouter(
    prefix="/study",
    tags=["Study Assistant"],
    dependencies=[Depends(rate_limit_dependency("api"))],
)


@router.get("/status", response_model=StudyStatusResponse)
async def study_status(settings: Settings = Depends(get_settings)) -> StudyStatusResponse:
    """Return non-sensitive AI readiness status and supported study formats."""
    ai = get_ai_status(settings)
    return StudyStatusResponse(
        configured=ai["configured"],
        provider=ai["provider"],
        model=ai["model"],
        missing_env_vars=[] if settings.is_production else ai["missing_env_vars"],
        btech_formats=BTECH_FORMATS,
        mba_formats=MBA_FORMATS,
    )


@router.post(
    "/generate",
    response_model=StudyGenerateResponse,
    dependencies=[Depends(user_rate_limit_dependency("expensive"))],
)
async def study_generate(
    payload: StudyGenerateRequest,
    _auth_user: AuthenticatedUser = Depends(get_current_user),
    orchestrator: AIOrchestrator = Depends(get_ai_orchestrator),
) -> StudyGenerateResponse:
    """Generate a structured BTech or MBA study answer via the AI orchestrator."""
    try:
        orchestrator.ensure_ready()
    except ProviderNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    try:
        answer = await generate_study_answer(
            orchestrator=orchestrator,
            track=payload.track,
            output_format=payload.output_format,
            topic=payload.topic,
            subject=payload.subject,
            semester_or_year=payload.semester_or_year,
            language_preference=payload.language_preference,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except ProviderNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except ProviderTimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=str(exc),
        ) from exc
    except ProviderRequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    return StudyGenerateResponse(
        track=answer.track,  # type: ignore[arg-type]
        output_format=answer.output_format,
        topic=answer.topic,
        subject=answer.subject,
        semester_or_year=answer.semester_or_year,
        language_preference=answer.language_preference,  # type: ignore[arg-type]
        detected_language=answer.detected_language,
        sections=answer.sections,
        plain_text=answer.plain_text,
        provider=answer.provider,
        model=answer.model,
        tokens_used=answer.tokens_used,
        latency_ms=answer.latency_ms,
    )
