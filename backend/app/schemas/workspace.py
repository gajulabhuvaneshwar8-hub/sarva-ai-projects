"""Pydantic schemas for user-isolated conversations, documents, and saved answers."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class MessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    conversation_id: UUID
    role: Literal["user", "assistant", "system"]
    content: str
    sections_json: dict[str, Any] | None = None
    citations_json: list[dict[str, Any]] | None = None
    model_name: str | None = None
    tokens_used: int | None = None
    created_at: datetime


class ConversationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., min_length=1, max_length=200)
    domain: str = Field(default="general", min_length=1, max_length=50)
    language_preference: Literal["both", "en", "te"] = "both"


class ConversationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    domain: str
    language_preference: Literal["both", "en", "te"]
    is_archived: bool
    created_at: datetime
    updated_at: datetime


class ConversationDetailResponse(ConversationResponse):
    messages: list[MessageResponse] = []


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    filename: str
    mime_type: str
    extension: str
    size_bytes: int
    page_count: int | None = None
    status: Literal["pending", "processing", "ready", "failed"]
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime


class SavedAnswerCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., min_length=1, max_length=200)
    question: str = Field(..., min_length=1, max_length=10000)
    answer_english: str | None = None
    answer_telugu: str | None = None
    additional_info: str | None = None
    domain: str = Field(default="general", min_length=1, max_length=50)
    tags: list[str] | None = Field(default=None, max_length=20)
    message_id: UUID | None = None


class SavedAnswerResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    message_id: UUID | None = None
    title: str
    question: str
    answer_english: str | None = None
    answer_telugu: str | None = None
    additional_info: str | None = None
    domain: str
    tags: list[str] | None = None
    created_at: datetime
