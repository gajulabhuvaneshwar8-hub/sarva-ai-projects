"""Deterministic unit, topic, definition, formula, example, and table/diagram extractor."""

from dataclasses import dataclass, field
import re

from app.services.rag.ingestion import ExtractedSegment

_UNIT_HEADING_RE = re.compile(
    r"^\s*(?:UNIT|CHAPTER|MODULE|PART)\s*[-–:]?\s*(\d+|[IVX]+)\s*[:.\-–]?\s*(.*)$",
    re.IGNORECASE,
)
_SECTION_HEADING_RE = re.compile(
    r"^\s*(\d+(?:\.\d+){0,2})[.)]?\s+([A-Z][^\n]{3,90})$"
)
_DEF_RE = re.compile(
    r"^\s*(?:Definition\s*[:\-]\s*)?([A-Z][A-Za-z0-9\s\-()/]{2,60}?)\s+(?:is defined as|is a |is an |refers to|means)\s+(.{15,280})",
    re.IGNORECASE,
)
_FORMULA_RE = re.compile(r"([A-Za-z][A-Za-z0-9_()]{0,20}\s*=\s*[A-Za-z0-9_+\-*/^().\s√Σ∫]{3,60})")
_EXAMPLE_RE = re.compile(r"^\s*(?:Example|Ex\.?|For example|Illustration)\s*[:\-]?\s*(.{10,240})", re.IGNORECASE)
_TABLE_FIG_RE = re.compile(r"^\s*(Table|Figure|Fig\.?|Diagram|Algorithm|Flowchart)\s*(\d+(?:\.\d+)?)?\s*[:.\-–]?\s*(.{0,120})", re.IGNORECASE)

_ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10}


def _parse_unit_num(raw: str) -> int:
    token = raw.strip().upper()
    if token.isdigit():
        return max(1, min(int(token), 50))
    return _ROMAN.get(token, 1)


@dataclass(frozen=True)
class DetectedUnit:
    unit_number: int
    unit_title: str
    page_start: int | None
    page_end: int | None
    topics: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class StructuredExtraction:
    units: list[DetectedUnit]
    topics: list[str]
    definitions: list[dict]
    formulas: list[dict]
    examples: list[dict]
    tables_diagrams: list[dict]
    detected_subject: str | None


def _guess_subject(filename: str, segments: list[ExtractedSegment]) -> str | None:
    stem = re.sub(r"[_.\-]+", " ", filename.rsplit(".", 1)[0]).strip()
    if len(stem) >= 3 and not stem.lower().startswith(("doc", "file", "notes", "scan")):
        return stem[:100]
    first_lines = [l.strip() for l in (segments[0].text.splitlines()[:8] if segments else []) if l.strip()]
    for line in first_lines:
        if 4 <= len(line) <= 80 and not _UNIT_HEADING_RE.match(line):
            return line
    return stem[:100] if stem else None


def extract_document_structure(filename: str, segments: list[ExtractedSegment]) -> StructuredExtraction:
    """Extract units, topics, definitions, formulas, examples, and figures with real page numbers."""
    units_map: dict[int, dict] = {}
    current_unit_num = 1
    definitions: list[dict] = []
    formulas: list[dict] = []
    examples: list[dict] = []
    tables_diagrams: list[dict] = []
    all_topics: list[str] = []
    seen_topics: set[str] = set()
    seen_defs: set[str] = set()
    seen_formulas: set[str] = set()

    def ensure_unit(num: int, title: str | None, page: int | None) -> dict:
        entry = units_map.get(num)
        if entry is None:
            entry = {
                "unit_number": num,
                "unit_title": (title or f"Unit {num}").strip()[:180],
                "page_start": page,
                "page_end": page,
                "topics": [],
                "topic_set": set(),
            }
            units_map[num] = entry
        else:
            if title and entry["unit_title"] == f"Unit {num}":
                entry["unit_title"] = title.strip()[:180]
            if page is not None:
                entry["page_start"] = page if entry["page_start"] is None else min(entry["page_start"], page)
                entry["page_end"] = page if entry["page_end"] is None else max(entry["page_end"], page)
        return entry

    for seg in segments:
        page = seg.page_number
        lines = [line.strip() for line in seg.text.splitlines() if line.strip()]
        for line in lines:
            u_match = _UNIT_HEADING_RE.match(line)
            if u_match:
                num = _parse_unit_num(u_match.group(1))
                raw_title = (u_match.group(2) or "").strip(" -–:.")
                current_unit_num = num
                ensure_unit(num, f"Unit {num}: {raw_title}" if raw_title else f"Unit {num}", page)
                continue

            entry = ensure_unit(current_unit_num, None, page)

            s_match = _SECTION_HEADING_RE.match(line)
            if s_match and len(line) <= 100:
                topic = s_match.group(2).strip(" .:-")
                if len(topic) >= 4 and topic.lower() not in entry["topic_set"] and len(entry["topics"]) < 15:
                    entry["topic_set"].add(topic.lower())
                    entry["topics"].append(topic)
                if topic.lower() not in seen_topics and len(all_topics) < 40:
                    seen_topics.add(topic.lower())
                    all_topics.append(topic)

            if len(definitions) < 25:
                d_match = _DEF_RE.match(line)
                if d_match:
                    term = d_match.group(1).strip()
                    if term.lower() not in seen_defs and len(term.split()) <= 6:
                        seen_defs.add(term.lower())
                        definitions.append({"term": term, "text": line[:300], "page": page, "unit_number": current_unit_num})

            if len(formulas) < 25 and "=" in line and not line.lower().startswith(("row ", "http", "columns:")):
                f_match = _FORMULA_RE.search(line)
                if f_match:
                    expr = f_match.group(1).strip()
                    if len(expr) >= 5 and expr not in seen_formulas and any(op in expr for op in "+-*/^()"):
                        seen_formulas.add(expr)
                        formulas.append({"expression": expr[:120], "page": page, "unit_number": current_unit_num})

            if len(examples) < 20:
                e_match = _EXAMPLE_RE.match(line)
                if e_match:
                    examples.append({"text": line[:260], "page": page, "unit_number": current_unit_num})

            if len(tables_diagrams) < 25:
                t_match = _TABLE_FIG_RE.match(line)
                if t_match:
                    kind = t_match.group(1).capitalize()
                    caption = (t_match.group(3) or "").strip()
                    label = f"{kind} {t_match.group(2) or ''}".strip()
                    tables_diagrams.append(
                        {"kind": kind, "label": label, "caption": caption[:140], "page": page, "unit_number": current_unit_num}
                    )

    units: list[DetectedUnit] = []
    for num in sorted(units_map):
        u = units_map[num]
        units.append(
            DetectedUnit(
                unit_number=u["unit_number"],
                unit_title=u["unit_title"],
                page_start=u["page_start"],
                page_end=u["page_end"],
                topics=u["topics"],
            )
        )

    if not units:
        units.append(DetectedUnit(unit_number=1, unit_title="Unit 1: General Content", page_start=1, page_end=None, topics=[]))

    return StructuredExtraction(
        units=units,
        topics=all_topics,
        definitions=definitions,
        formulas=formulas,
        examples=examples,
        tables_diagrams=tables_diagrams,
        detected_subject=_guess_subject(filename, segments),
    )
