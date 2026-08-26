"""PDF format analysis — always runs before structure detection.

Every textbook PDF can differ (TOC layout, heading style, image density,
running headers, unit vs lesson naming). This module profiles the extracted
pages so later stages (chunking, structure, optional embeddings) adapt
instead of assuming one book format.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any, Optional

from lib.textbook_pdf.extractor import NormalizedPage, PdfDocument


_TOC_CUE_RE = re.compile(r"\b(contents?|table of contents|index)\b", re.I)
_UNIT_CUE_RE = re.compile(
    r"\b(lesson|unit|chapter|module)\s+\d+\b",
    re.I,
)
_PAGE_RANGE_RE = re.compile(r"\b\d{1,4}\s*[-–—]\s*\d{1,4}\b")


@dataclass
class PdfFormatAnalysis:
    """Book-level format profile used to choose chunking/structure strategies."""

    page_count: int
    text_page_ratio: float
    image_heavy_ratio: float
    mean_chars_per_page: float
    median_font_size: float
    has_toc_signal: bool
    toc_candidate_pages: list[int] = field(default_factory=list)
    unit_naming: str = "unknown"  # lesson | unit | chapter | module | mixed | unknown
    unit_cue_counts: dict[str, int] = field(default_factory=dict)
    running_header_count: int = 0
    running_footer_count: int = 0
    low_confidence_pages: list[int] = field(default_factory=list)
    recommended_chunk_strategy: str = "page"  # page | sliding | heading_aware
    recommended_use_embeddings: bool = False
    embedding_reasons: list[str] = field(default_factory=list)
    structure_hints: list[str] = field(default_factory=list)
    confidence: float = 0.0
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return s[len(s) // 2]


def _detect_unit_naming(pages: list[NormalizedPage]) -> tuple[str, dict[str, int]]:
    counts: Counter[str] = Counter()
    for page in pages:
        text = page.text_for_structure
        for kind in ("lesson", "unit", "chapter", "module"):
            counts[kind] += len(
                re.findall(rf"\b{kind}\s+\d+\b", text, flags=re.IGNORECASE)
            )
    if not any(counts.values()):
        return "unknown", dict(counts)
    top = counts.most_common(2)
    if len(top) > 1 and top[0][1] > 0 and top[1][1] >= max(2, top[0][1] * 0.5):
        return "mixed", dict(counts)
    return top[0][0], dict(counts)


def _find_toc_candidates(pages: list[NormalizedPage]) -> list[int]:
    hits: list[int] = []
    for page in pages[: max(20, len(pages) // 5) or 1]:
        text = page.text_for_structure
        lower = text.lower()
        unit_hits = len(_UNIT_CUE_RE.findall(text))
        range_hits = len(_PAGE_RANGE_RE.findall(text))
        if _TOC_CUE_RE.search(lower) and (unit_hits >= 2 or range_hits >= 2):
            hits.append(page.page_number)
        elif unit_hits >= 3 and range_hits >= 2:
            hits.append(page.page_number)
    return hits


def analyze_pdf_format(document: PdfDocument) -> PdfFormatAnalysis:
    """Profile the PDF after extraction; never invents page content."""
    pages = document.pages
    n = max(len(pages), 1)
    warnings: list[str] = []
    structure_hints: list[str] = []
    embed_reasons: list[str] = []

    text_pages = sum(1 for p in pages if p.char_count >= 40)
    image_heavy = sum(1 for p in pages if p.is_image_heavy)
    mean_chars = sum(p.char_count for p in pages) / n
    fonts = [p.median_font_size for p in pages if p.median_font_size > 0]
    low_conf = [
        p.page_number for p in pages if p.text_extraction_confidence < 0.4
    ]
    toc_pages = _find_toc_candidates(pages)
    unit_naming, unit_counts = _detect_unit_naming(pages)

    text_ratio = text_pages / n
    image_ratio = image_heavy / n
    has_toc = bool(toc_pages)

    if has_toc:
        structure_hints.append(
            f"TOC-like signal on page(s) {', '.join(map(str, toc_pages[:5]))}"
        )
    else:
        structure_hints.append("No clear TOC; rely on body markers and chunk clustering")
        embed_reasons.append("weak_or_missing_toc")

    if unit_naming != "unknown":
        structure_hints.append(f"Dominant unit naming appears to be '{unit_naming}'")
    else:
        structure_hints.append("Unit/lesson naming unclear from text cues")
        embed_reasons.append("unclear_unit_naming")

    if image_ratio >= 0.35:
        warnings.append(
            f"High image-heavy page ratio ({image_ratio:.0%}); "
            "text structure may be incomplete without later visual/OCR pass"
        )
        embed_reasons.append("image_heavy_layout")

    if text_ratio < 0.5:
        warnings.append(
            f"Low text-page ratio ({text_ratio:.0%}); extraction confidence reduced"
        )
        embed_reasons.append("low_text_density")

    # Chunk strategy recommendation
    if has_toc and text_ratio >= 0.6:
        chunk_strategy = "heading_aware"
    elif mean_chars >= 800:
        chunk_strategy = "sliding"
    else:
        chunk_strategy = "page"

    # Embeddings help when format is ambiguous or title matching may be fuzzy
    use_embeddings = bool(embed_reasons) or (not has_toc) or unit_naming in {
        "unknown",
        "mixed",
    }
    if use_embeddings and "title_or_section_disambiguation" not in embed_reasons:
        embed_reasons.append("adaptive_matching")

    # Analysis confidence
    conf = 0.55
    if has_toc:
        conf += 0.2
    if unit_naming not in {"unknown", "mixed"}:
        conf += 0.15
    if text_ratio >= 0.7:
        conf += 0.1
    if image_ratio >= 0.5:
        conf -= 0.2
    conf = round(min(1.0, max(0.1, conf)), 3)

    return PdfFormatAnalysis(
        page_count=document.page_count,
        text_page_ratio=round(text_ratio, 3),
        image_heavy_ratio=round(image_ratio, 3),
        mean_chars_per_page=round(mean_chars, 1),
        median_font_size=round(_median(fonts), 2),
        has_toc_signal=has_toc,
        toc_candidate_pages=toc_pages,
        unit_naming=unit_naming,
        unit_cue_counts=unit_counts,
        running_header_count=len(document.running_headers),
        running_footer_count=len(document.running_footers),
        low_confidence_pages=low_conf,
        recommended_chunk_strategy=chunk_strategy,
        recommended_use_embeddings=use_embeddings,
        embedding_reasons=embed_reasons,
        structure_hints=structure_hints,
        confidence=conf,
        warnings=warnings,
    )
