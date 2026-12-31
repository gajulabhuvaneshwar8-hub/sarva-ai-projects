"""Protected, strictly user-isolated Data Analysis endpoints (/api/v1/analytics)."""

from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.database import get_db
from app.models.entities import UploadedDocument
from app.schemas.analytics import (
    AnalyticsStatusResponse,
    ChartDataRequest,
    ChartDataResponse,
    DatasetAnalysisResponse,
    DatasetInsightsRequest,
    DatasetInsightsResponse,
    DatasetItemResponse,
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
    ProviderNotConfiguredError,
    build_llm_provider,
    get_ai_status,
)
from app.services.analytics.service import (
    ALLOWED_DATASET_EXTENSIONS,
    MAX_COLS,
    MAX_ROWS,
    DatasetValidationError,
    analyze_dataframe,
    build_chart_data,
    generate_dataset_insights,
    parse_dataset_file,
    validate_magic_bytes,
)

router = APIRouter(
    prefix="/analytics",
    tags=["Data Analysis"],
    dependencies=[Depends(rate_limit_dependency("api"))],
)


def _user_dataset_dir(settings: Settings, user_id: UUID) -> Path:
    base = Path(settings.upload_storage_dir).resolve()
    target = (base / str(user_id)).resolve()
    if base not in target.parents:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid storage path.")
    target.mkdir(parents=True, exist_ok=True)
    return target


async def _get_owned_dataset(
    db: AsyncSession,
    auth_user: AuthenticatedUser,
    dataset_id: UUID,
) -> UploadedDocument:
    result = await db.execute(
        select(UploadedDocument).where(
            UploadedDocument.id == dataset_id,
            UploadedDocument.user_id == auth_user.id,
            UploadedDocument.extension.in_(ALLOWED_DATASET_EXTENSIONS),
        )
    )
    doc = result.scalar_one_or_none()
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Dataset not found.",
        )
    return doc


def _to_item(doc: UploadedDocument) -> DatasetItemResponse:
    return DatasetItemResponse(
        id=doc.id,
        filename=doc.filename,
        extension=doc.extension,
        size_bytes=doc.size_bytes,
        status=doc.status,
        created_at=doc.created_at,
    )


def _resolve_safe_file(settings: Settings, doc: UploadedDocument) -> Path:
    base = Path(settings.upload_storage_dir).resolve()
    file_path = Path(doc.storage_path).resolve()
    if base not in file_path.parents or not file_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Dataset file is unavailable on server storage.",
        )
    return file_path


@router.get("/status", response_model=AnalyticsStatusResponse)
async def analytics_status(
    settings: Settings = Depends(get_settings),
) -> AnalyticsStatusResponse:
    ai = get_ai_status(settings)
    return AnalyticsStatusResponse(
        supported_extensions=list(ALLOWED_DATASET_EXTENSIONS),
        max_upload_size_mb=settings.max_upload_size_mb,
        max_rows=MAX_ROWS,
        max_columns=MAX_COLS,
        ai_configured=ai["configured"],
    )


@router.post(
    "/datasets/upload",
    response_model=DatasetAnalysisResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(user_rate_limit_dependency("expensive"))],
)
async def upload_and_analyze_dataset(
    file: UploadFile = File(...),
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> DatasetAnalysisResponse:
    raw_name = Path(file.filename or "dataset").name
    ext = Path(raw_name).suffix.lower()
    if ext not in ALLOWED_DATASET_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unsupported file format '{ext}'. Upload a .csv, .xlsx, or .xls file.",
        )

    max_bytes = settings.max_upload_size_mb * 1024 * 1024
    content = await file.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Dataset exceeds the {settings.max_upload_size_mb} MB upload limit.",
        )

    try:
        validate_magic_bytes(content, ext)
    except DatasetValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    doc_id = uuid4()
    user_dir = _user_dataset_dir(settings, auth_user.id)
    storage_path = user_dir / f"{doc_id}{ext}"
    storage_path.write_bytes(content)

    try:
        df = parse_dataset_file(storage_path, ext)
        analysis = analyze_dataframe(df)
    except DatasetValidationError as exc:
        storage_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except Exception:
        storage_path.unlink(missing_ok=True)
        raise

    await ensure_user_profile(db, auth_user)
    doc = UploadedDocument(
        id=doc_id,
        user_id=auth_user.id,
        filename=raw_name[:255],
        storage_path=str(storage_path),
        mime_type=(file.content_type or "application/octet-stream")[:120],
        extension=ext,
        size_bytes=len(content),
        page_count=analysis["row_count"],
        status="ready",
    )
    db.add(doc)
    await db.commit()
    await db.refresh(doc)

    return DatasetAnalysisResponse(dataset=_to_item(doc), **analysis)


@router.get(
    "/datasets",
    response_model=list[DatasetItemResponse],
    dependencies=[Depends(user_rate_limit_dependency("api"))],
)
async def list_datasets(
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[DatasetItemResponse]:
    result = await db.execute(
        select(UploadedDocument)
        .where(
            UploadedDocument.user_id == auth_user.id,
            UploadedDocument.extension.in_(ALLOWED_DATASET_EXTENSIONS),
        )
        .order_by(UploadedDocument.created_at.desc())
        .limit(100)
    )
    return [_to_item(doc) for doc in result.scalars().all()]


@router.get(
    "/datasets/{dataset_id}/analyze",
    response_model=DatasetAnalysisResponse,
    dependencies=[Depends(user_rate_limit_dependency("api"))],
)
async def get_dataset_analysis(
    dataset_id: UUID,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> DatasetAnalysisResponse:
    doc = await _get_owned_dataset(db, auth_user, dataset_id)
    file_path = _resolve_safe_file(settings, doc)
    try:
        df = parse_dataset_file(file_path, doc.extension)
        analysis = analyze_dataframe(df)
    except DatasetValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    return DatasetAnalysisResponse(dataset=_to_item(doc), **analysis)


@router.post(
    "/datasets/{dataset_id}/chart",
    response_model=ChartDataResponse,
    dependencies=[Depends(user_rate_limit_dependency("api"))],
)
async def get_dataset_chart(
    dataset_id: UUID,
    payload: ChartDataRequest,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ChartDataResponse:
    doc = await _get_owned_dataset(db, auth_user, dataset_id)
    file_path = _resolve_safe_file(settings, doc)
    try:
        df = parse_dataset_file(file_path, doc.extension)
        chart = build_chart_data(
            df,
            chart_type=payload.chart_type,
            x_column=payload.x_column,
            y_column=payload.y_column,
            aggregation=payload.aggregation,
            bins=payload.bins,
        )
    except DatasetValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    return ChartDataResponse(**chart)


@router.post(
    "/datasets/{dataset_id}/insights",
    response_model=DatasetInsightsResponse,
    dependencies=[Depends(user_rate_limit_dependency("expensive"))],
)
async def get_dataset_insights(
    dataset_id: UUID,
    payload: DatasetInsightsRequest,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> DatasetInsightsResponse:
    doc = await _get_owned_dataset(db, auth_user, dataset_id)
    file_path = _resolve_safe_file(settings, doc)
    try:
        df = parse_dataset_file(file_path, doc.extension)
        analysis = analyze_dataframe(df)
    except DatasetValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    llm_provider = None
    try:
        candidate = build_llm_provider(settings)
        if candidate.is_configured():
            llm_provider = candidate
    except ProviderNotConfiguredError:
        llm_provider = None

    insights = await generate_dataset_insights(
        filename=doc.filename,
        analysis=analysis,
        language_preference=payload.language,
        question=payload.question.strip() if payload.question else None,
        llm_provider=llm_provider,
    )
    return DatasetInsightsResponse(
        dataset_id=doc.id,
        ai_available=insights.ai_available,
        note=insights.note,
        sections=insights.sections,
        model_name=insights.model_name,
    )


@router.delete(
    "/datasets/{dataset_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    dependencies=[Depends(user_rate_limit_dependency("api"))],
)
async def delete_dataset(
    dataset_id: UUID,
    request: Request,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    doc = await _get_owned_dataset(db, auth_user, dataset_id)
    storage_path = Path(doc.storage_path).resolve()
    base = Path(settings.upload_storage_dir).resolve()
    await db.delete(doc)
    await db.commit()
    if base in storage_path.parents:
        storage_path.unlink(missing_ok=True)
    await record_audit_event(
        db,
        user_id=auth_user.id,
        action="dataset.deleted",
        resource_type="uploaded_document",
        resource_id=str(dataset_id),
        request=request,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
