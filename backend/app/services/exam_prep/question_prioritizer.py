"""Deterministic study priority assignment (never claims guaranteed exam questions)."""

import re

_HIGH_RE = re.compile(
    r"\b(define|definition|algorithm|architecture|compare|difference|derive|derivation|"
    r"theorem|working|principle|explain|normalize|normalization|complexity|theorem|law|"
    r"mechanism|process|steps|diagram|proof)\b",
    re.IGNORECASE,
)
_MEDIUM_RE = re.compile(
    r"\b(example|application|advantage|disadvantage|feature|property|type|list|describe|discuss)\b",
    re.IGNORECASE,
)


def prioritize_question(
    *,
    question_text: str,
    question_type: str,
    has_formula: bool = False,
    has_definition: bool = False,
    explicit_priority: str | None = None,
) -> str:
    """Assign High Priority, Medium Priority, or Additional Practice honestly."""
    if explicit_priority in {"High Priority", "Medium Priority", "Additional Practice"}:
        return explicit_priority
    if question_type in {"10_mark", "important"}:
        return "High Priority"
    if has_formula or has_definition or _HIGH_RE.search(question_text):
        return "High Priority"
    if question_type in {"5_mark", "2_mark"} or _MEDIUM_RE.search(question_text):
        return "Medium Priority"
    return "Additional Practice"
