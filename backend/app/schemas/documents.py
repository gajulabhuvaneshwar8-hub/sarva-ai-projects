"""Strict Pydantic schemas for Document Intelligence & RAG endpoints (/api/v1/documents)."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class DocumentStatusConfigResponse(BaseModel):
    ai_configured: bool
    ai_provider: str
    ai_model: str
    embeddings_configured: bool
    embedding_provider: str
    embedding_model: str
    embedding_dimensions: int
    supported_extensions: list[str]
    max_upload_size_mb: int
    chunk_size: int | None
    chunk_overlap: int | None
    top_k: int | None
    min_similarity: float | None
    missing_env_vars: list[str]


class DocumentItemResponse(BaseModel):
    id: UUID
    filename: str
    extension: str
    mime_type: str
    size_bytes: int
    page_count: int | None = None
    chunk_count: int = 0
    status: Literal["pending", "processing", "ready", "failed"]
    status_label: str
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime


class DocumentChunkPreview(BaseModel):
    chunk_index: int
    page_number: int | None = None
    token_count: int | None = None
    content: str


class DocumentDetailResponse(DocumentItemResponse):
    preview_chunks: list[DocumentChunkPreview] = []


class DocumentChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(..., min_length=2, max_length=2000)
    document_ids: list[UUID] | None = Field(default=None, max_length=20)
    language_preference: Literal["both", "en", "te"] = "both"
    top_k: int | None = Field(default=None, ge=1, le=20)


class DocumentCitationResponse(BaseModel):
    index: int
    document_id: str
    document_name: str
    page_number: int | None = None
    chunk_index: int
    similarity: float
    snippet: str
    row_references: list[str] = []
    sheet_name: str | None = None


class ComputedStatResponse(BaseModel):
    column: str
    count: int
    min_value: float
    min_row_number: int
    min_source_index: int
    min_row_detail: str
    max_value: float
    max_row_number: int
    max_source_index: int
    max_row_detail: str
    total_sum: float
    average: float
    median: float | None = None
    std_dev: float | None = None
    scope_note: str
    partial_warning: bool = False
    source_document_id: str | None = None
    source_document_name: str | None = None
    sheet_name: str | None = None
    unique_source_rows: int = 0
    retrieved_row_occurrences: int = 0


class RelationshipStatResponse(BaseModel):
    x_column: str
    y_column: str
    n_observations: int
    skipped_rows: int = 0
    correlation_defined: bool
    pearson_r: float | None = None
    strength_label: str
    slope: float | None = None
    intercept: float | None = None
    r_squared: float | None = None
    regression_equation: str | None = None
    interpretation_en: str
    interpretation_te: str
    causation_note_en: str
    causation_note_te: str
    source_documents: list[str] = []
    source_document_id: str | None = None
    sheet_name: str | None = None
    row_references: list[str] = []
    retrieved_row_occurrences: int = 0
    unique_source_rows: int = 0
    scope_note: str = ""
    partial_warning: bool = False
    multiple_documents_note: str | None = None


class DocumentChatResponse(BaseModel):
    question: str
    detected_language: str
    found_in_documents: bool
    sections: dict[str, str]
    plain_text: str
    citations: list[DocumentCitationResponse]
    provider: str | None = None
    model: str | None = None
    tokens_used: int | None = None
    latency_ms: int
    prompt_injection_flagged: bool = False
    computed_stats: list[ComputedStatResponse] = []
    statistical_insights: list[RelationshipStatResponse] = []
    statistical_error: str | None = None
    multiple_documents_note: str | None = None
