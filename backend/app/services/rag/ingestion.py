"""Safe document validation and text extraction preserving page/slide numbers."""

from dataclasses import dataclass
import io
from pathlib import Path
import re
import zipfile

from docx import Document as DocxDocument
import openpyxl
import pandas as pd
from pptx import Presentation
from pypdf import PdfReader

SUPPORTED_DOCUMENT_EXTENSIONS = (".pdf", ".docx", ".txt", ".pptx", ".csv", ".xlsx")

ALLOWED_MIME_TYPES: dict[str, set[str]] = {
    ".pdf": {"application/pdf", "application/x-pdf"},
    ".docx": {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/zip",
        "application/octet-stream",
    },
    ".pptx": {
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "application/zip",
        "application/octet-stream",
    },
    ".xlsx": {
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/zip",
        "application/octet-stream",
    },
    ".txt": {"text/plain", "text/markdown", "application/octet-stream"},
    ".csv": {
        "text/csv",
        "application/csv",
        "text/plain",
        "application/vnd.ms-excel",
        "application/octet-stream",
    },
}

_PDF_MAGIC = b"%PDF-"
_ZIP_MAGIC = b"PK\x03\x04"

# Archive bomb limits for OOXML (.docx, .pptx, .xlsx)
_MAX_ZIP_ENTRIES = 2000
_MAX_ZIP_UNCOMPRESSED_BYTES = 50 * 1024 * 1024  # 50 MB
_MAX_ZIP_COMPRESSION_RATIO = 120.0
_MAX_SPREADSHEET_ROWS = 5000
_MIN_PDF_TEXT_CHARS = 20


class DocumentValidationError(Exception):
    """Raised when an uploaded document fails format, MIME, or safety checks."""


class DocumentExtractionError(Exception):
    """Raised when text cannot be safely extracted from a document."""


class ScannedPDFError(DocumentExtractionError):
    """Raised honestly when a PDF contains no extractable text and requires OCR."""


@dataclass(frozen=True)
class ExtractedSegment:
    """Extracted normalized text anchored to a 1-based page/slide/sheet when available."""

    text: str
    page_number: int | None
    label: str | None = None


@dataclass(frozen=True)
class ExtractionResult:
    segments: list[ExtractedSegment]
    page_count: int | None
    page_unit: str | None  # "page" | "slide" | "sheet" | None


def normalize_text(raw: str) -> str:
    """Normalize extracted text while preserving paragraph boundaries and Unicode (Telugu/English)."""
    if not raw:
        return ""
    # Remove null bytes and non-printable control chars except \n and \t
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", raw)
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    # Collapse trailing/leading horizontal whitespace per line
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in cleaned.split("\n")]
    normalized = "\n".join(lines)
    # Collapse 3+ consecutive newlines down to paragraph break
    normalized = re.sub(r"\n{3,}", "\n\n", normalized)
    return normalized.strip()


def _check_zip_safety(content: bytes, required_member: str, ext: str) -> None:
    """Guard against ZIP bombs, encrypted archives, and mismatched OOXML files."""
    if not content.startswith(_ZIP_MAGIC):
        raise DocumentValidationError(f"File content does not match a valid {ext} archive.")
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            infos = zf.infolist()
            if len(infos) > _MAX_ZIP_ENTRIES:
                raise DocumentValidationError(
                    f"Archive contains too many entries ({len(infos)}); rejected for safety."
                )
            total_uncompressed = 0
            names = set()
            for info in infos:
                # Reject absolute or path-traversal zip entries
                if info.filename.startswith("/") or ".." in Path(info.filename).parts:
                    raise DocumentValidationError("Unsafe file path detected inside archive.")
                if info.flag_bits & 0x1:
                    raise DocumentValidationError(
                        f"Password-protected {ext} files are not supported."
                    )
                total_uncompressed += info.file_size
                if total_uncompressed > _MAX_ZIP_UNCOMPRESSED_BYTES:
                    raise DocumentValidationError(
                        "Archive uncompressed size exceeds the safe processing limit (50 MB)."
                    )
                if info.compress_size > 0:
                    ratio = info.file_size / info.compress_size
                    if ratio > _MAX_ZIP_COMPRESSION_RATIO and info.file_size > 1_000_000:
                        raise DocumentValidationError(
                            "Suspicious archive compression ratio detected; rejected for safety."
                        )
                names.add(info.filename)
            if required_member not in names:
                raise DocumentValidationError(
                    f"Uploaded file is not a valid {ext} document (missing expected structure)."
                )
    except DocumentValidationError:
        raise
    except zipfile.BadZipFile as exc:
        raise DocumentValidationError(f"Corrupted or invalid {ext} archive.") from exc


def validate_document_upload(
    *,
    filename: str,
    content_type: str | None,
    content: bytes,
    max_size_bytes: int,
) -> tuple[str, str]:
    """Validate extension, MIME type, size limit, and file signature. Returns (extension, safe_mime)."""
    safe_name = Path(filename or "document").name
    ext = Path(safe_name).suffix.lower()
    if ext not in SUPPORTED_DOCUMENT_EXTENSIONS:
        raise DocumentValidationError(
            f"Unsupported file format '{ext or 'unknown'}'. "
            f"Supported: {', '.join(SUPPORTED_DOCUMENT_EXTENSIONS)}."
        )
    if not content:
        raise DocumentValidationError("Uploaded file is empty.")
    if len(content) > max_size_bytes:
        limit_mb = max_size_bytes // (1024 * 1024)
        raise DocumentValidationError(f"File exceeds the {limit_mb} MB upload limit.")

    mime = (content_type or "application/octet-stream").split(";")[0].strip().lower()
    allowed_mimes = ALLOWED_MIME_TYPES[ext]
    if mime not in allowed_mimes:
        raise DocumentValidationError(
            f"MIME type '{mime}' does not match expected type for {ext} files."
        )

    if ext == ".pdf":
        if not content.startswith(_PDF_MAGIC):
            raise DocumentValidationError("File signature does not match a valid PDF document.")
    elif ext == ".docx":
        _check_zip_safety(content, "word/document.xml", ext)
    elif ext == ".pptx":
        _check_zip_safety(content, "ppt/presentation.xml", ext)
    elif ext == ".xlsx":
        _check_zip_safety(content, "xl/workbook.xml", ext)
    elif ext in {".txt", ".csv"}:
        if b"\x00" in content[:4096]:
            raise DocumentValidationError(
                f"Binary content detected; file is not a valid {ext} text document."
            )

    return ext, mime[:120]


def _extract_pdf(file_path: Path) -> ExtractionResult:
    try:
        reader = PdfReader(str(file_path))
    except Exception as exc:
        raise DocumentExtractionError("Could not read PDF file. It may be corrupted.") from exc

    if reader.is_encrypted:
        raise DocumentExtractionError(
            "Password-protected PDFs are not supported. Upload an unlocked copy."
        )

    total_pages = len(reader.pages)
    if total_pages == 0:
        raise DocumentExtractionError("PDF contains zero pages.")

    segments: list[ExtractedSegment] = []
    total_chars = 0
    for idx, page in enumerate(reader.pages, start=1):
        try:
            raw_text = page.extract_text() or ""
        except Exception:
            raw_text = ""
        text = normalize_text(raw_text)
        if text:
            total_chars += len(re.sub(r"\s+", "", text))
            segments.append(ExtractedSegment(text=text, page_number=idx, label=f"Page {idx}"))

    if total_chars < _MIN_PDF_TEXT_CHARS:
        raise ScannedPDFError(
            "This PDF appears to be scanned or image-only with little/no extractable text. "
            "OCR is required before it can be indexed for RAG."
        )

    return ExtractionResult(segments=segments, page_count=total_pages, page_unit="page")


def _extract_docx(file_path: Path) -> ExtractionResult:
    try:
        doc = DocxDocument(str(file_path))
    except Exception as exc:
        raise DocumentExtractionError("Could not parse DOCX file.") from exc

    parts: list[str] = []
    for para in doc.paragraphs:
        t = para.text.strip()
        if t:
            parts.append(t)
    for table in doc.tables:
        for row in table.rows:
            row_vals = [cell.text.strip().replace("\n", " ") for cell in row.cells]
            if any(row_vals):
                parts.append(" | ".join(row_vals))

    combined = normalize_text("\n\n".join(parts))
    if not combined:
        raise DocumentExtractionError("No readable text found in DOCX file.")
    # DOCX pagination is layout-dependent; keep page_number=None honestly.
    return ExtractionResult(
        segments=[ExtractedSegment(text=combined, page_number=None, label=None)],
        page_count=None,
        page_unit=None,
    )


def _extract_pptx(file_path: Path) -> ExtractionResult:
    try:
        prs = Presentation(str(file_path))
    except Exception as exc:
        raise DocumentExtractionError("Could not parse PPTX file.") from exc

    total_slides = len(prs.slides)
    if total_slides == 0:
        raise DocumentExtractionError("Presentation contains zero slides.")

    segments: list[ExtractedSegment] = []
    for idx, slide in enumerate(prs.slides, start=1):
        slide_parts: list[str] = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    text = para.text.strip()
                    if text:
                        slide_parts.append(text)
            if shape.has_table:
                for row in shape.table.rows:
                    row_vals = [cell.text.strip().replace("\n", " ") for cell in row.cells]
                    if any(row_vals):
                        slide_parts.append(" | ".join(row_vals))
        slide_text = normalize_text("\n".join(slide_parts))
        if slide_text:
            segments.append(
                ExtractedSegment(text=slide_text, page_number=idx, label=f"Slide {idx}")
            )

    if not segments:
        raise DocumentExtractionError("No readable text found in PPTX slides.")
    return ExtractionResult(segments=segments, page_count=total_slides, page_unit="slide")


def _extract_txt(file_path: Path) -> ExtractionResult:
    raw = file_path.read_bytes()
    try:
        decoded = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        decoded = raw.decode("latin-1", errors="replace")
    text = normalize_text(decoded)
    if not text:
        raise DocumentExtractionError("Uploaded text file is empty or contains only whitespace.")
    return ExtractionResult(
        segments=[ExtractedSegment(text=text, page_number=None, label=None)],
        page_count=None,
        page_unit=None,
    )


def _extract_csv(file_path: Path) -> ExtractionResult:
    try:
        try:
            df = pd.read_csv(
                file_path, nrows=_MAX_SPREADSHEET_ROWS, encoding="utf-8-sig", low_memory=False
            )
        except UnicodeDecodeError:
            df = pd.read_csv(
                file_path, nrows=_MAX_SPREADSHEET_ROWS, encoding="latin-1", low_memory=False
            )
    except Exception as exc:
        raise DocumentExtractionError("Could not parse CSV file.") from exc

    if df.empty or len(df.columns) == 0:
        raise DocumentExtractionError("CSV file contains no readable rows or columns.")

    lines = [f"Columns: {', '.join(str(c) for c in df.columns)}"]
    for row_idx, (_, row) in enumerate(df.iterrows(), start=1):
        pairs = [f"{col}: {val}" for col, val in row.items() if pd.notna(val)]
        if pairs:
            lines.append(f"Row {row_idx} | " + " ; ".join(pairs))
    text = normalize_text("\n".join(lines))
    return ExtractionResult(
        segments=[ExtractedSegment(text=text, page_number=None, label="CSV Table")],
        page_count=1,
        page_unit=None,
    )


def _extract_xlsx(file_path: Path) -> ExtractionResult:
    try:
        wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    except Exception as exc:
        raise DocumentExtractionError("Could not parse XLSX workbook.") from exc

    segments: list[ExtractedSegment] = []
    sheet_count = 0
    try:
        for idx, sheet_name in enumerate(wb.sheetnames, start=1):
            sheet_count = idx
            ws = wb[sheet_name]
            rows_out: list[str] = [f"Sheet: {sheet_name}"]
            headers: list[str] | None = None
            for row_num, row in enumerate(ws.iter_rows(values_only=True), start=1):
                if row_num > _MAX_SPREADSHEET_ROWS + 1:
                    break
                if all(v is None or str(v).strip() == "" for v in row):
                    continue
                if headers is None:
                    headers = [
                        str(v).strip() if v is not None and str(v).strip() else f"col_{i+1}"
                        for i, v in enumerate(row)
                    ]
                    rows_out.append("Columns: " + ", ".join(headers))
                    continue
                pairs = [
                    f"{headers[i] if i < len(headers) else f'col_{i+1}'}: {v}"
                    for i, v in enumerate(row)
                    if v is not None and str(v).strip() != ""
                ]
                if pairs:
                    rows_out.append(f"Row {row_num - 1} | " + " ; ".join(pairs))
            if len(rows_out) > 1:
                text = normalize_text("\n".join(rows_out))
                if text:
                    segments.append(
                        ExtractedSegment(
                            text=text,
                            page_number=idx,
                            label=f"Sheet {idx}: {sheet_name}",
                        )
                    )
    finally:
        wb.close()

    if not segments:
        raise DocumentExtractionError("No readable data found in XLSX sheets.")
    return ExtractionResult(segments=segments, page_count=sheet_count, page_unit="sheet")


def extract_document_text(file_path: Path, extension: str) -> ExtractionResult:
    """Dispatch safe text extraction for a validated document file."""
    ext = extension.lower()
    if ext == ".pdf":
        return _extract_pdf(file_path)
    if ext == ".docx":
        return _extract_docx(file_path)
    if ext == ".pptx":
        return _extract_pptx(file_path)
    if ext == ".txt":
        return _extract_txt(file_path)
    if ext == ".csv":
        return _extract_csv(file_path)
    if ext == ".xlsx":
        return _extract_xlsx(file_path)
    raise DocumentValidationError(f"Unsupported document format '{ext}'.")
