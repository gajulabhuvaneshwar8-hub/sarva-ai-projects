"""Pydantic schemas for SarvaAI Astrology endpoints (/api/v1/astrology)."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

AstrologyMode = Literal["daily_horoscope", "birth_chart", "compatibility", "ask"]
AstrologyLanguage = Literal["both", "en", "te"]


class ZodiacSignInfo(BaseModel):
    id: str
    english: str
    vedic: str
    telugu: str


class AstrologyStatusResponse(BaseModel):
    configured: bool
    provider: str
    model: str
    supported_modes: list[str]
    zodiac_signs: list[ZodiacSignInfo]
    missing_env_vars: list[str]


class AstrologyReadingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: AstrologyMode
    language_preference: AstrologyLanguage = "both"
    sign: str | None = Field(default=None, max_length=24)
    partner_sign: str | None = Field(default=None, max_length=24)
    name: str | None = Field(default=None, max_length=80)
    birth_date: str | None = Field(default=None, max_length=16)
    birth_time: str | None = Field(default=None, max_length=8)
    birth_place: str | None = Field(default=None, max_length=120)
    question: str | None = Field(default=None, max_length=1000)


class AstrologySections(BaseModel):
    english: str | None = None
    telugu: str | None = None
    additional: str | None = None


class AstrologyReadingResponse(BaseModel):
    mode: AstrologyMode
    language_preference: AstrologyLanguage
    subject_label: str
    disclaimer: str
    sections: AstrologySections
    plain_text: str
    provider: str
    model: str
    tokens_used: int | None = None
    latency_ms: int
