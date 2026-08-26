"""Extensible textbook structure detection (book → lesson → component).

Expects PDF format analysis (+ optional chunks/embeddings) to have run first.
Does not assume one subject or one publisher layout.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from lib.textbook_pdf.analyze import PdfFormatAnalysis
from lib.textbook_pdf.catalogs import resolve_component_catalog
from lib.textbook_pdf.chunking import TextChunk
from lib.textbook_pdf.embeddings import ChunkEmbeddingIndex, best_chunk_matches
from lib.textbook_pdf.extractor import NormalizedPage, PdfDocument
from lib.textbook_pdf.headings import (
    build_effective_catalog,
    build_heading_matcher,
    component_type_for,
    find_heading_hits,
    normalize_heading,
    slugify,
)


_LESSON_TOC_RE = re.compile(
    r"^Lesson\s+(\d+)\s*[-–—:]\s*(.+?)\s*$",
    re.IGNORECASE,
)
_UNIT_TOC_RE = re.compile(
    r"^(?:Unit|Chapter|Module)\s+(\d+)\s*[-–—:]\s*(.+?)\s*$",
    re.IGNORECASE,
)
_PAGE_RANGE_RE = re.compile(r"^(\d{1,4})\s*[-–—]\s*(\d{1,4})\s*$")
_LESSON_MARKER_RE = re.compile(r"^(?:Lesson|Unit|Chapter|Module)\s*$", re.IGNORECASE)
_LESSON_NUM_ONLY_RE = re.compile(r"^(\d{1,3})$")
_INLINE_UNIT_RE = re.compile(
    r"^(?:Lesson|Unit|Chapter|Module)\s+(\d+)\s*[-–—:]\s*(.+?)\s*$",
    re.IGNORECASE,
)


@dataclass
class DetectedComponent:
    label: str
    type: str
    page_start: int
    page_end: int
    raw_text: str
    extraction_confidence: float
    id: str = ""

    def __post_init__(self) -> None:
        if not self.id:
            self.id = slugify(self.label)


@dataclass
class DetectedLesson:
    lesson_number: Optional[int]
    title: str
    page_start: int
    page_end: int
    unit_id: Optional[str] = None
    components: list[DetectedComponent] = field(default_factory=list)
    detection_source: str = "unknown"  # toc | body | hybrid | embedding
    confidence: float = 0.0

    @property
    def id(self) -> str:
        if self.lesson_number is not None:
            return f"lesson_{self.lesson_number}"
        if self.unit_id:
            return slugify(self.unit_id)
        return slugify(self.title) or "lesson"


@dataclass
class TextbookStructure:
    book_title: Optional[str]
    volume: Optional[str]
    grade: Optional[str]
    subject: Optional[str]
    lessons: list[DetectedLesson]
    warnings: list[str] = field(default_factory=list)
    toc_page: Optional[int] = None
    analysis: Optional[dict] = None
    chunk_strategy: Optional[str] = None
    embeddings_used: bool = False
    effective_catalog: list[str] = field(default_factory=list)


def infer_book_metadata(
    pages: list[NormalizedPage],
    pdf_metadata: dict,
    grade: Optional[str] = None,
    subject: Optional[str] = None,
) -> dict[str, Optional[str]]:
    """Best-effort book/volume detection — publisher-agnostic patterns."""
    book_title = (pdf_metadata or {}).get("title") or None
    volume = None

    header_patterns = [
        re.compile(
            r"Class\s+(\d+)\s*[-–—]\s*([A-Za-z][A-Za-z\s]+?)\s*\(Volume\s*[-–—]?\s*(\d+)\)",
            re.IGNORECASE,
        ),
        re.compile(
            r"Grade\s+(\d+)\s+([A-Za-z][A-Za-z\s]+?)\s+Volume\s+(\d+)",
            re.IGNORECASE,
        ),
        re.compile(
            r"Class\s+(\d+).{0,40}?(English|Maths?|Mathematics|EVS|Science|Social|GK)",
            re.IGNORECASE,
        ),
    ]

    for page in pages[:15]:
        for line in page.text_for_structure.splitlines():
            for pat in header_patterns:
                m = pat.search(line)
                if not m:
                    continue
                grade = grade or m.group(1)
                if m.lastindex and m.lastindex >= 2:
                    subject = subject or m.group(2).strip()
                if m.lastindex and m.lastindex >= 3:
                    volume = m.group(3)
                book_title = book_title or line.strip()[:160]
                break
            if volume or (grade and subject and book_title):
                break
        if volume:
            break

    return {
        "book_title": book_title,
        "volume": volume,
        "grade": str(grade) if grade is not None else None,
        "subject": subject.strip() if isinstance(subject, str) else subject,
    }


def _parse_toc_lessons(
    pages: list[NormalizedPage],
    toc_candidate_pages: Optional[list[int]] = None,
) -> tuple[list[DetectedLesson], Optional[int], list[str]]:
    warnings: list[str] = []
    lessons: list[DetectedLesson] = []
    toc_page: Optional[int] = None

    preferred = set(toc_candidate_pages or [])
    ordered = sorted(
        pages,
        key=lambda p: (0 if p.page_number in preferred else 1, p.page_number),
    )

    for page in ordered:
        lines = [ln.strip() for ln in page.text_for_structure.splitlines() if ln.strip()]
        lower_blob = " ".join(lines).lower()
        lesson_hits = sum(
            1 for ln in lines if _LESSON_TOC_RE.match(ln) or _UNIT_TOC_RE.match(ln)
        )
        if "content" not in lower_blob and "contents" not in lower_blob:
            if lesson_hits < 2 and page.page_number not in preferred:
                continue

        toc_page = page.page_number
        i = 0
        while i < len(lines):
            line = lines[i]
            m = _LESSON_TOC_RE.match(line) or _UNIT_TOC_RE.match(line)
            if not m:
                i += 1
                continue

            number = int(m.group(1))
            title = m.group(2).strip()
            j = i + 1
            while j < len(lines) and not _PAGE_RANGE_RE.match(lines[j]) and not (
                _LESSON_TOC_RE.match(lines[j]) or _UNIT_TOC_RE.match(lines[j])
            ):
                if lines[j].lower() not in {"page", "pages"}:
                    title = f"{title} {lines[j]}".strip()
                j += 1

            page_start = page_end = None
            if j < len(lines) and _PAGE_RANGE_RE.match(lines[j]):
                rm = _PAGE_RANGE_RE.match(lines[j])
                assert rm
                page_start, page_end = int(rm.group(1)), int(rm.group(2))
                j += 1

            if page_start is None or page_end is None:
                warnings.append(
                    f"TOC entry for item {number} ({title!r}) missing page range"
                )
                i = j
                continue

            unit_id = None
            if _UNIT_TOC_RE.match(line) and not _LESSON_TOC_RE.match(line):
                unit_id = f"unit_{number}"

            title = re.sub(r"\(\s*Poem\s*\)\s*", "", title, flags=re.IGNORECASE).strip()
            title = re.sub(r"\s+", " ", title)

            lessons.append(
                DetectedLesson(
                    lesson_number=number,
                    title=title,
                    page_start=page_start,
                    page_end=page_end,
                    unit_id=unit_id,
                    detection_source="toc",
                    confidence=0.9,
                )
            )
            i = j

        if lessons:
            break

    if not lessons:
        warnings.append("No TOC lesson entries detected; falling back to body markers")
    return lessons, toc_page, warnings


def _is_componentish_line(line: str, catalog: tuple[str, ...] | list[str]) -> bool:
    matcher = build_heading_matcher(tuple(catalog))
    return bool(matcher.match(line.strip()))


def _detect_body_lesson_starts(
    pages: list[NormalizedPage],
    catalog: tuple[str, ...] | list[str],
) -> list[tuple[int, Optional[int], str]]:
    starts: list[tuple[int, Optional[int], str]] = []
    for page in pages:
        lines = [ln.strip() for ln in page.text_for_structure.splitlines() if ln.strip()]
        for idx, line in enumerate(lines):
            inline = _INLINE_UNIT_RE.match(line)
            if inline:
                starts.append(
                    (page.page_number, int(inline.group(1)), inline.group(2).strip())
                )
                break
            if not _LESSON_MARKER_RE.match(line):
                continue
            number: Optional[int] = None
            title_parts: list[str] = []
            for back in range(idx - 1, max(-1, idx - 6), -1):
                prev = lines[back]
                if _LESSON_NUM_ONLY_RE.match(prev) and number is None:
                    number = int(prev)
                    continue
                if _PAGE_RANGE_RE.match(prev):
                    continue
                if _is_componentish_line(prev, catalog):
                    continue
                if len(prev) <= 80 and not prev.endswith("?"):
                    title_parts.insert(0, prev)
            title = " ".join(title_parts).strip()
            if number is not None or title:
                starts.append((page.page_number, number, title))
            break
    return starts


def _merge_toc_with_body(
    toc_lessons: list[DetectedLesson],
    body_starts: list[tuple[int, Optional[int], str]],
    page_count: int,
) -> list[DetectedLesson]:
    by_num = {L.lesson_number: L for L in toc_lessons if L.lesson_number is not None}
    for page_num, number, title in body_starts:
        if number is None:
            continue
        if number in by_num:
            L = by_num[number]
            L.detection_source = "hybrid"
            L.confidence = min(1.0, L.confidence + 0.05)
            if title and len(title) > len(L.title) + 3:
                if not _is_componentish_line(title.split("\n")[0], []):
                    # Avoid component-polluted titles
                    first = title.split()[0].lower() if title else ""
                    if first not in {"warm", "read", "glossary", "activity", "exercise"}:
                        L.title = title
            if abs(L.page_start - page_num) <= 1:
                L.page_start = min(L.page_start, page_num)
        else:
            by_num[number] = DetectedLesson(
                lesson_number=number,
                title=title or f"Lesson {number}",
                page_start=page_num,
                page_end=page_count,
                detection_source="body",
                confidence=0.6,
            )

    lessons = sorted(by_num.values(), key=lambda L: (L.page_start, L.lesson_number or 0))
    for i, L in enumerate(lessons):
        if L.detection_source == "body" or L.page_end < L.page_start:
            nxt = lessons[i + 1].page_start - 1 if i + 1 < len(lessons) else page_count
            L.page_end = max(L.page_start, nxt)
        L.page_end = min(L.page_end, page_count)
    return lessons


def _heading_line_pattern(label: str) -> re.Pattern[str]:
    return re.compile(
        rf"^(?:[IVXLC]+\.\s*)?{re.escape(label)}\s*:?\s*$",
        re.IGNORECASE | re.MULTILINE,
    )


def _slice_page_from_heading(
    text: str, label: str, catalog: tuple[str, ...] | list[str]
) -> str:
    pat = _heading_line_pattern(label)
    m = pat.search(text)
    if not m:
        return text
    matcher = build_heading_matcher(tuple(catalog))
    rest = text[m.end() :]
    offset = 0
    for line in rest.splitlines(keepends=True):
        if matcher.match(line.strip()):
            return text[m.start() : m.end() + offset]
        offset += len(line)
    return text[m.start() :]


def _slice_page_until_heading(text: str, end_label: str) -> str:
    end_m = _heading_line_pattern(end_label).search(text)
    if not end_m:
        return text
    return text[: end_m.start()]


def _slice_page_between_headings(text: str, start_label: str, end_label: str) -> str:
    start_m = _heading_line_pattern(start_label).search(text)
    if not start_m:
        return ""
    end_m = _heading_line_pattern(end_label).search(text, start_m.end())
    if not end_m:
        return text[start_m.start() :]
    return text[start_m.start() : end_m.start()]


def _page_text(page: NormalizedPage) -> str:
    return page.text_for_structure


def _detect_components_in_range(
    pages: list[NormalizedPage],
    page_start: int,
    page_end: int,
    catalog: tuple[str, ...] | list[str],
) -> list[DetectedComponent]:
    hits = find_heading_hits(pages, page_start, page_end, catalog)
    page_map = {p.page_number: p for p in pages}

    if not hits:
        texts = []
        confs = []
        for pnum in range(page_start, page_end + 1):
            page = page_map.get(pnum)
            if not page:
                continue
            texts.append(_page_text(page))
            confs.append(page.text_extraction_confidence)
        raw = "\n".join(texts).strip()
        avg = sum(confs) / len(confs) if confs else 0.0
        return [
            DetectedComponent(
                label="Lesson Body",
                type="lesson_body",
                page_start=page_start,
                page_end=page_end,
                raw_text=raw,
                extraction_confidence=round(avg, 3),
                id="lesson_body",
            )
        ]

    deduped: list[tuple[int, str]] = [(h.page_number, h.label) for h in hits]
    # collapse consecutive duplicates
    compact: list[tuple[int, str]] = []
    for pnum, label in deduped:
        if compact and compact[-1][0] == pnum and compact[-1][1].lower() == label.lower():
            continue
        compact.append((pnum, label))

    components: list[DetectedComponent] = []
    for i, (pnum, label) in enumerate(compact):
        next_page = next_label = None
        if i + 1 < len(compact):
            next_page, next_label = compact[i + 1]

        end = min(next_page, page_end) if next_page is not None else page_end
        end = max(end, pnum)

        raw_parts: list[str] = []
        confs: list[float] = []
        for pn in range(pnum, end + 1):
            page = page_map.get(pn)
            if not page:
                continue
            confs.append(page.text_extraction_confidence)
            text = _page_text(page)
            if next_page is not None and pn == next_page and next_label:
                if pn == pnum:
                    raw_parts.append(
                        _slice_page_between_headings(text, label, next_label)
                    )
                else:
                    raw_parts.append(_slice_page_until_heading(text, next_label))
            elif pn == pnum:
                raw_parts.append(_slice_page_from_heading(text, label, catalog))
            else:
                raw_parts.append(text)

        raw = "\n".join(part for part in raw_parts if part).strip()
        avg = sum(confs) / len(confs) if confs else 0.0
        if not raw:
            avg = min(avg, 0.2)

        reported_end = end
        if (
            next_page is not None
            and next_page == end
            and next_page != pnum
            and next_label
            and next_page in page_map
        ):
            before = _slice_page_until_heading(
                _page_text(page_map[next_page]), next_label
            ).strip()
            if not before:
                reported_end = max(pnum, end - 1)

        ctype = component_type_for(label)
        cid = ctype
        existing = {c.id for c in components}
        if cid in existing:
            n = 2
            while f"{cid}_{n}" in existing:
                n += 1
            cid = f"{cid}_{n}"

        components.append(
            DetectedComponent(
                id=cid,
                label=normalize_heading(label),
                type=ctype,
                page_start=pnum,
                page_end=reported_end,
                raw_text=raw,
                extraction_confidence=round(avg, 3),
            )
        )
    return components


def _enrich_lessons_with_embeddings(
    lessons: list[DetectedLesson],
    chunks: list[TextChunk],
    index: ChunkEmbeddingIndex,
    warnings: list[str],
) -> None:
    """Optional: verify/adjust lesson titles via chunk similarity (never fabricates)."""
    if not lessons or index.vectors.size == 0:
        return
    by_id = {c.id: c for c in chunks}
    for lesson in lessons:
        query = f"Lesson {lesson.lesson_number} {lesson.title}".strip()
        hits = best_chunk_matches(index, query, by_id, top_k=5)
        in_range = [
            h
            for h in hits
            if lesson.page_start <= h["page_start"] <= lesson.page_end
            or lesson.page_start <= h["page_end"] <= lesson.page_end
        ]
        if in_range and in_range[0]["score"] >= 0.15:
            lesson.confidence = min(1.0, lesson.confidence + 0.03)
            if lesson.detection_source != "toc":
                lesson.detection_source = (
                    "embedding"
                    if lesson.detection_source == "body"
                    else lesson.detection_source
                )
        elif hits and not in_range:
            warnings.append(
                f"Embedding matches for {lesson.id} mostly outside TOC page range "
                f"{lesson.page_start}-{lesson.page_end}; keeping TOC/body bounds"
            )


def detect_textbook_structure(
    document: PdfDocument,
    *,
    grade: Optional[str] = None,
    subject: Optional[str] = None,
    component_catalog: Optional[list[str]] = None,
    analysis: Optional[PdfFormatAnalysis] = None,
    chunks: Optional[list[TextChunk]] = None,
    embedding_index: Optional[ChunkEmbeddingIndex] = None,
) -> TextbookStructure:
    """Detect structure using prior analysis/chunks when provided."""
    meta = infer_book_metadata(
        document.pages,
        document.metadata,
        grade=grade,
        subject=subject,
    )
    warnings: list[str] = []
    if analysis:
        warnings.extend(analysis.warnings)

    toc_candidates = analysis.toc_candidate_pages if analysis else None
    toc_lessons, toc_page, toc_warnings = _parse_toc_lessons(
        document.pages, toc_candidate_pages=toc_candidates
    )
    warnings.extend(toc_warnings)

    lesson_ranges = [(L.page_start, L.page_end) for L in toc_lessons]
    # Bootstrap catalog for body detection even before ranges known
    if not lesson_ranges:
        catalog = resolve_component_catalog(
            subject=subject or meta["subject"],
            explicit=component_catalog,
            discovered=[],
        )
    else:
        catalog = build_effective_catalog(
            document,
            subject=subject or meta["subject"],
            explicit=component_catalog,
            lesson_ranges=lesson_ranges,
        )

    body_starts = _detect_body_lesson_starts(document.pages, catalog)
    lessons = _merge_toc_with_body(toc_lessons, body_starts, document.page_count)

    # Rebuild catalog once lesson ranges are known
    if lessons:
        catalog = build_effective_catalog(
            document,
            subject=subject or meta["subject"],
            explicit=component_catalog,
            lesson_ranges=[(L.page_start, L.page_end) for L in lessons],
        )

    embeddings_used = embedding_index is not None and embedding_index.vectors.size > 0
    if embeddings_used and chunks is not None:
        _enrich_lessons_with_embeddings(lessons, chunks, embedding_index, warnings)

    for lesson in lessons:
        lesson.components = _detect_components_in_range(
            document.pages,
            lesson.page_start,
            lesson.page_end,
            catalog,
        )
        page_confs = [
            p.text_extraction_confidence
            for p in document.pages
            if lesson.page_start <= p.page_number <= lesson.page_end
        ]
        avg_page = sum(page_confs) / len(page_confs) if page_confs else 0.0
        lesson.confidence = round(min(lesson.confidence, avg_page + 0.1, 1.0), 3)

    if not lessons:
        warnings.append("No lessons detected in PDF")

    return TextbookStructure(
        book_title=meta["book_title"],
        volume=meta["volume"],
        grade=meta["grade"],
        subject=meta["subject"],
        lessons=lessons,
        warnings=warnings,
        toc_page=toc_page,
        analysis=analysis.to_dict() if analysis else None,
        chunk_strategy=analysis.recommended_chunk_strategy if analysis else None,
        embeddings_used=embeddings_used,
        effective_catalog=list(catalog),
    )
