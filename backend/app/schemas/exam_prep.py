"""Pydantic schemas for AI Exam Preparation endpoints (/api/v1/exam-prep)."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

ExamQuestionType = Literal[
    "important", "2_mark", "5_mark", "10_mark", "mcq", "viva", "revision_notes"
]
ExamDegree = Literal["BTech", "MBA", "Other"]
ExamBranch = Literal["CSE", "IT", "ECE", "EEE", "Mechanical", "Civil", "Other"]
ExamType = Literal[
    "Internal", "Mid Examination", "Semester Examination", "General Practice"
]


class ExamPrepStatusResponse(BaseModel):
    ai_configured: bool
    ai_provider: str
    ai_model: str
    embeddings_configured: bool
    telugu_pdf_font_available: bool
    supported_extensions: list[str]
    max_upload_size_mb: int
    missing_env_vars: list[str]


class ExamTopicItem(BaseModel):
    id: UUID | None = None
    unit_number: int = Field(..., ge=1, le=50)
    unit_title: str = Field(..., min_length=1, max_length=200)
    topic_name: str = Field(..., min_length=1, max_length=200)
    page_start: int | None = None
    page_end: int | None = None
    importance_hint: str = "Medium Priority"
    is_user_edited: bool = False


class ExamTopicsUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topics: list[ExamTopicItem] = Field(..., min_length=1, max_length=120)


class ExamMaterialResponse(BaseModel):
    id: UUID
    document_id: UUID
    title: str
    degree: str
    branch: str | None = None
    semester: str | None = None
    subject_name: str | None = None
    subject_code: str | None = None
    exam_type: str
    page_count: int | None = None
    status: str
    error_message: str | None = None
    analysis_summary: str | None = None
    detected_topics: list[str] = []
    outline: list[dict[str, Any]] = []
    definitions: list[dict[str, Any]] = []
    formulas: list[dict[str, Any]] = []
    examples: list[dict[str, Any]] = []
    tables_diagrams: list[dict[str, Any]] = []
    indexed_chunks: int = 0
    created_at: datetime
    updated_at: datetime


class ExamMaterialDetailResponse(ExamMaterialResponse):
    topics: list[ExamTopicItem] = []


class GenerateQuestionsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    material_id: UUID
    question_type: ExamQuestionType = "important"
    count: int = Field(default=5, ge=1, le=12)
    unit_number: int | None = Field(default=None, ge=1, le=50)
    unit_title: str | None = Field(default=None, max_length=200)
    topics: list[str] | None = Field(default=None, max_length=12)
    language_preference: Literal["both", "en", "te"] = "both"
    exam_type: ExamType = "Semester Examination"


class ExamQuestionResponse(BaseModel):
    id: UUID
    bank_id: UUID
    material_id: UUID
    question_type: str
    unit_number: int | None = None
    topic_name: str | None = None
    question_text: str
    answer_english: str | None = None
    answer_telugu: str | None = None
    additional_info: str | None = None
    options: list[str] | None = None
    correct_option: str | None = None
    explanation_english: str | None = None
    explanation_telugu: str | None = None
    difficulty: str
    priority: str
    marks: int
    source_document_name: str | None = None
    source_page_number: int | None = None
    source_section: str | None = None
    is_completed: bool = False
    is_bookmarked: bool = False


class ExamQuestionBankSummaryResponse(BaseModel):
    id: UUID
    material_id: UUID
    title: str
    unit_number: int | None = None
    unit_title: str | None = None
    question_type: str
    language_preference: str
    exam_type: str
    model_name: str | None = None
    question_count: int = 0
    created_at: datetime


class ExamQuestionBankDetailResponse(ExamQuestionBankSummaryResponse):
    disclaimer: str
    insufficient_evidence: bool = False
    questions: list[ExamQuestionResponse] = []


class QuestionCompleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_completed: bool


class BookmarkCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_id: UUID
    note: str | None = Field(default=None, max_length=300)


class BookmarkItemResponse(BaseModel):
    id: UUID
    question_id: UUID
    note: str | None = None
    created_at: datetime
    question: ExamQuestionResponse


class MockTestGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    material_id: UUID
    title: str | None = Field(default=None, max_length=200)
    unit_number: int | None = Field(default=None, ge=1, le=50)
    difficulty: Literal["Easy", "Medium", "Hard"] = "Medium"
    question_count: int = Field(default=5, ge=1, le=15)
    question_types: list[Literal["mcq", "2_mark", "5_mark", "10_mark", "viva"]] = Field(
        default_factory=lambda: ["mcq", "2_mark"],
        min_length=1,
    )
    language_preference: Literal["both", "en", "te"] = "both"


class MockTestResponse(BaseModel):
    id: UUID
    material_id: UUID
    title: str
    difficulty: str
    total_marks: int
    question_count: int
    question_types: list[str]
    questions: list[dict[str, Any]]
    language_preference: str
    created_at: datetime


class MockTestSubmitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answers: dict[str, str]


class MockTestAttemptResponse(BaseModel):
    id: UUID
    test_id: UUID
    objective_score: float
    descriptive_score: float
    total_score: float
    max_score: float
    percentage: float
    weak_topics: list[str]
    evaluations: list[dict[str, Any]]
    disclaimer: str
    submitted_at: datetime


class ProgressUnitItem(BaseModel):
    material_id: UUID
    material_title: str
    unit_number: int
    questions_total: int
    questions_completed: int
    completion_percent: float
    attempts_count: int
    best_score_percent: float | None = None
    last_studied_at: datetime | None = None


class ExamProgressSummaryResponse(BaseModel):
    total_materials: int
    total_question_banks: int
    total_questions: int
    completed_questions: int
    bookmarked_questions: int
    total_mock_attempts: int
    average_score_percent: float | None = None
    units: list[ProgressUnitItem] = []
