"""Mock test paper builder reusing existing ExamQuestion records or grounded LLM generation."""

from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from app.services.ai.providers import LLMProvider
from app.services.exam_prep.question_generator import generate_exam_questions

SUPPORTED_MOCK_QUESTION_TYPES = ("mcq", "2_mark", "5_mark", "10_mark", "viva")


@dataclass(frozen=True)
class MockTestBuildResult:
    questions: list[dict[str, Any]]
    total_marks: int
    model_used: str | None
    reused_count: int
    generated_count: int
    matching_existing_count: int
    requested_count: int
    insufficient_evidence: bool = False
    validation_errors: list[str] = field(default_factory=list)
    dropped_count: int = 0
    failed_types: list[str] = field(default_factory=list)


def filter_matching_questions(
    existing_questions: list[dict[str, Any]],
    *,
    question_types: list[str],
    unit_number: int | None = None,
    difficulty: str = "Medium",
) -> list[dict[str, Any]]:
    """Return deduplicated saved questions matching the requested mock test types and unit."""
    allowed_types = set(question_types or ["mcq", "2_mark", "5_mark"])
    target_diff = difficulty.title() if difficulty else "Medium"

    candidates = []
    for q in existing_questions:
        qtype = q.get("question_type")
        if qtype not in allowed_types:
            continue
        if unit_number is not None and q.get("unit_number") != unit_number:
            continue
        if qtype == "mcq":
            opts = q.get("options_json") or q.get("options")
            correct = str(q.get("correct_option") or "").strip().upper()
            if not isinstance(opts, list) or len(opts) != 4 or correct not in {"A", "B", "C", "D"}:
                continue
        candidates.append(q)

    candidates.sort(key=lambda q: 0 if str(q.get("difficulty", "")).title() == target_diff else 1)

    deduped: list[dict[str, Any]] = []
    seen_texts: set[str] = set()
    for q in candidates:
        qt = str(q.get("question_text", "")).strip()
        if not qt or qt.lower() in seen_texts:
            continue
        seen_texts.add(qt.lower())
        deduped.append(q)
    return deduped


async def build_mock_test_result(
    *,
    existing_questions: list[dict[str, Any]],
    llm_provider: LLMProvider | None,
    document_name: str,
    context_text: str,
    valid_pages: list[int],
    difficulty: str,
    question_count: int,
    question_types: list[str],
    language_preference: str,
    degree: str,
    branch: str | None,
    subject_name: str | None,
    unit_number: int | None = None,
) -> MockTestBuildResult:
    """Build a mock test paper with balanced types and honest diagnostics, never fabricating content."""
    safe_count = max(1, min(int(question_count), 20))
    target_diff = difficulty.title() if difficulty else "Medium"

    # Prefer reusing already-generated, source-grounded matching questions first (cost control!)
    matching = filter_matching_questions(
        existing_questions,
        question_types=question_types,
        unit_number=unit_number,
        difficulty=target_diff,
    )

    selected: list[dict[str, Any]] = []
    seen_texts: set[str] = set()
    for q in matching:
        qt = str(q.get("question_text", "")).strip()
        seen_texts.add(qt.lower())
        selected.append(
            {
                "id": str(q.get("id") or uuid4()),
                "question_type": q["question_type"],
                "unit_number": q.get("unit_number"),
                "topic_name": q.get("topic_name"),
                "question_text": qt,
                "options": q.get("options_json") or q.get("options"),
                "correct_option": q.get("correct_option"),
                "model_answer_english": q.get("answer_english"),
                "model_answer_telugu": q.get("answer_telugu"),
                "explanation_english": q.get("explanation_english"),
                "explanation_telugu": q.get("explanation_telugu"),
                "difficulty": q.get("difficulty") or target_diff,
                "marks": int(q.get("marks") or (1 if q["question_type"] == "mcq" else 2)),
                "source_document_name": q.get("source_document_name") or document_name,
                "source_page_number": q.get("source_page_number"),
                "source_section": q.get("source_section"),
            }
        )
        if len(selected) >= safe_count:
            break

    reused_count = len(selected)
    model_used: str | None = None
    insufficient_evidence = False
    validation_errors: list[str] = []
    dropped_count = 0
    failed_types: list[str] = []

    # Generate remaining questions from source context if LLM is configured
    remaining = safe_count - len(selected)
    if remaining > 0 and llm_provider is not None and llm_provider.is_configured() and context_text.strip():
        gen_types = [t for t in question_types if t in SUPPORTED_MOCK_QUESTION_TYPES] or ["mcq"]
        per_type = max(1, (remaining + len(gen_types) - 1) // len(gen_types))
        for qtype in gen_types:
            if len(selected) >= safe_count:
                break
            batch_size = min(per_type, safe_count - len(selected))
            res = await generate_exam_questions(
                llm_provider=llm_provider,
                document_name=document_name,
                context_text=context_text,
                valid_pages=valid_pages,
                question_type=qtype,
                count=batch_size,
                language_preference=language_preference,
                degree=degree,
                branch=branch,
                subject_name=subject_name,
                exam_type="Mock Examination",
                unit_number=unit_number,
            )
            model_used = res.model
            dropped_count += res.dropped_count
            if res.validation_error:
                validation_errors.append(f"{qtype}: {res.validation_error}")
                failed_types.append(qtype)
                continue
            if res.insufficient_evidence and not res.items:
                insufficient_evidence = True
                failed_types.append(qtype)
                continue

            added_this_type = 0
            for item in res.items:
                if item.question_text.lower() in seen_texts:
                    continue
                seen_texts.add(item.question_text.lower())
                selected.append(
                    {
                        "id": str(uuid4()),
                        "question_type": item.question_type,
                        "unit_number": item.unit_number,
                        "topic_name": item.topic_name,
                        "question_text": item.question_text,
                        "options": item.options,
                        "correct_option": item.correct_option,
                        "model_answer_english": item.answer_english,
                        "model_answer_telugu": item.answer_telugu,
                        "explanation_english": item.explanation_english,
                        "explanation_telugu": item.explanation_telugu,
                        "difficulty": item.difficulty,
                        "marks": item.marks,
                        "source_document_name": item.source_document_name,
                        "source_page_number": item.source_page_number,
                        "source_section": item.source_section,
                    }
                )
                added_this_type += 1
                if len(selected) >= safe_count:
                    break
            if added_this_type == 0:
                failed_types.append(qtype)

    total_marks = sum(int(q.get("marks") or 0) for q in selected)
    return MockTestBuildResult(
        questions=selected,
        total_marks=total_marks,
        model_used=model_used,
        reused_count=reused_count,
        generated_count=len(selected) - reused_count,
        matching_existing_count=len(matching),
        requested_count=safe_count,
        insufficient_evidence=insufficient_evidence,
        validation_errors=validation_errors,
        dropped_count=dropped_count,
        failed_types=failed_types,
    )


async def build_mock_test_questions(
    *,
    existing_questions: list[dict[str, Any]],
    llm_provider: LLMProvider | None,
    document_name: str,
    context_text: str,
    valid_pages: list[int],
    difficulty: str,
    question_count: int,
    question_types: list[str],
    language_preference: str,
    degree: str,
    branch: str | None,
    subject_name: str | None,
    unit_number: int | None = None,
) -> tuple[list[dict[str, Any]], int, str | None]:
    """Backwards-compatible tuple wrapper around build_mock_test_result."""
    res = await build_mock_test_result(
        existing_questions=existing_questions,
        llm_provider=llm_provider,
        document_name=document_name,
        context_text=context_text,
        valid_pages=valid_pages,
        difficulty=difficulty,
        question_count=question_count,
        question_types=question_types,
        language_preference=language_preference,
        degree=degree,
        branch=branch,
        subject_name=subject_name,
        unit_number=unit_number,
    )
    return res.questions, res.total_marks, res.model_used
