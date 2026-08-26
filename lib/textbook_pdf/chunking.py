"""Textbook chunking — runs after PDF format analysis, before structure.

Chunks preserve page traceability so educational QA can always answer
where content came from. Strategy is chosen from PdfFormatAnalysis
(or an explicit override).
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any, Optional

from lib.textbook_pdf.analyze import PdfFormatAnalysis
from lib.textbook_pdf.extractor import PdfDocument


@dataclass
class TextChunk:
    """A retrievable text unit with PDF provenance."""

    id: str
    text: str
    page_start: int
    page_end: int
    char_count: int
    kind: str = "page"  # page | window | heading_block
    heading: Optional[str] = None
    extraction_confidence: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _split_paragraphs(text: str) -> list[str]:
    parts = re.split(r"\n\s*\n+", text.strip())
    return [p.strip() for p in parts if p.strip()]


def chunk_by_page(document: PdfDocument) -> list[TextChunk]:
    chunks: list[TextChunk] = []
    for page in document.pages:
        text = page.text_for_structure.strip()
        chunks.append(
            TextChunk(
                id=f"page_{page.page_number:04d}",
                text=text,
                page_start=page.page_number,
                page_end=page.page_number,
                char_count=len(text),
                kind="page",
                extraction_confidence=page.text_extraction_confidence,
                metadata={"is_image_heavy": page.is_image_heavy},
            )
        )
    return chunks


def chunk_sliding(
    document: PdfDocument,
    *,
    target_chars: int = 1200,
    overlap_chars: int = 150,
) -> list[TextChunk]:
    """Sliding windows across page text, tagged with page spans."""
    # Build a continuous stream with page markers
    pieces: list[tuple[int, str]] = []
    for page in document.pages:
        text = page.text_for_structure.strip()
        if text:
            pieces.append((page.page_number, text))

    if not pieces:
        return chunk_by_page(document)

    chunks: list[TextChunk] = []
    buf = ""
    buf_pages: list[int] = []
    idx = 1

    def _flush() -> None:
        nonlocal buf, buf_pages, idx
        if not buf.strip():
            buf = ""
            buf_pages = []
            return
        confs = [
            p.text_extraction_confidence
            for p in document.pages
            if p.page_number in set(buf_pages)
        ]
        chunks.append(
            TextChunk(
                id=f"win_{idx:04d}",
                text=buf.strip(),
                page_start=min(buf_pages),
                page_end=max(buf_pages),
                char_count=len(buf.strip()),
                kind="window",
                extraction_confidence=round(sum(confs) / len(confs), 3) if confs else 0.0,
            )
        )
        idx += 1
        if overlap_chars > 0 and len(buf) > overlap_chars:
            buf = buf[-overlap_chars:]
            # keep last page for overlap provenance
            buf_pages = [buf_pages[-1]] if buf_pages else []
        else:
            buf = ""
            buf_pages = []

    for page_number, text in pieces:
        for para in _split_paragraphs(text):
            candidate = f"{buf}\n\n{para}".strip() if buf else para
            if len(candidate) <= target_chars:
                buf = candidate
                if not buf_pages or buf_pages[-1] != page_number:
                    buf_pages.append(page_number)
            else:
                _flush()
                buf = para
                buf_pages = [page_number]
                if len(buf) > target_chars:
                    # Hard-split oversized paragraph
                    start = 0
                    while start < len(buf):
                        part = buf[start : start + target_chars]
                        chunks.append(
                            TextChunk(
                                id=f"win_{idx:04d}",
                                text=part,
                                page_start=page_number,
                                page_end=page_number,
                                char_count=len(part),
                                kind="window",
                                extraction_confidence=next(
                                    (
                                        p.text_extraction_confidence
                                        for p in document.pages
                                        if p.page_number == page_number
                                    ),
                                    0.0,
                                ),
                            )
                        )
                        idx += 1
                        start += max(1, target_chars - overlap_chars)
                    buf = ""
                    buf_pages = []
    _flush()
    return chunks or chunk_by_page(document)


_HEADING_LINE_RE = re.compile(
    r"^(?:[IVXLC]+\.\s*)?([A-Z][A-Za-z0-9'&/-]+(?:\s+[A-Z][A-Za-z0-9'&/-]+){0,6})\s*:?\s*$"
)


def chunk_heading_aware(document: PdfDocument) -> list[TextChunk]:
    """Split each page on short Title-Case heading lines when present."""
    chunks: list[TextChunk] = []
    idx = 1
    for page in document.pages:
        lines = page.text_for_structure.splitlines()
        if not lines:
            chunks.append(
                TextChunk(
                    id=f"blk_{idx:04d}",
                    text="",
                    page_start=page.page_number,
                    page_end=page.page_number,
                    char_count=0,
                    kind="heading_block",
                    extraction_confidence=page.text_extraction_confidence,
                )
            )
            idx += 1
            continue

        current_heading: Optional[str] = None
        buf: list[str] = []

        def flush() -> None:
            nonlocal idx, buf, current_heading
            text = "\n".join(buf).strip()
            chunks.append(
                TextChunk(
                    id=f"blk_{idx:04d}",
                    text=text,
                    page_start=page.page_number,
                    page_end=page.page_number,
                    char_count=len(text),
                    kind="heading_block",
                    heading=current_heading,
                    extraction_confidence=page.text_extraction_confidence,
                )
            )
            idx += 1
            buf = []

        for line in lines:
            s = line.strip()
            m = _HEADING_LINE_RE.match(s) if s else None
            if m and len(s) <= 60:
                if buf or current_heading:
                    flush()
                current_heading = m.group(1).rstrip(" :")
                buf = [line]
            else:
                buf.append(line)
        if buf or current_heading is not None:
            flush()

    return chunks


def build_chunks(
    document: PdfDocument,
    analysis: PdfFormatAnalysis,
    *,
    strategy: Optional[str] = None,
) -> list[TextChunk]:
    """Create chunks using analysis recommendation unless overridden."""
    key = (strategy or analysis.recommended_chunk_strategy or "page").strip().lower()
    if key in {"sliding", "window", "sliding_window"}:
        return chunk_sliding(document)
    if key in {"heading", "heading_aware", "heading-aware"}:
        return chunk_heading_aware(document)
    return chunk_by_page(document)
