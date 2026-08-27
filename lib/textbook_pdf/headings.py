"""Subject-agnostic heading discovery for textbook components.

Combines three signals (no single subject hard-coded as universal):

1. Catalog hints (subject profile + caller overrides)
2. Auto-discovered short standalone lines that repeat across lessons
3. Font size / bold cues from the PDF text layer when available
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Optional

from lib.textbook_pdf.catalogs import TYPE_ALIASES, merge_catalogs
from lib.textbook_pdf.extractor import NormalizedPage, PdfDocument, TextLine, sort_lines_visual


_ENUM_PREFIX_RE = re.compile(r"^[IVXLC]+\.\s+", re.IGNORECASE)
_QUESTION_RE = re.compile(r"[?？]$")
_SENTENCE_RE = re.compile(r"[.!]\"?$")
_TOC_UNIT_RE = re.compile(
    r"^(?:Lesson|Unit|Chapter|Module)\s+\d+\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class HeadingHit:
    page_number: int
    label: str
    score: float
    source: str  # catalog | discovered | font | hybrid


def slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "_", (text or "").strip().lower())
    return s.strip("_") or "section"


def normalize_heading(line: str) -> str:
    s = line.strip()
    s = re.sub(r"\s+", " ", s)
    s = s.rstrip(" :")
    s = _ENUM_PREFIX_RE.sub("", s)
    return s


def component_type_for(label: str) -> str:
    key = normalize_heading(label).lower()
    return TYPE_ALIASES.get(key, slugify(key))


def build_heading_matcher(catalog: tuple[str, ...] | list[str]) -> re.Pattern[str]:
    escaped = [re.escape(h) for h in catalog if h and h.strip()]
    if not escaped:
        return re.compile(
            r"^(?P<label>[A-Z][A-Za-z0-9'&/-]+(?:\s+[A-Z][A-Za-z0-9'&/-]+){0,6})\s*:?\s*$"
        )
    body = "|".join(escaped)
    return re.compile(
        rf"^(?:[IVXLC]+\.\s*)?(?P<label>(?:{body}))\s*:?\s*$",
        re.IGNORECASE,
    )


def _looks_like_heading_text(text: str) -> bool:
    s = text.strip()
    if not s or len(s) > 60 or len(s) < 3:
        return False
    if _QUESTION_RE.search(s):
        return False
    if _TOC_UNIT_RE.match(s):
        return False
    if _SENTENCE_RE.search(s):
        return False
    words = s.split()
    if len(words) > 8:
        return False
    # Prefer Title Case / short labels; allow all-caps headings
    letters = [c for c in s if c.isalpha()]
    if not letters:
        return False
    upper_ratio = sum(1 for c in letters if c.isupper()) / len(letters)
    if upper_ratio < 0.2 and not s[:1].isupper():
        return False
    return True


def _line_score(line: TextLine, median_font: float, catalog_norms: set[str]) -> float:
    text = normalize_heading(line.text)
    if not _looks_like_heading_text(text):
        return 0.0
    score = 0.35
    low = text.lower()
    if low in catalog_norms:
        score += 0.45
    if median_font > 0 and line.font_size >= median_font * 1.12:
        score += 0.2
    if line.is_bold:
        score += 0.15
    if text.endswith(":") or line.text.strip().endswith(":"):
        score += 0.05
    if len(text.split()) <= 4:
        score += 0.05
    return min(score, 1.0)


_DISCOVERY_BLOCKLIST = frozenset(
    {
        "yes",
        "no",
        "a little",
        "example",
        "examples",
        "positive",
        "negative",
        "lesson",
        "unit",
        "chapter",
        "module",
        "page",
        "pages",
        "content",
        "contents",
        "now i can",
        "the poem",
        "the drive",
        "the gist",
        "read these sentences",
        "work in pairs",
        "look at this table",
        "complete these sentences",
    }
)


def _is_discovery_candidate(label: str) -> bool:
    s = normalize_heading(label)
    if not _looks_like_heading_text(s):
        return False
    if s.lower() in _DISCOVERY_BLOCKLIST:
        return False
    # Avoid promoting bare assessment UI / single generic words
    if len(s.split()) == 1 and s.lower() in {
        "observe",
        "discuss",
        "recall",
        "quiz",
        "summary",
        "revision",
        "practice",
        "activity",
        "remember",
    }:
        return True  # these are legitimate short section labels
    return True


def discover_headings_from_overview(
    pages: list[NormalizedPage],
    *,
    before_page: Optional[int] = None,
) -> list[str]:
    """Mine early 'how to use this book' pages for component label lists."""
    candidates: Counter[str] = Counter()
    for page in pages:
        if before_page is not None and page.page_number >= before_page:
            break
        if page.page_number > 12:
            break
        for raw in page.text_for_structure.splitlines():
            s = normalize_heading(raw)
            if _is_discovery_candidate(s) and len(s.split()) <= 5:
                candidates[s] += 1
    return [label for label, _ in candidates.most_common(40)]


def discover_repeated_headings(
    pages: list[NormalizedPage],
    lesson_ranges: list[tuple[int, int]],
    *,
    min_lessons: int = 2,
) -> list[str]:
    """Labels that appear as short standalone lines in multiple lessons."""
    if not lesson_ranges:
        return []

    page_map = {p.page_number: p for p in pages}
    label_lessons: dict[str, set[int]] = defaultdict(set)

    for li, (start, end) in enumerate(lesson_ranges):
        seen_in_lesson: set[str] = set()
        for pnum in range(start, end + 1):
            page = page_map.get(pnum)
            if not page:
                continue
            for raw in page.text_for_structure.splitlines():
                s = normalize_heading(raw.strip())
                if not _is_discovery_candidate(s):
                    continue
                low = s.lower()
                if low in seen_in_lesson:
                    continue
                seen_in_lesson.add(low)
                label_lessons[s].add(li)

    out = [
        label
        for label, lessons in label_lessons.items()
        if len(lessons) >= min_lessons
    ]
    out.sort(key=lambda s: (-len(label_lessons[s]), -len(s), s.lower()))
    return out


def find_heading_hits(
    pages: list[NormalizedPage],
    page_start: int,
    page_end: int,
    catalog: tuple[str, ...] | list[str],
    *,
    min_score: float = 0.55,
) -> list[HeadingHit]:
    """Detect *component* heading positions inside a page range.

    Catalog-primary: when a catalog is available, only catalog labels become
    component boundaries. Narrative beats inside long passages (e.g. story
    subheads) are left for the teaching planner to split — they must not
    become sibling textbook components.
    """
    _ = min_score
    matcher = build_heading_matcher(tuple(catalog))
    catalog_norms = {normalize_heading(h).lower() for h in catalog}
    page_map = {p.page_number: p for p in pages}
    hits: list[HeadingHit] = []

    for pnum in range(page_start, page_end + 1):
        page = page_map.get(pnum)
        if not page:
            continue

        structured = list(page.lines) or [
            TextLine(text=ln.strip())
            for ln in page.text_for_structure.splitlines()
            if ln.strip()
        ]
        if page.lines:
            structured = sort_lines_visual(structured)
        median = page.median_font_size

        for line in structured:
            raw = line.text.strip()
            if not raw:
                continue
            m = matcher.match(raw)
            if not m:
                continue
            label = normalize_heading(m.group("label"))
            if label.lower() not in catalog_norms:
                continue
            score = max(0.85, _line_score(line, median, catalog_norms))
            hits.append(
                HeadingHit(
                    page_number=pnum,
                    label=label,
                    score=score,
                    source="catalog",
                )
            )

    deduped: list[HeadingHit] = []
    for hit in hits:
        if (
            deduped
            and deduped[-1].page_number == hit.page_number
            and deduped[-1].label.lower() == hit.label.lower()
        ):
            if hit.score > deduped[-1].score:
                deduped[-1] = hit
            continue
        deduped.append(hit)
    return deduped


def build_effective_catalog(
    document: PdfDocument,
    *,
    subject: Optional[str],
    explicit: Optional[list[str]],
    lesson_ranges: list[tuple[int, int]],
) -> tuple[str, ...]:
    """Resolve subject catalog + discoveries into one effective catalog."""
    from lib.textbook_pdf.catalogs import resolve_component_catalog

    first_lesson_page = min((s for s, _ in lesson_ranges), default=None)
    overview = discover_headings_from_overview(
        document.pages, before_page=first_lesson_page
    )
    repeated = discover_repeated_headings(document.pages, lesson_ranges)
    discovered = merge_catalogs(overview, repeated)
    return resolve_component_catalog(
        subject=subject,
        explicit=explicit,
        discovered=list(discovered),
    )
