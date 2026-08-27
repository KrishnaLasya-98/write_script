"""PDF text extraction strategies for textbook ingestion."""

from __future__ import annotations

import hashlib
import re
from abc import ABC, abstractmethod
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class TextLine:
    """One visual text line with optional font cues (subject-agnostic)."""

    text: str
    font_size: float = 0.0
    is_bold: bool = False
    y0: float = 0.0
    y1: float = 0.0
    x0: float = 0.0
    x1: float = 0.0


@dataclass
class NormalizedPage:
    """One PDF page after text extraction."""

    page_number: int  # 1-based
    raw_text: str
    char_count: int
    text_extraction_confidence: float
    is_image_heavy: bool
    has_embedded_images: bool = False
    warnings: list[str] = field(default_factory=list)
    page_image_ref: str = ""
    page_image_path: Optional[str] = None
    # Production fields
    cleaned_text: str = ""
    lines: list[TextLine] = field(default_factory=list)
    median_font_size: float = 0.0
    width: float = 0.0
    height: float = 0.0

    def __post_init__(self) -> None:
        if not self.page_image_ref:
            self.page_image_ref = f"page:{self.page_number}"
        if not self.cleaned_text and self.raw_text:
            self.cleaned_text = self.raw_text

    @property
    def text_for_structure(self) -> str:
        """Prefer cleaned text for structure/component slicing."""
        return self.cleaned_text or self.raw_text


@dataclass
class PdfDocument:
    """Normalized PDF after extraction."""

    path: Path
    file_hash: str
    page_count: int
    pages: list[NormalizedPage]
    extractor_id: str
    metadata: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    running_headers: list[str] = field(default_factory=list)
    running_footers: list[str] = field(default_factory=list)


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


_PAGE_NUM_ONLY_RE = re.compile(r"^\d{1,4}$")


def _line_texts_from_raw(raw_text: str) -> list[str]:
    return [ln.strip() for ln in raw_text.splitlines() if ln.strip()]


def detect_running_chrome(
    pages: list[NormalizedPage],
    *,
    min_ratio: float = 0.35,
) -> tuple[list[str], list[str]]:
    """Find repeated top/bottom lines (headers/footers) across the book."""
    if len(pages) < 4:
        return [], []

    top_counts: Counter[str] = Counter()
    bottom_counts: Counter[str] = Counter()
    usable = 0
    for page in pages:
        lines = _line_texts_from_raw(page.raw_text)
        if len(lines) < 2:
            continue
        usable += 1
        # First 2 / last 2 non-empty lines are chrome candidates
        for ln in lines[:2]:
            if len(ln) <= 120:
                top_counts[ln] += 1
        for ln in lines[-2:]:
            if len(ln) <= 120:
                bottom_counts[ln] += 1

    if usable == 0:
        return [], []
    threshold = max(3, int(usable * min_ratio))

    def _pick(counter: Counter[str]) -> list[str]:
        out = []
        for text, count in counter.most_common():
            if count < threshold:
                break
            # Keep page-number-only as footer chrome
            if _PAGE_NUM_ONLY_RE.match(text) or len(text) >= 8:
                out.append(text)
        return out

    return _pick(top_counts), _pick(bottom_counts)


def clean_page_text(
    raw_text: str,
    *,
    headers: list[str],
    footers: list[str],
    page_number: int,
) -> str:
    """Strip running headers/footers and lone page numbers; never invent text."""
    header_set = {h.strip() for h in headers}
    footer_set = {f.strip() for f in footers}
    footer_set.add(str(page_number))

    kept: list[str] = []
    for ln in raw_text.splitlines():
        s = ln.strip()
        if not s:
            kept.append("")
            continue
        if s in header_set or s in footer_set:
            continue
        if _PAGE_NUM_ONLY_RE.match(s):
            continue
        kept.append(ln.rstrip())

    # Collapse excessive blank lines
    text = "\n".join(kept)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text


def score_text_confidence(
    raw_text: str,
    cleaned_text: str,
    has_images: bool,
) -> tuple[float, bool, list[str]]:
    """Estimate how usable extracted text is. Never invents content."""
    warnings: list[str] = []
    content = cleaned_text.strip() or raw_text.strip()
    char_count = len(content)

    if char_count == 0:
        warnings.append("no extractable text (possible image-only page)")
        return 0.05 if has_images else 0.0, True, warnings

    if char_count < 40:
        warnings.append("very little extractable text; page may be image-heavy")
        return 0.25, True, warnings

    printable = sum(1 for c in content if c.isprintable() or c in "\n\t")
    ratio = printable / max(len(content), 1)
    if ratio < 0.85:
        warnings.append("extracted text contains many non-printable characters")
        return 0.4, has_images, warnings

    confidence = 0.95 if char_count >= 120 else 0.75
    if has_images and char_count < 200:
        confidence = min(confidence, 0.65)
        warnings.append(
            "page has embedded images; text layer may miss diagrams/exercises"
        )
    return confidence, False, warnings


def _extract_lines_from_dict(page_dict: dict) -> tuple[list[TextLine], float]:
    """Build TextLine list + median font size from PyMuPDF dict output."""
    lines: list[TextLine] = []
    sizes: list[float] = []
    for block in page_dict.get("blocks", []):
        if block.get("type", 0) != 0:
            continue
        for line in block.get("lines", []):
            spans = line.get("spans") or []
            if not spans:
                continue
            text = "".join(span.get("text", "") for span in spans).strip()
            if not text:
                continue
            font_size = max(float(span.get("size") or 0.0) for span in spans)
            is_bold = any(
                "bold" in str(span.get("font", "")).lower()
                or int(span.get("flags") or 0) & 2 ** 4  # bit 4 = bold in MuPDF
                for span in spans
            )
            bbox = line.get("bbox") or (0, 0, 0, 0)
            lines.append(
                TextLine(
                    text=text,
                    font_size=font_size,
                    is_bold=is_bold,
                    x0=float(bbox[0]),
                    y0=float(bbox[1]),
                    x1=float(bbox[2]),
                    y1=float(bbox[3]),
                )
            )
            if font_size > 0:
                sizes.append(font_size)

    median = 0.0
    if sizes:
        sizes.sort()
        median = sizes[len(sizes) // 2]
    return lines, median


_VISUAL_ROW_TOL = 6.0


def sort_lines_visual(
    lines: list[TextLine], *, y_tol: float = _VISUAL_ROW_TOL
) -> list[TextLine]:
    """Reading order: top-to-bottom, then left-to-right on the same row.

    Many textbooks draw unit titles in a separate text frame. PyMuPDF
    ``get_text('text')`` then emits the title *after* the body, so heading
    detection treats the footer-positioned label as the start of the next
    page. Sorting by bbox Y/X restores the printed layout.
    """
    if not lines:
        return []
    tol = max(1.0, float(y_tol))
    return sorted(lines, key=lambda ln: (round(ln.y0 / tol), ln.x0, ln.y0, ln.x1))


def text_from_lines(lines: list[TextLine]) -> str:
    return "\n".join(ln.text for ln in lines if (ln.text or "").strip())


class BasePdfExtractor(ABC):
    """Abstraction so alternate PDF strategies can be plugged in later."""

    extractor_id: str = "base"

    @abstractmethod
    def extract(self, pdf_path: Path) -> PdfDocument:
        raise NotImplementedError


class PyMuPdfExtractor(BasePdfExtractor):
    """Production text-layer extraction via PyMuPDF (blocks + chrome cleanup)."""

    extractor_id = "pymupdf"

    def extract(self, pdf_path: Path) -> PdfDocument:
        try:
            import pymupdf
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError(
                "pymupdf is required for pdf_ingest. Install with: pip install pymupdf"
            ) from exc

        path = Path(pdf_path)
        if not path.is_file():
            raise FileNotFoundError(f"PDF not found: {path}")

        doc = pymupdf.open(path)
        notes: list[str] = []
        draft_pages: list[NormalizedPage] = []
        meta = {
            "title": (doc.metadata or {}).get("title") or None,
            "author": (doc.metadata or {}).get("author") or None,
            "creator": (doc.metadata or {}).get("creator") or None,
            "producer": (doc.metadata or {}).get("producer") or None,
        }

        for i in range(doc.page_count):
            page = doc[i]
            page_dict = page.get_text("dict") or {}
            lines, median = _extract_lines_from_dict(page_dict)
            lines = sort_lines_visual(lines)
            raw = text_from_lines(lines) or (page.get_text("text") or "")
            images = page.get_images(full=True) or []
            has_images = len(images) > 0
            rect = page.rect
            draft_pages.append(
                NormalizedPage(
                    page_number=i + 1,
                    raw_text=raw,
                    char_count=len(raw.strip()),
                    text_extraction_confidence=0.0,  # filled after chrome cleanup
                    is_image_heavy=False,
                    has_embedded_images=has_images,
                    lines=lines,
                    median_font_size=median,
                    width=float(rect.width),
                    height=float(rect.height),
                )
            )

        headers, footers = detect_running_chrome(draft_pages)
        pages: list[NormalizedPage] = []
        for draft in draft_pages:
            cleaned = clean_page_text(
                draft.raw_text,
                headers=headers,
                footers=footers,
                page_number=draft.page_number,
            )
            confidence, image_heavy, warnings = score_text_confidence(
                draft.raw_text, cleaned, draft.has_embedded_images
            )
            draft.cleaned_text = cleaned
            draft.char_count = len(cleaned)
            draft.text_extraction_confidence = confidence
            draft.is_image_heavy = image_heavy
            draft.warnings = warnings
            pages.append(draft)

        if any(p.text_extraction_confidence < 0.4 for p in pages):
            notes.append(
                "Some pages have low text-extraction confidence; "
                "diagrams/tables may require later visual inspection or OCR."
            )
        if headers or footers:
            notes.append(
                f"Stripped running chrome: {len(headers)} header(s), "
                f"{len(footers)} footer pattern(s)."
            )

        result = PdfDocument(
            path=path.resolve(),
            file_hash=file_sha256(path),
            page_count=doc.page_count,
            pages=pages,
            extractor_id=self.extractor_id,
            metadata=meta,
            notes=notes,
            running_headers=headers,
            running_footers=footers,
        )
        doc.close()
        return result


def get_extractor(name: str = "pymupdf") -> BasePdfExtractor:
    key = (name or "pymupdf").strip().lower()
    if key in {"pymupdf", "fitz"}:
        return PyMuPdfExtractor()
    raise ValueError(
        f"Unknown PDF extractor '{name}'. Supported: pymupdf. "
        "Add a new BasePdfExtractor subclass to extend."
    )
