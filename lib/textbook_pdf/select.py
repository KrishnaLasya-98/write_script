"""Locate a lesson by number, title, or unit identifier.

When embeddings are available (recommended by PDF analysis), title queries
can fall back to chunk similarity — still returns only detected lessons,
never fabricates a lesson that was not found in structure detection.
"""

from __future__ import annotations

import re
from typing import Optional

from lib.textbook_pdf.chunking import TextChunk
from lib.textbook_pdf.embeddings import ChunkEmbeddingIndex, best_chunk_matches
from lib.textbook_pdf.structure import DetectedLesson, TextbookStructure


_LEADING_LESSON_NUM_RE = re.compile(
    r"^\s*(?:lesson|unit|chapter|module)\s+(\d+)\b",
    re.IGNORECASE,
)
_PURE_NUMBER_RE = re.compile(r"^\s*(\d{1,3})\s*$")


def _norm_title(s: str) -> str:
    s = s.lower().strip()
    s = re.sub(r"[^\w\s]", " ", s)
    s = re.sub(r"\s+", " ", s)
    return s


def _select_by_embedding_title(
    structure: TextbookStructure,
    title_query: str,
    chunks: list[TextChunk],
    index: ChunkEmbeddingIndex,
) -> Optional[DetectedLesson]:
    by_id = {c.id: c for c in chunks}
    hits = best_chunk_matches(index, title_query, by_id, top_k=12)
    if not hits:
        return None

    # Score lessons by how often top hits land in their page range
    scores: dict[str, float] = {}
    for hit in hits:
        for lesson in structure.lessons:
            if lesson.page_start <= hit["page_start"] <= lesson.page_end:
                scores[lesson.id] = scores.get(lesson.id, 0.0) + max(hit["score"], 0.0)

    if not scores:
        return None
    best_id = max(scores, key=scores.get)
    if scores[best_id] <= 0:
        return None
    for lesson in structure.lessons:
        if lesson.id == best_id:
            return lesson
    return None


def select_lesson(
    structure: TextbookStructure,
    *,
    lesson_number: Optional[int] = None,
    lesson_title: Optional[str] = None,
    unit_id: Optional[str] = None,
    query: Optional[str] = None,
    chunks: Optional[list[TextChunk]] = None,
    embedding_index: Optional[ChunkEmbeddingIndex] = None,
) -> tuple[DetectedLesson, dict]:
    """Resolve one lesson. Raises ValueError if not found or ambiguous."""
    selection: dict = {"by": "query", "query": ""}

    if query and lesson_number is None and lesson_title is None and unit_id is None:
        q = query.strip()
        selection = {"by": "query", "query": q}
        pure = _PURE_NUMBER_RE.match(q)
        leading = _LEADING_LESSON_NUM_RE.match(q)
        if pure:
            lesson_number = int(pure.group(1))
            selection = {"by": "lesson_number", "query": q}
        elif leading:
            lesson_number = int(leading.group(1))
            selection = {"by": "lesson_number", "query": q}
        else:
            lesson_title = q
            selection = {"by": "lesson_title", "query": q}

    if unit_id:
        selection = {"by": "unit_id", "query": unit_id}
        uid = unit_id.strip().lower()
        for lesson in structure.lessons:
            candidates = {
                (lesson.unit_id or "").lower(),
                lesson.id.lower(),
            }
            if lesson.lesson_number is not None:
                n = lesson.lesson_number
                candidates.update({f"lesson_{n}", f"lesson {n}", str(n)})
            if uid in candidates:
                return lesson, selection
        raise ValueError(f"No lesson found for unit_id={unit_id!r}")

    if lesson_number is not None:
        selection = {
            "by": "lesson_number",
            "query": str(selection.get("query") or lesson_number),
        }
        matches = [L for L in structure.lessons if L.lesson_number == lesson_number]
        if not matches:
            raise ValueError(f"No lesson found with lesson_number={lesson_number}")
        return matches[0], selection

    if lesson_title:
        selection = {"by": "lesson_title", "query": lesson_title}
        needle = _norm_title(lesson_title)
        exact = [L for L in structure.lessons if _norm_title(L.title) == needle]
        if exact:
            return exact[0], selection
        partial = [
            L
            for L in structure.lessons
            if needle in _norm_title(L.title) or _norm_title(L.title) in needle
        ]
        if len(partial) == 1:
            return partial[0], selection
        if len(partial) > 1:
            titles = ", ".join(repr(L.title) for L in partial)
            raise ValueError(
                f"Ambiguous lesson title {lesson_title!r}; matches: {titles}"
            )

        # Embedding-assisted fallback (only among already-detected lessons)
        if (
            chunks is not None
            and embedding_index is not None
            and embedding_index.vectors.size > 0
        ):
            hit = _select_by_embedding_title(
                structure, lesson_title, chunks, embedding_index
            )
            if hit is not None:
                selection = {
                    "by": "lesson_title",
                    "query": lesson_title,
                    "method": "embedding",
                }
                return hit, selection

        raise ValueError(f"No lesson found with title matching {lesson_title!r}")

    raise ValueError(
        "Lesson selection requires lesson_number, lesson_title, unit_id, or query"
    )
