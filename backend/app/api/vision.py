"""Protected Vision Analysis API endpoints (/api/v1/vision)."""

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status

from app.config import Settings, get_settings
from app.schemas.vision import VisionAnalyzeResponse, VisionSections, VisionStatusResponse
from app.security.rate_limit import (
    rate_limit_dependency,
    user_rate_limit_dependency,
)
from app.security.supabase_auth import AuthenticatedUser, get_current_user
from app.services.vision.service import (
    ALLOWED_VISION_LANGUAGES,
    VISION_MODES,
    GeminiVisionProvider,
    VisionNotConfiguredError,
    VisionPayloadTooLargeError,
    VisionRequestError,
    VisionTimeoutError,
    VisionValidationError,
    analyze_image,
    build_vision_provider,
    get_vision_status,
    resolve_max_image_bytes,
    validate_vision_upload,
)

router = APIRouter(
    prefix="/vision",
    tags=["Vision"],
    dependencies=[Depends(rate_limit_dependency("api"))],
)


def get_vision_provider(
    settings: Settings = Depends(get_settings),
) -> GeminiVisionProvider:
    try:
        return build_vision_provider(settings)
    except VisionRequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Vision service is not configured on the server.",
        ) from exc


@router.get("/status", response_model=VisionStatusResponse)
async def vision_status(settings: Settings = Depends(get_settings)) -> VisionStatusResponse:
    """Return non-sensitive vision service readiness status."""
    return VisionStatusResponse(**get_vision_status(settings))


@router.post(
    "/analyze",
    response_model=VisionAnalyzeResponse,
    dependencies=[Depends(user_rate_limit_dependency("expensive"))],
)
async def vision_analyze(
    file: UploadFile = File(...),
    mode: str = Form("describe"),
    language_preference: str = Form("both"),
    prompt: str = Form(""),
    _auth_user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    provider: GeminiVisionProvider = Depends(get_vision_provider),
) -> VisionAnalyzeResponse:
    """Analyze an uploaded image in memory using the configured Gemini vision model."""
    clean_mode = (mode or "describe").strip().lower()
    if clean_mode not in VISION_MODES:
        allowed = ", ".join(VISION_MODES.keys())
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unsupported vision mode '{clean_mode}'. Allowed modes: {allowed}.",
        )

    clean_lang = (language_preference or "both").strip().lower()
    if clean_lang not in ALLOWED_VISION_LANGUAGES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Unsupported language preference. Allowed values: both, en, te.",
        )

    max_bytes = resolve_max_image_bytes(settings)
    # Bounded read prevents oversized uploads from consuming unbounded memory.
    data = await file.read(max_bytes + 1)

    try:
        validated = validate_vision_upload(
            filename=file.filename,
            content_type=file.content_type,
            data=data,
            max_bytes=max_bytes,
        )
    except VisionPayloadTooLargeError as exc:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=str(exc),
        ) from exc
    except VisionValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    if not provider.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Vision service is not configured on the server.",
        )

    try:
        result = await analyze_image(
            provider=provider,
            image=validated,
            mode=clean_mode,
            language_preference=clean_lang,
            user_prompt=prompt,
        )
    except VisionValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except VisionNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Vision service is not configured on the server.",
        ) from exc
    except VisionTimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=str(exc),
        ) from exc
    except VisionRequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    return VisionAnalyzeResponse(
        mode=result.mode,  # type: ignore[arg-type]
        language_preference=result.language_preference,  # type: ignore[arg-type]
        mime_type=result.mime_type,
        size_bytes=result.size_bytes,
        prompt=result.prompt,
        sections=VisionSections(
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
