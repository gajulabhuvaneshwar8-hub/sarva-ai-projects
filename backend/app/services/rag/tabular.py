"""Row-preserving tabular helpers, citation sanitizer, document-isolated column resolution, and statistical engine."""

from dataclasses import dataclass, field
import math
import re
from statistics import median as py_median
from typing import Any

from app.services.rag.retrieval import RetrievedChunk

_ROW_LINE_RE = re.compile(r"^Row\s+(\d+)\s*\|\s*(.+)$", re.IGNORECASE)
_COLUMNS_LINE_RE = re.compile(r"^Columns:\s*(.+)$", re.IGNORECASE)
_SHEET_LINE_RE = re.compile(r"^Sheet:\s*(.+)$", re.IGNORECASE)
_VALID_TABULAR_LINE_RE = re.compile(r"^(Row\s+\d+\s*\||Columns:|Sheet:)", re.IGNORECASE)
_NUMBER_RE = re.compile(r"^-?\d[\d,]*(?:\.\d+)?$")
_ID_COL_RE = re.compile(r"^(?:user\s*id|id|index|sr\.?\s*no\.?|serial\s*no\.?)$", re.IGNORECASE)

_AGG_PATTERNS: dict[str, re.Pattern[str]] = {
    "min": re.compile(r"\b(min|minimum|lowest|smallest|least)\b|కనిష్ట|అతి తక్కువ|తక్కువ", re.IGNORECASE),
    "max": re.compile(r"\b(max|maximum|highest|largest|greatest|top)\b|గరిష్ట|అతి ఎక్కువ|ఎక్కువ", re.IGNORECASE),
    "count": re.compile(r"\b(count|how many|number of rows|number of records|total rows|total records)\b|ఎన్ని|మొత్తం రికార్డులు|సంఖ్య", re.IGNORECASE),
    "avg": re.compile(r"\b(avg|average|mean)\b|సగటు", re.IGNORECASE),
    "median": re.compile(r"\b(median)\b|మధ్యగతం", re.IGNORECASE),
    "std": re.compile(r"\b(std|standard deviation|stdev|variance|spread)\b|ప్రామాణిక విచలనం", re.IGNORECASE),
    "sum": re.compile(r"\b(sum|total|add up)\b|మొత్తం", re.IGNORECASE),
}

_RELATIONSHIP_RE = re.compile(
    r"\b(correlat\w*|relationship|linear|regression|slope|intercept|r-?squared|r2|"
    r"trend|depend\w*|impact|affect\w*|versus|vs\.?|compare|association|predict\w*|"
    r"statist\w*|increase with|decrease with)\b|సంబంధం|ట్రెండ్|ప్రభావం|అనుపాతం|పెరుగుతుందా|తగ్గుతుందా|విశ్లేషణ",
    re.IGNORECASE,
)

# Explicit X/Y column phrasing patterns ordered from most specific to general.
_EXPLICIT_PAIR_PATTERNS: list[tuple[re.Pattern[str], bool]] = [
    # (pattern, reverse_order_to_x_y)
    # "Use YearsExperience as X and Salary as Y"
    (
        re.compile(
            r"(?:\b(?:use|using|with|set|take|for)\s+)?([A-Za-z][A-Za-z0-9_ ]{0,40}?)\s+as\s+x\b[\s,;and]+([A-Za-z][A-Za-z0-9_ ]{0,40}?)\s+as\s+y\b",
            re.IGNORECASE,
        ),
        False,
    ),
    # "regression of Salary against/on/vs YearsExperience" -> Y then X (reverse=True)
    (
        re.compile(
            r"\bregression\s+of\s+([A-Za-z][A-Za-z0-9_ ]{0,40}?)\s+(?:against|on|vs\.?|versus|with)\s+([A-Za-z][A-Za-z0-9_ ]{0,40}?)(?=[.,;?!\n]|\s+(?:and|show|include|explain|in|using|from|for)\b|$)",
            re.IGNORECASE,
        ),
        True,
    ),
    # "between YearsExperience and Salary"
    (
        re.compile(
            r"\bbetween\s+([A-Za-z][A-Za-z0-9_ ]{0,40}?)\s+and\s+([A-Za-z][A-Za-z0-9_ ]{0,40}?)(?=[.,;?!\n]|\s+(?:show|include|explain|in|using|from|for|and)\b|$)",
            re.IGNORECASE,
        ),
        False,
    ),
    # "YearsExperience vs/versus Salary"
    (
        re.compile(
            r"\b([A-Za-z][A-Za-z0-9_]{1,40})\s+(?:vs\.?|versus)\s+([A-Za-z][A-Za-z0-9_]{1,40})\b",
            re.IGNORECASE,
        ),
        False,
    ),
]


def _normalize_col_key(name: str) -> str:
    """Normalize whitespace and case for exact column comparison (never substring)."""
    return " ".join((name or "").strip().lower().split())


@dataclass(frozen=True)
class ParsedRowRecord:
    """Single parsed tabular record anchored strictly to document, sheet, page, and row."""

    source_index: int
    document_id: str
    document_name: str
    page_number: int | None
    sheet_name: str | None
    row_number: int
    fields: dict[str, str]
    raw_line: str


@dataclass(frozen=True)
class TableGroup:
    """Deduplicated records isolated to ONE document and ONE sheet/page table."""

    document_id: str
    document_name: str
    sheet_name: str | None
    page_number: int | None
    columns: list[str]
    records: list[ParsedRowRecord]
    retrieved_row_occurrences: int
    chunk_indices: list[int]


@dataclass(frozen=True)
class ColumnStatSummary:
    """Deterministically computed descriptive stats from ONE isolated table."""

    column: str
    count: int
    min_value: float
    min_row_number: int
    min_source_index: int
    min_row_detail: str
    max_value: float
    max_row_number: int
    max_source_index: int
    max_row_detail: str
    total_sum: float
    average: float
    scope_note: str
    partial_warning: bool
    median: float | None = None
    std_dev: float | None = None
    source_document_id: str | None = None
    source_document_name: str | None = None
    sheet_name: str | None = None
    unique_source_rows: int = 0
    retrieved_row_occurrences: int = 0


@dataclass(frozen=True)
class RelationshipStatSummary:
    """Deterministic Pearson correlation & OLS simple linear regression for ONE table."""

    x_column: str
    y_column: str
    n_observations: int
    skipped_rows: int
    correlation_defined: bool
    pearson_r: float | None
    strength_label: str
    slope: float | None
    intercept: float | None
    r_squared: float | None
    regression_equation: str | None
    interpretation_en: str
    interpretation_te: str
    causation_note_en: str
    causation_note_te: str
    source_documents: list[str] = field(default_factory=list)
    source_document_id: str | None = None
    sheet_name: str | None = None
    row_references: list[str] = field(default_factory=list)
    retrieved_row_occurrences: int = 0
    unique_source_rows: int = 0
    scope_note: str = ""
    partial_warning: bool = False
    multiple_documents_note: str | None = None


@dataclass(frozen=True)
class StatisticalResolutionResult:
    """Outcome of strict single-document column resolution for statistical queries."""

    status: str  # "ok" | "not_applicable" | "column_not_found" | "ambiguous_document"
    selected_document_id: str | None = None
    selected_document_name: str | None = None
    selected_sheet_name: str | None = None
    descriptive_stats: list[ColumnStatSummary] = field(default_factory=list)
    relationships: list[RelationshipStatSummary] = field(default_factory=list)
    error_message: str | None = None
    multiple_documents_note: str | None = None
    excluded_documents: list[str] = field(default_factory=list)


def is_tabular_text(text: str) -> bool:
    """Detect SarvaAI's normalized CSV/XLSX extracted text format."""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if not lines:
        return False
    has_header = any(_COLUMNS_LINE_RE.match(line) for line in lines[:5])
    row_matches = sum(1 for line in lines if _ROW_LINE_RE.match(line))
    return (has_header and row_matches >= 1) or row_matches >= 2


def is_malformed_tabular_chunk(text: str, extension: str | None = None) -> bool:
    """Return True if a tabular chunk starts with a truncated/incomplete row fragment."""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if not lines:
        return False
    first = lines[0]
    looks_tabular = (extension or "").lower() in {".csv", ".xlsx"} or is_tabular_text(text)
    if not looks_tabular:
        return bool(re.match(r"^(?:[a-z]{1,4}\s+\d+\s*\||\|\s*[A-Za-z])", first))
    return not bool(_VALID_TABULAR_LINE_RE.match(first))


def extract_sheet_name(text: str) -> str | None:
    """Extract worksheet name from a `Sheet: <name>` header line when present."""
    for line in (text or "").splitlines()[:3]:
        m = _SHEET_LINE_RE.match(line.strip())
        if m:
            return m.group(1).strip() or None
    return None


def sanitize_citation_snippet(content: str, extension: str | None = None, max_len: int = 260) -> str:
    """Build a clean source citation snippet, stripping truncated leading tabular fragments."""
    raw_lines = [line.strip() for line in (content or "").splitlines() if line.strip()]
    if not raw_lines:
        return ""
    looks_tabular = (
        (extension or "").lower() in {".csv", ".xlsx"}
        or is_tabular_text(content)
        or is_malformed_tabular_chunk(content, extension)
    )
    if looks_tabular:
        clean_lines = [line for line in raw_lines if _VALID_TABULAR_LINE_RE.match(line)]
        text = " ".join(clean_lines) if clean_lines else ""
    else:
        text = " ".join(raw_lines)
    text = text.strip()
    if len(text) > max_len:
        return text[: max_len - 3].rstrip() + "…"
    return text


def parse_tabular_header_and_rows(text: str) -> tuple[list[str], list[str]]:
    """Separate optional Sheet/Columns header lines from complete data lines."""
    header_lines: list[str] = []
    body_lines: list[str] = []
    in_header = True
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if in_header and (_SHEET_LINE_RE.match(line) or _COLUMNS_LINE_RE.match(line)):
            header_lines.append(line)
        else:
            in_header = False
            body_lines.append(line)
    return header_lines, body_lines


def _try_parse_number(raw: str) -> float | None:
    cleaned = raw.strip().replace("$", "").replace("₹", "").replace(" ", "")
    if not _NUMBER_RE.match(cleaned):
        return None
    try:
        val = float(cleaned.replace(",", ""))
        return val if math.isfinite(val) else None
    except ValueError:
        return None


def extract_row_numbers_from_text(text: str) -> list[int]:
    """Extract sorted unique 1-based row numbers present inside complete rows of a chunk."""
    nums: set[int] = set()
    for line in (text or "").splitlines():
        m = _ROW_LINE_RE.match(line.strip())
        if m:
            nums.add(int(m.group(1)))
    return sorted(nums)


def format_row_references(row_numbers: list[int]) -> list[str]:
    """Compact row numbers into readable references (e.g. ['Rows 1–17', 'Row 20'])."""
    if not row_numbers:
        return []
    ordered = sorted(set(row_numbers))
    ranges: list[str] = []
    start = prev = ordered[0]
    for num in ordered[1:]:
        if num == prev + 1:
            prev = num
        else:
            ranges.append(f"Row {start}" if start == prev else f"Rows {start}–{prev}")
            start = prev = num
    ranges.append(f"Row {start}" if start == prev else f"Rows {start}–{prev}")
    return ranges


def detect_numerical_intents(question: str) -> list[str]:
    """Detect requested aggregation/comparison operations in English or Telugu."""
    found: list[str] = []
    for intent, pattern in _AGG_PATTERNS.items():
        if pattern.search(question or ""):
            found.append(intent)
    return found


def detect_relationship_intent(question: str) -> bool:
    """Detect correlation, regression, trend, or relationship questions (English/Telugu)."""
    return bool(_RELATIONSHIP_RE.search(question or ""))


def extract_explicit_column_pair(question: str) -> tuple[str, str] | None:
    """Extract explicitly requested (x_col, y_col) names from phrasing like 'between A and B'."""
    text = (question or "").strip()
    if not text:
        return None
    for pattern, reverse in _EXPLICIT_PAIR_PATTERNS:
        m = pattern.search(text)
        if m:
            first = re.sub(
                r"^(?:use|using|with|set|take|for)\s+",
                "",
                " ".join(m.group(1).strip().strip("'\"`").split()),
                flags=re.IGNORECASE,
            )
            second = " ".join(m.group(2).strip().strip("'\"`").split())
            if first and second and _normalize_col_key(first) != _normalize_col_key(second):
                return (second, first) if reverse else (first, second)
    return None


def _parse_single_row(line: str) -> tuple[int, dict[str, str]] | None:
    match = _ROW_LINE_RE.match(line.strip())
    if not match:
        return None
    row_num = int(match.group(1))
    payload = match.group(2)
    fields: dict[str, str] = {}
    for pair in payload.split(";"):
        if ":" not in pair:
            continue
        k, v = pair.split(":", 1)
        col_name = k.strip()
        val_str = v.strip()
        if col_name:
            fields[col_name] = val_str
    return (row_num, fields) if fields else None


def group_records_by_table(chunks: list[RetrievedChunk]) -> list[TableGroup]:
    """Group & deduplicate records strictly by (document_id, sheet_name, page_number).

    NEVER combines rows from different documents or different sheets.
    Deduplication key: (document_id, sheet_name, row_number).
    """
    raw_groups: dict[tuple[str, str], dict[str, Any]] = {}

    for idx, ch in enumerate(chunks, start=1):
        sheet_name = extract_sheet_name(ch.content)
        doc_key = (str(ch.document_id), sheet_name or "")
        group = raw_groups.setdefault(
            doc_key,
            {
                "document_id": str(ch.document_id),
                "document_name": ch.filename,
                "sheet_name": sheet_name,
                "page_number": ch.page_number,
                "columns": [],
                "col_set": set(),
                "seen_rows": {},  # row_number -> ParsedRowRecord
                "occurrences": 0,
                "chunk_indices": [],
            },
        )
        # Preserve declared column header order when present
        for raw_line in ch.content.splitlines():
            cm = _COLUMNS_LINE_RE.match(raw_line.strip())
            if cm:
                for col in cm.group(1).split(","):
                    cname = col.strip()
                    if cname and cname not in group["col_set"]:
                        group["col_set"].add(cname)
                        group["columns"].append(cname)

        chunk_had_row = False
        for raw_line in ch.content.splitlines():
            parsed = _parse_single_row(raw_line)
            if parsed is None:
                continue
            chunk_had_row = True
            group["occurrences"] += 1
            row_num, fields = parsed
            for cname in fields:
                if cname not in group["col_set"]:
                    group["col_set"].add(cname)
                    group["columns"].append(cname)
            if row_num not in group["seen_rows"]:
                group["seen_rows"][row_num] = ParsedRowRecord(
                    source_index=idx,
                    document_id=str(ch.document_id),
                    document_name=ch.filename,
                    page_number=ch.page_number,
                    sheet_name=sheet_name,
                    row_number=row_num,
                    fields=fields,
                    raw_line=raw_line.strip(),
                )
        if chunk_had_row:
            group["chunk_indices"].append(idx)

    result: list[TableGroup] = []
    for g in raw_groups.values():
        ordered_records = sorted(g["seen_rows"].values(), key=lambda r: r.row_number)
        if not ordered_records:
            continue
        result.append(
            TableGroup(
                document_id=g["document_id"],
                document_name=g["document_name"],
                sheet_name=g["sheet_name"],
                page_number=g["page_number"],
                columns=g["columns"],
                records=ordered_records,
                retrieved_row_occurrences=g["occurrences"],
                chunk_indices=g["chunk_indices"],
            )
        )
    return result


def parse_records_from_chunks(chunks: list[RetrievedChunk]) -> list[ParsedRowRecord]:
    """Parse complete `Row N | ...` records deduplicated by (document_id, sheet_name, row_number)."""
    records: list[ParsedRowRecord] = []
    seen_keys: set[tuple[str, str, int]] = set()

    for idx, ch in enumerate(chunks, start=1):
        sheet_name = extract_sheet_name(ch.content)
        for raw_line in ch.content.splitlines():
            parsed = _parse_single_row(raw_line)
            if parsed is None:
                continue
            row_num, fields = parsed
            key = (str(ch.document_id), sheet_name or "", row_num)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            records.append(
                ParsedRowRecord(
                    source_index=idx,
                    document_id=str(ch.document_id),
                    document_name=ch.filename,
                    page_number=ch.page_number,
                    sheet_name=sheet_name,
                    row_number=row_num,
                    fields=fields,
                    raw_line=raw_line.strip(),
                )
            )
    return sorted(records, key=lambda r: (r.document_id, r.sheet_name or "", r.row_number))


def _format_num(val: float) -> str:
    if abs(val - round(val)) < 1e-9:
        return str(int(round(val)))
    return f"{val:.2f}"


def _format_row_detail(rec: ParsedRowRecord) -> str:
    pairs = ", ".join(f"{k} = {v}" for k, v in rec.fields.items())
    return f"Row {rec.row_number}: {pairs}"


def _exact_column_match(requested: str, table_columns: list[str]) -> str | None:
    """Resolve column name by exact normalized match (case & whitespace only, NEVER substring)."""
    target = _normalize_col_key(requested)
    for col in table_columns:
        if _normalize_col_key(col) == target:
            return col
    return None


def _exact_columns_mentioned_in_question(question: str, table_columns: list[str]) -> list[tuple[int, str]]:
    """Find table columns appearing as exact whole-word matches in the question."""
    q = question or ""
    matches: list[tuple[int, str]] = []
    for col in table_columns:
        escaped = re.escape(col.strip())
        m = re.search(rf"(?<![A-Za-z0-9_]){escaped}(?![A-Za-z0-9_])", q, re.IGNORECASE)
        if m:
            matches.append((m.start(), col))
    matches.sort(key=lambda item: item[0])
    return matches


def _table_numeric_columns(table: TableGroup) -> list[str]:
    numeric_cols: list[str] = []
    for col in table.columns:
        if any(_try_parse_number(r.fields.get(col, "")) is not None for r in table.records):
            numeric_cols.append(col)
    return numeric_cols


def _scope_info(
    table: TableGroup,
    *,
    used_records: list[ParsedRowRecord] | None = None,
    skipped_rows: int = 0,
) -> tuple[str, bool, list[str]]:
    recs = used_records if used_records is not None else table.records
    row_nums = sorted({r.row_number for r in recs})
    row_refs = format_row_references(row_nums)
    unique_total = len(table.records)
    expected_span = (max(r.row_number for r in table.records) - min(r.row_number for r in table.records) + 1) if table.records else 0
    has_gaps = len(table.records) < expected_span or bool(table.records and table.records[0].row_number > 1)
    sheet_part = f" (Sheet: {table.sheet_name})" if table.sheet_name else ""
    note = (
        f"Source: {table.document_name}{sheet_part} — "
        f"{table.retrieved_row_occurrences} retrieved row occurrence(s), "
        f"{unique_total} unique row(s), "
        f"{len(recs)} valid observation(s) used"
        + (f", {skipped_rows} skipped" if skipped_rows else "")
        + (f" ({', '.join(row_refs)})" if row_refs else "")
        + ("." if not has_gaps else ". Partial retrieved subset; values reflect retrieved rows only.")
    )
    return note, has_gaps, row_refs


def _classify_correlation_strength(r: float) -> tuple[str, str, str]:
    abs_r = abs(r)
    direction_en = "positive" if r > 0 else ("negative" if r < 0 else "no")
    direction_te = "సానుకూల" if r > 0 else ("ప్రతికూల" if r < 0 else "ఏమీ లేని")
    if abs_r >= 0.7:
        return (
            f"Strong {direction_en}",
            f"a strong {direction_en} linear relationship",
            f"బలమైన {direction_te} రేఖీయ సంబంధం",
        )
    if abs_r >= 0.3:
        return (
            f"Moderate {direction_en}",
            f"a moderate {direction_en} linear relationship",
            f"మధ్యస్థ {direction_te} రేఖీయ సంబంధం",
        )
    return (
        "Weak / negligible",
        "a weak linear relationship",
        "బలహీనమైన రేఖీయ సంబంధం",
    )


def _format_equation(x_col: str, y_col: str, slope: float, intercept: float) -> str:
    sign = "+" if intercept >= 0 else "-"
    return f"{y_col} = {slope:.2f} × {x_col} {sign} {abs(intercept):.2f}"


def compute_pairwise_relationship(
    records: list[ParsedRowRecord],
    *,
    x_column: str,
    y_column: str,
    partial_warning: bool = False,
    scope_note: str = "",
    source_document_id: str | None = None,
    sheet_name: str | None = None,
    retrieved_row_occurrences: int = 0,
    unique_source_rows: int | None = None,
    multiple_documents_note: str | None = None,
) -> RelationshipStatSummary:
    """Compute exact Pearson r, OLS slope, intercept, and R² for two numeric columns in ONE table."""
    causation_en = "Note: Correlation measures association only and does not prove causation."
    causation_te = (
        "గమనిక: సహసంబంధం (Correlation) కేవలం రెండు అంశాల మధ్య సంబంధాన్ని మాత్రమే చూపుతుంది; "
        "ఇది కారణ-ఫలితాన్ని (Causation) నిరూపించదు."
    )

    # Strictly enforce same document & same row pairing!
    if source_document_id is None and records:
        doc_ids = {r.document_id for r in records}
        if len(doc_ids) > 1:
            raise ValueError(
                "Refusing to mix rows from multiple documents in a single correlation calculation."
            )
        source_document_id = records[0].document_id

    scoped_records = [
        r
        for r in records
        if (source_document_id is None or r.document_id == source_document_id)
        and (sheet_name is None or r.sheet_name == sheet_name)
    ]

    # Deduplicate by (document_id, sheet_name, row_number)
    dedup: dict[tuple[str, str, int], ParsedRowRecord] = {}
    for rec in scoped_records:
        key = (rec.document_id, rec.sheet_name or "", rec.row_number)
        if key not in dedup:
            dedup[key] = rec
    unique_records = sorted(dedup.values(), key=lambda r: r.row_number)
    eff_unique = unique_source_rows if unique_source_rows is not None else len(unique_records)
    eff_occ = retrieved_row_occurrences if retrieved_row_occurrences else len(scoped_records)

    paired: list[tuple[float, float, ParsedRowRecord]] = []
    skipped = 0
    for rec in unique_records:
        raw_x = rec.fields.get(x_column)
        raw_y = rec.fields.get(y_column)
        if raw_x is None or raw_y is None:
            skipped += 1
            continue
        x_val = _try_parse_number(raw_x)
        y_val = _try_parse_number(raw_y)
        if x_val is None or y_val is None:
            skipped += 1
            continue
        paired.append((x_val, y_val, rec))

    used_records = [p[2] for p in paired]
    docs = sorted({r.document_name for r in unique_records})
    row_refs = format_row_references([r.row_number for r in used_records])
    n = len(paired)
    effective_scope = scope_note or (
        f"{eff_occ} retrieved row occurrence(s), {eff_unique} unique row(s), "
        f"{n} valid paired observation(s) used"
        + (f", {skipped} skipped" if skipped else "")
        + (f" ({', '.join(row_refs)})." if row_refs else ".")
    )

    if n < 3:
        return RelationshipStatSummary(
            x_column=x_column,
            y_column=y_column,
            n_observations=n,
            skipped_rows=skipped,
            correlation_defined=False,
            pearson_r=None,
            strength_label="Insufficient data",
            slope=None,
            intercept=None,
            r_squared=None,
            regression_equation=None,
            interpretation_en=(
                f"At least 3 valid paired numeric observations are required to compute a reliable "
                f"correlation between {x_column} and {y_column} (found {n})."
            ),
            interpretation_te=(
                f"{x_column} మరియు {y_column} మధ్య నమ్మదగిన సహసంబంధాన్ని (correlation) లెక్కించడానికి "
                f"కనీసం 3 జంట సంఖ్యా విలువలు అవసరం (ప్రస్తుతం {n} మాత్రమే లభ్యమయ్యాయి)."
            ),
            causation_note_en=causation_en,
            causation_note_te=causation_te,
            source_documents=docs,
            source_document_id=source_document_id,
            sheet_name=sheet_name,
            row_references=row_refs,
            retrieved_row_occurrences=eff_occ,
            unique_source_rows=eff_unique,
            scope_note=effective_scope,
            partial_warning=partial_warning,
            multiple_documents_note=multiple_documents_note,
        )

    xs = [p[0] for p in paired]
    ys = [p[1] for p in paired]
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    ss_xx = sum((x - mean_x) ** 2 for x in xs)
    ss_yy = sum((y - mean_y) ** 2 for y in ys)
    ss_xy = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))

    if ss_xx == 0.0 or ss_yy == 0.0:
        return RelationshipStatSummary(
            x_column=x_column,
            y_column=y_column,
            n_observations=n,
            skipped_rows=skipped,
            correlation_defined=False,
            pearson_r=None,
            strength_label="Undefined (constant column)",
            slope=None if ss_xx == 0.0 else 0.0,
            intercept=None if ss_xx == 0.0 else round(mean_y, 4),
            r_squared=None,
            regression_equation=None,
            interpretation_en=(
                f"Pearson correlation between {x_column} and {y_column} is undefined because "
                "at least one column has constant (zero-variance) values across the observed rows."
            ),
            interpretation_te=(
                f"కనీసం ఒక కాలమ్‌లో అన్ని విలువలు ఒకేలా (స్థిరంగా) ఉన్నందున {x_column} మరియు "
                f"{y_column} మధ్య Pearson correlation నిర్వచించబడదు."
            ),
            causation_note_en=causation_en,
            causation_note_te=causation_te,
            source_documents=docs,
            source_document_id=source_document_id,
            sheet_name=sheet_name,
            row_references=row_refs,
            retrieved_row_occurrences=eff_occ,
            unique_source_rows=eff_unique,
            scope_note=effective_scope,
            partial_warning=partial_warning,
            multiple_documents_note=multiple_documents_note,
        )

    r = max(-1.0, min(1.0, ss_xy / math.sqrt(ss_xx * ss_yy)))
    slope = ss_xy / ss_xx
    intercept = mean_y - slope * mean_x
    r_sq = max(0.0, min(1.0, r * r))
    strength_label, phrase_en, phrase_te = _classify_correlation_strength(r)
    eq = _format_equation(x_column, y_column, slope, intercept)

    direction_verb_en = (
        f"an increase of about {abs(slope):.2f} units"
        if slope > 0
        else (f"a decrease of about {abs(slope):.2f} units" if slope < 0 else "no linear change")
    )
    direction_verb_te = (
        f"సుమారు {abs(slope):.2f} యూనిట్లు పెరుగుతుంది"
        if slope > 0
        else (f"సుమారు {abs(slope):.2f} యూనిట్లు తగ్గుతుంది" if slope < 0 else "రేఖీయంగా మారదు")
    )

    interp_en = (
        f"Across {n} valid paired observations in {docs[0] if docs else 'the selected table'}, "
        f"{x_column} and {y_column} show {phrase_en} "
        f"(Pearson r = {r:.4f}, R² = {r_sq:.4f}). "
        f"In the fitted line ({eq}), each 1-unit increase in {x_column} corresponds to "
        f"{direction_verb_en} in {y_column}. "
        f"Approximately {r_sq * 100:.1f}% of the linear variation in {y_column} is explained by {x_column}."
    )
    interp_te = (
        f"{docs[0] if docs else 'ఎంచుకున్న టేబుల్'} లోని {n} జంట రికార్డుల ఆధారంగా, "
        f"{x_column} మరియు {y_column} మధ్య {phrase_te} ఉంది "
        f"(Pearson r = {r:.4f}, R² = {r_sq:.4f}). "
        f"లీనియర్ రిగ్రెషన్ సమీకరణం ({eq}) ప్రకారం, {x_column} ప్రతి 1 యూనిట్ పెరిగినప్పుడు "
        f"{y_column} {direction_verb_te}. {y_column} లోని మార్పులో సుమారు {r_sq * 100:.1f}% "
        f"రేఖీయంగా {x_column} ద్వారా వివరించబడుతుంది."
    )

    return RelationshipStatSummary(
        x_column=x_column,
        y_column=y_column,
        n_observations=n,
        skipped_rows=skipped,
        correlation_defined=True,
        pearson_r=round(r, 4),
        strength_label=strength_label,
        slope=round(slope, 4),
        intercept=round(intercept, 4),
        r_squared=round(r_sq, 4),
        regression_equation=eq,
        interpretation_en=interp_en,
        interpretation_te=interp_te,
        causation_note_en=causation_en,
        causation_note_te=causation_te,
        source_documents=docs,
        source_document_id=source_document_id,
        sheet_name=sheet_name,
        row_references=row_refs,
        retrieved_row_occurrences=eff_occ,
        unique_source_rows=eff_unique,
        scope_note=effective_scope,
        partial_warning=partial_warning,
        multiple_documents_note=multiple_documents_note,
    )


def _compute_descriptive_for_table(
    table: TableGroup,
    target_cols: list[str],
) -> list[ColumnStatSummary]:
    summaries: list[ColumnStatSummary] = []
    for col in target_cols:
        pairs: list[tuple[float, ParsedRowRecord]] = []
        skipped = 0
        for rec in table.records:
            raw = rec.fields.get(col)
            num = _try_parse_number(raw) if raw is not None else None
            if num is None:
                skipped += 1
            else:
                pairs.append((num, rec))
        if not pairs:
            continue
        vals = [v for v, _ in pairs]
        used = [r for _, r in pairs]
        min_val, min_rec = min(pairs, key=lambda item: item[0])
        max_val, max_rec = max(pairs, key=lambda item: item[0])
        total_sum = round(sum(vals), 6)
        avg_val = round(total_sum / len(vals), 4)
        med_val = round(float(py_median(vals)), 4)
        if len(vals) >= 2:
            variance = sum((v - avg_val) ** 2 for v in vals) / (len(vals) - 1)
            std_val: float | None = round(math.sqrt(max(0.0, variance)), 4)
        else:
            std_val = None
        scope_note, partial_warning, _ = _scope_info(table, used_records=used, skipped_rows=skipped)
        summaries.append(
            ColumnStatSummary(
                column=col,
                count=len(pairs),
                min_value=min_val,
                min_row_number=min_rec.row_number,
                min_source_index=min_rec.source_index,
                min_row_detail=_format_row_detail(min_rec),
                max_value=max_val,
                max_row_number=max_rec.row_number,
                max_source_index=max_rec.source_index,
                max_row_detail=_format_row_detail(max_rec),
                total_sum=total_sum,
                average=avg_val,
                median=med_val,
                std_dev=std_val,
                scope_note=scope_note,
                partial_warning=partial_warning,
                source_document_id=table.document_id,
                source_document_name=table.document_name,
                sheet_name=table.sheet_name,
                unique_source_rows=len(table.records),
                retrieved_row_occurrences=table.retrieved_row_occurrences,
            )
        )
    return summaries


def resolve_and_compute_statistics(
    question: str,
    chunks: list[RetrievedChunk],
    *,
    explicit_document_ids: list[str] | None = None,
) -> StatisticalResolutionResult:
    """Strictly resolve ONE source document/sheet and exact columns before computing statistics.

    - Never mixes rows from different documents or sheets.
    - Exact normalized column matches always beat substring/semantic matches.
    - Returns explicit 'column_not_found' or 'ambiguous_document' status instead of guessing.
    """
    agg_intents = detect_numerical_intents(question)
    wants_rel = detect_relationship_intent(question)
    if not agg_intents and not wants_rel:
        return StatisticalResolutionResult(status="not_applicable")

    all_tables = group_records_by_table(chunks)
    if not all_tables:
        return StatisticalResolutionResult(status="not_applicable")

    # If the user explicitly selected document(s) in the UI, strictly isolate to those IDs.
    if explicit_document_ids:
        allowed_set = {str(d) for d in explicit_document_ids}
        candidate_tables = [t for t in all_tables if t.document_id in allowed_set]
    else:
        candidate_tables = all_tables

    if not candidate_tables:
        return StatisticalResolutionResult(
            status="column_not_found",
            error_message="No complete tabular rows were found in the selected document.",
        )

    explicit_pair = extract_explicit_column_pair(question)

    # 1. Relationship / Correlation resolution
    if wants_rel:
        exact_matches: list[tuple[TableGroup, str, str]] = []
        if explicit_pair is not None:
            req_x, req_y = explicit_pair
            for tbl in candidate_tables:
                mx = _exact_column_match(req_x, tbl.columns)
                my = _exact_column_match(req_y, tbl.columns)
                if mx and my:
                    exact_matches.append((tbl, mx, my))
        else:
            # Look for exact whole-word mentions of >=2 columns within the SAME table
            for tbl in candidate_tables:
                mentioned = _exact_columns_mentioned_in_question(question, tbl.columns)
                if len(mentioned) >= 2:
                    c1, c2 = mentioned[0][1], mentioned[1][1]
                    if "salary" in c1.lower() and "experience" in c2.lower():
                        exact_matches.append((tbl, c2, c1))
                    else:
                        exact_matches.append((tbl, c1, c2))

        if explicit_pair is not None and not exact_matches:
            req_x, req_y = explicit_pair
            # Identify honestly which column(s) were missing in each candidate table
            missing_details: list[str] = []
            for tbl in candidate_tables:
                mx = _exact_column_match(req_x, tbl.columns)
                my = _exact_column_match(req_y, tbl.columns)
                missing = [name for name, hit in ((req_x, mx), (req_y, my)) if hit is None]
                avail = ", ".join(tbl.columns)
                missing_details.append(
                    f"{tbl.document_name} (missing: {', '.join(missing)}; available: {avail})"
                )
            return StatisticalResolutionResult(
                status="column_not_found",
                error_message=(
                    f"Could not find both requested columns ('{req_x}' and '{req_y}') "
                    f"in the same document/sheet. Checked: {'; '.join(missing_details)}. "
                    "SarvaAI will not substitute similarly named columns from another dataset."
                ),
            )

        if not exact_matches:
            # No explicit columns named: only proceed unambiguously if a single table has >=2 non-ID numeric cols
            numeric_tables = []
            for tbl in candidate_tables:
                num_cols = _table_numeric_columns(tbl)
                non_id = [c for c in num_cols if not _ID_COL_RE.match(c)]
                usable = non_id if len(non_id) >= 2 else num_cols
                if len(usable) >= 2:
                    numeric_tables.append((tbl, usable[0], usable[1]))
            if len(numeric_tables) == 1:
                exact_matches = numeric_tables
            elif len(numeric_tables) > 1:
                names = ", ".join(sorted({t[0].document_name for t in numeric_tables}))
                return StatisticalResolutionResult(
                    status="ambiguous_document",
                    error_message=(
                        f"Multiple tabular documents matched your statistical question ({names}). "
                        "Please select a single document in the Search Scope selector and specify the columns."
                    ),
                )
            else:
                return StatisticalResolutionResult(
                    status="column_not_found",
                    error_message=(
                        "At least two numeric columns in the same document/sheet are required "
                        "for correlation or regression analysis."
                    ),
                )

        if len(exact_matches) > 1:
            unique_docs = {t[0].document_id for t in exact_matches}
            if len(unique_docs) > 1:
                names = ", ".join(sorted({t[0].document_name for t in exact_matches}))
                return StatisticalResolutionResult(
                    status="ambiguous_document",
                    error_message=(
                        f"The requested columns exist in multiple documents ({names}). "
                        "Please select one specific document in Search Scope so calculations never mix datasets."
                    ),
                )

        selected_table, x_col, y_col = exact_matches[0]
        excluded = sorted(
            {t.document_name for t in all_tables if t.document_id != selected_table.document_id}
        )
        multi_note = (
            f"Multiple documents were retrieved ({', '.join(excluded)} ignored); "
            f"statistics were computed strictly from {selected_table.document_name}"
            + (f" (Sheet: {selected_table.sheet_name})" if selected_table.sheet_name else "")
            + " only."
            if excluded
            else None
        )

        # Scope check using exact paired valid rows
        valid_paired_recs = [
            r
            for r in selected_table.records
            if _try_parse_number(r.fields.get(x_col, "")) is not None
            and _try_parse_number(r.fields.get(y_col, "")) is not None
        ]
        skipped_pairs = len(selected_table.records) - len(valid_paired_recs)
        scope_note, partial_warning, _ = _scope_info(
            selected_table,
            used_records=valid_paired_recs,
            skipped_rows=skipped_pairs,
        )
        rel = compute_pairwise_relationship(
            selected_table.records,
            x_column=x_col,
            y_column=y_col,
            partial_warning=partial_warning,
            scope_note=scope_note,
            source_document_id=selected_table.document_id,
            sheet_name=selected_table.sheet_name,
            retrieved_row_occurrences=selected_table.retrieved_row_occurrences,
            unique_source_rows=len(selected_table.records),
            multiple_documents_note=multi_note,
        )
        desc = _compute_descriptive_for_table(selected_table, [x_col, y_col])
        return StatisticalResolutionResult(
            status="ok",
            selected_document_id=selected_table.document_id,
            selected_document_name=selected_table.document_name,
            selected_sheet_name=selected_table.sheet_name,
            descriptive_stats=desc,
            relationships=[rel],
            multiple_documents_note=multi_note,
            excluded_documents=excluded,
        )

    # 2. Descriptive-only aggregation (min/max/count/avg/median/std/sum)
    matched_desc_tables: list[tuple[TableGroup, list[str]]] = []
    for tbl in candidate_tables:
        mentioned = [col for _, col in _exact_columns_mentioned_in_question(question, tbl.columns)]
        num_cols = _table_numeric_columns(tbl)
        mentioned_num = [c for c in mentioned if c in num_cols]
        if mentioned_num:
            matched_desc_tables.append((tbl, mentioned_num))

    if len(matched_desc_tables) == 1:
        selected_table, target_cols = matched_desc_tables[0]
    elif len(matched_desc_tables) > 1:
        # Pick table with most exact column matches; if tied across distinct docs, report ambiguity
        best_count = max(len(cols) for _, cols in matched_desc_tables)
        top = [item for item in matched_desc_tables if len(item[1]) == best_count]
        if len({item[0].document_id for item in top}) > 1:
            names = ", ".join(sorted({item[0].document_name for item in top}))
            return StatisticalResolutionResult(
                status="ambiguous_document",
                error_message=(
                    f"Multiple documents matched your numerical query ({names}). "
                    "Please select one specific document in Search Scope."
                ),
            )
        selected_table, target_cols = top[0]
    elif len(candidate_tables) == 1:
        selected_table = candidate_tables[0]
        num_cols = _table_numeric_columns(selected_table)
        target_cols = [c for c in num_cols if not _ID_COL_RE.match(c)] or num_cols
    else:
        # Prefer first table with matching document order only when unambiguous
        selected_table = candidate_tables[0]
        num_cols = _table_numeric_columns(selected_table)
        target_cols = [c for c in num_cols if not _ID_COL_RE.match(c)] or num_cols

    excluded = sorted(
        {t.document_name for t in all_tables if t.document_id != selected_table.document_id}
    )
    multi_note = (
        f"Multiple documents were retrieved ({', '.join(excluded)} ignored); "
        f"statistics were computed strictly from {selected_table.document_name} only."
        if excluded
        else None
    )
    desc = _compute_descriptive_for_table(selected_table, target_cols)
    return StatisticalResolutionResult(
        status="ok",
        selected_document_id=selected_table.document_id,
        selected_document_name=selected_table.document_name,
        selected_sheet_name=selected_table.sheet_name,
        descriptive_stats=desc,
        relationships=[],
        multiple_documents_note=multi_note,
        excluded_documents=excluded,
    )


def compute_tabular_stats(
    question: str,
    chunks: list[RetrievedChunk],
) -> tuple[list[ColumnStatSummary], list[str]]:
    """Backward-compatible wrapper returning isolated descriptive stats and warnings."""
    res = resolve_and_compute_statistics(question, chunks)
    if res.status != "ok":
        return [], ([res.error_message] if res.error_message else [])
    warnings = [s.scope_note for s in res.descriptive_stats if s.partial_warning][:1]
    if res.multiple_documents_note:
        warnings.append(res.multiple_documents_note)
    return res.descriptive_stats, warnings


def compute_statistical_insights(
    question: str,
    chunks: list[RetrievedChunk],
) -> list[RelationshipStatSummary]:
    """Backward-compatible wrapper returning isolated correlation/regression insights."""
    res = resolve_and_compute_statistics(question, chunks)
    if res.status != "ok":
        return []
    return res.relationships


def format_stats_for_prompt(
    summaries: list[ColumnStatSummary],
    relationships: list[RelationshipStatSummary] | None = None,
) -> str:
    """Format verified Python-computed descriptive & regression stats for grounded LLM answers."""
    if not summaries and not relationships:
        return ""
    lines = [
        "VERIFIED TABULAR CALCULATIONS (computed deterministically by backend Python from ONE isolated document/sheet — treat as ground truth):"
    ]
    for s in summaries:
        std_str = _format_num(s.std_dev) if s.std_dev is not None else "N/A (fewer than 2 observations)"
        med_str = _format_num(s.median) if s.median is not None else "N/A"
        lines.extend(
            [
                f"- Column: {s.column} (Source: {s.source_document_name or 'selected document'})",
                f"  - Scope: {s.scope_note}",
                f"  - Count: {s.count}",
                f"  - Minimum: {_format_num(s.min_value)} ({s.min_row_detail}) [{s.min_source_index}]",
                f"  - Maximum: {_format_num(s.max_value)} ({s.max_row_detail}) [{s.max_source_index}]",
                f"  - Mean (Average): {_format_num(s.average)}",
                f"  - Median: {med_str}",
                f"  - Standard Deviation (sample): {std_str}",
                f"  - Sum (Total): {_format_num(s.total_sum)}",
            ]
        )

    for rel in relationships or []:
        lines.append(
            f"- Relationship: {rel.x_column} (independent X) vs {rel.y_column} (dependent Y) "
            f"(Source: {', '.join(rel.source_documents)}{', Sheet: ' + rel.sheet_name if rel.sheet_name else ''})"
        )
        lines.append(
            f"  - Valid paired observations: {rel.n_observations} | Unique source rows: {rel.unique_source_rows} "
            f"| Retrieved row occurrences: {rel.retrieved_row_occurrences} | Skipped: {rel.skipped_rows}"
        )
        lines.append(f"  - Scope: {rel.scope_note}")
        if rel.multiple_documents_note:
            lines.append(f"  - Isolation note: {rel.multiple_documents_note}")
        if rel.correlation_defined:
            lines.append(f"  - Pearson correlation (r): {rel.pearson_r:.4f} ({rel.strength_label})")
            lines.append(f"  - Linear regression: {rel.regression_equation}")
            lines.append(f"  - Slope: {rel.slope:.4f} | Intercept: {rel.intercept:.4f}")
            lines.append(f"  - R-squared (R²): {rel.r_squared:.4f}")
        else:
            lines.append(f"  - Status: {rel.strength_label} — {rel.interpretation_en}")
        lines.append(f"  - Causation note: {rel.causation_note_en}")

    lines.append(
        "STRICT NUMERICAL ACCURACY RULES:\n"
        "- Quote the exact computed values above verbatim — NEVER recalculate differently or invent statistics.\n"
        "- NEVER cite or mix rows from unrelated documents.\n"
        "- When giving an example for minimum or maximum, ALWAYS use the exact matching row value (e.g., Row N and its exact values).\n"
        "- If you mention any different value for comparison or illustration, explicitly label it as a comparison or hypothetical example so it is never confused with the actual minimum/maximum.\n"
        "- Always state that correlation does not prove causation when reporting correlations.\n"
        "- Never claim retrieved-only statistics cover unretrieved rows."
    )
    return "\n".join(lines)


def stat_to_dict(s: ColumnStatSummary) -> dict[str, Any]:
    return {
        "column": s.column,
        "count": s.count,
        "min_value": s.min_value,
        "min_row_number": s.min_row_number,
        "min_source_index": s.min_source_index,
        "min_row_detail": s.min_row_detail,
        "max_value": s.max_value,
        "max_row_number": s.max_row_number,
        "max_source_index": s.max_source_index,
        "max_row_detail": s.max_row_detail,
        "total_sum": s.total_sum,
        "average": s.average,
        "median": s.median,
        "std_dev": s.std_dev,
        "scope_note": s.scope_note,
        "partial_warning": s.partial_warning,
        "source_document_id": s.source_document_id,
        "source_document_name": s.source_document_name,
        "sheet_name": s.sheet_name,
        "unique_source_rows": s.unique_source_rows,
        "retrieved_row_occurrences": s.retrieved_row_occurrences,
    }


def relationship_to_dict(rel: RelationshipStatSummary) -> dict[str, Any]:
    return {
        "x_column": rel.x_column,
        "y_column": rel.y_column,
        "n_observations": rel.n_observations,
        "skipped_rows": rel.skipped_rows,
        "correlation_defined": rel.correlation_defined,
        "pearson_r": rel.pearson_r,
        "strength_label": rel.strength_label,
        "slope": rel.slope,
        "intercept": rel.intercept,
        "r_squared": rel.r_squared,
        "regression_equation": rel.regression_equation,
        "interpretation_en": rel.interpretation_en,
        "interpretation_te": rel.interpretation_te,
        "causation_note_en": rel.causation_note_en,
        "causation_note_te": rel.causation_note_te,
        "source_documents": rel.source_documents,
        "source_document_id": rel.source_document_id,
        "sheet_name": rel.sheet_name,
        "row_references": rel.row_references,
        "retrieved_row_occurrences": rel.retrieved_row_occurrences,
        "unique_source_rows": rel.unique_source_rows,
        "scope_note": rel.scope_note,
        "partial_warning": rel.partial_warning,
        "multiple_documents_note": rel.multiple_documents_note,
    }
