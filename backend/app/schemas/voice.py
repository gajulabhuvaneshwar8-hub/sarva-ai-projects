"""Pydantic schemas for SarvaAI Voice endpoints (/api/v1/voice)."""

from typing import Literal

from pydantic import BaseModel

VoiceMode = Literal["respond", "transcribe"]
VoiceLanguage = Literal["both", "en", "te"]


class VoiceStatusResponse(BaseModel):
    configured: bool
    provider: str
    model: str
    supported_extensions: list[str]
    supported_modes: list[str]
    max_audio_size_mb: int
    missing_env_vars: list[str]


class VoiceSections(BaseModel):
    english: str | None = None
    telugu: str | None = None
    additional: str | None = None


class VoiceProcessResponse(BaseModel):
    mode: VoiceMode
    language_preference: VoiceLanguage
    mime_type: str
    size_bytes: int
    transcript: str
    sections: VoiceSections
    plain_text: str
    provider: str
    model: str
    tokens_used: int | None = None
    latency_ms: int
