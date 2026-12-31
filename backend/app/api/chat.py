"""Protected AI chat and SSE streaming endpoints (/api/v1/chat)."""

from collections.abc import AsyncIterator
from datetime import datetime, timezone
import json
import logging
import time
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.database import get_db
from app.models.entities import Conversation, Message
from app.schemas.chat import ChatRequest, ChatResponse, ChatStatusResponse
from app.schemas.workspace import MessageResponse
from app.security.rate_limit import (
    rate_limit_dependency,
    user_rate_limit_dependency,
)
from app.security.supabase_auth import (
    AuthenticatedUser,
    ensure_user_profile,
    get_current_user,
)
from app.services.ai.language_service import (
    format_sections_as_plain_text,
    parse_structured_sections,
)
from app.services.ai.orchestrator import AIOrchestrator
from app.services.ai.providers import (
    ChatTurn,
    ProviderNotConfiguredError,
    ProviderRequestError,
    ProviderTimeoutError,
    build_llm_provider,
    get_ai_status,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["AI Chat"])


def _make_title(text: str) -> str:
    compact = " ".join(text.strip().split())
    return compact[:60] + ("…" if len(compact) > 60 else "")


def get_ai_orchestrator(settings: Settings = Depends(get_settings)) -> AIOrchestrator:
    """FastAPI dependency constructing the configured AI orchestrator."""
    try:
        provider = build_llm_provider(settings)
    except ProviderNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return AIOrchestrator(provider)


async def _load_or_create_conversation(
    db: AsyncSession,
    auth_user: AuthenticatedUser,
    conversation_id: UUID | None,
    first_message: str,
    language_preference: str,
    domain: str,
) -> tuple[Conversation, list[ChatTurn]]:
    await ensure_user_profile(db, auth_user)
    if conversation_id is not None:
        result = await db.execute(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.user_id == auth_user.id,
            )
        )
        conv = result.scalar_one_or_none()
        if conv is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Conversation not found.",
            )
        msg_result = await db.execute(
            select(Message)
            .where(
                Message.conversation_id == conv.id,
                Message.user_id == auth_user.id,
                Message.role.in_(["user", "assistant"]),
            )
            .order_by(Message.created_at.asc())
            .limit(24)
        )
        history = [
            ChatTurn(role=m.role, content=m.content)  # type: ignore[arg-type]
            for m in msg_result.scalars().all()
        ]
        conv.language_preference = language_preference
        return conv, history

    conv = Conversation(
        user_id=auth_user.id,
        title=_make_title(first_message),
        domain=domain,
        language_preference=language_preference,
    )
    db.add(conv)
    await db.commit()
    await db.refresh(conv)
    return conv, []


@router.get(
    "/status",
    response_model=ChatStatusResponse,
    summary="Non-sensitive AI provider configuration status",
    dependencies=[Depends(rate_limit_dependency("api"))],
)
async def chat_status(settings: Settings = Depends(get_settings)) -> ChatStatusResponse:
    """Return active AI provider metadata and missing env var names without secrets."""
    data = get_ai_status(settings)
    if settings.is_production:
        data = {**data, "missing_env_vars": []}
    return ChatStatusResponse(**data)


@router.post(
    "",
    response_model=ChatResponse,
    summary="Send a chat message and receive a structured bilingual AI response",
    dependencies=[
        Depends(rate_limit_dependency("api")),
        Depends(user_rate_limit_dependency("expensive")),
    ],
)
async def send_chat(
    payload: ChatRequest,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    orchestrator: AIOrchestrator = Depends(get_ai_orchestrator),
) -> ChatResponse:
    prompt = payload.message.strip()
    if not prompt:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Message cannot be empty.",
        )

    # Fail closed before writing anything if LLM provider key is missing
    try:
        orchestrator.ensure_ready()
    except ProviderNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    domain_hint = (payload.domain or "general").strip().lower()[:50]
    conv, history = await _load_or_create_conversation(
        db,
        auth_user,
        payload.conversation_id,
        prompt,
        payload.language_preference,
        domain_hint,
    )

    try:
        answer = await orchestrator.answer(
            message=prompt,
            history=history,
            language_preference=payload.language_preference,
            explicit_domain=payload.domain,
        )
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

    user_msg = Message(
        conversation_id=conv.id,
        user_id=auth_user.id,
        role="user",
        content=prompt,
    )
    assistant_msg = Message(
        conversation_id=conv.id,
        user_id=auth_user.id,
        role="assistant",
        content=answer.plain_text,
        sections_json=answer.sections,
        model_name=answer.model,
        tokens_used=answer.tokens_used,
    )
    conv.domain = answer.detected_domain
    conv.updated_at = datetime.now(timezone.utc)
    db.add(user_msg)
    db.add(assistant_msg)
    await db.commit()
    await db.refresh(user_msg)
    await db.refresh(assistant_msg)

    return ChatResponse(
        conversation_id=conv.id,
        conversation_title=conv.title,
        user_message=MessageResponse.model_validate(user_msg),
        assistant_message=MessageResponse.model_validate(assistant_msg),
        detected_language=answer.detected_language,
        detected_domain=answer.detected_domain,
        provider=answer.provider,
        model=answer.model,
        latency_ms=answer.latency_ms,
    )


def _sse_event(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post(
    "/stream",
    summary="Stream a bilingual AI chat response over Server-Sent Events (SSE)",
    dependencies=[
        Depends(rate_limit_dependency("api")),
        Depends(user_rate_limit_dependency("expensive")),
    ],
)
async def stream_chat(
    payload: ChatRequest,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    orchestrator: AIOrchestrator = Depends(get_ai_orchestrator),
) -> StreamingResponse:
    prompt = payload.message.strip()
    if not prompt:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Message cannot be empty.",
        )

    try:
        orchestrator.ensure_ready()
    except ProviderNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    domain_hint = (payload.domain or "general").strip().lower()[:50]
    conv, history = await _load_or_create_conversation(
        db,
        auth_user,
        payload.conversation_id,
        prompt,
        payload.language_preference,
        domain_hint,
    )

    user_msg = Message(
        conversation_id=conv.id,
        user_id=auth_user.id,
        role="user",
        content=prompt,
    )
    db.add(user_msg)
    await db.commit()
    await db.refresh(user_msg)

    detected_lang, detected_domain, stream_iter = orchestrator.prepare_stream(
        message=prompt,
        history=history,
        language_preference=payload.language_preference,
        explicit_domain=payload.domain,
    )

    async def event_generator() -> AsyncIterator[str]:
        start = time.perf_counter()
        chunks: list[str] = []
        yield _sse_event(
            "start",
            {
                "conversation_id": str(conv.id),
                "conversation_title": conv.title,
                "detected_language": detected_lang,
                "detected_domain": detected_domain,
                "user_message": MessageResponse.model_validate(user_msg).model_dump(mode="json"),
            },
        )
        try:
            async for delta in stream_iter:
                chunks.append(delta)
                yield _sse_event("delta", {"text": delta})
        except ProviderTimeoutError as exc:
            yield _sse_event("error", {"code": "timeout", "message": str(exc)})
            return
        except (ProviderRequestError, ProviderNotConfiguredError) as exc:
            yield _sse_event("error", {"code": "provider_error", "message": str(exc)})
            return
        except Exception:
            logger.exception("Unexpected error during chat streaming")
            yield _sse_event(
                "error",
                {"code": "stream_error", "message": "An unexpected streaming error occurred."},
            )
            return

        full_text = "".join(chunks).strip()
        if not full_text:
            yield _sse_event(
                "error",
                {"code": "empty_response", "message": "AI provider returned an empty response."},
            )
            return

        sections = parse_structured_sections(full_text, payload.language_preference)
        plain = format_sections_as_plain_text(sections, fallback=full_text)
        latency_ms = int((time.perf_counter() - start) * 1000)

        assistant_msg = Message(
            conversation_id=conv.id,
            user_id=auth_user.id,
            role="assistant",
            content=plain,
            sections_json=sections,
            model_name=orchestrator._provider.model_name,
        )
        conv.domain = detected_domain
        conv.updated_at = datetime.now(timezone.utc)
        db.add(assistant_msg)
        await db.commit()
        await db.refresh(assistant_msg)

        yield _sse_event(
            "done",
            {
                "conversation_id": str(conv.id),
                "assistant_message": MessageResponse.model_validate(assistant_msg).model_dump(
                    mode="json"
                ),
                "provider": orchestrator._provider.provider_name,
                "model": orchestrator._provider.model_name,
                "latency_ms": latency_ms,
            },
        )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
