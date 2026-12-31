"""Input language detection and bilingual structured response parsing."""

import json
import re
from typing import Any

_TELUGU_CHAR_RE = re.compile(r"[\u0C00-\u0C7F]")
_LATIN_CHAR_RE = re.compile(r"[A-Za-z]")


def detect_input_language(text: str) -> str:
    """Classify input text as 'en', 'te', or 'mixed'."""
    te_count = len(_TELUGU_CHAR_RE.findall(text))
    en_count = len(_LATIN_CHAR_RE.findall(text))
    if te_count > 0 and en_count > 0:
        return "mixed" if te_count >= 2 and en_count >= 3 else ("te" if te_count >= en_count else "en")
    if te_count > 0:
        return "te"
    return "en"


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text).strip()
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", text)
        if not match:
            return None
        try:
            parsed = json.loads(match.group(0))
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None


def parse_structured_sections(
    raw_text: str,
    language_preference: str = "both",
) -> dict[str, str]:
    """Parse provider output into {english, telugu, additional} sections.

    Supports both JSON responses and Markdown section-heading responses.
    """
    cleaned = raw_text.strip()
    if not cleaned:
        return {}

    parsed = _extract_json_object(cleaned)
    if parsed is not None:
        sections: dict[str, str] = {}
        for key in ("english", "telugu", "additional"):
            val = parsed.get(key)
            if isinstance(val, str) and val.strip():
                sections[key] = val.strip()
        if sections:
            return sections

    # Heading-based fallback (matches our streaming & prompt format)
    pattern = re.compile(
        r"(?:^|\n)\s*(?:#{1,3}\s*|\*\*)?(?:SECTION\s*\d+\s*[:·.\-]\s*)?"
        r"(SIMPLE ENGLISH|SIMPLE TELUGU|ADDITIONAL INFORMATION)\s*(?:\*\*)?\s*:?\s*(?:\n|$)",
        flags=re.IGNORECASE,
    )
    matches = list(pattern.finditer(cleaned))
    if matches:
        sections = {}
        for idx, match in enumerate(matches):
            label = match.group(1).lower()
            start = match.end()
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(cleaned)
            body = cleaned[start:end].strip()
            if not body:
                continue
            if "english" in label:
                sections["english"] = body
            elif "telugu" in label:
                sections["telugu"] = body
            elif "additional" in label:
                sections["additional"] = body
        if sections:
            return sections

    if language_preference == "te":
        return {"telugu": cleaned}
    return {"english": cleaned}


def format_sections_as_plain_text(sections: dict[str, str], fallback: str = "") -> str:
    """Build a readable plain-text representation for message.content & history."""
    parts: list[str] = []
    if sections.get("english"):
        parts.append(sections["english"])
    if sections.get("telugu"):
        parts.append(sections["telugu"])
    if sections.get("additional"):
        parts.append(sections["additional"])
    return "\n\n".join(parts) if parts else fallback.strip()
