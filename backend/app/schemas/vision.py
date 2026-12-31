"""Pydantic schemas for SarvaAI Vision endpoints (/api/v1/vision)."""

from typing import Literal

from pydantic import BaseModel

VisionMode = Literal["describe", "ocr", "study_notes", "analyze"]
VisionLanguage = Literal["both", "en", "te"]


class VisionStatusResponse(BaseModel):
    configured: bool
    provider: str
    model: str
    supported_extensions: list[str]
    supported_modes: list[str]
    max_image_size_mb: int
    missing_env_vars: list[str]


class VisionSections(BaseModel):
    english: str | None = None
    telugu: str | None = None
    additional: str | None = None


class VisionAnalyzeResponse(BaseModel):
    mode: VisionMode
    language_preference: VisionLanguage
    mime_type: str
    size_bytes: int
    prompt: str
    sections: VisionSections
    plain_text: str
    provider: str
    model: str
    tokens_used: int | None = None
    latency_ms: int
