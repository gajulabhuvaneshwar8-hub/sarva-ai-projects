"""Protected, strictly user-isolated CRUD endpoints for Phase 3 tables."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.models.entities import (
    Conversation,
    Message,
    SavedAnswer,
)
from app.schemas.workspace import (
    ConversationCreate,
    ConversationDetailResponse,
    ConversationResponse,
    SavedAnswerCreate,
    SavedAnswerResponse,
)
from app.security.audit import record_audit_event
from app.security.rate_limit import (
    rate_limit_dependency,
    user_rate_limit_dependency,
)
from app.security.supabase_auth import (
    AuthenticatedUser,
    ensure_user_profile,
    get_current_user,
)

router = APIRouter(
    tags=["Workspace"],
    dependencies=[
        Depends(rate_limit_dependency("api")),
        Depends(user_rate_limit_dependency("api")),
    ],
)


# ---------------------------------------------------------------------------
# Conversations (owner-scoped)
# ---------------------------------------------------------------------------


@router.get("/conversations", response_model=list[ConversationResponse])
async def list_conversations(
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ConversationResponse]:
    result = await db.execute(
        select(Conversation)
        .where(Conversation.user_id == auth_user.id)
        .order_by(Conversation.updated_at.desc())
        .limit(100)
    )
    return [ConversationResponse.model_validate(c) for c in result.scalars().all()]


@router.post(
    "/conversations",
    response_model=ConversationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_conversation(
    payload: ConversationCreate,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConversationResponse:
    await ensure_user_profile(db, auth_user)
    conv = Conversation(
        user_id=auth_user.id,
        title=payload.title.strip(),
        domain=payload.domain.strip(),
        language_preference=payload.language_preference,
    )
    db.add(conv)
    await db.commit()
    await db.refresh(conv)
    return ConversationResponse.model_validate(conv)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailResponse)
async def get_conversation(
    conversation_id: UUID,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConversationDetailResponse:
    result = await db.execute(
        select(Conversation)
        .options(selectinload(Conversation.messages))
        .where(
            Conversation.id == conversation_id,
            Conversation.user_id == auth_user.id,
        )
    )
    conv = result.scalar_one_or_none()
    if conv is None:
        # Return 404 whether missing or owned by another user to avoid leaking existence
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found.",
        )
    return ConversationDetailResponse.model_validate(conv)


@router.delete(
    "/conversations/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def delete_conversation(
    conversation_id: UUID,
    request: Request,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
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
    await db.delete(conv)
    await db.commit()
    await record_audit_event(
        db,
        user_id=auth_user.id,
        action="conversation.deleted",
        resource_type="conversation",
        resource_id=str(conversation_id),
        request=request,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# Note: /api/v1/documents endpoints are implemented in app/api/documents.py (Phase 6 RAG).

# ---------------------------------------------------------------------------
# Saved Answers (owner-scoped)
# ---------------------------------------------------------------------------


@router.get("/saved-answers", response_model=list[SavedAnswerResponse])
async def list_saved_answers(
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[SavedAnswerResponse]:
    result = await db.execute(
        select(SavedAnswer)
        .where(SavedAnswer.user_id == auth_user.id)
        .order_by(SavedAnswer.created_at.desc())
        .limit(200)
    )
    return [SavedAnswerResponse.model_validate(s) for s in result.scalars().all()]


@router.post(
    "/saved-answers",
    response_model=SavedAnswerResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_saved_answer(
    payload: SavedAnswerCreate,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SavedAnswerResponse:
    await ensure_user_profile(db, auth_user)
    if payload.message_id is not None:
        # Ensure referenced message belongs to the authenticated user
        msg_result = await db.execute(
            select(Message.id).where(
                Message.id == payload.message_id,
                Message.user_id == auth_user.id,
            )
        )
        if msg_result.scalar_one_or_none() is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Referenced message not found.",
            )

    item = SavedAnswer(
        user_id=auth_user.id,
        message_id=payload.message_id,
        title=payload.title.strip(),
        question=payload.question.strip(),
        answer_english=payload.answer_english,
        answer_telugu=payload.answer_telugu,
        additional_info=payload.additional_info,
        domain=payload.domain.strip(),
        tags=payload.tags,
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return SavedAnswerResponse.model_validate(item)


@router.delete(
    "/saved-answers/{saved_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def delete_saved_answer(
    saved_id: UUID,
    request: Request,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    result = await db.execute(
        select(SavedAnswer).where(
            SavedAnswer.id == saved_id,
            SavedAnswer.user_id == auth_user.id,
        )
    )
    item = result.scalar_one_or_none()
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Saved answer not found.",
        )
    await db.delete(item)
    await db.commit()
    await record_audit_event(
        db,
        user_id=auth_user.id,
        action="saved_answer.deleted",
        resource_type="saved_answer",
        resource_id=str(saved_id),
        request=request,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
