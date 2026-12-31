"""Export SQLAlchemy models so Alembic metadata discovers all tables."""

from app.models.entities import (
    AuditLog,
    Conversation,
    DocumentChunk,
    EMBEDDING_DIMENSIONS,
    Message,
    SavedAnswer,
    UploadedDocument,
    UserProfile,
)
from app.models.exam_prep import (
    ExamBookmark,
    ExamMaterial,
    ExamMockTest,
    ExamProgress,
    ExamQuestion,
    ExamQuestionBank,
    ExamTestAttempt,
    ExamTopic,
)

__all__ = [
    "AuditLog",
    "Conversation",
    "DocumentChunk",
    "EMBEDDING_DIMENSIONS",
    "ExamBookmark",
    "ExamMaterial",
    "ExamMockTest",
    "ExamProgress",
    "ExamQuestion",
    "ExamQuestionBank",
    "ExamTestAttempt",
    "ExamTopic",
    "Message",
    "SavedAnswer",
    "UploadedDocument",
    "UserProfile",
]
