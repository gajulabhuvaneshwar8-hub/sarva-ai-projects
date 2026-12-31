"""Protected Voice Transcription & Response API endpoints (/api/v1/voice)."""

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status

from app.config import Settings, get_settings
from app.schemas.voice import VoiceProcessResponse, VoiceSections, VoiceStatusResponse
from app.security.rate_limit import (
    rate_limit_dependency,
    user_rate_limit_dependency,
)
from app.security.supabase_auth import AuthenticatedUser, get_current_user
from app.services.voice.service import (
    ALLOWED_VOICE_LANGUAGES,
    VOICE_MODES,
    GeminiVoiceProvider,
    VoiceNotConfiguredError,
    VoicePayloadTooLargeError,
    VoiceRequestError,
    VoiceTimeoutError,
    VoiceValidationError,
    build_voice_provider,
    get_voice_status,
    process_voice_audio,
    resolve_max_audio_bytes,
    validate_voice_upload,
)

router = APIRouter(
    prefix="/voice",
    tags=["Voice"],
    dependencies=[Depends(rate_limit_dependency("api"))],
)


def get_voice_provider(
    settings: Settings = Depends(get_settings),
) -> GeminiVoiceProvider:
    try:
        return build_voice_provider(settings)
    except VoiceRequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Voice service is not configured on the server.",
        ) from exc


@router.get("/status", response_model=VoiceStatusResponse)
async def voice_status(settings: Settings = Depends(get_settings)) -> VoiceStatusResponse:
    """Return non-sensitive voice service readiness status."""
    return VoiceStatusResponse(**get_voice_status(settings))


@router.post(
    "/transcribe-and-respond",
    response_model=VoiceProcessResponse,
    dependencies=[Depends(user_rate_limit_dependency("expensive"))],
)
async def voice_transcribe_and_respond(
    file: UploadFile = File(...),
    mode: str = Form("respond"),
    language_preference: str = Form("both"),
    prompt: str = Form(""),
    _auth_user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    provider: GeminiVoiceProvider = Depends(get_voice_provider),
) -> VoiceProcessResponse:
    """Transcribe and respond to uploaded audio in memory via the Gemini API."""
    clean_mode = (mode or "respond").strip().lower()
    if clean_mode not in VOICE_MODES:
        allowed = ", ".join(VOICE_MODES.keys())
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unsupported voice mode '{clean_mode}'. Allowed modes: {allowed}.",
        )

    clean_lang = (language_preference or "both").strip().lower()
    if clean_lang not in ALLOWED_VOICE_LANGUAGES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Unsupported language preference. Allowed values: both, en, te.",
        )

    max_bytes = resolve_max_audio_bytes(settings)
    # Bounded read prevents oversized uploads from consuming unbounded memory.
    data = await file.read(max_bytes + 1)

    try:
        validated = validate_voice_upload(
            filename=file.filename,
            content_type=file.content_type,
            data=data,
            max_bytes=max_bytes,
        )
    except VoicePayloadTooLargeError as exc:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=str(exc),
        ) from exc
    except VoiceValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    if not provider.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Voice service is not configured on the server.",
        )

    try:
        result = await process_voice_audio(
            provider=provider,
            audio=validated,
            mode=clean_mode,
            language_preference=clean_lang,
            user_prompt=prompt,
        )
    except VoiceValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except VoiceNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Voice service is not configured on the server.",
        ) from exc
    except VoiceTimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=str(exc),
        ) from exc
    except VoiceRequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    return VoiceProcessResponse(
        mode=result.mode,  # type: ignore[arg-type]
        language_preference=result.language_preference,  # type: ignore[arg-type]
        mime_type=result.mime_type,
        size_bytes=result.size_bytes,
        transcript=result.transcript,
        sections=VoiceSections(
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
