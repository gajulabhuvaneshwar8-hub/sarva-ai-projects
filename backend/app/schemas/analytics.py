"""Pydantic schemas for Phase 10 Data Analysis endpoints."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class AnalyticsStatusResponse(BaseModel):
    supported_extensions: list[str]
    max_upload_size_mb: int
    max_rows: int
    max_columns: int
    ai_configured: bool


class DatasetItemResponse(BaseModel):
    id: UUID
    filename: str
    extension: str
    size_bytes: int
    status: str
    created_at: datetime


class DatasetAnalysisResponse(BaseModel):
    dataset: DatasetItemResponse
    row_count: int
    column_count: int
    preview: list[dict[str, Any]]
    columns: list[dict[str, Any]]
    descriptive_stats: list[dict[str, Any]]
    missing_values: dict[str, Any]
    duplicates: dict[str, Any]
    correlations: dict[str, Any]
    categorical_distributions: list[dict[str, Any]]


class ChartDataRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chart_type: Literal["bar", "line", "pie", "histogram", "scatter", "heatmap"]
    x_column: str | None = Field(default=None, max_length=200)
    y_column: str | None = Field(default=None, max_length=200)
    aggregation: Literal["mean", "sum", "median"] = "mean"
    bins: int = Field(default=10, ge=3, le=40)


class ChartDataResponse(BaseModel):
    chart_type: str
    x_column: str | None = None
    y_column: str | None = None
    series: list[dict[str, Any]]
    heatmap: dict[str, Any] | None = None


class DatasetInsightsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str | None = Field(default=None, max_length=1000)
    language: Literal["both", "en", "te"] = "both"


class DatasetInsightsResponse(BaseModel):
    dataset_id: UUID
    ai_available: bool
    note: str | None = None
    sections: dict[str, str]
    model_name: str | None = None
