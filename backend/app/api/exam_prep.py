"""Protected, user-isolated AI Exam Preparation Assistant API (/api/v1/exam-prep)."""

import asyncio
from datetime import datetime, timezone
import logging
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.database import get_db
from app.models.entities import DocumentChunk, UploadedDocument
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
from app.schemas.exam_prep import (
    BookmarkCreateRequest,
    BookmarkItemResponse,
    ExamMaterialDetailResponse,
    ExamMaterialResponse,
    ExamPrepStatusResponse,
    ExamProgressSummaryResponse,
    ExamQuestionBankDetailResponse,
    ExamQuestionBankSummaryResponse,
    ExamQuestionResponse,
    ExamTopicItem,
    ExamTopicsUpdateRequest,
    GenerateQuestionsRequest,
    MockTestAttemptResponse,
    MockTestGenerateRequest,
    MockTestResponse,
    MockTestSubmitRequest,
    ProgressUnitItem,
    QuestionCompleteRequest,
)
from app.security.rate_limit import (
    rate_limit_dependency,
    user_rate_limit_dependency,
)
from app.security.supabase_auth import AuthenticatedUser, ensure_user_profile, get_current_user
from app.services.ai.providers import (
    ProviderNotConfiguredError,
    ProviderRequestError,
    ProviderTimeoutError,
    build_llm_provider,
    get_ai_status,
)
from app.services.exam_prep.document_analyzer import analyze_study_material, build_unit_chunk_text
from app.services.exam_prep.evaluation_service import EVALUATION_DISCLAIMER, evaluate_mock_test
from app.services.exam_prep.export_service import (
    build_attempt_result_pdf,
    build_question_bank_pdf,
    ensure_unicode_font,
)
from app.services.exam_prep.mock_test_service import (
    build_mock_test_result,
    filter_matching_questions,
)
from app.services.exam_prep.progress_service import sync_unit_progress
from app.services.exam_prep.question_generator import (
    EXAM_GROUNDING_DISCLAIMER,
    generate_exam_questions,
)
from app.services.rag.chunking import chunk_segments
from app.services.rag.embeddings import EmbeddingNotConfiguredError, build_embedding_provider, get_embedding_status
from app.services.rag.ingestion import (
    DocumentExtractionError,
    DocumentValidationError,
    ScannedPDFError,
    extract_document_text,
    validate_document_upload,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/exam-prep",
    tags=["AI Exam Preparation"],
    dependencies=[Depends(rate_limit_dependency("api"))],
)

_EXAM_ALLOWED_EXTENSIONS = (".pdf", ".docx", ".pptx", ".txt")


def _safe_storage_dir(settings: Settings, user_id: UUID) -> Path:
    base = (Path(settings.upload_storage_dir).resolve() / "documents").resolve()
    target = (base / str(user_id)).resolve()
    if base not in target.parents:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid storage path.")
    target.mkdir(parents=True, exist_ok=True)
    return target


def _resolve_doc_file(settings: Settings, doc: UploadedDocument) -> Path:
    base = Path(settings.upload_storage_dir).resolve()
    raw = Path(doc.storage_path)
    candidate = raw.resolve() if raw.is_absolute() else (Path.cwd() / raw).resolve()
    if base not in candidate.parents or not candidate.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Underlying study material file is unavailable on server storage.",
        )
    return candidate


async def _get_owned_material(
    db: AsyncSession, auth_user: AuthenticatedUser, material_id: UUID
) -> ExamMaterial:
    res = await db.execute(
        select(ExamMaterial).where(
            ExamMaterial.id == material_id, ExamMaterial.user_id == auth_user.id
        )
    )
    mat = res.scalar_one_or_none()
    if mat is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study material not found.")
    return mat


async def _get_owned_doc(
    db: AsyncSession, auth_user: AuthenticatedUser, doc_id: UUID
) -> UploadedDocument:
    res = await db.execute(
        select(UploadedDocument).where(
            UploadedDocument.id == doc_id, UploadedDocument.user_id == auth_user.id
        )
    )
    doc = res.scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source document not found.")
    return doc


def _material_to_resp(mat: ExamMaterial, indexed_chunks: int = 0) -> ExamMaterialResponse:
    return ExamMaterialResponse(
        id=mat.id,
        document_id=mat.document_id,
        title=mat.title,
        degree=mat.degree,
        branch=mat.branch,
        semester=mat.semester,
        subject_name=mat.subject_name,
        subject_code=mat.subject_code,
        exam_type=mat.exam_type,
        page_count=mat.page_count,
        status=mat.status,
        error_message=mat.error_message,
        analysis_summary=mat.analysis_summary,
        detected_topics=mat.detected_topics_json or [],
        outline=mat.outline_json or [],
        definitions=mat.definitions_json or [],
        formulas=mat.formulas_json or [],
        examples=mat.examples_json or [],
        tables_diagrams=mat.tables_diagrams_json or [],
        indexed_chunks=indexed_chunks,
        created_at=mat.created_at,
        updated_at=mat.updated_at,
    )


def _question_to_resp(q: ExamQuestion, bookmarked_ids: set[UUID] | None = None) -> ExamQuestionResponse:
    return ExamQuestionResponse(
        id=q.id,
        bank_id=q.bank_id,
        material_id=q.material_id,
        question_type=q.question_type,
        unit_number=q.unit_number,
        topic_name=q.topic_name,
        question_text=q.question_text,
        answer_english=q.answer_english,
        answer_telugu=q.answer_telugu,
        additional_info=q.additional_info,
        options=q.options_json,
        correct_option=q.correct_option,
        explanation_english=q.explanation_english,
        explanation_telugu=q.explanation_telugu,
        difficulty=q.difficulty,
        priority=q.priority,
        marks=q.marks,
        source_document_name=q.source_document_name,
        source_page_number=q.source_page_number,
        source_section=q.source_section,
        is_completed=q.is_completed,
        is_bookmarked=(q.id in bookmarked_ids) if bookmarked_ids else False,
    )


async def _run_material_analysis(
    *,
    db: AsyncSession,
    mat: ExamMaterial,
    doc: UploadedDocument,
    file_path: Path,
    settings: Settings,
) -> int:
    """Extract structure, populate exam_topics, and index chunks into pgvector if embeddings configured."""
    mat.status = "analyzing"
    mat.error_message = None
    mat.updated_at = datetime.now(timezone.utc)
    await db.commit()

    try:
        analysis = await asyncio.wait_for(
            asyncio.to_thread(analyze_study_material, file_path, doc.extension, doc.filename),
            timeout=settings.rag_processing_timeout_seconds,
        )
    except (ScannedPDFError, DocumentExtractionError, DocumentValidationError) as exc:
        mat.status = "failed"
        mat.error_message = str(exc)
        mat.updated_at = datetime.now(timezone.utc)
        await db.commit()
        return 0
    except asyncio.TimeoutError:
        mat.status = "failed"
        mat.error_message = "Study material analysis timed out."
        mat.updated_at = datetime.now(timezone.utc)
        await db.commit()
        return 0
    except Exception:
        logger.exception("Unexpected exam material analysis error mat_id=%s", mat.id)
        await db.rollback()
        mat.status = "failed"
        mat.error_message = "Document analysis failed unexpectedly."
        mat.updated_at = datetime.now(timezone.utc)
        db.add(mat)
        await db.commit()
        return 0

    mat.page_count = analysis.extraction.page_count
    mat.analysis_summary = analysis.summary
    mat.outline_json = analysis.outline
    mat.definitions_json = analysis.structure.definitions
    mat.formulas_json = analysis.structure.formulas
    mat.examples_json = analysis.structure.examples
    mat.detected_topics_json = analysis.structure.topics
    mat.tables_diagrams_json = analysis.structure.tables_diagrams
    if not mat.subject_name and analysis.structure.detected_subject:
        mat.subject_name = analysis.structure.detected_subject[:160]

    # Replace auto-detected topics only (preserve user-edited topics if any exist)
    existing_edited = await db.execute(
        select(func.count(ExamTopic.id)).where(
            ExamTopic.material_id == mat.id, ExamTopic.is_user_edited.is_(True)
        )
    )
    if int(existing_edited.scalar() or 0) == 0:
        await db.execute(delete(ExamTopic).where(ExamTopic.material_id == mat.id))
        for u in analysis.structure.units:
            if u.topics:
                for topic in u.topics[:12]:
                    db.add(
                        ExamTopic(
                            material_id=mat.id,
                            user_id=mat.user_id,
                            unit_number=u.unit_number,
                            unit_title=u.unit_title,
                            topic_name=topic[:200],
                            page_start=u.page_start,
                            page_end=u.page_end,
                            importance_hint="Medium Priority",
                        )
                    )
            else:
                db.add(
                    ExamTopic(
                        material_id=mat.id,
                        user_id=mat.user_id,
                        unit_number=u.unit_number,
                        unit_title=u.unit_title,
                        topic_name=u.unit_title[:200],
                        page_start=u.page_start,
                        page_end=u.page_end,
                        importance_hint="Medium Priority",
                    )
                )

    # Also index chunks in existing pgvector table if embeddings are configured & not yet indexed
    existing_chunks_res = await db.execute(
        select(func.count(DocumentChunk.id)).where(
            DocumentChunk.document_id == doc.id, DocumentChunk.user_id == doc.user_id
        )
    )
    indexed_count = int(existing_chunks_res.scalar() or 0)
    if indexed_count == 0:
        try:
            emb = build_embedding_provider(settings)
            if emb.is_configured():
                chunks = chunk_segments(
                    analysis.extraction.segments,
                    chunk_size=settings.rag_chunk_size,
                    chunk_overlap=settings.rag_chunk_overlap,
                    max_chunks=settings.rag_max_chunks_per_doc,
                )
                if chunks:
                    vectors = await emb.embed_texts([c.content for c in chunks], task_type="document")
                    if len(vectors) == len(chunks):
                        db.add_all(
                            [
                                DocumentChunk(
                                    document_id=doc.id,
                                    user_id=doc.user_id,
                                    chunk_index=c.chunk_index,
                                    content=c.content,
                                    page_number=c.page_number,
                                    token_count=c.token_count,
                                    embedding=vec,
                                )
                                for c, vec in zip(chunks, vectors)
                            ]
                        )
                        doc.status = "ready"
                        doc.page_count = analysis.extraction.page_count
                        indexed_count = len(chunks)
        except Exception as exc:
            logger.warning("Optional pgvector indexing skipped for doc=%s: %s", doc.id, type(exc).__name__)

    mat.status = "ready"
    mat.error_message = None
    mat.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(mat)
    return indexed_count


@router.get("/status", response_model=ExamPrepStatusResponse)
async def exam_prep_status(settings: Settings = Depends(get_settings)) -> ExamPrepStatusResponse:
    ai = get_ai_status(settings)
    emb = get_embedding_status(settings)
    _, has_te_font = ensure_unicode_font()
    missing = sorted(set(ai["missing_env_vars"] + emb["missing_env_vars"]))
    return ExamPrepStatusResponse(
        ai_configured=ai["configured"],
        ai_provider=ai["provider"],
        ai_model=ai["model"],
        embeddings_configured=emb["configured"],
        telugu_pdf_font_available=has_te_font,
        supported_extensions=list(_EXAM_ALLOWED_EXTENSIONS),
        max_upload_size_mb=settings.max_upload_size_mb,
        missing_env_vars=[] if settings.is_production else missing,
    )


@router.post("/materials", response_model=ExamMaterialDetailResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(user_rate_limit_dependency("expensive"))])
async def upload_exam_material(
    file: UploadFile = File(...),
    degree: str = Form("BTech"),
    branch: str | None = Form(None),
    semester: str | None = Form(None),
    subject_name: str | None = Form(None),
    subject_code: str | None = Form(None),
    exam_type: str = Form("Semester Examination"),
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ExamMaterialDetailResponse:
    raw_name = Path(file.filename or "material").name
    ext_guess = Path(raw_name).suffix.lower()
    if ext_guess not in _EXAM_ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unsupported study material format '{ext_guess}'. Upload PDF, DOCX, PPTX, or TXT.",
        )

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
        code = status.HTTP_413_CONTENT_TOO_LARGE if len(content) > max_bytes else status.HTTP_422_UNPROCESSABLE_CONTENT
        raise HTTPException(status_code=code, detail=str(exc)) from exc

    safe_degree = degree if degree in {"BTech", "MBA", "Other"} else "BTech"
    doc_id = uuid4()
    storage_dir = _safe_storage_dir(settings, auth_user.id)
    storage_path = storage_dir / f"{doc_id}{ext}"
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

    mat = ExamMaterial(
        user_id=auth_user.id,
        document_id=doc.id,
        title=raw_name[:255],
        degree=safe_degree,
        branch=branch.strip()[:60] if branch and branch.strip() else None,
        semester=semester.strip()[:40] if semester and semester.strip() else None,
        subject_name=subject_name.strip()[:160] if subject_name and subject_name.strip() else None,
        subject_code=subject_code.strip()[:40] if subject_code and subject_code.strip() else None,
        exam_type=exam_type[:40] if exam_type else "Semester Examination",
        status="pending",
    )
    db.add(mat)
    await db.commit()
    await db.refresh(mat)

    indexed = await _run_material_analysis(db=db, mat=mat, doc=doc, file_path=storage_path, settings=settings)
    topics_res = await db.execute(
        select(ExamTopic).where(ExamTopic.material_id == mat.id, ExamTopic.user_id == auth_user.id).order_by(ExamTopic.unit_number, ExamTopic.created_at)
    )
    topics = [
        ExamTopicItem(
            id=t.id,
            unit_number=t.unit_number,
            unit_title=t.unit_title,
            topic_name=t.topic_name,
            page_start=t.page_start,
            page_end=t.page_end,
            importance_hint=t.importance_hint,
            is_user_edited=t.is_user_edited,
        )
        for t in topics_res.scalars().all()
    ]
    return ExamMaterialDetailResponse(**_material_to_resp(mat, indexed).model_dump(), topics=topics)


@router.get("/materials", response_model=list[ExamMaterialResponse], dependencies=[Depends(user_rate_limit_dependency("api"))])
async def list_exam_materials(
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ExamMaterialResponse]:
    res = await db.execute(
        select(ExamMaterial)
        .where(ExamMaterial.user_id == auth_user.id)
        .order_by(ExamMaterial.created_at.desc())
        .limit(100)
    )
    mats = list(res.scalars().all())
    if not mats:
        return []
    doc_ids = [m.document_id for m in mats]
    cnt_res = await db.execute(
        select(DocumentChunk.document_id, func.count(DocumentChunk.id))
        .where(DocumentChunk.user_id == auth_user.id, DocumentChunk.document_id.in_(doc_ids))
        .group_by(DocumentChunk.document_id)
    )
    counts = {row[0]: int(row[1]) for row in cnt_res.all()}
    return [_material_to_resp(m, counts.get(m.document_id, 0)) for m in mats]


@router.get("/materials/{material_id}", response_model=ExamMaterialDetailResponse, dependencies=[Depends(user_rate_limit_dependency("api"))])
async def get_exam_material_detail(
    material_id: UUID,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ExamMaterialDetailResponse:
    mat = await _get_owned_material(db, auth_user, material_id)
    cnt_res = await db.execute(
        select(func.count(DocumentChunk.id)).where(
            DocumentChunk.document_id == mat.document_id, DocumentChunk.user_id == auth_user.id
        )
    )
    indexed = int(cnt_res.scalar() or 0)
    t_res = await db.execute(
        select(ExamTopic)
        .where(ExamTopic.material_id == mat.id, ExamTopic.user_id == auth_user.id)
        .order_by(ExamTopic.unit_number, ExamTopic.created_at)
    )
    topics = [
        ExamTopicItem(
            id=t.id,
            unit_number=t.unit_number,
            unit_title=t.unit_title,
            topic_name=t.topic_name,
            page_start=t.page_start,
            page_end=t.page_end,
            importance_hint=t.importance_hint,
            is_user_edited=t.is_user_edited,
        )
        for t in t_res.scalars().all()
    ]
    return ExamMaterialDetailResponse(**_material_to_resp(mat, indexed).model_dump(), topics=topics)


@router.post("/materials/{material_id}/analyze", response_model=ExamMaterialDetailResponse, dependencies=[Depends(user_rate_limit_dependency("expensive"))])
async def reanalyze_exam_material(
    material_id: UUID,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ExamMaterialDetailResponse:
    mat = await _get_owned_material(db, auth_user, material_id)
    doc = await _get_owned_doc(db, auth_user, mat.document_id)
    file_path = _resolve_doc_file(settings, doc)
    indexed = await _run_material_analysis(db=db, mat=mat, doc=doc, file_path=file_path, settings=settings)
    t_res = await db.execute(
        select(ExamTopic)
        .where(ExamTopic.material_id == mat.id, ExamTopic.user_id == auth_user.id)
        .order_by(ExamTopic.unit_number, ExamTopic.created_at)
    )
    topics = [
        ExamTopicItem(
            id=t.id,
            unit_number=t.unit_number,
            unit_title=t.unit_title,
            topic_name=t.topic_name,
            page_start=t.page_start,
            page_end=t.page_end,
            importance_hint=t.importance_hint,
            is_user_edited=t.is_user_edited,
        )
        for t in t_res.scalars().all()
    ]
    return ExamMaterialDetailResponse(**_material_to_resp(mat, indexed).model_dump(), topics=topics)


@router.patch("/materials/{material_id}/topics", response_model=list[ExamTopicItem], dependencies=[Depends(user_rate_limit_dependency("api"))])
async def update_material_topics(
    material_id: UUID,
    payload: ExamTopicsUpdateRequest,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ExamTopicItem]:
    """Allow students to manually edit detected units and topics."""
    mat = await _get_owned_material(db, auth_user, material_id)
    await db.execute(
        delete(ExamTopic).where(ExamTopic.material_id == mat.id, ExamTopic.user_id == auth_user.id)
    )
    new_topics: list[ExamTopic] = []
    for item in payload.topics:
        t = ExamTopic(
            material_id=mat.id,
            user_id=auth_user.id,
            unit_number=item.unit_number,
            unit_title=item.unit_title.strip(),
            topic_name=item.topic_name.strip(),
            page_start=item.page_start,
            page_end=item.page_end,
            importance_hint=item.importance_hint,
            is_user_edited=True,
        )
        db.add(t)
        new_topics.append(t)
    await db.commit()
    return [
        ExamTopicItem(
            id=t.id,
            unit_number=t.unit_number,
            unit_title=t.unit_title,
            topic_name=t.topic_name,
            page_start=t.page_start,
            page_end=t.page_end,
            importance_hint=t.importance_hint,
            is_user_edited=t.is_user_edited,
        )
        for t in new_topics
    ]


@router.delete("/materials/{material_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response, dependencies=[Depends(user_rate_limit_dependency("api"))])
async def delete_exam_material(
    material_id: UUID,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    mat = await _get_owned_material(db, auth_user, material_id)
    doc = await _get_owned_doc(db, auth_user, mat.document_id)
    raw = Path(doc.storage_path)
    candidate = raw.resolve() if raw.is_absolute() else (Path.cwd() / raw).resolve()
    base = Path(settings.upload_storage_dir).resolve()
    await db.delete(mat)
    await db.delete(doc)
    await db.commit()
    if base in candidate.parents:
        candidate.unlink(missing_ok=True)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _load_unit_context(
    db: AsyncSession,
    auth_user: AuthenticatedUser,
    mat: ExamMaterial,
    doc: UploadedDocument,
    settings: Settings,
    unit_number: int | None,
) -> tuple[str, list[int], str | None]:
    page_start = page_end = None
    unit_title: str | None = None
    if unit_number is not None:
        t_res = await db.execute(
            select(ExamTopic).where(
                ExamTopic.material_id == mat.id,
                ExamTopic.user_id == auth_user.id,
                ExamTopic.unit_number == unit_number,
            )
        )
        unit_rows = list(t_res.scalars().all())
        if unit_rows:
            unit_title = unit_rows[0].unit_title
            starts = [r.page_start for r in unit_rows if r.page_start is not None]
            ends = [r.page_end for r in unit_rows if r.page_end is not None]
            page_start = min(starts) if starts else None
            page_end = max(ends) if ends else None

    file_path = _resolve_doc_file(settings, doc)
    extraction = await asyncio.to_thread(extract_document_text, file_path, doc.extension)
    context_text, valid_pages = build_unit_chunk_text(
        extraction.segments, page_start=page_start, page_end=page_end, max_chars=9000
    )
    return context_text, valid_pages, unit_title


@router.post("/questions/generate", response_model=ExamQuestionBankDetailResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(user_rate_limit_dependency("expensive"))])
async def generate_questions_endpoint(
    payload: GenerateQuestionsRequest,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ExamQuestionBankDetailResponse:
    mat = await _get_owned_material(db, auth_user, payload.material_id)
    if mat.status != "ready":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=mat.error_message or "Study material must finish analysis before generating questions.",
        )

    try:
        llm = build_llm_provider(settings)
        if not llm.is_configured():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="AI service is not configured.",
            )
    except ProviderNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI service is not configured.",
        ) from exc

    doc = await _get_owned_doc(db, auth_user, mat.document_id)
    try:
        context_text, valid_pages, detected_unit_title = await _load_unit_context(
            db, auth_user, mat, doc, settings, payload.unit_number
        )
    except (ScannedPDFError, DocumentExtractionError) as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    if not context_text.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="No readable source content found for the selected unit.",
        )

    try:
        batch = await generate_exam_questions(
            llm_provider=llm,
            document_name=doc.filename,
            context_text=context_text,
            valid_pages=valid_pages,
            question_type=payload.question_type,
            count=payload.count,
            language_preference=payload.language_preference,
            degree=mat.degree,
            branch=mat.branch,
            subject_name=mat.subject_name,
            exam_type=payload.exam_type,
            unit_number=payload.unit_number,
            unit_title=payload.unit_title or detected_unit_title,
            topics=payload.topics,
        )
    except ProviderTimeoutError as exc:
        raise HTTPException(status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail=str(exc)) from exc
    except (ProviderRequestError, ProviderNotConfiguredError) as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    unit_label = f" · Unit {payload.unit_number}" if payload.unit_number else ""
    type_label = payload.question_type.replace("_", " ").title()
    bank = ExamQuestionBank(
        material_id=mat.id,
        user_id=auth_user.id,
        title=f"{mat.subject_name or doc.filename}{unit_label} · {type_label}"[:220],
        unit_number=payload.unit_number,
        unit_title=payload.unit_title or detected_unit_title,
        question_type=payload.question_type,
        language_preference=payload.language_preference,
        exam_type=payload.exam_type,
        model_name=batch.model,
    )
    db.add(bank)
    await db.commit()
    await db.refresh(bank)

    db_questions: list[ExamQuestion] = []
    for item in batch.items:
        q = ExamQuestion(
            bank_id=bank.id,
            material_id=mat.id,
            user_id=auth_user.id,
            question_type=item.question_type,
            unit_number=item.unit_number,
            topic_name=item.topic_name,
            question_text=item.question_text,
            answer_english=item.answer_english,
            answer_telugu=item.answer_telugu,
            additional_info=item.additional_info,
            options_json=item.options,
            correct_option=item.correct_option,
            explanation_english=item.explanation_english,
            explanation_telugu=item.explanation_telugu,
            difficulty=item.difficulty,
            priority=item.priority,
            marks=item.marks,
            source_document_name=item.source_document_name,
            source_page_number=item.source_page_number,
            source_section=item.source_section,
        )
        db.add(q)
        db_questions.append(q)
    await db.commit()
    for q in db_questions:
        await db.refresh(q)

    await sync_unit_progress(db, user_id=auth_user.id, material_id=mat.id, unit_number=payload.unit_number or 0)

    return ExamQuestionBankDetailResponse(
        id=bank.id,
        material_id=bank.material_id,
        title=bank.title,
        unit_number=bank.unit_number,
        unit_title=bank.unit_title,
        question_type=bank.question_type,
        language_preference=bank.language_preference,
        exam_type=bank.exam_type,
        model_name=bank.model_name,
        question_count=len(db_questions),
        created_at=bank.created_at,
        disclaimer=EXAM_GROUNDING_DISCLAIMER,
        insufficient_evidence=batch.insufficient_evidence,
        questions=[_question_to_resp(q) for q in db_questions],
    )


@router.get("/question-banks", response_model=list[ExamQuestionBankSummaryResponse], dependencies=[Depends(user_rate_limit_dependency("api"))])
async def list_question_banks(
    material_id: UUID | None = None,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ExamQuestionBankSummaryResponse]:
    stmt = select(ExamQuestionBank).where(ExamQuestionBank.user_id == auth_user.id)
    if material_id:
        stmt = stmt.where(ExamQuestionBank.material_id == material_id)
    res = await db.execute(stmt.order_by(ExamQuestionBank.created_at.desc()).limit(100))
    banks = list(res.scalars().all())
    if not banks:
        return []
    cnt_res = await db.execute(
        select(ExamQuestion.bank_id, func.count(ExamQuestion.id))
        .where(
            ExamQuestion.user_id == auth_user.id,
            ExamQuestion.bank_id.in_([b.id for b in banks]),
        )
        .group_by(ExamQuestion.bank_id)
    )
    counts = {row[0]: int(row[1]) for row in cnt_res.all()}
    return [
        ExamQuestionBankSummaryResponse(
            id=b.id,
            material_id=b.material_id,
            title=b.title,
            unit_number=b.unit_number,
            unit_title=b.unit_title,
            question_type=b.question_type,
            language_preference=b.language_preference,
            exam_type=b.exam_type,
            model_name=b.model_name,
            question_count=counts.get(b.id, 0),
            created_at=b.created_at,
        )
        for b in banks
    ]


@router.get("/question-banks/{bank_id}", response_model=ExamQuestionBankDetailResponse, dependencies=[Depends(user_rate_limit_dependency("api"))])
async def get_question_bank(
    bank_id: UUID,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ExamQuestionBankDetailResponse:
    b_res = await db.execute(
        select(ExamQuestionBank).where(
            ExamQuestionBank.id == bank_id, ExamQuestionBank.user_id == auth_user.id
        )
    )
    bank = b_res.scalar_one_or_none()
    if bank is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question bank not found.")
    q_res = await db.execute(
        select(ExamQuestion)
        .where(ExamQuestion.bank_id == bank.id, ExamQuestion.user_id == auth_user.id)
        .order_by(ExamQuestion.created_at.asc())
    )
    questions = list(q_res.scalars().all())
    bm_res = await db.execute(
        select(ExamBookmark.question_id).where(ExamBookmark.user_id == auth_user.id)
    )
    bookmarked = set(bm_res.scalars().all())
    return ExamQuestionBankDetailResponse(
        id=bank.id,
        material_id=bank.material_id,
        title=bank.title,
        unit_number=bank.unit_number,
        unit_title=bank.unit_title,
        question_type=bank.question_type,
        language_preference=bank.language_preference,
        exam_type=bank.exam_type,
        model_name=bank.model_name,
        question_count=len(questions),
        created_at=bank.created_at,
        disclaimer=EXAM_GROUNDING_DISCLAIMER,
        questions=[_question_to_resp(q, bookmarked) for q in questions],
    )


@router.post("/question-banks/{bank_id}/regenerate", response_model=ExamQuestionBankDetailResponse, dependencies=[Depends(user_rate_limit_dependency("expensive"))])
async def regenerate_question_bank(
    bank_id: UUID,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ExamQuestionBankDetailResponse:
    b_res = await db.execute(
        select(ExamQuestionBank).where(
            ExamQuestionBank.id == bank_id, ExamQuestionBank.user_id == auth_user.id
        )
    )
    bank = b_res.scalar_one_or_none()
    if bank is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question bank not found.")

    mat = await _get_owned_material(db, auth_user, bank.material_id)
    doc = await _get_owned_doc(db, auth_user, mat.document_id)
    llm = build_llm_provider(settings)
    if not llm.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI service is not configured.",
        )

    context_text, valid_pages, detected_title = await _load_unit_context(
        db, auth_user, mat, doc, settings, bank.unit_number
    )
    cnt_res = await db.execute(select(func.count(ExamQuestion.id)).where(ExamQuestion.bank_id == bank.id))
    target_count = max(1, min(int(cnt_res.scalar() or 5), 10))
    batch = await generate_exam_questions(
        llm_provider=llm,
        document_name=doc.filename,
        context_text=context_text,
        valid_pages=valid_pages,
        question_type=bank.question_type,
        count=target_count,
        language_preference=bank.language_preference,
        degree=mat.degree,
        branch=mat.branch,
        subject_name=mat.subject_name,
        exam_type=bank.exam_type,
        unit_number=bank.unit_number,
        unit_title=bank.unit_title or detected_title,
    )
    if not batch.items:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Insufficient source evidence to regenerate questions for this unit.",
        )
    await db.execute(delete(ExamQuestion).where(ExamQuestion.bank_id == bank.id, ExamQuestion.user_id == auth_user.id))
    db_questions: list[ExamQuestion] = []
    for item in batch.items:
        q = ExamQuestion(
            bank_id=bank.id,
            material_id=mat.id,
            user_id=auth_user.id,
            question_type=item.question_type,
            unit_number=item.unit_number,
            topic_name=item.topic_name,
            question_text=item.question_text,
            answer_english=item.answer_english,
            answer_telugu=item.answer_telugu,
            additional_info=item.additional_info,
            options_json=item.options,
            correct_option=item.correct_option,
            explanation_english=item.explanation_english,
            explanation_telugu=item.explanation_telugu,
            difficulty=item.difficulty,
            priority=item.priority,
            marks=item.marks,
            source_document_name=item.source_document_name,
            source_page_number=item.source_page_number,
            source_section=item.source_section,
        )
        db.add(q)
        db_questions.append(q)
    bank.model_name = batch.model
    bank.updated_at = datetime.now(timezone.utc)
    await db.commit()
    for q in db_questions:
        await db.refresh(q)
    await sync_unit_progress(db, user_id=auth_user.id, material_id=mat.id, unit_number=bank.unit_number or 0)
    return ExamQuestionBankDetailResponse(
        id=bank.id,
        material_id=bank.material_id,
        title=bank.title,
        unit_number=bank.unit_number,
        unit_title=bank.unit_title,
        question_type=bank.question_type,
        language_preference=bank.language_preference,
        exam_type=bank.exam_type,
        model_name=bank.model_name,
        question_count=len(db_questions),
        created_at=bank.created_at,
        disclaimer=EXAM_GROUNDING_DISCLAIMER,
        questions=[_question_to_resp(q) for q in db_questions],
    )


@router.get("/question-banks/{bank_id}/export/pdf", dependencies=[Depends(user_rate_limit_dependency("api"))])
async def export_question_bank_pdf(
    bank_id: UUID,
    include_answers: bool = True,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    detail = await get_question_bank(bank_id, auth_user, db)
    pdf_bytes, has_te = build_question_bank_pdf(
        title=detail.title,
        subtitle=EXAM_GROUNDING_DISCLAIMER,
        items=[q.model_dump() for q in detail.questions],
        include_answers=include_answers,
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="sarvaai_qbank_{bank_id}.pdf"',
            "X-SarvaAI-Telugu-Font": "available" if has_te else "unavailable",
        },
    )


@router.patch("/questions/{question_id}/complete", response_model=ExamQuestionResponse, dependencies=[Depends(user_rate_limit_dependency("api"))])
async def toggle_question_complete(
    question_id: UUID,
    payload: QuestionCompleteRequest,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ExamQuestionResponse:
    res = await db.execute(
        select(ExamQuestion).where(ExamQuestion.id == question_id, ExamQuestion.user_id == auth_user.id)
    )
    q = res.scalar_one_or_none()
    if q is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found.")
    q.is_completed = payload.is_completed
    q.completed_at = datetime.now(timezone.utc) if payload.is_completed else None
    await db.commit()
    await db.refresh(q)
    await sync_unit_progress(db, user_id=auth_user.id, material_id=q.material_id, unit_number=q.unit_number or 0)
    await sync_unit_progress(db, user_id=auth_user.id, material_id=q.material_id, unit_number=0)
    return _question_to_resp(q)


@router.get("/bookmarks", response_model=list[BookmarkItemResponse], dependencies=[Depends(user_rate_limit_dependency("api"))])
async def list_bookmarks(
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[BookmarkItemResponse]:
    res = await db.execute(
        select(ExamBookmark, ExamQuestion)
        .join(ExamQuestion, ExamQuestion.id == ExamBookmark.question_id)
        .where(ExamBookmark.user_id == auth_user.id, ExamQuestion.user_id == auth_user.id)
        .order_by(ExamBookmark.created_at.desc())
    )
    return [
        BookmarkItemResponse(
            id=bm.id,
            question_id=bm.question_id,
            note=bm.note,
            created_at=bm.created_at,
            question=_question_to_resp(q, {q.id}),
        )
        for bm, q in res.all()
    ]


@router.post("/bookmarks", response_model=BookmarkItemResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(user_rate_limit_dependency("api"))])
async def create_bookmark(
    payload: BookmarkCreateRequest,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> BookmarkItemResponse:
    q_res = await db.execute(
        select(ExamQuestion).where(
            ExamQuestion.id == payload.question_id, ExamQuestion.user_id == auth_user.id
        )
    )
    q = q_res.scalar_one_or_none()
    if q is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found.")
    existing = await db.execute(
        select(ExamBookmark).where(
            ExamBookmark.user_id == auth_user.id, ExamBookmark.question_id == q.id
        )
    )
    bm = existing.scalar_one_or_none()
    if bm is None:
        bm = ExamBookmark(user_id=auth_user.id, question_id=q.id, note=payload.note)
        db.add(bm)
        await db.commit()
        await db.refresh(bm)
    return BookmarkItemResponse(
        id=bm.id,
        question_id=bm.question_id,
        note=bm.note,
        created_at=bm.created_at,
        question=_question_to_resp(q, {q.id}),
    )


@router.delete("/bookmarks/{bookmark_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response, dependencies=[Depends(user_rate_limit_dependency("api"))])
async def delete_bookmark(
    bookmark_id: UUID,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    res = await db.execute(
        select(ExamBookmark).where(
            ExamBookmark.id == bookmark_id, ExamBookmark.user_id == auth_user.id
        )
    )
    bm = res.scalar_one_or_none()
    if bm is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bookmark not found.")
    await db.delete(bm)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/mock-tests/generate", response_model=MockTestResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(user_rate_limit_dependency("expensive"))])
async def generate_mock_test_endpoint(
    payload: MockTestGenerateRequest,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> MockTestResponse:
    mat = await _get_owned_material(db, auth_user, payload.material_id)
    doc = await _get_owned_doc(db, auth_user, mat.document_id)

    q_res = await db.execute(
        select(ExamQuestion).where(
            ExamQuestion.material_id == mat.id, ExamQuestion.user_id == auth_user.id
        )
    )
    existing = [
        {
            "id": q.id,
            "question_type": q.question_type,
            "unit_number": q.unit_number,
            "topic_name": q.topic_name,
            "question_text": q.question_text,
            "options_json": q.options_json,
            "correct_option": q.correct_option,
            "answer_english": q.answer_english,
            "answer_telugu": q.answer_telugu,
            "explanation_english": q.explanation_english,
            "explanation_telugu": q.explanation_telugu,
            "difficulty": q.difficulty,
            "marks": q.marks,
            "source_document_name": q.source_document_name,
            "source_page_number": q.source_page_number,
            "source_section": q.source_section,
        }
        for q in q_res.scalars().all()
    ]

    matching_existing = filter_matching_questions(
        existing,
        question_types=payload.question_types,
        unit_number=payload.unit_number,
        difficulty=payload.difficulty,
    )
    needed_count = max(0, payload.question_count - len(matching_existing))
    scope_label = f"Unit {payload.unit_number}" if payload.unit_number is not None else "all units"
    types_label = ", ".join(t.replace("_", " ").upper() for t in payload.question_types)

    llm = None
    context_text = ""
    valid_pages: list[int] = []

    if needed_count > 0:
        if mat.status != "ready":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    mat.error_message
                    or f"Study material must finish analysis before generating {needed_count} additional mock test question(s)."
                ),
            )

        try:
            cand = build_llm_provider(settings)
            if not cand.is_configured():
                if not matching_existing:
                    raise HTTPException(
                        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                        detail=(
                            f"AI generation service is not configured, and no saved "
                            f"{types_label} questions were found for {scope_label}. "
                            "Generate matching question banks once AI generation is configured."
                        ),
                    )
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=(
                        f"Insufficient saved questions: found {len(matching_existing)} of {payload.question_count} "
                        f"matching {types_label} question(s) for {scope_label}, and AI generation is not "
                        f"configured to generate the remaining {needed_count}."
                    ),
                )
            llm = cand
        except ProviderNotConfiguredError as exc:
            logger.warning("Mock test AI provider not configured: %s", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="AI service is not configured.",
            ) from exc

        try:
            context_text, valid_pages, _ = await _load_unit_context(
                db, auth_user, mat, doc, settings, payload.unit_number
            )
        except (ScannedPDFError, DocumentExtractionError) as exc:
            logger.warning(
                "Mock test context extraction failed for material=%s unit=%s: %s",
                mat.id,
                payload.unit_number,
                exc,
            )
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Could not extract readable content from study material for {scope_label}: {exc}",
            ) from exc

        if not context_text.strip():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"No readable source content found for {scope_label} in '{doc.filename}' to generate "
                    f"{needed_count} mock test question(s). Try selecting All Units or re-analyzing the material."
                ),
            )

    try:
        build_res = await build_mock_test_result(
            existing_questions=matching_existing,
            llm_provider=llm,
            document_name=doc.filename,
            context_text=context_text,
            valid_pages=valid_pages,
            difficulty=payload.difficulty,
            question_count=payload.question_count,
            question_types=payload.question_types,
            language_preference=payload.language_preference,
            degree=mat.degree,
            branch=mat.branch,
            subject_name=mat.subject_name,
            unit_number=payload.unit_number,
        )
    except ProviderTimeoutError as exc:
        logger.warning(
            "Mock test AI generation timed out for material=%s unit=%s: %s",
            mat.id,
            payload.unit_number,
            exc,
        )
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=(
                "AI provider timed out while generating mock test questions. "
                "Please try again or reduce the requested question count."
            ),
        ) from exc
    except (ProviderRequestError, ProviderNotConfiguredError) as exc:
        logger.warning(
            "Mock test AI generation failed for material=%s unit=%s: %s",
            mat.id,
            payload.unit_number,
            exc,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"AI provider request failed while generating mock test questions: {exc}",
        ) from exc

    test_questions = build_res.questions
    total_marks = build_res.total_marks
    model_used = build_res.model_used

    if not test_questions:
        if build_res.validation_errors:
            details = "; ".join(build_res.validation_errors)
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"Question validation failed for {types_label} ({details}). "
                    "Please retry or adjust the selected question types."
                ),
            )
        if build_res.insufficient_evidence:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"Insufficient source content in '{doc.filename}' ({scope_label}) to generate "
                    f"{types_label} mock test questions. Try selecting All Units or uploading more detailed notes."
                ),
            )
        if existing:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"Insufficient matching questions: your {len(existing)} saved question(s) do not match "
                    f"{types_label} ({scope_label}), and AI generation returned no valid questions."
                ),
            )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"No question bank found for '{doc.filename}' ({scope_label}), and AI generation returned "
                "no valid mock test questions."
            ),
        )

    title = payload.title or f"{mat.subject_name or doc.filename} Mock Test ({payload.difficulty})"
    mock = ExamMockTest(
        material_id=mat.id,
        user_id=auth_user.id,
        title=title[:220],
        difficulty=payload.difficulty,
        total_marks=total_marks,
        question_count=len(test_questions),
        units_json=[payload.unit_number] if payload.unit_number else None,
        question_types_json=payload.question_types,
        questions_json=test_questions,
        language_preference=payload.language_preference,
        model_name=model_used,
    )
    db.add(mock)
    await db.commit()
    await db.refresh(mock)

    return MockTestResponse(
        id=mock.id,
        material_id=mock.material_id,
        title=mock.title,
        difficulty=mock.difficulty,
        total_marks=mock.total_marks,
        question_count=mock.question_count,
        question_types=mock.question_types_json or [],
        questions=mock.questions_json,
        language_preference=mock.language_preference,
        created_at=mock.created_at,
    )


@router.get("/mock-tests", response_model=list[MockTestResponse], dependencies=[Depends(user_rate_limit_dependency("api"))])
async def list_mock_tests(
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[MockTestResponse]:
    res = await db.execute(
        select(ExamMockTest)
        .where(ExamMockTest.user_id == auth_user.id)
        .order_by(ExamMockTest.created_at.desc())
        .limit(50)
    )
    return [
        MockTestResponse(
            id=m.id,
            material_id=m.material_id,
            title=m.title,
            difficulty=m.difficulty,
            total_marks=m.total_marks,
            question_count=m.question_count,
            question_types=m.question_types_json or [],
            questions=m.questions_json,
            language_preference=m.language_preference,
            created_at=m.created_at,
        )
        for m in res.scalars().all()
    ]


@router.get("/mock-tests/{test_id}/export/pdf", dependencies=[Depends(user_rate_limit_dependency("api"))])
async def export_mock_test_pdf(
    test_id: UUID,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    res = await db.execute(
        select(ExamMockTest).where(ExamMockTest.id == test_id, ExamMockTest.user_id == auth_user.id)
    )
    mock = res.scalar_one_or_none()
    if mock is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mock test not found.")
    pdf_bytes, has_te = build_question_bank_pdf(
        title=mock.title,
        subtitle=f"Difficulty: {mock.difficulty} | Total Marks: {mock.total_marks}",
        items=mock.questions_json,
        include_answers=False,
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="sarvaai_mock_test_{test_id}.pdf"',
            "X-SarvaAI-Telugu-Font": "available" if has_te else "unavailable",
        },
    )


@router.post("/mock-tests/{test_id}/submit", response_model=MockTestAttemptResponse, dependencies=[Depends(user_rate_limit_dependency("api"))])
async def submit_mock_test(
    test_id: UUID,
    payload: MockTestSubmitRequest,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> MockTestAttemptResponse:
    res = await db.execute(
        select(ExamMockTest).where(ExamMockTest.id == test_id, ExamMockTest.user_id == auth_user.id)
    )
    mock = res.scalar_one_or_none()
    if mock is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mock test not found.")

    llm = None
    try:
        cand = build_llm_provider(settings)
        if cand.is_configured():
            llm = cand
    except ProviderNotConfiguredError:
        llm = None

    ev = await evaluate_mock_test(
        questions=mock.questions_json,
        submitted_answers=payload.answers,
        llm_provider=llm,
    )
    attempt = ExamTestAttempt(
        test_id=mock.id,
        user_id=auth_user.id,
        answers_json=payload.answers,
        evaluation_json=ev.evaluations,
        objective_score=ev.objective_score,
        descriptive_score=ev.descriptive_score,
        total_score=ev.total_score,
        max_score=ev.max_score,
        weak_topics_json=ev.weak_topics,
    )
    db.add(attempt)
    await db.commit()
    await db.refresh(attempt)

    pct = (ev.total_score / ev.max_score * 100.0) if ev.max_score > 0 else 0.0
    await sync_unit_progress(db, user_id=auth_user.id, material_id=mock.material_id, unit_number=0, score_percent=pct)

    return MockTestAttemptResponse(
        id=attempt.id,
        test_id=attempt.test_id,
        objective_score=attempt.objective_score,
        descriptive_score=attempt.descriptive_score,
        total_score=attempt.total_score,
        max_score=attempt.max_score,
        percentage=round(pct, 2),
        weak_topics=ev.weak_topics,
        evaluations=ev.evaluations,
        disclaimer=EVALUATION_DISCLAIMER,
        submitted_at=attempt.submitted_at,
    )


@router.get("/attempts/{attempt_id}/export/pdf", dependencies=[Depends(user_rate_limit_dependency("api"))])
async def export_attempt_pdf(
    attempt_id: UUID,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    res = await db.execute(
        select(ExamTestAttempt, ExamMockTest)
        .join(ExamMockTest, ExamMockTest.id == ExamTestAttempt.test_id)
        .where(ExamTestAttempt.id == attempt_id, ExamTestAttempt.user_id == auth_user.id)
    )
    row = res.first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test attempt not found.")
    attempt, mock = row
    pdf_bytes, has_te = build_attempt_result_pdf(
        test_title=mock.title,
        objective_score=attempt.objective_score,
        descriptive_score=attempt.descriptive_score,
        total_score=attempt.total_score,
        max_score=attempt.max_score,
        weak_topics=attempt.weak_topics_json or [],
        evaluations=attempt.evaluation_json,
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="sarvaai_result_{attempt_id}.pdf"',
            "X-SarvaAI-Telugu-Font": "available" if has_te else "unavailable",
        },
    )


@router.get("/progress", response_model=ExamProgressSummaryResponse, dependencies=[Depends(user_rate_limit_dependency("api"))])
async def get_exam_progress(
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ExamProgressSummaryResponse:
    total_mats = int(
        (await db.execute(select(func.count(ExamMaterial.id)).where(ExamMaterial.user_id == auth_user.id))).scalar() or 0
    )
    total_banks = int(
        (await db.execute(select(func.count(ExamQuestionBank.id)).where(ExamQuestionBank.user_id == auth_user.id))).scalar() or 0
    )
    total_q = int(
        (await db.execute(select(func.count(ExamQuestion.id)).where(ExamQuestion.user_id == auth_user.id))).scalar() or 0
    )
    comp_q = int(
        (
            await db.execute(
                select(func.count(ExamQuestion.id)).where(
                    ExamQuestion.user_id == auth_user.id, ExamQuestion.is_completed.is_(True)
                )
            )
        ).scalar()
        or 0
    )
    bm_q = int(
        (await db.execute(select(func.count(ExamBookmark.id)).where(ExamBookmark.user_id == auth_user.id))).scalar() or 0
    )
    att_res = await db.execute(select(ExamTestAttempt).where(ExamTestAttempt.user_id == auth_user.id))
    attempts = list(att_res.scalars().all())
    pcts = [a.total_score / a.max_score * 100.0 for a in attempts if a.max_score > 0]
    avg_pct = round(sum(pcts) / len(pcts), 2) if pcts else None

    p_res = await db.execute(
        select(ExamProgress, ExamMaterial.title)
        .join(ExamMaterial, ExamMaterial.id == ExamProgress.material_id)
        .where(ExamProgress.user_id == auth_user.id)
        .order_by(ExamProgress.updated_at.desc())
    )
    units = [
        ProgressUnitItem(
            material_id=p.material_id,
            material_title=title,
            unit_number=p.unit_number,
            questions_total=p.questions_total,
            questions_completed=p.questions_completed,
            completion_percent=round(p.questions_completed / p.questions_total * 100.0, 1) if p.questions_total > 0 else 0.0,
            attempts_count=p.attempts_count,
            best_score_percent=p.best_score_percent,
            last_studied_at=p.last_studied_at,
        )
        for p, title in p_res.all()
    ]
    return ExamProgressSummaryResponse(
        total_materials=total_mats,
        total_question_banks=total_banks,
        total_questions=total_q,
        completed_questions=comp_q,
        bookmarked_questions=bm_q,
        total_mock_attempts=len(attempts),
        average_score_percent=avg_pct,
        units=units,
    )
