"""Pydantic schemas for authentication and user profile endpoints."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class AuthStatusResponse(BaseModel):
    """Non-sensitive Supabase authentication configuration status."""

    supabase_auth_configured: bool
    jwt_secret_configured: bool
    jwks_configured: bool
    audience: str


class UserProfileResponse(BaseModel):
    """Authenticated user's application profile."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str | None = None
    full_name: str | None = None
    preferred_language: Literal["both", "en", "te"]
    theme_mode: Literal["light", "dark", "system"]
    avatar_url: str | None = None
    created_at: datetime
    updated_at: datetime


class UserProfileUpdate(BaseModel):
    """Allowed user-editable profile fields (never accepts user_id or role)."""

    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    preferred_language: Literal["both", "en", "te"] | None = None
    theme_mode: Literal["light", "dark", "system"] | None = None
