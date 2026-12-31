"""Comprehensive automated tests for the BTech AI Exam Preparation Assistant."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import jwt
import pytest
from httpx import AsyncClient

from app.config import Settings, get_settings
from app.database import get_db
from app.main import app
from app.security.rate_limit import _auth_limiter, _global_limiter
from app.services.ai.providers import (
    LLMProvider,
    LLMResult,
    ProviderRequestError,
    ProviderTimeoutError,
)
from app.services.exam_prep.answer_generator import parse_json_payload, validate_mcq_item
from app.services.exam_prep.document_analyzer import analyze_study_material, build_unit_chunk_text
from app.services.exam_prep.evaluation_service import evaluate_mock_test
from app.services.exam_prep.export_service import (
    build_attempt_result_pdf,
    build_question_bank_pdf,
    ensure_unicode_font,
)
from app.services.exam_prep.mock_test_service import filter_matching_questions
from app.services.exam_prep.question_generator import generate_exam_questions
from app.services.exam_prep.question_prioritizer import prioritize_question
from app.services.rag.ingestion import ExtractedSegment, ScannedPDFError

TEST_JWT_SECRET = "exam-prep-test-secret-key-at-least-32-bytes!!"


def _settings(**overrides) -> Settings:
    defaults = {
        "_env_file": None,
        "environment": "test",
        "supabase_url": "https://example-project.supabase.co",
        "supabase_anon_key": "public-key",
        "supabase_jwt_secret": TEST_JWT_SECRET,
        "supabase_jwt_audience": "authenticated",
        "ai_provider": "gemini",
        "gemini_api_key": "configured",
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _token() -> str:
    return jwt.encode(
        {
            "sub": str(uuid4()),
            "aud": "authenticated",
            "iss": "https://example-project.supabase.co/auth/v1",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=20),
        },
        TEST_JWT_SECRET,
        algorithm="HS256",
    )


class _StubExamLLM(LLMProvider):
    provider_name = "gemini"
    model_name = "gemini-3.5-flash-lite"

    def __init__(self, response_text: str) -> None:
        self._text = response_text

    def is_configured(self) -> bool:
        return True

    async def generate(self, *, system_prompt, history, user_message) -> LLMResult:
        return LLMResult(
            text=self._text,
            provider="gemini",
            model="gemini-3.5-flash-lite",
            prompt_tokens=30,
            completion_tokens=60,
            total_tokens=90,
            latency_ms=40,
        )

    async def stream(self, *, system_prompt, history, user_message):
        yield ""


@pytest.fixture(autouse=True)
def _cleanup():
    _global_limiter.reset()
    _auth_limiter.reset()
    yield
    app.dependency_overrides.clear()
    _global_limiter.reset()
    _auth_limiter.reset()


def test_topic_unit_definition_formula_extraction(tmp_path: Path) -> None:
    sample_txt = (
        "UNIT 1: Introduction to Machine Learning\n"
        "1.1 Supervised Learning\n"
        "Supervised learning is defined as learning from labeled input-output pairs.\n"
        "Example: Predicting house prices using historical records.\n"
        "Loss = (y - y_hat)^2\n"
        "Figure 1: Training Pipeline Overview\n"
        "UNIT 2: Neural Networks\n"
        "2.1 Backpropagation\n"
        "Backpropagation refers to propagating error gradients backward through layers.\n"
        "Table 1: Activation Functions Comparison\n"
    )
    file_path = tmp_path / "ml_notes.txt"
    file_path.write_text(sample_txt, encoding="utf-8")

    analysis = analyze_study_material(file_path, ".txt", "ml_notes.txt")
    assert len(analysis.structure.units) == 2
    assert "Machine Learning" in analysis.structure.units[0].unit_title
    assert "Neural Networks" in analysis.structure.units[1].unit_title
    assert "Supervised Learning" in analysis.structure.topics
    assert "Backpropagation" in analysis.structure.topics
    assert len(analysis.structure.definitions) >= 2
    assert len(analysis.structure.formulas) >= 1
    assert len(analysis.structure.examples) >= 1
    assert len(analysis.structure.tables_diagrams) >= 2


def test_unit_chunk_builder_filters_pages() -> None:
    segs = [
        ExtractedSegment(text="Page 1 intro content", page_number=1),
        ExtractedSegment(text="Page 2 unit two content", page_number=2),
        ExtractedSegment(text="Page 3 unit three content", page_number=3),
    ]
    ctx, pages = build_unit_chunk_text(segs, page_start=2, page_end=2)
    assert pages == [2]
    assert "Page 2 unit two content" in ctx
    assert "Page 1 intro" not in ctx
    assert "Page 3 unit three" not in ctx


def test_mcq_validation_and_question_prioritization() -> None:
    assert (
        validate_mcq_item(
            {
                "question": "What is 1NF?",
                "options": ["A) Atomic values", "B) No FK", "C) Indexes", "D) Views"],
                "correct_option": "A",
            }
        )
        is True
    )
    assert (
        validate_mcq_item(
            {
                "question": "Broken MCQ",
                "options": ["A) Only one"],
                "correct_option": "A",
            }
        )
        is False
    )
    assert (
        validate_mcq_item(
            {
                "question": "Invalid key",
                "options": ["A) 1", "B) 2", "C) 3", "D) 4"],
                "correct_option": "E",
            }
        )
        is False
    )
    assert prioritize_question(question_text="Define normalization", question_type="2_mark", has_definition=True) == "High Priority"
    assert prioritize_question(question_text="Explain architecture", question_type="10_mark") == "High Priority"
    assert prioritize_question(question_text="List advantages", question_type="5_mark") == "Medium Priority"
    assert prioritize_question(question_text="Quick oral check", question_type="viva") == "Additional Practice"
    assert parse_json_payload('```json\n{"ok": true}\n```') == {"ok": True}


async def test_question_generation_and_fabricated_page_rejection() -> None:
    llm_json = """
    {
      "insufficient_evidence": false,
      "items": [
        {
          "topic_name": "Supervised Learning",
          "question": "Define Supervised Learning.",
          "answer_english": "Supervised learning uses labeled input-output pairs.",
          "answer_telugu": "సూపర్వైజ్డ్ లెర్నింగ్ లేబుల్ చేసిన డేటాతో పనిచేస్తుంది.",
          "difficulty": "Easy",
          "priority": "High Priority",
          "source_page_number": 2,
          "source_section": "Unit 1"
        },
        {
          "topic_name": "Fake Page Check",
          "question": "What is gradient descent?",
          "answer_english": "Iterative optimization.",
          "answer_telugu": "క్రమబద్ధమైన ఆప్టిమైజేషన్.",
          "source_page_number": 999
        }
      ]
    }
    """
    res = await generate_exam_questions(
        llm_provider=_StubExamLLM(llm_json),
        document_name="ml.pdf",
        context_text="<<<SOURCE_EXCERPT Page 2>>>\nSupervised learning uses labeled pairs.\n<<<END_SOURCE_EXCERPT>>>",
        valid_pages=[2],
        question_type="2_mark",
        count=2,
        language_preference="both",
    )
    assert res.insufficient_evidence is False
    assert len(res.items) == 2
    assert res.items[0].source_page_number == 2
    # Fabricated page 999 MUST be dropped to None!
    assert res.items[1].source_page_number is None


async def test_insufficient_evidence_returns_empty_honestly() -> None:
    res = await generate_exam_questions(
        llm_provider=_StubExamLLM('{"insufficient_evidence": true, "items": []}'),
        document_name="empty.pdf",
        context_text="minimal text",
        valid_pages=[1],
        question_type="10_mark",
        count=2,
        language_preference="both",
    )
    assert res.insufficient_evidence is True
    assert res.items == []


async def test_mock_test_objective_and_descriptive_evaluation() -> None:
    questions = [
        {
            "id": "q1",
            "question_type": "mcq",
            "topic_name": "DBMS",
            "question_text": "What removes partial dependency?",
            "correct_option": "B",
            "marks": 1,
            "source_document_name": "dbms.pdf",
            "source_page_number": 4,
        },
        {
            "id": "q2",
            "question_type": "2_mark",
            "topic_name": "ML",
            "question_text": "Define overfitting.",
            "model_answer_english": "Model fits training noise poorly generalizing to test data.",
            "marks": 2,
            "source_document_name": "ml.pdf",
            "source_page_number": 7,
        },
    ]
    eval_res = await evaluate_mock_test(
        questions=questions,
        submitted_answers={"q1": "A", "q2": "It memorizes training data and fails on new data."},
        llm_provider=_StubExamLLM('{"score": 1.8, "feedback": "Good conceptual understanding."}'),
    )
    assert eval_res.objective_score == 0.0
    assert eval_res.descriptive_score == pytest.approx(1.8)
    assert eval_res.total_score == pytest.approx(1.8)
    assert eval_res.max_score == 3.0
    assert "DBMS" in eval_res.weak_topics
    assert "ML" not in eval_res.weak_topics


def test_pdf_export_valid_bytes_and_telugu_font_check() -> None:
    _, has_te = ensure_unicode_font()
    pdf_bytes, flag = build_question_bank_pdf(
        title="DBMS Question Bank",
        subtitle="BTech CSE Sem 5",
        items=[
            {
                "question_text": "Explain 1NF, 2NF, and 3NF.",
                "marks": 10,
                "priority": "High Priority",
                "answer_english": "Normalization eliminates redundancy.",
                "answer_telugu": "నార్మలైజేషన్ డేటా డూప్లికేషన్‌ను తగ్గిస్తుంది.",
                "source_document_name": "dbms.pdf",
                "source_page_number": 5,
            }
        ],
    )
    assert pdf_bytes.startswith(b"%PDF-")
    assert flag == has_te

    res_pdf, _ = build_attempt_result_pdf(
        test_title="Mid Exam",
        objective_score=4.0,
        descriptive_score=3.5,
        total_score=7.5,
        max_score=10.0,
        weak_topics=["Normalization"],
        evaluations=[
            {
                "question_text": "Define 2NF",
                "score": 1.5,
                "max_score": 2.0,
                "student_answer": "No partial dependency",
                "feedback": "Correct concept!",
            }
        ],
    )
    assert res_pdf.startswith(b"%PDF-")


async def test_exam_prep_api_auth_and_status(async_client: AsyncClient) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings()
    st = await async_client.get("/api/v1/exam-prep/status")
    assert st.status_code == 200
    assert st.json()["ai_configured"] is True
    assert ".pdf" in st.json()["supported_extensions"]

    assert (await async_client.get("/api/v1/exam-prep/materials")).status_code == 401
    assert (await async_client.get("/api/v1/exam-prep/progress")).status_code == 401
    assert (
        await async_client.post(
            "/api/v1/exam-prep/questions/generate",
            json={"material_id": str(uuid4()), "question_type": "2_mark"},
        )
    ).status_code == 401

    # Unsupported file format rejected cleanly
    resp = await async_client.post(
        "/api/v1/exam-prep/materials",
        headers={"Authorization": f"Bearer {_token()}"},
        files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
    )
    assert resp.status_code == 422


class _FakeScalarResult:
    def __init__(self, items):
        self._items = items

    def scalars(self):
        return self

    def all(self):
        return list(self._items)

    def scalar_one_or_none(self):
        return self._items[0] if self._items else None


class _FakeMockTestDB:
    def __init__(self, material, doc, questions, owner_id):
        self._material = material
        self._doc = doc
        self._questions = questions
        self._owner_id = owner_id
        self.added = []
        self._call = 0

    async def execute(self, stmt):
        self._call += 1
        sql = str(stmt)
        if "FROM exam_materials" in sql:
            return _FakeScalarResult([self._material] if self._material and self._material.user_id == self._owner_id else [])
        if "FROM uploaded_documents" in sql:
            return _FakeScalarResult([self._doc] if self._doc and self._doc.user_id == self._owner_id else [])
        if "FROM exam_questions" in sql:
            return _FakeScalarResult([q for q in self._questions if q.user_id == self._owner_id])
        return _FakeScalarResult([])

    def add(self, obj):
        self.added.append(obj)

    async def commit(self):
        return None

    async def refresh(self, obj):
        if getattr(obj, "id", None) is None:
            obj.id = uuid4()
        if getattr(obj, "created_at", None) is None:
            obj.created_at = datetime.now(timezone.utc)


def _token_for(user_id) -> str:
    return jwt.encode(
        {
            "sub": str(user_id),
            "aud": "authenticated",
            "iss": "https://example-project.supabase.co/auth/v1",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=20),
        },
        TEST_JWT_SECRET,
        algorithm="HS256",
    )


def _make_mat_and_doc(user_id, *, status_val="ready"):
    doc_id = uuid4()
    mat_id = uuid4()
    mat = SimpleNamespace(
        id=mat_id,
        document_id=doc_id,
        user_id=user_id,
        degree="BTech",
        branch="CSE",
        subject_name="DBMS",
        status=status_val,
        error_message=None,
    )
    doc = SimpleNamespace(
        id=doc_id,
        user_id=user_id,
        filename="DBMS_Notes.pdf",
        extension=".pdf",
        storage_path="uploads/documents/test.pdf",
    )
    return mat, doc


def _make_question_row(mat_id, user_id, *, qtype="important", unit_number=None, diff="Medium", idx=1, options=None, correct=None):
    return SimpleNamespace(
        id=uuid4(),
        material_id=mat_id,
        user_id=user_id,
        question_type=qtype,
        unit_number=unit_number,
        topic_name="Relational Model",
        question_text=f"Sample {qtype} question {idx}",
        options_json=options,
        correct_option=correct,
        answer_english="Grounded answer in English.",
        answer_telugu="తెలుగు సమాధానం.",
        explanation_english="Explanation EN",
        explanation_telugu="Explanation TE",
        difficulty=diff,
        marks=1 if qtype == "mcq" else 2,
        source_document_name="DBMS_Notes.pdf",
        source_page_number=2,
        source_section="Unit 1",
    )


class _RoutedStubLLM(LLMProvider):
    provider_name = "gemini"
    model_name = "gemini-3.5-flash-lite"

    def __init__(self, *, configured=True, responses=None, exc=None):
        self._configured = configured
        self._responses = list(responses or [])
        self._exc = exc
        self.calls = 0

    def is_configured(self) -> bool:
        return self._configured

    async def generate(self, *, system_prompt, history, user_message) -> LLMResult:
        self.calls += 1
        if self._exc is not None:
            raise self._exc
        text = self._responses.pop(0) if self._responses else '{"insufficient_evidence": true, "items": []}'
        return LLMResult(
            text=text,
            provider="gemini",
            model="gemini-3.5-flash-lite",
            prompt_tokens=20,
            completion_tokens=40,
            total_tokens=60,
            latency_ms=10,
        )

    async def stream(self, *, system_prompt, history, user_message):
        yield ""


def test_filter_matching_questions_filters_type_unit_and_invalid_mcq() -> None:
    rows = [
        {"id": "1", "question_type": "important", "unit_number": 1, "difficulty": "Medium", "question_text": "Important Q"},
        {
            "id": "2",
            "question_type": "mcq",
            "unit_number": 1,
            "difficulty": "Easy",
            "question_text": "Valid MCQ",
            "options_json": ["A) 1", "B) 2", "C) 3", "D) 4"],
            "correct_option": "B",
        },
        {
            "id": "3",
            "question_type": "mcq",
            "unit_number": 1,
            "difficulty": "Medium",
            "question_text": "Broken MCQ missing options",
            "options_json": ["A) only one"],
            "correct_option": "A",
        },
        {"id": "4", "question_type": "2_mark", "unit_number": 2, "difficulty": "Medium", "question_text": "Unit 2 Q"},
        {"id": "5", "question_type": "mcq", "unit_number": 1, "difficulty": "Easy", "question_text": "Valid MCQ"},
    ]
    matched = filter_matching_questions(rows, question_types=["mcq", "2_mark"], unit_number=1, difficulty="Medium")
    assert [m["id"] for m in matched] == ["2"]


async def test_mock_test_reuses_matching_existing_bank_without_llm(async_client: AsyncClient) -> None:
    user_id = uuid4()
    mat, doc = _make_mat_and_doc(user_id)
    saved = [
        _make_question_row(
            mat.id,
            user_id,
            qtype="mcq",
            unit_number=1,
            idx=1,
            options=["A) 1NF", "B) 2NF", "C) 3NF", "D) BCNF"],
            correct="A",
        ),
        _make_question_row(mat.id, user_id, qtype="2_mark", unit_number=1, idx=2),
    ]
    fake_db = _FakeMockTestDB(mat, doc, saved, owner_id=user_id)
    stub_llm = _RoutedStubLLM(configured=False)

    async def _override_db():
        yield fake_db

    app.dependency_overrides[get_settings] = lambda: _settings(gemini_api_key="")
    app.dependency_overrides[get_db] = _override_db

    with patch("app.api.exam_prep.build_llm_provider", return_value=stub_llm):
        resp = await async_client.post(
            "/api/v1/exam-prep/mock-tests/generate",
            headers={"Authorization": f"Bearer {_token_for(user_id)}"},
            json={
                "material_id": str(mat.id),
                "unit_number": 1,
                "difficulty": "Medium",
                "question_count": 2,
                "question_types": ["mcq", "2_mark"],
                "language_preference": "both",
            },
        )
    assert resp.status_code == 201
    data = resp.json()
    assert data["question_count"] == 2
    assert data["total_marks"] == 3
    assert stub_llm.calls == 0
    assert len(fake_db.added) == 1


async def test_mock_test_regression_ignores_non_matching_important_questions_and_generates(
    async_client: AsyncClient,
) -> None:
    """Reproduces the exact live bug: 5 saved 'important' questions must NOT block generating 5 MCQ/2_mark."""
    user_id = uuid4()
    mat, doc = _make_mat_and_doc(user_id)
    saved_important = [
        _make_question_row(mat.id, user_id, qtype="important", unit_number=None, idx=i)
        for i in range(1, 6)
    ]
    fake_db = _FakeMockTestDB(mat, doc, saved_important, owner_id=user_id)

    mcq_json = """
    {"insufficient_evidence": false, "items": [
      {"topic_name": "Keys", "question": "Which key uniquely identifies a tuple?", "options": ["A) Primary key", "B) Foreign key", "C) Non-key", "D) View"], "correct_option": "A", "explanation_english": "Unique and non-null.", "explanation_telugu": "యూనిక్ కీ.", "difficulty": "Medium", "source_page_number": 2},
      {"topic_name": "SQL", "question": "Which SQL command removes a table structure?", "options": ["A) DELETE", "B) DROP", "C) UPDATE", "D) INSERT"], "correct_option": "B", "explanation_english": "DROP deletes schema.", "explanation_telugu": "DROP టేబుల్ తొలగిస్తుంది.", "difficulty": "Easy", "source_page_number": 3},
      {"topic_name": "ACID", "question": "What does A stand for in ACID?", "options": ["A) Atomicity", "B) Array", "C) Alias", "D) Aggregate"], "correct_option": "A", "explanation_english": "All or nothing.", "explanation_telugu": "పూర్తిగా లేదా అసలు కాదు.", "difficulty": "Easy", "source_page_number": 4}
    ]}
    """
    two_mark_json = """
    {"insufficient_evidence": false, "items": [
      {"topic_name": "DBMS", "question": "Define Primary Key.", "answer_english": "A unique non-null identifier.", "answer_telugu": "యూనిక్ ఐడెంటిఫైయర్.", "difficulty": "Easy", "source_page_number": 2},
      {"topic_name": "SQL", "question": "Differentiate DDL and DML.", "answer_english": "DDL defines schema; DML manipulates rows.", "answer_telugu": "DDL నిర్మాణం; DML డేటా.", "difficulty": "Medium", "source_page_number": 3}
    ]}
    """
    stub_llm = _RoutedStubLLM(configured=True, responses=[mcq_json, two_mark_json])

    async def _override_db():
        yield fake_db

    app.dependency_overrides[get_settings] = lambda: _settings()
    app.dependency_overrides[get_db] = _override_db

    with (
        patch("app.api.exam_prep.build_llm_provider", return_value=stub_llm),
        patch(
            "app.api.exam_prep._load_unit_context",
            new=AsyncMock(return_value=("<<<SOURCE_EXCERPT Page 2>>>DBMS content<<<END_SOURCE_EXCERPT>>>", [2, 3, 4], None)),
        ),
    ):
        resp = await async_client.post(
            "/api/v1/exam-prep/mock-tests/generate",
            headers={"Authorization": f"Bearer {_token_for(user_id)}"},
            json={
                "material_id": str(mat.id),
                "difficulty": "Medium",
                "question_count": 5,
                "question_types": ["mcq", "2_mark"],
                "language_preference": "both",
            },
        )
    assert resp.status_code == 201
    data = resp.json()
    assert data["question_count"] == 5
    assert stub_llm.calls == 2
    assert {q["question_type"] for q in data["questions"]} == {"mcq", "2_mark"}


async def test_mock_test_actionable_errors(async_client: AsyncClient) -> None:
    user_id = uuid4()
    other_user_id = uuid4()
    mat, doc = _make_mat_and_doc(user_id)

    async def _run_case(
        *,
        owner_id=user_id,
        saved_questions=None,
        llm=None,
        context_side_effect=None,
        context_return=("<<<SOURCE_EXCERPT Page 1>>>DBMS<<<END_SOURCE_EXCERPT>>>", [1], None),
        req_count=3,
    ):
        fake_db = _FakeMockTestDB(mat, doc, saved_questions or [], owner_id=owner_id)

        async def _override_db():
            yield fake_db

        app.dependency_overrides[get_settings] = lambda: _settings()
        app.dependency_overrides[get_db] = _override_db
        load_mock = (
            AsyncMock(side_effect=context_side_effect)
            if context_side_effect is not None
            else AsyncMock(return_value=context_return)
        )
        with (
            patch("app.api.exam_prep.build_llm_provider", return_value=llm),
            patch("app.api.exam_prep._load_unit_context", new=load_mock),
        ):
            return await async_client.post(
                "/api/v1/exam-prep/mock-tests/generate",
                headers={"Authorization": f"Bearer {_token_for(owner_id)}"},
                json={
                    "material_id": str(mat.id),
                    "difficulty": "Medium",
                    "question_count": req_count,
                    "question_types": ["mcq"],
                    "language_preference": "both",
                },
            )

    # 1. Cross-user isolation -> 404
    r_iso = await _run_case(owner_id=other_user_id, llm=_RoutedStubLLM(configured=True))
    assert r_iso.status_code == 404

    # 2. Missing GEMINI_API_KEY and no matching saved questions -> 503
    r_key = await _run_case(llm=_RoutedStubLLM(configured=False))
    assert r_key.status_code == 503
    assert "not configured" in r_key.json()["error"]["message"].lower()
    assert "backend/.env" not in r_key.json()["error"]["message"]
    assert "GEMINI_API_KEY" not in r_key.json()["error"]["message"]

    # 3. Partial saved questions + missing key -> 503 with exact counts
    partial_q = _make_question_row(
        mat.id,
        user_id,
        qtype="mcq",
        options=["A) 1", "B) 2", "C) 3", "D) 4"],
        correct="A",
    )
    r_partial = await _run_case(saved_questions=[partial_q], llm=_RoutedStubLLM(configured=False), req_count=3)
    assert r_partial.status_code == 503
    assert "1 of 3" in r_partial.json()["error"]["message"]

    # 4. Scanned PDF extraction error -> 422 (not silently swallowed!)
    r_scan = await _run_case(
        llm=_RoutedStubLLM(configured=True),
        context_side_effect=ScannedPDFError("PDF appears scanned; OCR required."),
    )
    assert r_scan.status_code == 422
    assert "OCR" in r_scan.json()["error"]["message"]

    # 5. Provider timeout -> 504
    r_timeout = await _run_case(
        llm=_RoutedStubLLM(configured=True, exc=ProviderTimeoutError("Gemini timed out")),
    )
    assert r_timeout.status_code == 504
    assert "timed out" in r_timeout.json()["error"]["message"].lower()

    # 6. Provider request failure -> 502
    r_fail = await _run_case(
        llm=_RoutedStubLLM(configured=True, exc=ProviderRequestError("HTTP 429 quota exceeded")),
    )
    assert r_fail.status_code == 502
    assert "AI provider request failed" in r_fail.json()["error"]["message"]

    # 7. Validation failure (invalid JSON / broken MCQ) -> 422
    r_invalid = await _run_case(
        llm=_RoutedStubLLM(configured=True, responses=["not json at all"]),
    )
    assert r_invalid.status_code == 422
    assert "Question validation failed" in r_invalid.json()["error"]["message"]

    # 8. Invalid MCQ items dropped -> 422 validation failed
    bad_mcq = '{"insufficient_evidence": false, "items": [{"question": "Bad?", "options": ["A) only 1"], "correct_option": "Z"}]}'
    r_bad_mcq = await _run_case(llm=_RoutedStubLLM(configured=True, responses=[bad_mcq]))
    assert r_bad_mcq.status_code == 422
    assert "Question validation failed" in r_bad_mcq.json()["error"]["message"]

    # 9. Insufficient evidence -> 422
    r_insuff = await _run_case(
        llm=_RoutedStubLLM(configured=True, responses=['{"insufficient_evidence": true, "items": []}']),
    )
    assert r_insuff.status_code == 422
    assert "Insufficient source content" in r_insuff.json()["error"]["message"]
