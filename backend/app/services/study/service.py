"""Phase 7 Study Assistant service reusing the centralized AIOrchestrator."""

from dataclasses import dataclass

from app.services.ai.orchestrator import AIOrchestrator

BTECH_FORMATS: list[str] = [
    "2-Mark Answer",
    "5-Mark Answer",
    "10-Mark Answer",
    "MCQs",
    "Revision Notes",
    "Viva Questions",
]

MBA_FORMATS: list[str] = [
    "Case Study",
    "SWOT Analysis",
    "Marketing Plan",
    "Financial Calc",
    "Management Report",
]

_FORMAT_GUIDANCE: dict[str, str] = {
    "2-Mark Answer": (
        "Write a crisp, exam-ready 2-mark answer: a direct 1-2 sentence definition, "
        "plus 1 key point or short example. Keep it concise and easy to memorize."
    ),
    "5-Mark Answer": (
        "Write a structured 5-mark exam answer using clear Markdown headings (`###`), "
        "bullet points covering core concepts/features, 1 practical example or short code/formula "
        "snippet when relevant, and a 1-2 line conclusion."
    ),
    "10-Mark Answer": (
        "Write a comprehensive, university-exam-ready 10-mark answer using clear Markdown headings (`###`): "
        "Introduction/Definition, Core Principles or Architecture/Steps (numbered/bulleted), "
        "Detailed Example (with fenced code block or formula if technical), Advantages & Limitations, "
        "Real-World Applications, and Conclusion."
    ),
    "MCQs": (
        "Generate 5 well-crafted multiple-choice questions (MCQs) covering the topic from basic to applied level. "
        "Format each with numbered heading, options A/B/C/D as bullet points, and list the correct answer "
        "with a brief 1-line explanation."
    ),
    "Revision Notes": (
        "Produce high-yield quick revision notes with concise headings (`###`), bulleted key takeaways, "
        "important definitions, formulas/code syntax in fenced blocks if applicable, common exam mistakes, "
        "and a short memory tip."
    ),
    "Viva Questions": (
        "Provide 6 likely viva/interview questions on the topic, ordered from fundamentals to follow-up "
        "deep-dive questions, each paired with a clear, confident spoken-style answer."
    ),
    "Case Study": (
        "Write a structured MBA case study analysis using Markdown headings (`###`): Background & Context, "
        "Core Business Problem, Key Stakeholders, Strategic Alternatives (bulleted), Recommended Option "
        "with Rationale, Implementation Steps, and Key Risks."
    ),
    "SWOT Analysis": (
        "Provide a structured SWOT Analysis with separate Markdown headings (`###`) for Strengths, "
        "Weaknesses, Opportunities, and Threats (bulleted, specific, and practical), followed by "
        "2-3 actionable strategic recommendations."
    ),
    "Marketing Plan": (
        "Draft a structured Marketing Plan with Markdown headings (`###`): Executive Summary, "
        "Target Audience & Segmentation, Value Proposition, 4Ps (Product, Price, Place, Promotion), "
        "Channels & Execution Tactics, and KPIs/Metrics to Track. Do not invent real-world market statistics."
    ),
    "Financial Calc": (
        "Present the financial concept and calculation step by step: State the Formula clearly, "
        "explain each variable, walk through a clearly labeled illustrative example (explicitly marked "
        "as illustrative numbers, not live market data), show intermediate steps, and interpret the result."
    ),
    "Management Report": (
        "Write an executive-ready Management Report with Markdown headings (`###`): Purpose & Scope, "
        "Key Findings & Analysis (bulleted), Implications, Actionable Recommendations (prioritized), "
        "and Limitations/Next Steps."
    ),
}


def validate_study_format(track: str, output_format: str) -> str:
    """Validate and return the canonical output format for the selected track."""
    allowed = BTECH_FORMATS if track == "btech" else MBA_FORMATS
    cleaned = " ".join((output_format or "").strip().split())
    for item in allowed:
        if item.lower() == cleaned.lower():
            return item
    raise ValueError(
        f"Unsupported output format '{output_format}' for {track.upper()}. "
        f"Choose one of: {', '.join(allowed)}."
    )


def build_study_prompt(
    *,
    track: str,
    output_format: str,
    topic: str,
    subject: str | None,
    semester_or_year: str | None,
) -> str:
    """Build a structured academic prompt without exposing internal system prompts."""
    track_label = "BTech Engineering" if track == "btech" else "MBA Business"
    guidance = _FORMAT_GUIDANCE.get(
        output_format,
        "Provide a clear, structured, student-friendly academic explanation with examples.",
    )
    meta_lines = [
        f"- Academic Track: {track_label}",
        f"- Required Output Format: {output_format}",
    ]
    if subject:
        meta_lines.append(f"- Subject: {subject}")
    if semester_or_year:
        meta_lines.append(f"- Level / Semester / Year: {semester_or_year}")

    return (
        "Generate a structured academic study response for a student.\n\n"
        "Study Context:\n"
        + "\n".join(meta_lines)
        + f"\n\nStudent Topic / Question:\n{topic}\n\n"
        "Format Instructions:\n"
        f"- {guidance}\n"
        "- Use clean Markdown formatting: `###` headings, bullet points (`- `), numbered steps, "
        "bold key terms (`**term**`), and fenced code blocks (with language tag) whenever code, "
        "pseudocode, SQL, or formulas improve clarity.\n"
        "- Include concrete, accurate examples suited to the student's subject and level.\n"
        "- Clearly label any illustrative numbers as examples rather than real-world statistics.\n"
        "- Keep technical terms, formulas, and code blocks verbatim across English and Telugu sections."
    )


@dataclass(frozen=True)
class StudyAnswer:
    track: str
    output_format: str
    topic: str
    subject: str | None
    semester_or_year: str | None
    language_preference: str
    detected_language: str
    sections: dict[str, str]
    plain_text: str
    provider: str
    model: str
    tokens_used: int | None
    latency_ms: int


async def generate_study_answer(
    *,
    orchestrator: AIOrchestrator,
    track: str,
    output_format: str,
    topic: str,
    subject: str | None = None,
    semester_or_year: str | None = None,
    language_preference: str = "both",
) -> StudyAnswer:
    """Generate a study answer using the centralized AIOrchestrator."""
    canonical_format = validate_study_format(track, output_format)
    clean_topic = topic.strip()
    if len(clean_topic) < 3:
        raise ValueError("Please enter a topic or question (at least 3 characters).")

    clean_subject = subject.strip() if subject and subject.strip() else None
    clean_semester = (
        semester_or_year.strip() if semester_or_year and semester_or_year.strip() else None
    )

    prompt = build_study_prompt(
        track=track,
        output_format=canonical_format,
        topic=clean_topic,
        subject=clean_subject,
        semester_or_year=clean_semester,
    )

    orchestrated = await orchestrator.answer(
        message=prompt,
        history=[],
        language_preference=language_preference,
        explicit_domain=f"study:{track}",
    )

    return StudyAnswer(
        track=track,
        output_format=canonical_format,
        topic=clean_topic,
        subject=clean_subject,
        semester_or_year=clean_semester,
        language_preference=language_preference,
        detected_language=orchestrated.detected_language,
        sections=orchestrated.sections,
        plain_text=orchestrated.plain_text,
        provider=orchestrated.provider,
        model=orchestrated.model,
        tokens_used=orchestrated.tokens_used,
        latency_ms=orchestrated.latency_ms,
    )
