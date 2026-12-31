"""AI Exam Preparation Assistant schema (8 user-isolated tables + Supabase RLS).

Revision ID: 0002_exam_prep_schema
Revises: 0001_initial_supabase_schema
Create Date: 2026-12-26
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0002_exam_prep_schema"
down_revision: Union[str, None] = "0001_initial_supabase_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "exam_materials",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("uploaded_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("degree", sa.String(length=20), server_default="BTech", nullable=False),
        sa.Column("branch", sa.String(length=60), nullable=True),
        sa.Column("semester", sa.String(length=40), nullable=True),
        sa.Column("subject_name", sa.String(length=160), nullable=True),
        sa.Column("subject_code", sa.String(length=40), nullable=True),
        sa.Column(
            "exam_type",
            sa.String(length=40),
            server_default="Semester Examination",
            nullable=False,
        ),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=20), server_default="pending", nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("analysis_summary", sa.Text(), nullable=True),
        sa.Column("outline_json", sa.JSON(), nullable=True),
        sa.Column("definitions_json", sa.JSON(), nullable=True),
        sa.Column("formulas_json", sa.JSON(), nullable=True),
        sa.Column("examples_json", sa.JSON(), nullable=True),
        sa.Column("detected_topics_json", sa.JSON(), nullable=True),
        sa.Column("tables_diagrams_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'analyzing', 'ready', 'failed')",
            name="ck_exam_materials_status",
        ),
        sa.CheckConstraint(
            "degree IN ('BTech', 'MBA', 'Other')",
            name="ck_exam_materials_degree",
        ),
    )
    op.create_index("ix_exam_materials_user_id", "exam_materials", ["user_id"])
    op.create_index("ix_exam_materials_user_created", "exam_materials", ["user_id", "created_at"])
    op.create_index("ix_exam_materials_document_id", "exam_materials", ["document_id"])

    op.create_table(
        "exam_topics",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "material_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("exam_materials.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("unit_number", sa.Integer(), server_default="1", nullable=False),
        sa.Column("unit_title", sa.String(length=200), nullable=False),
        sa.Column("topic_name", sa.String(length=200), nullable=False),
        sa.Column("page_start", sa.Integer(), nullable=True),
        sa.Column("page_end", sa.Integer(), nullable=True),
        sa.Column(
            "importance_hint",
            sa.String(length=30),
            server_default="Medium Priority",
            nullable=False,
        ),
        sa.Column("is_user_edited", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_exam_topics_material_unit", "exam_topics", ["material_id", "unit_number"])
    op.create_index("ix_exam_topics_user_id", "exam_topics", ["user_id"])

    op.create_table(
        "exam_question_banks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "material_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("exam_materials.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=220), nullable=False),
        sa.Column("unit_number", sa.Integer(), nullable=True),
        sa.Column("unit_title", sa.String(length=200), nullable=True),
        sa.Column("question_type", sa.String(length=40), nullable=False),
        sa.Column("language_preference", sa.String(length=10), server_default="both", nullable=False),
        sa.Column(
            "exam_type",
            sa.String(length=40),
            server_default="Semester Examination",
            nullable=False,
        ),
        sa.Column("model_name", sa.String(length=100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_exam_qbanks_user_created", "exam_question_banks", ["user_id", "created_at"])
    op.create_index("ix_exam_qbanks_material", "exam_question_banks", ["material_id"])

    op.create_table(
        "exam_questions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "bank_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("exam_question_banks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "material_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("exam_materials.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("question_type", sa.String(length=30), nullable=False),
        sa.Column("unit_number", sa.Integer(), nullable=True),
        sa.Column("topic_name", sa.String(length=200), nullable=True),
        sa.Column("question_text", sa.Text(), nullable=False),
        sa.Column("answer_english", sa.Text(), nullable=True),
        sa.Column("answer_telugu", sa.Text(), nullable=True),
        sa.Column("additional_info", sa.Text(), nullable=True),
        sa.Column("options_json", sa.JSON(), nullable=True),
        sa.Column("correct_option", sa.String(length=10), nullable=True),
        sa.Column("explanation_english", sa.Text(), nullable=True),
        sa.Column("explanation_telugu", sa.Text(), nullable=True),
        sa.Column("difficulty", sa.String(length=20), server_default="Medium", nullable=False),
        sa.Column(
            "priority",
            sa.String(length=30),
            server_default="Medium Priority",
            nullable=False,
        ),
        sa.Column("marks", sa.Integer(), server_default="2", nullable=False),
        sa.Column("source_document_name", sa.String(length=255), nullable=True),
        sa.Column("source_page_number", sa.Integer(), nullable=True),
        sa.Column("source_section", sa.String(length=200), nullable=True),
        sa.Column("is_completed", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "question_type IN ('important', '2_mark', '5_mark', '10_mark', 'mcq', 'viva', 'revision_notes')",
            name="ck_exam_questions_type",
        ),
        sa.CheckConstraint(
            "priority IN ('High Priority', 'Medium Priority', 'Additional Practice')",
            name="ck_exam_questions_priority",
        ),
    )
    op.create_index("ix_exam_questions_bank_id", "exam_questions", ["bank_id"])
    op.create_index("ix_exam_questions_user_material", "exam_questions", ["user_id", "material_id"])

    op.create_table(
        "exam_mock_tests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "material_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("exam_materials.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=220), nullable=False),
        sa.Column("difficulty", sa.String(length=20), server_default="Medium", nullable=False),
        sa.Column("total_marks", sa.Integer(), nullable=False),
        sa.Column("question_count", sa.Integer(), nullable=False),
        sa.Column("units_json", sa.JSON(), nullable=True),
        sa.Column("question_types_json", sa.JSON(), nullable=True),
        sa.Column("questions_json", sa.JSON(), nullable=False),
        sa.Column("language_preference", sa.String(length=10), server_default="both", nullable=False),
        sa.Column("model_name", sa.String(length=100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_exam_mock_tests_user_created", "exam_mock_tests", ["user_id", "created_at"])

    op.create_table(
        "exam_test_attempts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "test_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("exam_mock_tests.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("answers_json", sa.JSON(), nullable=False),
        sa.Column("evaluation_json", sa.JSON(), nullable=False),
        sa.Column("objective_score", sa.Float(), server_default="0", nullable=False),
        sa.Column("descriptive_score", sa.Float(), server_default="0", nullable=False),
        sa.Column("total_score", sa.Float(), server_default="0", nullable=False),
        sa.Column("max_score", sa.Float(), server_default="0", nullable=False),
        sa.Column("weak_topics_json", sa.JSON(), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_exam_attempts_user_submitted", "exam_test_attempts", ["user_id", "submitted_at"])
    op.create_index("ix_exam_attempts_test_id", "exam_test_attempts", ["test_id"])

    op.create_table(
        "exam_bookmarks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "question_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("exam_questions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("note", sa.String(length=300), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("user_id", "question_id", name="uq_exam_bookmarks_user_question"),
    )
    op.create_index("ix_exam_bookmarks_user_created", "exam_bookmarks", ["user_id", "created_at"])

    op.create_table(
        "exam_progress",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "material_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("exam_materials.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("unit_number", sa.Integer(), server_default="0", nullable=False),
        sa.Column("questions_total", sa.Integer(), server_default="0", nullable=False),
        sa.Column("questions_completed", sa.Integer(), server_default="0", nullable=False),
        sa.Column("attempts_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("best_score_percent", sa.Float(), nullable=True),
        sa.Column("last_studied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint(
            "user_id", "material_id", "unit_number", name="uq_exam_progress_user_mat_unit"
        ),
    )
    op.create_index("ix_exam_progress_user_updated", "exam_progress", ["user_id", "updated_at"])

    # Enable Supabase RLS and strict owner policies on all 8 exam-prep tables
    op.execute(
        """
        DO $$
        BEGIN
          IF EXISTS (
            SELECT 1 FROM pg_proc p
            JOIN pg_namespace n ON n.oid = p.pronamespace
            WHERE n.nspname = 'auth' AND p.proname = 'uid'
          ) THEN
            ALTER TABLE exam_materials ENABLE ROW LEVEL SECURITY;
            ALTER TABLE exam_topics ENABLE ROW LEVEL SECURITY;
            ALTER TABLE exam_question_banks ENABLE ROW LEVEL SECURITY;
            ALTER TABLE exam_questions ENABLE ROW LEVEL SECURITY;
            ALTER TABLE exam_mock_tests ENABLE ROW LEVEL SECURITY;
            ALTER TABLE exam_test_attempts ENABLE ROW LEVEL SECURITY;
            ALTER TABLE exam_bookmarks ENABLE ROW LEVEL SECURITY;
            ALTER TABLE exam_progress ENABLE ROW LEVEL SECURITY;

            CREATE POLICY exam_materials_owner_all ON exam_materials
              FOR ALL USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);
            CREATE POLICY exam_topics_owner_all ON exam_topics
              FOR ALL USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);
            CREATE POLICY exam_question_banks_owner_all ON exam_question_banks
              FOR ALL USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);
            CREATE POLICY exam_questions_owner_all ON exam_questions
              FOR ALL USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);
            CREATE POLICY exam_mock_tests_owner_all ON exam_mock_tests
              FOR ALL USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);
            CREATE POLICY exam_test_attempts_owner_all ON exam_test_attempts
              FOR ALL USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);
            CREATE POLICY exam_bookmarks_owner_all ON exam_bookmarks
              FOR ALL USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);
            CREATE POLICY exam_progress_owner_all ON exam_progress
              FOR ALL USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);
          END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.drop_table("exam_progress")
    op.drop_table("exam_bookmarks")
    op.drop_table("exam_test_attempts")
    op.drop_table("exam_mock_tests")
    op.drop_table("exam_questions")
    op.drop_table("exam_question_banks")
    op.drop_table("exam_topics")
    op.drop_table("exam_materials")
