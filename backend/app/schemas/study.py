"""Pydantic schemas for the Phase 7 Study Assistant endpoints (/api/v1/study)."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StudyStatusResponse(BaseModel):
    configured: bool
    provider: str
    model: str
    missing_env_vars: list[str]
    btech_formats: list[str]
    mba_formats: list[str]


class StudyGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    track: Literal["btech", "mba"] = "btech"
    output_format: str = Field(..., min_length=2, max_length=60)
    topic: str = Field(..., min_length=3, max_length=4000)
    subject: str | None = Field(default=None, max_length=150)
    semester_or_year: str | None = Field(default=None, max_length=80)
    language_preference: Literal["both", "en", "te"] = "both"


class StudyGenerateResponse(BaseModel):
    track: Literal["btech", "mba"]
    output_format: str
    topic: str
    subject: str | None = None
    semester_or_year: str | None = None
    language_preference: Literal["both", "en", "te"]
    detected_language: str
    sections: dict[str, str]
    plain_text: str
    provider: str
    model: str
    tokens_used: int | None = None
    latency_ms: int
