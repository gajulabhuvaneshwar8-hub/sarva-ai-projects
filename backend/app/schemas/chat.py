"""Pydantic schemas for Stage A AI chat and streaming endpoints."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.workspace import MessageResponse


class ChatRequest(BaseModel):
    """User chat prompt payload (never accepts user_id or system prompt overrides)."""

    model_config = ConfigDict(extra="forbid")

    message: str = Field(..., min_length=1, max_length=10000)
    conversation_id: UUID | None = None
    language_preference: Literal["both", "en", "te"] = "both"
    domain: str | None = Field(default=None, max_length=50)


class ChatStatusResponse(BaseModel):
    """Non-sensitive AI provider configuration status."""

    configured: bool
    provider: str
    model: str
    available_providers: dict[str, bool]
    missing_env_vars: list[str]


class ChatResponse(BaseModel):
    """Structured response from POST /api/v1/chat."""

    conversation_id: UUID
    conversation_title: str
    user_message: MessageResponse
    assistant_message: MessageResponse
    detected_language: str
    detected_domain: str
    provider: str
    model: str
    latency_ms: int
