"""Protected, user-isolated Document Intelligence & RAG endpoints (/api/v1/documents)."""

import asyncio
from datetime import datetime, timezone
import logging
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile, status
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.database import get_db
from app.models.entities import EMBEDDING_DIMENSIONS, DocumentChunk, UploadedDocument
from app.schemas.documents import (
    ComputedStatResponse,
    DocumentChatRequest,
    DocumentChatResponse,
    DocumentChunkPreview,
    DocumentCitationResponse,
    DocumentDetailResponse,
    DocumentItemResponse,
    DocumentStatusConfigResponse,
    RelationshipStatResponse,
)
from app.security.audit import record_audit_event
from app.security.rate_limit import (
    rate_limit_dependency,
    user_rate_limit_dependency,
)
from app.security.supabase_auth import (
    AuthenticatedUser,
    ensure_user_profile,
    get_current_user,
)
from app.services.ai.providers import (
    LLMProvider,
    ProviderNotConfiguredError,
    ProviderRequestError,
    ProviderTimeoutError,
    build_llm_provider,
    get_ai_status,
)
from app.services.rag.chunking import chunk_segments
from app.services.rag.embeddings import (
    EmbeddingError,
    EmbeddingNotConfiguredError,
    EmbeddingProvider,
    EmbeddingRequestError,
    EmbeddingTimeoutError,
    build_embedding_provider,
    get_embedding_status,
)
from app.services.rag.ingestion import (
    DocumentExtractionError,
    DocumentValidationError,
    SUPPORTED_DOCUMENT_EXTENSIONS,
    ScannedPDFError,
    extract_document_text,
    validate_document_upload,
)
from app.services.rag.retrieval import retrieve_relevant_chunks
from app.services.rag.service import answer_with_rag

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/documents",
    tags=["Documents & RAG"],
    dependencies=[Depends(rate_limit_dependency("api"))],
)

_STATUS_LABELS: dict[str, str] = {
    "pending": "Uploaded",
    "processing": "Processing",
    "ready": "Ready",
    "failed": "Failed",
}


def get_embedding_provider_dep(
    settings: Settings = Depends(get_settings),
) -> EmbeddingProvider:
    try:
        return build_embedding_provider(settings)
    except EmbeddingNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


def get_rag_llm_provider_dep(settings: Settings = Depends(get_settings)) -> LLMProvider:
    try:
        return build_llm_provider(settings)
    except ProviderNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


def _user_documents_dir(settings: Settings, user_id: UUID) -> Path:
    base = (Path(settings.upload_storage_dir).resolve() / "documents").resolve()
    target = (base / str(user_id)).resolve()
    if base not in target.parents:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid storage path.",
        )
    target.mkdir(parents=True, exist_ok=True)
    return target


def _resolve_safe_document_path(settings: Settings, doc: UploadedDocument) -> Path:
    base = Path(settings.upload_storage_dir).resolve()
    file_path = Path(doc.storage_path).resolve()
    if base not in file_path.parents or not file_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document file is unavailable in private storage.",
        )
    return file_path


async def _get_owned_document(
    db: AsyncSession,
    auth_user: AuthenticatedUser,
    document_id: UUID,
) -> UploadedDocument:
    result = await db.execute(
        select(UploadedDocument).where(
            UploadedDocument.id == document_id,
            UploadedDocument.user_id == auth_user.id,
            UploadedDocument.extension.in_(SUPPORTED_DOCUMENT_EXTENSIONS),
        )
    )
    doc = result.scalar_one_or_none()
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )
    return doc


async def _chunk_counts_for_docs(
    db: AsyncSession,
    user_id: UUID,
    doc_ids: list[UUID],
) -> dict[UUID, int]:
    if not doc_ids:
        return {}
    result = await db.execute(
        select(DocumentChunk.document_id, func.count(DocumentChunk.id))
        .where(
            DocumentChunk.user_id == user_id,
            DocumentChunk.document_id.in_(doc_ids),
        )
        .group_by(DocumentChunk.document_id)
    )
    return {row[0]: int(row[1]) for row in result.all()}


def _to_item(doc: UploadedDocument, chunk_count: int = 0) -> DocumentItemResponse:
    safe_status = doc.status if doc.status in _STATUS_LABELS else "pending"
    error_message = doc.error_message
    # A document must never be exposed as RAG-Ready when it has zero valid chunks
    # (for example, datasets previously uploaded via Data Analysis without RAG indexing).
    if safe_status == "ready" and chunk_count == 0:
        safe_status = "pending"
        status_label = "Not indexed"
        if not error_message:
            error_message = (
                "No RAG chunks are indexed for this file yet "
                "(it may have been uploaded in Data Analysis). Click Retry to index it."
            )
    else:
        status_label = _STATUS_LABELS[safe_status]

    return DocumentItemResponse(
        id=doc.id,
        filename=doc.filename,
        extension=doc.extension,
        mime_type=doc.mime_type,
        size_bytes=doc.size_bytes,
        page_count=doc.page_count,
        chunk_count=chunk_count,
        status=safe_status,  # type: ignore[arg-type]
        status_label=status_label,
        error_message=error_message,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
    )


async def _mark_document_failed(db: AsyncSession, doc: UploadedDocument, message: str) -> None:
    """Safely roll back any partial transaction and record a sanitized failure status."""
    try:
        await db.rollback()
    except Exception:
        pass
    try:
        doc.status = "failed"
        doc.error_message = message[:500]
        doc.updated_at = datetime.now(timezone.utc)
        db.add(doc)
        await db.commit()
    except Exception:
        logger.exception("Could not persist failed status for doc_id=%s", doc.id)


async def _process_document_pipeline(
    *,
    db: AsyncSession,
    doc: UploadedDocument,
    file_path: Path,
    settings: Settings,
    embedding_provider: EmbeddingProvider | None,
) -> int:
    """Run extraction -> normalization -> chunking -> embedding -> pgvector storage.

    Guarantees `doc.status` becomes 'ready' ONLY when >= 1 valid 768-dim embedded chunk
    is persisted, and transitions to 'failed' on ANY unexpected error so documents never
    get stuck indefinitely in 'processing'.
    """
    doc.status = "processing"
    doc.error_message = None
    doc.updated_at = datetime.now(timezone.utc)
    await db.commit()

    try:
        # Always remove stale chunks before re-indexing so retries never duplicate vectors.
        await db.execute(
            delete(DocumentChunk).where(
                DocumentChunk.document_id == doc.id,
                DocumentChunk.user_id == doc.user_id,
            )
        )
        await db.commit()

        try:
            extraction = await asyncio.wait_for(
                asyncio.to_thread(extract_document_text, file_path, doc.extension),
                timeout=settings.rag_processing_timeout_seconds,
            )
        except asyncio.TimeoutError:
            await _mark_document_failed(
                db,
                doc,
                f"Document processing timed out after {int(settings.rag_processing_timeout_seconds)}s.",
            )
            return 0
        except (ScannedPDFError, DocumentExtractionError, DocumentValidationError) as exc:
            await _mark_document_failed(db, doc, str(exc))
            return 0

        chunks = chunk_segments(
            extraction.segments,
            chunk_size=settings.rag_chunk_size,
            chunk_overlap=settings.rag_chunk_overlap,
            max_chunks=settings.rag_max_chunks_per_doc,
        )
        if not chunks:
            await _mark_document_failed(
                db, doc, "No indexable text chunks could be created from this document."
            )
            return 0

        doc.page_count = extraction.page_count

        if embedding_provider is None or not embedding_provider.is_configured():
            await _mark_document_failed(
                db,
                doc,
                "Text extracted successfully, but embeddings are not configured. "
                "Configure the AI embedding provider on the server and click Retry.",
            )
            return 0

        try:
            vectors = await embedding_provider.embed_texts(
                [c.content for c in chunks],
                task_type="document",
            )
        except (EmbeddingNotConfiguredError, EmbeddingTimeoutError, EmbeddingRequestError, EmbeddingError) as exc:
            await _mark_document_failed(db, doc, str(exc))
            return 0

        if len(vectors) != len(chunks) or not vectors:
            await _mark_document_failed(
                db, doc, "Embedding provider returned an unexpected vector count."
            )
            return 0

        for vec in vectors:
            if len(vec) != EMBEDDING_DIMENSIONS:
                await _mark_document_failed(
                    db,
                    doc,
                    f"Embedding dimension mismatch: expected {EMBEDDING_DIMENSIONS}, got {len(vec)}.",
                )
                return 0

        db_chunks = [
            DocumentChunk(
                document_id=doc.id,
                user_id=doc.user_id,
                chunk_index=ch.chunk_index,
                content=ch.content,
                page_number=ch.page_number,
                token_count=ch.token_count,
                embedding=vec,
            )
            for ch, vec in zip(chunks, vectors)
        ]
        if not db_chunks:
            await _mark_document_failed(
                db, doc, "No valid vector chunks were produced for indexing."
            )
            return 0

        db.add_all(db_chunks)
        doc.status = "ready"
        doc.error_message = None
        doc.updated_at = datetime.now(timezone.utc)
        await db.commit()
        return len(db_chunks)
    except Exception:
        logger.exception("Unexpected RAG indexing failure for doc_id=%s", doc.id)
        await _mark_document_failed(
            db,
            doc,
            "Document indexing failed unexpectedly. Click Retry to reprocess this file.",
        )
        return 0


@router.get("/status", response_model=DocumentStatusConfigResponse)
async def documents_status(
    settings: Settings = Depends(get_settings),
) -> DocumentStatusConfigResponse:
    """Return non-sensitive AI, embedding, and upload limit readiness."""
    ai = get_ai_status(settings)
    emb = get_embedding_status(settings)
    missing = sorted(set(ai["missing_env_vars"] + emb["missing_env_vars"]))
    return DocumentStatusConfigResponse(
        ai_configured=ai["configured"],
        ai_provider=ai["provider"],
        ai_model=ai["model"],
        embeddings_configured=emb["configured"],
        embedding_provider=emb["provider"],
        embedding_model=emb["model"],
        embedding_dimensions=emb["dimensions"],
        supported_extensions=list(SUPPORTED_DOCUMENT_EXTENSIONS),
        max_upload_size_mb=settings.max_upload_size_mb,
        chunk_size=None if settings.is_production else settings.rag_chunk_size,
        chunk_overlap=None if settings.is_production else settings.rag_chunk_overlap,
        top_k=None if settings.is_production else settings.rag_top_k,
        min_similarity=None if settings.is_production else settings.rag_min_similarity,
        missing_env_vars=[] if settings.is_production else missing,
    )


@router.post(
    "/upload",
    response_model=DocumentItemResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(user_rate_limit_dependency("expensive"))],
)
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> DocumentItemResponse:
    """Validate, store privately, extract, chunk, and embed a user document for RAG."""
    raw_name = Path(file.filename or "document").name
    max_bytes = settings.max_upload_size_mb * 1024 * 1024
    content = await file.read(max_bytes + 1)

    try:
        ext, safe_mime = validate_document_upload(
            filename=raw_name,
            content_type=file.content_type,
            content=content,
            max_size_bytes=max_bytes,
        )
    except DocumentValidationError as exc:
        code = (
            status.HTTP_413_CONTENT_TOO_LARGE
            if len(content) > max_bytes
            else status.HTTP_422_UNPROCESSABLE_CONTENT
        )
        raise HTTPException(status_code=code, detail=str(exc)) from exc

    doc_id = uuid4()
    user_dir = _user_documents_dir(settings, auth_user.id)
    storage_path = user_dir / f"{doc_id}{ext}"
    storage_path.write_bytes(content)

    await ensure_user_profile(db, auth_user)
    doc = UploadedDocument(
        id=doc_id,
        user_id=auth_user.id,
        filename=raw_name[:255],
        storage_path=str(storage_path),
        mime_type=safe_mime,
        extension=ext,
        size_bytes=len(content),
        status="pending",
    )
    db.add(doc)
    await db.commit()
    await db.refresh(doc)

    embedding_provider: EmbeddingProvider | None = None
    try:
        candidate = build_embedding_provider(settings)
        if candidate.is_configured():
            embedding_provider = candidate
    except EmbeddingNotConfiguredError:
        embedding_provider = None

    chunk_count = await _process_document_pipeline(
        db=db,
        doc=doc,
        file_path=storage_path,
        settings=settings,
        embedding_provider=embedding_provider,
    )
    await db.refresh(doc)
    await record_audit_event(
        db,
        user_id=auth_user.id,
        action="document.uploaded",
        resource_type="uploaded_document",
        resource_id=str(doc.id),
        request=request,
        metadata={"extension": ext, "size_bytes": len(content), "status": doc.status},
    )
    return _to_item(doc, chunk_count=chunk_count)


@router.get(
    "",
    response_model=list[DocumentItemResponse],
    dependencies=[Depends(user_rate_limit_dependency("api"))],
)
async def list_documents(
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[DocumentItemResponse]:
    """List only the authenticated user's documents with processing status and chunk counts."""
    result = await db.execute(
        select(UploadedDocument)
        .where(
            UploadedDocument.user_id == auth_user.id,
            UploadedDocument.extension.in_(SUPPORTED_DOCUMENT_EXTENSIONS),
        )
        .order_by(UploadedDocument.created_at.desc())
        .limit(200)
    )
    docs = list(result.scalars().all())
    counts = await _chunk_counts_for_docs(db, auth_user.id, [d.id for d in docs])
    return [_to_item(doc, chunk_count=counts.get(doc.id, 0)) for doc in docs]


@router.get(
    "/{document_id}",
    response_model=DocumentDetailResponse,
    dependencies=[Depends(user_rate_limit_dependency("api"))],
)
async def get_document_detail(
    document_id: UUID,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DocumentDetailResponse:
    """Retrieve metadata and preview chunks for an owned document."""
    doc = await _get_owned_document(db, auth_user, document_id)
    counts = await _chunk_counts_for_docs(db, auth_user.id, [doc.id])
    chunk_result = await db.execute(
        select(DocumentChunk)
        .where(
            DocumentChunk.document_id == doc.id,
            DocumentChunk.user_id == auth_user.id,
        )
        .order_by(DocumentChunk.chunk_index.asc())
        .limit(8)
    )
    previews = [
        DocumentChunkPreview(
            chunk_index=c.chunk_index,
            page_number=c.page_number,
            token_count=c.token_count,
            content=c.content,
        )
        for c in chunk_result.scalars().all()
    ]
    item = _to_item(doc, chunk_count=counts.get(doc.id, 0))
    return DocumentDetailResponse(**item.model_dump(), preview_chunks=previews)


@router.post(
    "/{document_id}/reprocess",
    response_model=DocumentItemResponse,
    dependencies=[Depends(user_rate_limit_dependency("expensive"))],
)
async def reprocess_document(
    document_id: UUID,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    embedding_provider: EmbeddingProvider = Depends(get_embedding_provider_dep),
) -> DocumentItemResponse:
    """Re-extract, re-chunk, and re-embed an owned document."""
    doc = await _get_owned_document(db, auth_user, document_id)
    if not embedding_provider.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Document embedding service is not configured.",
        )
    file_path = _resolve_safe_document_path(settings, doc)
    chunk_count = await _process_document_pipeline(
        db=db,
        doc=doc,
        file_path=file_path,
        settings=settings,
        embedding_provider=embedding_provider,
    )
    await db.refresh(doc)
    return _to_item(doc, chunk_count=chunk_count)


@router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    dependencies=[Depends(user_rate_limit_dependency("api"))],
)
async def delete_document(
    document_id: UUID,
    request: Request,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    """Delete an owned document, cascade-delete its chunks, and remove its private file."""
    doc = await _get_owned_document(db, auth_user, document_id)
    base = Path(settings.upload_storage_dir).resolve()
    storage_path = Path(doc.storage_path).resolve()
    await db.delete(doc)
    await db.commit()
    if base in storage_path.parents:
        storage_path.unlink(missing_ok=True)
    await record_audit_event(
        db,
        user_id=auth_user.id,
        action="document.deleted",
        resource_type="uploaded_document",
        resource_id=str(document_id),
        request=request,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/chat",
    response_model=DocumentChatResponse,
    dependencies=[Depends(user_rate_limit_dependency("expensive"))],
)
async def chat_with_documents(
    payload: DocumentChatRequest,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    embedding_provider: EmbeddingProvider = Depends(get_embedding_provider_dep),
    llm_provider: LLMProvider = Depends(get_rag_llm_provider_dep),
) -> DocumentChatResponse:
    """Answer a question grounded strictly in the authenticated user's indexed documents."""
    question = payload.question.strip()
    if len(question) < 2:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Please enter a valid question.",
        )

    if not embedding_provider.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Document embedding service is not configured.",
        )
    if not llm_provider.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI service is not configured.",
        )

    # Verify ownership and indexed chunk availability of explicitly selected document IDs.
    target_doc_ids: list[UUID] | None = None
    if payload.document_ids:
        unique_ids = list(dict.fromkeys(payload.document_ids))
        owned_res = await db.execute(
            select(UploadedDocument.id).where(
                UploadedDocument.user_id == auth_user.id,
                UploadedDocument.id.in_(unique_ids),
            )
        )
        owned_ids = set(owned_res.scalars().all())
        if len(owned_ids) != len(unique_ids):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="One or more selected documents were not found.",
            )
        counts = await _chunk_counts_for_docs(db, auth_user.id, unique_ids)
        total_selected_chunks = sum(counts.get(did, 0) for did in unique_ids)
        if total_selected_chunks == 0:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    "The selected document has no indexed RAG chunks yet "
                    "(it may have been uploaded in Data Analysis or failed indexing). "
                    "Click Retry on that document before asking questions."
                ),
            )
        target_doc_ids = unique_ids

    try:
        query_vectors = await embedding_provider.embed_texts([question], task_type="query")
        query_vector = query_vectors[0]
    except EmbeddingNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except EmbeddingTimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=str(exc),
        ) from exc
    except (EmbeddingRequestError, EmbeddingError, IndexError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    top_k = payload.top_k or settings.rag_top_k
    chunks = await retrieve_relevant_chunks(
        db,
        user_id=auth_user.id,
        query_embedding=query_vector,
        document_ids=target_doc_ids,
        top_k=top_k,
        min_similarity=settings.rag_min_similarity,
    )

    try:
        answer = await answer_with_rag(
            question=question,
            chunks=chunks,
            language_preference=payload.language_preference,
            llm_provider=llm_provider,
            explicit_document_ids=[str(d) for d in target_doc_ids] if target_doc_ids else None,
        )
    except ProviderNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except ProviderTimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=str(exc),
        ) from exc
    except ProviderRequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    return DocumentChatResponse(
        question=answer.question,
        detected_language=answer.detected_language,
        found_in_documents=answer.found_in_documents,
        sections=answer.sections,
        plain_text=answer.plain_text,
        citations=[
            DocumentCitationResponse(
                index=c.index,
                document_id=c.document_id,
                document_name=c.document_name,
                page_number=c.page_number,
                chunk_index=c.chunk_index,
                similarity=c.similarity,
                snippet=c.snippet,
                row_references=c.row_references,
                sheet_name=c.sheet_name,
            )
            for c in answer.citations
        ],
        provider=answer.provider,
        model=answer.model,
        tokens_used=answer.tokens_used,
        latency_ms=answer.latency_ms,
        prompt_injection_flagged=answer.prompt_injection_flagged,
        computed_stats=[ComputedStatResponse(**s) for s in answer.computed_stats],
        statistical_insights=[
            RelationshipStatResponse(**rel) for rel in answer.statistical_insights
        ],
        statistical_error=answer.statistical_error,
        multiple_documents_note=answer.multiple_documents_note,
    )
