"""SQLAlchemy ORM models for the AI Exam Preparation Assistant (BTech first, MBA-extensible)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class ExamMaterial(Base):
    """Structured exam-prep analysis linked to an existing UploadedDocument."""

    __tablename__ = "exam_materials"
    __table_args__ = (
        Index("ix_exam_materials_user_created", "user_id", "created_at"),
        Index("ix_exam_materials_document_id", "document_id"),
        CheckConstraint(
            "status IN ('pending', 'analyzing', 'ready', 'failed')",
            name="ck_exam_materials_status",
        ),
        CheckConstraint(
            "degree IN ('BTech', 'MBA', 'Other')",
            name="ck_exam_materials_degree",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("user_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("uploaded_documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    degree: Mapped[str] = mapped_column(String(20), default="BTech", server_default="BTech")
    branch: Mapped[str | None] = mapped_column(String(60), nullable=True)
    semester: Mapped[str | None] = mapped_column(String(40), nullable=True)
    subject_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    subject_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    exam_type: Mapped[str] = mapped_column(
        String(40), default="Semester Examination", server_default="Semester Examination"
    )
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    analysis_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    outline_json: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    definitions_json: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    formulas_json: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    examples_json: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    detected_topics_json: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    tables_diagrams_json: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    topics: Mapped[list["ExamTopic"]] = relationship(
        back_populates="material", cascade="all, delete-orphan"
    )
    question_banks: Mapped[list["ExamQuestionBank"]] = relationship(
        back_populates="material", cascade="all, delete-orphan"
    )


class ExamTopic(Base):
    """Detected or user-edited unit/chapter and topic entries for an ExamMaterial."""

    __tablename__ = "exam_topics"
    __table_args__ = (
        Index("ix_exam_topics_material_unit", "material_id", "unit_number"),
        Index("ix_exam_topics_user_id", "user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    material_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("exam_materials.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("user_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    unit_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    unit_title: Mapped[str] = mapped_column(String(200), nullable=False)
    topic_name: Mapped[str] = mapped_column(String(200), nullable=False)
    page_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    importance_hint: Mapped[str] = mapped_column(
        String(30), default="Medium Priority", server_default="Medium Priority"
    )
    is_user_edited: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    material: Mapped["ExamMaterial"] = relationship(back_populates="topics")


class ExamQuestionBank(Base):
    """Generated question bank scoped to a material, optional unit, and format."""

    __tablename__ = "exam_question_banks"
    __table_args__ = (
        Index("ix_exam_qbanks_user_created", "user_id", "created_at"),
        Index("ix_exam_qbanks_material", "material_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    material_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("exam_materials.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("user_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(220), nullable=False)
    unit_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    unit_title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    question_type: Mapped[str] = mapped_column(String(40), nullable=False)
    language_preference: Mapped[str] = mapped_column(
        String(10), default="both", server_default="both"
    )
    exam_type: Mapped[str] = mapped_column(
        String(40), default="Semester Examination", server_default="Semester Examination"
    )
    model_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    material: Mapped["ExamMaterial"] = relationship(back_populates="question_banks")
    questions: Mapped[list["ExamQuestion"]] = relationship(
        back_populates="bank", cascade="all, delete-orphan"
    )


class ExamQuestion(Base):
    """Individual grounded exam question & answer with citation & priority."""

    __tablename__ = "exam_questions"
    __table_args__ = (
        Index("ix_exam_questions_bank_id", "bank_id"),
        Index("ix_exam_questions_user_material", "user_id", "material_id"),
        CheckConstraint(
            "question_type IN ('important', '2_mark', '5_mark', '10_mark', 'mcq', 'viva', 'revision_notes')",
            name="ck_exam_questions_type",
        ),
        CheckConstraint(
            "priority IN ('High Priority', 'Medium Priority', 'Additional Practice')",
            name="ck_exam_questions_priority",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    bank_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("exam_question_banks.id", ondelete="CASCADE"),
        nullable=False,
    )
    material_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("exam_materials.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("user_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    question_type: Mapped[str] = mapped_column(String(30), nullable=False)
    unit_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    topic_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    answer_english: Mapped[str | None] = mapped_column(Text, nullable=True)
    answer_telugu: Mapped[str | None] = mapped_column(Text, nullable=True)
    additional_info: Mapped[str | None] = mapped_column(Text, nullable=True)
    options_json: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    correct_option: Mapped[str | None] = mapped_column(String(10), nullable=True)
    explanation_english: Mapped[str | None] = mapped_column(Text, nullable=True)
    explanation_telugu: Mapped[str | None] = mapped_column(Text, nullable=True)
    difficulty: Mapped[str] = mapped_column(
        String(20), default="Medium", server_default="Medium"
    )
    priority: Mapped[str] = mapped_column(
        String(30), default="Medium Priority", server_default="Medium Priority"
    )
    marks: Mapped[int] = mapped_column(Integer, default=2, server_default="2")
    source_document_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_section: Mapped[str | None] = mapped_column(String(200), nullable=True)
    is_completed: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    bank: Mapped["ExamQuestionBank"] = relationship(back_populates="questions")


class ExamMockTest(Base):
    """Generated mock exam paper tied to a user's study material."""

    __tablename__ = "exam_mock_tests"
    __table_args__ = (
        Index("ix_exam_mock_tests_user_created", "user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    material_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("exam_materials.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("user_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(220), nullable=False)
    difficulty: Mapped[str] = mapped_column(String(20), default="Medium", server_default="Medium")
    total_marks: Mapped[int] = mapped_column(Integer, nullable=False)
    question_count: Mapped[int] = mapped_column(Integer, nullable=False)
    units_json: Mapped[list[int] | None] = mapped_column(JSON, nullable=True)
    question_types_json: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    questions_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    language_preference: Mapped[str] = mapped_column(
        String(10), default="both", server_default="both"
    )
    model_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    attempts: Mapped[list["ExamTestAttempt"]] = relationship(
        back_populates="mock_test", cascade="all, delete-orphan"
    )


class ExamTestAttempt(Base):
    """Submitted mock test answers and AI-assisted rubric evaluation."""

    __tablename__ = "exam_test_attempts"
    __table_args__ = (
        Index("ix_exam_attempts_user_submitted", "user_id", "submitted_at"),
        Index("ix_exam_attempts_test_id", "test_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    test_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("exam_mock_tests.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("user_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    answers_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    evaluation_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    objective_score: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    descriptive_score: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    total_score: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    max_score: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    weak_topics_json: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    mock_test: Mapped["ExamMockTest"] = relationship(back_populates="attempts")


class ExamBookmark(Base):
    """User-bookmarked exam question."""

    __tablename__ = "exam_bookmarks"
    __table_args__ = (
        UniqueConstraint("user_id", "question_id", name="uq_exam_bookmarks_user_question"),
        Index("ix_exam_bookmarks_user_created", "user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("user_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    question_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("exam_questions.id", ondelete="CASCADE"),
        nullable=False,
    )
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ExamProgress(Base):
    """Unit-wise study preparation progress per user and material."""

    __tablename__ = "exam_progress"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "material_id", "unit_number", name="uq_exam_progress_user_mat_unit"
        ),
        Index("ix_exam_progress_user_updated", "user_id", "updated_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("user_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    material_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("exam_materials.id", ondelete="CASCADE"),
        nullable=False,
    )
    unit_number: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    questions_total: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    questions_completed: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    attempts_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    best_score_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_studied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
