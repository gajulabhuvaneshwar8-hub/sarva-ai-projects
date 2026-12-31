"""Document analysis orchestrator reusing existing RAG extraction and unit detection."""

from dataclasses import dataclass
from pathlib import Path

from app.services.exam_prep.topic_extractor import StructuredExtraction, extract_document_structure
from app.services.rag.ingestion import ExtractedSegment, ExtractionResult, extract_document_text


@dataclass(frozen=True)
class MaterialAnalysisOutput:
    extraction: ExtractionResult
    structure: StructuredExtraction
    summary: str
    outline: list[dict]


def analyze_study_material(file_path: Path, extension: str, filename: str) -> MaterialAnalysisOutput:
    """Extract text with real page numbers and detect units, topics, definitions, and formulas."""
    extraction = extract_document_text(file_path, extension)
    structure = extract_document_structure(filename, extraction.segments)

    outline = [
        {
            "unit_number": u.unit_number,
            "unit_title": u.unit_title,
            "page_start": u.page_start,
            "page_end": u.page_end,
            "topics": u.topics,
        }
        for u in structure.units
    ]

    page_desc = f"{extraction.page_count} page(s)/slide(s)" if extraction.page_count else "unpaginated document"
    summary = (
        f"Analyzed {filename} ({page_desc}): detected {len(structure.units)} unit(s), "
        f"{len(structure.topics)} section heading(s), {len(structure.definitions)} definition(s), "
        f"{len(structure.formulas)} formula(s), {len(structure.examples)} example(s), and "
        f"{len(structure.tables_diagrams)} table/diagram reference(s)."
    )
    return MaterialAnalysisOutput(
        extraction=extraction,
        structure=structure,
        summary=summary,
        outline=outline,
    )


def build_unit_chunk_text(
    segments: list[ExtractedSegment],
    *,
    page_start: int | None = None,
    page_end: int | None = None,
    max_chars: int = 9000,
) -> tuple[str, list[int]]:
    """Build bounded source context tagged with real page numbers for grounded generation."""
    blocks: list[str] = []
    pages_used: list[int] = []
    total_len = 0

    for seg in segments:
        if seg.page_number is not None:
            if page_start is not None and seg.page_number < page_start:
                continue
            if page_end is not None and seg.page_number > page_end:
                continue
        page_label = f"Page {seg.page_number}" if seg.page_number is not None else "Page N/A"
        block = f"<<<SOURCE_EXCERPT {page_label}>>>\n{seg.text}\n<<<END_SOURCE_EXCERPT>>>"
        if total_len + len(block) > max_chars and blocks:
            break
        blocks.append(block)
        if seg.page_number is not None and seg.page_number not in pages_used:
            pages_used.append(seg.page_number)
        total_len += len(block)

    return "\n\n".join(blocks), sorted(pages_used)
