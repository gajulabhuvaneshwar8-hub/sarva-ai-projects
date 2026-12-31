"""User-isolated pgvector similarity retrieval for Document Intelligence RAG."""

from dataclasses import dataclass
import math
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import DocumentChunk, UploadedDocument


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: UUID
    document_id: UUID
    filename: str
    extension: str
    chunk_index: int
    page_number: int | None
    content: str
    similarity: float


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two equal-length vectors."""
    if not a or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return max(-1.0, min(1.0, dot / (norm_a * norm_b)))


async def retrieve_relevant_chunks(
    db: AsyncSession,
    *,
    user_id: UUID,
    query_embedding: list[float],
    document_ids: list[UUID] | None = None,
    top_k: int = 5,
    min_similarity: float = 0.35,
) -> list[RetrievedChunk]:
    """Retrieve strictly user-scoped chunks ordered by pgvector cosine distance.

    Filters out documents that are not owned by `user_id` or not in `ready` state,
    and discards chunks scoring below `min_similarity`.
    """
    distance_expr = DocumentChunk.embedding.cosine_distance(query_embedding).label("distance")
    stmt = (
        select(
            DocumentChunk.id,
            DocumentChunk.document_id,
            UploadedDocument.filename,
            UploadedDocument.extension,
            DocumentChunk.chunk_index,
            DocumentChunk.page_number,
            DocumentChunk.content,
            distance_expr,
        )
        .join(UploadedDocument, UploadedDocument.id == DocumentChunk.document_id)
        .where(
            DocumentChunk.user_id == user_id,
            UploadedDocument.user_id == user_id,
            UploadedDocument.status == "ready",
            DocumentChunk.embedding.is_not(None),
        )
    )
    if document_ids:
        stmt = stmt.where(DocumentChunk.document_id.in_(document_ids))

    stmt = stmt.order_by(distance_expr.asc()).limit(max(1, min(top_k, 20)))
    result = await db.execute(stmt)
    rows = result.all()

    retrieved: list[RetrievedChunk] = []
    for row in rows:
        raw_distance = float(row.distance) if row.distance is not None else 1.0
        sim = max(-1.0, min(1.0, 1.0 - raw_distance))
        if sim < min_similarity:
            continue
        retrieved.append(
            RetrievedChunk(
                chunk_id=row.id,
                document_id=row.document_id,
                filename=row.filename,
                extension=row.extension,
                chunk_index=row.chunk_index,
                page_number=row.page_number,
                content=row.content,
                similarity=round(sim, 4),
            )
        )
    return retrieved
