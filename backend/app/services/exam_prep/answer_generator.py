"""Safe JSON extraction, grounding prompt builders, and answer validation for exam prep."""

import json
import re
from typing import Any

_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)


def parse_json_payload(raw_text: str) -> dict[str, Any] | list[Any] | None:
    """Safely parse a JSON object or array returned by an LLM."""
    text = (raw_text or "").strip()
    if not text:
        return None
    fence = _JSON_BLOCK_RE.search(text)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    obj_start = text.find("{")
    obj_end = text.rfind("}")
    if obj_start != -1 and obj_end > obj_start:
        try:
            return json.loads(text[obj_start : obj_end + 1])
        except json.JSONDecodeError:
            pass
    arr_start = text.find("[")
    arr_end = text.rfind("]")
    if arr_start != -1 and arr_end > arr_start:
        try:
            return json.loads(text[arr_start : arr_end + 1])
        except json.JSONDecodeError:
            pass
    return None


def default_marks_for_type(question_type: str) -> int:
    return {
        "2_mark": 2,
        "5_mark": 5,
        "10_mark": 10,
        "mcq": 1,
        "viva": 2,
        "important": 5,
        "revision_notes": 0,
    }.get(question_type, 2)


def validate_mcq_item(item: dict[str, Any]) -> bool:
    """Ensure every generated MCQ has 4 options and a valid correct answer key."""
    opts = item.get("options")
    correct = str(item.get("correct_option") or "").strip().upper()
    if not isinstance(opts, list) or len(opts) != 4:
        return False
    if correct not in {"A", "B", "C", "D"}:
        return False
    return bool(str(item.get("question") or "").strip())


def build_format_rules(question_type: str) -> str:
    if question_type == "2_mark":
        return (
            "Generate concise 2-mark exam questions & answers: direct definition or concept, "
            "2-4 short important points, simple wording, and a brief example when helpful."
        )
    if question_type == "5_mark":
        return (
            "Generate structured 5-mark exam questions & answers: Introduction, Main explanation, "
            "4-6 clear bullet points, one example/application, and a short conclusion."
        )
    if question_type == "10_mark":
        return (
            "Generate comprehensive 10-mark exam questions & answers: Introduction, detailed explanation "
            "with Markdown headings (`###`), step-by-step working/algorithms/formulas where relevant, "
            "examples, advantages/disadvantages when appropriate, text-based diagram when useful, and Conclusion. "
            "Do not pad with irrelevant fluff."
        )
    if question_type == "mcq":
        return (
            "Generate multiple-choice questions (MCQs) with EXACTLY 4 options (prefixed 'A) ', 'B) ', 'C) ', 'D) '), "
            "correct_option ('A'|'B'|'C'|'D'), difficulty ('Easy'|'Medium'|'Hard'), and clear explanation."
        )
    if question_type == "viva":
        return (
            "Generate short oral-examination (viva) questions with crisp, confident, student-friendly answers."
        )
    if question_type == "revision_notes":
        return (
            "Generate high-yield Revision Notes cards covering important definitions, key concepts, formulas, "
            "differences/comparisons, key algorithms, and short summaries."
        )
    return (
        "Generate high-value important exam study questions covering definitions, fundamentals, formulas, "
        "algorithms, comparisons, applications, and concept relationships, each with a concise grounded answer."
    )


def build_language_rules(language_preference: str) -> str:
    if language_preference == "en":
        return "Populate answer_english clearly in simple English; leave answer_telugu empty string."
    if language_preference == "te":
        return (
            "Populate answer_telugu in natural, easy-to-understand Simple Telugu "
            "(keeping technical terms like Machine Learning, Database, Algorithm, Operating System in English verbatim); "
            "leave answer_english empty string."
        )
    return (
        "Populate BOTH answer_english (clear simple English) AND answer_telugu "
        "(natural Simple Telugu preserving English technical terms verbatim — NOT awkward literal translation)."
    )
