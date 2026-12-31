"""Overlapping boundary-aware text chunker preserving page/slide numbers."""

from dataclasses import dataclass

from app.services.rag.ingestion import ExtractedSegment
from app.services.rag.tabular import is_tabular_text, parse_tabular_header_and_rows


@dataclass(frozen=True)
class TextChunk:
    chunk_index: int
    content: str
    page_number: int | None
    token_count: int
    label: str | None = None


def estimate_token_count(text: str) -> int:
    """Conservative token estimate suitable for mixed English/Telugu text."""
    return max(1, (len(text) + 3) // 4)


def _find_split_point(text: str, start: int, target_end: int) -> int:
    """Prefer splitting cleanly at paragraph, sentence, or whitespace boundaries."""
    if target_end >= len(text):
        return len(text)

    window_start = start + max(1, int((target_end - start) * 0.55))
    window = text[window_start:target_end]

    for sep in ("\n\n", "\n", ". ", "। ", "? ", "! ", "; ", " "):
        pos = window.rfind(sep)
        if pos != -1:
            return window_start + pos + len(sep)
    return target_end


def _snap_overlap_start(text: str, raw_start: int, split_at: int) -> int:
    """Snap overlap start forward to a clean line or word boundary (never mid-word)."""
    if raw_start <= 0:
        return 0
    if raw_start >= split_at:
        return split_at
    # If we are already at a clean boundary, keep it.
    if text[raw_start - 1] in "\n \t":
        return raw_start
    # Prefer advancing to the start of the next complete line within the overlap window.
    nl = text.find("\n", raw_start, split_at)
    if nl != -1 and nl + 1 < split_at:
        return nl + 1
    # Otherwise advance to the next whitespace boundary.
    sp = text.find(" ", raw_start, split_at)
    if sp != -1 and sp + 1 < split_at:
        return sp + 1
    return split_at


def _chunk_tabular_segment(
    seg: ExtractedSegment,
    *,
    safe_size: int,
    safe_overlap: int,
    start_index: int,
    remaining_budget: int,
) -> list[TextChunk]:
    """Pack complete table rows into self-contained chunks with repeated headers.

    Never splits a `Row N | ...` line mid-word or loses column header context.
    """
    header_lines, row_lines = parse_tabular_header_and_rows(seg.text)
    if not row_lines:
        return []

    header_block = "\n".join(header_lines).strip()
    header_prefix = f"{header_block}\n" if header_block else ""
    body_budget = max(120, safe_size - len(header_prefix))

    out: list[TextChunk] = []
    idx = 0
    chunk_idx = start_index

    while idx < len(row_lines) and len(out) < remaining_budget:
        current_rows: list[str] = []
        current_len = 0
        start_row_idx = idx

        while idx < len(row_lines):
            row = row_lines[idx]
            add_len = len(row) + (1 if current_rows else 0)
            # Always keep at least one complete row even if it exceeds body_budget.
            if current_rows and current_len + add_len > body_budget:
                break
            current_rows.append(row)
            current_len += add_len
            idx += 1

        content = (header_prefix + "\n".join(current_rows)).strip()
        out.append(
            TextChunk(
                chunk_index=chunk_idx,
                content=content,
                page_number=seg.page_number,
                token_count=estimate_token_count(content),
                label=seg.label,
            )
        )
        chunk_idx += 1

        if idx >= len(row_lines):
            break

        # Overlap complete trailing rows (never mid-row character slicing)
        overlap_rows = 0
        overlap_chars = 0
        for r_line in reversed(current_rows):
            if overlap_chars + len(r_line) + 1 > safe_overlap:
                break
            overlap_chars += len(r_line) + 1
            overlap_rows += 1

        next_idx = idx - overlap_rows
        if next_idx <= start_row_idx:
            next_idx = idx
        idx = next_idx

    return out


def chunk_segments(
    segments: list[ExtractedSegment],
    *,
    chunk_size: int = 1000,
    chunk_overlap: int = 180,
    max_chunks: int = 500,
) -> list[TextChunk]:
    """Split extracted segments into overlapping chunks WITHOUT mixing page numbers or slicing words."""
    safe_size = max(150, chunk_size)
    safe_overlap = max(0, min(chunk_overlap, safe_size // 2))

    chunks: list[TextChunk] = []
    chunk_idx = 0

    for seg in segments:
        text = seg.text.strip()
        if not text:
            continue

        remaining = max_chunks - len(chunks)
        if remaining <= 0:
            return chunks

        if is_tabular_text(text):
            tab_chunks = _chunk_tabular_segment(
                seg,
                safe_size=safe_size,
                safe_overlap=safe_overlap,
                start_index=chunk_idx,
                remaining_budget=remaining,
            )
            chunks.extend(tab_chunks)
            chunk_idx += len(tab_chunks)
            continue

        pos = 0
        text_len = len(text)
        while pos < text_len:
            if len(chunks) >= max_chunks:
                return chunks

            target_end = min(pos + safe_size, text_len)
            split_at = _find_split_point(text, pos, target_end)
            if split_at <= pos:
                split_at = target_end

            piece = text[pos:split_at].strip()
            if piece:
                chunks.append(
                    TextChunk(
                        chunk_index=chunk_idx,
                        content=piece,
                        page_number=seg.page_number,
                        token_count=estimate_token_count(piece),
                        label=seg.label,
                    )
                )
                chunk_idx += 1

            if split_at >= text_len:
                break

            raw_next = max(0, split_at - safe_overlap)
            next_pos = _snap_overlap_start(text, raw_next, split_at)
            # Advance forward strictly to avoid infinite loops
            if next_pos <= pos:
                next_pos = split_at
            pos = next_pos

    return chunks
