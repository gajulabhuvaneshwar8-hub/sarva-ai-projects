"""Pydantic schemas for Stage D Code Sandbox endpoints."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class SandboxLimits(BaseModel):
    max_code_bytes: int
    timeout_seconds: int
    max_memory_mb: int
    max_output_bytes: int


class CodeStatusResponse(BaseModel):
    configured: bool
    supported_languages: list[str]
    limits: SandboxLimits
    missing_env_vars: list[str]


class CodeValidateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    language: str = Field(..., min_length=1, max_length=20)
    code: str = Field(..., min_length=1, max_length=65536)


class CodeValidateResponse(BaseModel):
    valid: bool
    language: str
    error_message: str | None = None
    error_line: int | None = None
    error_column: int | None = None


class CodeExecuteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    language: str = Field(..., min_length=1, max_length=20)
    code: str = Field(..., min_length=1, max_length=65536)
    timeout_seconds: int | None = Field(default=None, ge=1, le=60)


class CodeExecuteResponse(BaseModel):
    execution_id: str
    status: str
    stdout: str
    stderr: str
    exit_code: int | None = None
    execution_time_ms: int
    language: str
    truncated: bool = False


class CodeConvertRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_language: str = Field(..., min_length=1, max_length=20)
    target_language: str = Field(..., min_length=1, max_length=20)
    code: str = Field(..., max_length=65536)
    language_preference: Literal["en", "te"] = "en"


class CodeConvertResponse(BaseModel):
    source_language: str
    target_language: str
    converted_code: str
    notes: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
