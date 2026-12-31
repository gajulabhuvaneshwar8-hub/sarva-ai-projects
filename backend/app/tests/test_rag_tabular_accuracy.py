"""Regression tests for row-preserving tabular chunking and deterministic RAG numerical accuracy."""

from uuid import uuid4

import pytest

from app.services.ai.providers import LLMProvider, LLMResult
from app.services.rag.chunking import chunk_segments
from app.services.rag.ingestion import ExtractedSegment
from app.services.rag.retrieval import RetrievedChunk
from app.services.rag.service import answer_with_rag, build_rag_prompt
from app.services.rag.tabular import (
    ParsedRowRecord,
    compute_pairwise_relationship,
    compute_statistical_insights,
    compute_tabular_stats,
    detect_numerical_intents,
    detect_relationship_intent,
    extract_explicit_column_pair,
    format_row_references,
    is_malformed_tabular_chunk,
    parse_records_from_chunks,
    resolve_and_compute_statistics,
    sanitize_citation_snippet,
)

# Realistic Salary_Data sample rows (30 records, exact classic dataset values)
_SALARY_ROWS = [
    (1.1, 39343), (1.3, 46205), (1.5, 37731), (2.0, 43525), (2.2, 39891),
    (2.9, 56642), (3.0, 60150), (3.2, 54445), (3.2, 64445), (3.7, 57189),
    (3.9, 63218), (4.0, 55794), (4.0, 56957), (4.1, 57081), (4.5, 61111),
    (4.9, 67938), (5.1, 66029), (5.3, 83088), (5.9, 81363), (6.0, 93940),
    (6.8, 91738), (7.1, 98273), (7.9, 101302), (8.2, 113812), (8.7, 109431),
    (9.0, 105582), (9.5, 116969), (9.6, 112635), (10.3, 122391), (10.5, 121872),
]


def _salary_segment() -> ExtractedSegment:
    lines = ["Sheet: Salary_Data", "Columns: YearsExperience, Salary"]
    for idx, (exp, sal) in enumerate(_SALARY_ROWS, start=1):
        lines.append(f"Row {idx} | YearsExperience: {exp} ; Salary: {sal}")
    return ExtractedSegment(text="\n".join(lines), page_number=1, label="Sheet 1: Salary_Data")


class _EchoCapturingLLM(LLMProvider):
    provider_name = "gemini"
    model_name = "gemini-3.5-flash-lite"

    def __init__(self) -> None:
        self.last_prompt = ""

    def is_configured(self) -> bool:
        return True

    async def generate(self, *, system_prompt, history, user_message) -> LLMResult:
        self.last_prompt = user_message
        return LLMResult(
            text=(
                "SECTION 1: SIMPLE ENGLISH\n"
                "The maximum salary is 122391 (Row 29: YearsExperience = 10.3, Salary = 122391) [2].\n\n"
                "SECTION 2: SIMPLE TELUGU\n"
                "గరిష్ట జీతం 122391 (Row 29: YearsExperience = 10.3, Salary = 122391) [2]."
            ),
            provider="gemini",
            model="gemini-3.5-flash-lite",
            prompt_tokens=40,
            completion_tokens=40,
            total_tokens=80,
            latency_ms=30,
        )

    async def stream(self, *, system_prompt, history, user_message):
        yield ""


def test_tabular_chunking_preserves_complete_rows_and_headers() -> None:
    seg = _salary_segment()
    chunks = chunk_segments([seg], chunk_size=600, chunk_overlap=120)
    assert len(chunks) >= 3

    seen_rows: set[int] = set()
    for ch in chunks:
        lines = [line.strip() for line in ch.content.splitlines() if line.strip()]
        assert lines[0] == "Sheet: Salary_Data"
        assert lines[1] == "Columns: YearsExperience, Salary"
        # Every data line must be a complete 'Row N | ...' record (never 'w 18' or 'rsExperience')
        for data_line in lines[2:]:
            assert data_line.startswith("Row "), f"Broken row fragment found: {data_line!r}"
            row_num = int(data_line.split("|", 1)[0].replace("Row", "").strip())
            seen_rows.add(row_num)

    assert seen_rows == set(range(1, 31))


def test_deterministic_stats_deduplicates_overlaps_and_handles_legacy_fragments() -> None:
    doc_id = uuid4()
    seg = _salary_segment()
    chunks_raw = chunk_segments([seg], chunk_size=900, chunk_overlap=150)
    retrieved = [
        RetrievedChunk(
            chunk_id=uuid4(),
            document_id=doc_id,
            filename="Salary_Data.xlsx",
            extension=".xlsx",
            chunk_index=c.chunk_index,
            page_number=c.page_number,
            content=c.content,
            similarity=0.80 - 0.02 * i,
        )
        for i, c in enumerate(chunks_raw)
    ]

    records = parse_records_from_chunks(retrieved)
    assert len(records) == 30  # Overlapping rows must NOT be double-counted

    summaries, warnings = compute_tabular_stats(
        "What is the maximum, minimum, average, sum, and count of Salary?",
        retrieved,
    )
    assert len(summaries) == 1
    sal_stat = summaries[0]
    assert sal_stat.column == "Salary"
    assert sal_stat.count == 30
    assert sal_stat.min_value == pytest.approx(37731.0)
    assert sal_stat.min_row_number == 3
    assert sal_stat.max_value == pytest.approx(122391.0)
    assert sal_stat.max_row_number == 29
    expected_sum = sum(s for _, s in _SALARY_ROWS)
    assert sal_stat.total_sum == pytest.approx(expected_sum)
    assert sal_stat.average == pytest.approx(expected_sum / 30, abs=1e-2)
    assert sal_stat.partial_warning is False
    assert warnings == []

    # Legacy truncated fragment ('w 18 | ...') must be ignored safely without corrupting row parsing
    legacy_chunk = RetrievedChunk(
        chunk_id=uuid4(),
        document_id=doc_id,
        filename="Salary_Data.xlsx",
        extension=".xlsx",
        chunk_index=1,
        page_number=1,
        content=(
            "w 18 | YearsExperience: 5.3 ; Salary: 83088\n"
            "Row 19 | YearsExperience: 5.9 ; Salary: 81363\n"
            "Row 29 | YearsExperience: 10.3 ; Salary: 122391"
        ),
        similarity=0.72,
    )
    partial_stats, partial_warnings = compute_tabular_stats("What is the highest salary?", [legacy_chunk])
    assert len(partial_stats) == 1
    assert partial_stats[0].count == 2  # Only complete Rows 19 and 29 parsed
    assert partial_stats[0].partial_warning is True
    assert len(partial_warnings) == 1
    assert "partial retrieved subset" in partial_stats[0].scope_note.lower()


def test_telugu_numerical_intents_and_row_reference_formatting() -> None:
    assert "max" in detect_numerical_intents("గరిష్ట జీతం ఎంత?")
    assert "min" in detect_numerical_intents("కనిష్ట Salary ఎంత?")
    assert "avg" in detect_numerical_intents("సగటు జీతం చెప్పండి")
    assert "sum" in detect_numerical_intents("మొత్తం Salary ఎంత?")
    assert "count" in detect_numerical_intents("ఎన్ని రికార్డులు ఉన్నాయి?")
    assert format_row_references([1, 2, 3, 5, 18, 19, 20]) == ["Rows 1–3", "Row 5", "Rows 18–20"]


async def test_rag_answer_injects_verified_stats_and_preserves_row_citations() -> None:
    doc_id = uuid4()
    c0 = RetrievedChunk(
        chunk_id=uuid4(),
        document_id=doc_id,
        filename="Salary_Data.xlsx",
        extension=".xlsx",
        chunk_index=0,
        page_number=1,
        content=(
            "Sheet: Salary_Data\nColumns: YearsExperience, Salary\n"
            "Row 1 | YearsExperience: 1.1 ; Salary: 39343\n"
            "Row 3 | YearsExperience: 1.5 ; Salary: 37731"
        ),
        similarity=0.71,
    )
    c1 = RetrievedChunk(
        chunk_id=uuid4(),
        document_id=doc_id,
        filename="Salary_Data.xlsx",
        extension=".xlsx",
        chunk_index=1,
        page_number=1,
        content=(
            "Sheet: Salary_Data\nColumns: YearsExperience, Salary\n"
            "Row 29 | YearsExperience: 10.3 ; Salary: 122391\n"
            "Row 30 | YearsExperience: 10.5 ; Salary: 121872"
        ),
        similarity=0.75,
    )
    llm = _EchoCapturingLLM()
    ans = await answer_with_rag(
        question="What is the maximum salary in Salary_Data?",
        chunks=[c0, c1],
        language_preference="both",
        llm_provider=llm,
    )
    assert ans.found_in_documents is True
    assert len(ans.computed_stats) == 1
    assert ans.computed_stats[0]["max_value"] == pytest.approx(122391.0)
    assert ans.computed_stats[0]["max_row_number"] == 29
    assert ans.computed_stats[0]["min_value"] == pytest.approx(37731.0)
    assert ans.computed_stats[0]["min_row_number"] == 3

    # Verify LLM prompt contains verified ground truth and example-distinction rules
    assert "VERIFIED TABULAR CALCULATIONS" in llm.last_prompt
    assert "122391 (Row 29: YearsExperience = 10.3, Salary = 122391)" in llm.last_prompt
    assert "never be confused" in llm.last_prompt.lower() or "never confused" in llm.last_prompt.lower()

    # Verify citation preserves exact row references & bilingual output
    assert len(ans.citations) == 1
    assert ans.citations[0].document_name == "Salary_Data.xlsx"
    assert ans.citations[0].page_number == 1
    assert ans.citations[0].row_references == ["Rows 29–30"]
    assert "122391" in ans.sections["english"]
    assert "122391" in ans.sections["telugu"]

    # Non-numerical query must NOT inject computed stats
    non_num_prompt = build_rag_prompt("Describe the document columns", [c0])
    assert "VERIFIED TABULAR CALCULATIONS" not in non_num_prompt


def _make_record(row_num: int, x: str | None, y: str | None) -> ParsedRowRecord:
    fields: dict[str, str] = {}
    if x is not None:
        fields["X"] = x
    if y is not None:
        fields["Y"] = y
    return ParsedRowRecord(
        source_index=1,
        document_id="doc-1",
        document_name="sample.csv",
        page_number=None,
        sheet_name=None,
        row_number=row_num,
        fields=fields,
        raw_line=f"Row {row_num} | X: {x} ; Y: {y}",
    )


def test_pearson_correlation_regression_and_edge_cases() -> None:
    # 1. Exact positive linear relationship: Y = 2*X + 3 -> r=+1, slope=2, intercept=3, R^2=1
    pos = [_make_record(i, str(i), str(2 * i + 3)) for i in range(1, 6)]
    res_pos = compute_pairwise_relationship(pos, x_column="X", y_column="Y")
    assert res_pos.correlation_defined is True
    assert res_pos.pearson_r == pytest.approx(1.0, abs=1e-4)
    assert res_pos.slope == pytest.approx(2.0, abs=1e-4)
    assert res_pos.intercept == pytest.approx(3.0, abs=1e-4)
    assert res_pos.r_squared == pytest.approx(1.0, abs=1e-4)
    assert "strong positive" in res_pos.interpretation_en.lower()
    assert "బలమైన సానుకూల" in res_pos.interpretation_te
    assert "causation" in res_pos.causation_note_en.lower()
    assert "causation" in res_pos.causation_note_te.lower()

    # 2. Exact negative linear relationship: Y = -3*X + 10 -> r=-1, slope=-3, intercept=10, R^2=1
    neg = [_make_record(i, str(i), str(-3 * i + 10)) for i in range(1, 6)]
    res_neg = compute_pairwise_relationship(neg, x_column="X", y_column="Y")
    assert res_neg.pearson_r == pytest.approx(-1.0, abs=1e-4)
    assert res_neg.slope == pytest.approx(-3.0, abs=1e-4)
    assert res_neg.intercept == pytest.approx(10.0, abs=1e-4)
    assert "strong negative" in res_neg.interpretation_en.lower()
    assert "బలమైన ప్రతికూల" in res_neg.interpretation_te

    # 3. Exact zero correlation (symmetric) -> r=0, R^2=0
    zero = [
        _make_record(1, "-2", "4"),
        _make_record(2, "-1", "1"),
        _make_record(3, "0", "0"),
        _make_record(4, "1", "1"),
        _make_record(5, "2", "4"),
    ]
    res_zero = compute_pairwise_relationship(zero, x_column="X", y_column="Y")
    assert res_zero.correlation_defined is True
    assert res_zero.pearson_r == pytest.approx(0.0, abs=1e-4)
    assert res_zero.r_squared == pytest.approx(0.0, abs=1e-4)
    assert "weak" in res_zero.interpretation_en.lower()

    # 4. Constant column -> undefined correlation
    const = [_make_record(i, str(i), "50") for i in range(1, 6)]
    res_const = compute_pairwise_relationship(const, x_column="X", y_column="Y")
    assert res_const.correlation_defined is False
    assert res_const.pearson_r is None
    assert "constant" in res_const.strength_label.lower()

    # 5. Missing and invalid numeric values safely skipped
    dirty = [
        _make_record(1, "1", "10"),
        _make_record(2, "N/A", "20"),
        _make_record(3, "2", "invalid"),
        _make_record(4, None, "30"),
        _make_record(5, "3", "30"),
        _make_record(6, "4", "40"),
    ]
    res_dirty = compute_pairwise_relationship(dirty, x_column="X", y_column="Y")
    assert res_dirty.n_observations == 3
    assert res_dirty.skipped_rows == 3
    assert res_dirty.pearson_r == pytest.approx(1.0, abs=1e-4)

    # 6. Insufficient observations (< 3)
    tiny = [_make_record(1, "1", "2"), _make_record(2, "2", "4")]
    res_tiny = compute_pairwise_relationship(tiny, x_column="X", y_column="Y")
    assert res_tiny.correlation_defined is False
    assert "at least 3" in res_tiny.interpretation_en.lower()


def test_malformed_citation_sanitization() -> None:
    bad_chunk = (
        "w 18 | YearsExperience: 5.3 ; Salary: 83088\n"
        "Row 19 | YearsExperience: 5.9 ; Salary: 81363\n"
        "Row 20 | YearsExperience: 6.0 ; Salary: 93940"
    )
    assert is_malformed_tabular_chunk(bad_chunk, ".xlsx") is True
    snippet = sanitize_citation_snippet(bad_chunk, ".xlsx")
    assert not snippet.startswith("w 18")
    assert "w 18" not in snippet
    assert snippet.startswith("Row 19 | YearsExperience: 5.9")

    pipe_chunk = "| User ID: 15600575 ; Gender: Male\nRow 10 | User ID: 15727311 ; Age: 25"
    assert is_malformed_tabular_chunk(pipe_chunk, ".csv") is True
    assert sanitize_citation_snippet(pipe_chunk, ".csv").startswith("Row 10 |")


def test_salary_data_full_stats_correlation_and_regression() -> None:
    doc_id = uuid4()
    seg = _salary_segment()
    chunks_raw = chunk_segments([seg], chunk_size=1000, chunk_overlap=180)
    retrieved = [
        RetrievedChunk(
            chunk_id=uuid4(),
            document_id=doc_id,
            filename="Salary_Data.xlsx",
            extension=".xlsx",
            chunk_index=c.chunk_index,
            page_number=c.page_number,
            content=c.content,
            similarity=0.80,
        )
        for c in chunks_raw
    ]
    assert detect_relationship_intent("What is the correlation between YearsExperience and Salary?") is True
    assert detect_relationship_intent("YearsExperience మరియు Salary మధ్య సంబంధం ఏమిటి?") is True

    desc, _ = compute_tabular_stats("mean median standard deviation of Salary", retrieved)
    sal_desc = desc[0]
    assert sal_desc.count == 30
    assert sal_desc.min_value == pytest.approx(37731.0)
    assert sal_desc.max_value == pytest.approx(122391.0)
    assert sal_desc.median == pytest.approx(65237.0, abs=1.0)
    assert sal_desc.std_dev is not None and sal_desc.std_dev == pytest.approx(27414.43, abs=1.0)

    insights = compute_statistical_insights(
        "What is the linear regression and correlation between YearsExperience and Salary?",
        retrieved,
    )
    assert len(insights) == 1
    rel = insights[0]
    assert rel.x_column == "YearsExperience"
    assert rel.y_column == "Salary"
    assert rel.n_observations == 30
    assert rel.partial_warning is False
    # Classic Salary_Data OLS results: r ≈ 0.9782, slope ≈ 9449.96, intercept ≈ 25792.20, R² ≈ 0.9570
    assert rel.pearson_r == pytest.approx(0.9782, abs=1e-3)
    assert rel.slope == pytest.approx(9449.96, abs=1.0)
    assert rel.intercept == pytest.approx(25792.20, abs=1.0)
    assert rel.r_squared == pytest.approx(0.9570, abs=1e-3)
    assert rel.source_documents == ["Salary_Data.xlsx"]
    assert rel.row_references == ["Rows 1–30"]


def _ads_chunk(doc_id) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=uuid4(),
        document_id=doc_id,
        filename="Social_Network_Ads.csv",
        extension=".csv",
        chunk_index=0,
        page_number=None,
        content=(
            "Columns: User ID, Gender, Age, EstimatedSalary, Purchased\n"
            "Row 1 | User ID: 15624510 ; Gender: Male ; Age: 19 ; EstimatedSalary: 19000 ; Purchased: 0\n"
            "Row 2 | User ID: 15810944 ; Gender: Male ; Age: 35 ; EstimatedSalary: 20000 ; Purchased: 0\n"
            "Row 3 | User ID: 15668575 ; Gender: Female ; Age: 26 ; EstimatedSalary: 43000 ; Purchased: 0\n"
            "Row 4 | User ID: 15603246 ; Gender: Female ; Age: 27 ; EstimatedSalary: 57000 ; Purchased: 0"
        ),
        similarity=0.60,
    )


async def test_document_isolation_exact_columns_and_ambiguity() -> None:
    sal_doc_id = uuid4()
    ads_doc_id = uuid4()
    sal_chunks_raw = chunk_segments([_salary_segment()], chunk_size=1000, chunk_overlap=180)
    sal_chunks = [
        RetrievedChunk(
            chunk_id=uuid4(),
            document_id=sal_doc_id,
            filename="Salary_Data.xlsx",
            extension=".xlsx",
            chunk_index=c.chunk_index,
            page_number=c.page_number,
            content=c.content,
            similarity=0.80,
        )
        for c in sal_chunks_raw
    ]
    # Deliberately place Social_Network_Ads.csv FIRST to prove exact column matching beats chunk order!
    mixed_chunks = [_ads_chunk(ads_doc_id)] + sal_chunks

    # Explicit phrasing parsing
    assert extract_explicit_column_pair(
        "Calculate the Pearson correlation between YearsExperience and Salary."
    ) == ("YearsExperience", "Salary")
    assert extract_explicit_column_pair(
        "Compute the regression of Salary against YearsExperience"
    ) == ("YearsExperience", "Salary")
    assert extract_explicit_column_pair(
        "Use YearsExperience as X and Salary as Y"
    ) == ("YearsExperience", "Salary")
    assert extract_explicit_column_pair(
        "relationship between Age and EstimatedSalary"
    ) == ("Age", "EstimatedSalary")

    # 1. YearsExperience + Salary resolves strictly to Salary_Data.xlsx (30 unique, 30 paired; Ads ignored!)
    res = resolve_and_compute_statistics(
        "Calculate the Pearson correlation between YearsExperience and Salary.",
        mixed_chunks,
    )
    assert res.status == "ok"
    assert res.selected_document_id == str(sal_doc_id)
    assert res.selected_document_name == "Salary_Data.xlsx"
    assert res.selected_sheet_name == "Salary_Data"
    assert res.excluded_documents == ["Social_Network_Ads.csv"]
    assert res.multiple_documents_note is not None
    rel = res.relationships[0]
    assert rel.x_column == "YearsExperience"
    assert rel.y_column == "Salary"
    assert rel.n_observations == 30
    assert rel.unique_source_rows == 30
    assert rel.retrieved_row_occurrences >= 30
    assert rel.pearson_r == pytest.approx(0.9782, abs=1e-3)
    assert rel.source_documents == ["Salary_Data.xlsx"]

    # 2. YearsExperience + EstimatedSalary MUST fail honestly (never mix the two docs!)
    cross = resolve_and_compute_statistics(
        "Calculate the Pearson correlation between YearsExperience and EstimatedSalary.",
        mixed_chunks,
    )
    assert cross.status == "column_not_found"
    assert "EstimatedSalary" in (cross.error_message or "")
    assert "YearsExperience" in (cross.error_message or "")
    assert cross.relationships == []

    # 3. Direct call mixing two document_ids raises ValueError
    r_a = _make_record(1, "1", "10")
    r_b = ParsedRowRecord(
        source_index=1,
        document_id="doc-2",
        document_name="other.csv",
        page_number=None,
        sheet_name=None,
        row_number=1,
        fields={"X": "2", "Y": "20"},
        raw_line="Row 1 | X: 2 ; Y: 20",
    )
    with pytest.raises(ValueError, match="multiple documents"):
        compute_pairwise_relationship([r_a, r_b], x_column="X", y_column="Y")

    # 4. Explicitly selected document_id overrides other retrieved chunks
    explicit_ads = resolve_and_compute_statistics(
        "Calculate the correlation between YearsExperience and Salary.",
        mixed_chunks,
        explicit_document_ids=[str(ads_doc_id)],
    )
    assert explicit_ads.status == "column_not_found"

    # 5. Missing column returns honest error inside answer_with_rag (no fake stat card!)
    llm = _EchoCapturingLLM()
    err_ans = await answer_with_rag(
        question="Calculate correlation between YearsExperience and Bonus.",
        chunks=sal_chunks,
        language_preference="both",
        llm_provider=llm,
    )
    assert err_ans.statistical_error is not None
    assert "Bonus" in err_ans.statistical_error
    assert err_ans.statistical_insights == []
    assert err_ans.citations == []

    # 6. Ambiguous documents containing identical columns trigger explicit ambiguity response
    sal_copy_id = uuid4()
    sal_copy = RetrievedChunk(
        chunk_id=uuid4(),
        document_id=sal_copy_id,
        filename="Salary_Data_Copy.xlsx",
        extension=".xlsx",
        chunk_index=0,
        page_number=1,
        content=sal_chunks[0].content,
        similarity=0.79,
    )
    ambig = resolve_and_compute_statistics(
        "Calculate the Pearson correlation between YearsExperience and Salary.",
        [sal_chunks[0], sal_copy],
    )
    assert ambig.status == "ambiguous_document"
    assert "multiple documents" in (ambig.error_message or "").lower()

    # 7. answer_with_rag isolates citations strictly to Salary_Data.xlsx (NO Social_Network_Ads.csv!)
    full_ans = await answer_with_rag(
        question="Calculate the Pearson correlation between YearsExperience and Salary.",
        chunks=mixed_chunks,
        language_preference="both",
        llm_provider=llm,
    )
    assert full_ans.statistical_error is None
    assert full_ans.multiple_documents_note is not None
    assert all(c.document_name == "Salary_Data.xlsx" for c in full_ans.citations)
    assert 'document="Social_Network_Ads.csv"' not in llm.last_prompt
    assert "EstimatedSalary" not in llm.last_prompt
    assert "Social_Network_Ads.csv ignored" in llm.last_prompt
    assert full_ans.statistical_insights[0]["x_column"] == "YearsExperience"
    assert full_ans.statistical_insights[0]["y_column"] == "Salary"
    assert full_ans.statistical_insights[0]["n_observations"] == 30
