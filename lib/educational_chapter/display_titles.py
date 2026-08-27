"""Viewer-facing titles vs internal production labels."""

from __future__ import annotations

import re
from typing import Any

# Leaked internal labels like "Story — Part 1: Story — Part 1"
_INTERNAL_STORY_TITLE = re.compile(
    r"^Story\s*[—\-]\s*Part\s*(\d+)\s*(:\s*Story\s*[—\-]\s*Part\s*\1)?\s*$",
    re.I,
)
_STORY_PART_ONLY = re.compile(r"^Story\s*[—\-]\s*Part\s*\d+\s*$", re.I)


def clean_section_title(title: str) -> str:
    """Strip redundant internal production prefixes for viewer display."""
    t = re.sub(r"\s+", " ", (title or "")).strip()
    m = _INTERNAL_STORY_TITLE.match(t)
    if m:
        return ""  # story parts never show a section title card
    if _STORY_PART_ONLY.match(t):
        return ""
    # Collapse duplicated halves: "Vocabulary: Vocabulary" -> "Vocabulary"
    if ":" in t:
        left, _, right = t.partition(":")
        if left.strip().lower() == right.strip().lower():
            return left.strip()
    return t


def is_story_section(section: dict[str, Any]) -> bool:
    title = str(section.get("title") or "").lower()
    strategies = [str(s).upper() for s in (section.get("visual_strategies") or [])]
    if "read and enjoy" in title:
        return True
    if "STORY_ANIMATION" in strategies:
        return True
    if section.get("narrative_beat") and "story" in title:
        return True
    if re.search(r"story\s*[—\-]\s*part", title):
        return True
    if section.get("narrative_beat") and not any(
        k in title for k in ("vocabulary", "grammar", "comprehension", "creative", "listening", "life skill", "self assessment")
    ):
        beat = str(section.get("narrative_beat") or "").lower()
        if beat and beat not in {"full passage", "opening"}:
            return "part" in title or "read and enjoy" in title
    return False


def _lesson_number(lesson: dict[str, Any], textbook_lesson: dict[str, Any] | None = None) -> str:
    lid = str(lesson.get("id") or "")
    m = re.search(r"(\d+)", lid)
    if m:
        return m.group(1)
    src = (textbook_lesson or {}).get("source") or {}
    for key in ("lesson_number", "lesson", "unit"):
        val = src.get(key)
        if val is not None and str(val).strip().isdigit():
            return str(val).strip()
    return ""


def build_title_card_policy(
    *,
    teaching_section: dict[str, Any],
    lesson: dict[str, Any],
    section_index: int,
    textbook_lesson: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Decide whether and how to show a title card for this section."""
    title = str(teaching_section.get("title") or "")
    grade = str((textbook_lesson or {}).get("source", {}).get("grade") or lesson.get("grade") or "4")
    subject = str((textbook_lesson or {}).get("source", {}).get("subject") or lesson.get("subject") or "English")
    lesson_num = _lesson_number(lesson, textbook_lesson)

    if section_index == 1:
        subtitle = f"Class {grade} {subject}"
        if lesson_num:
            subtitle = f"{subtitle} — Lesson {lesson_num}"
        return {
            "mode": "chapter_opener",
            "title": str(lesson.get("title") or "Lesson"),
            "subtitle": subtitle,
            "max_duration_seconds": 3.0,
            "narrate": False,
        }

    if is_story_section(teaching_section):
        return {"mode": "none", "title": "", "subtitle": "", "max_duration_seconds": 0.0, "narrate": False}

    viewer = clean_section_title(title)
    if not viewer:
        return {"mode": "none", "title": "", "subtitle": "", "max_duration_seconds": 0.0, "narrate": False}

    # Short transition for educational sections only (vocab, grammar, etc.)
    return {
        "mode": "section_transition",
        "title": viewer,
        "subtitle": "",
        "max_duration_seconds": 1.2,
        "narrate": False,
    }


def title_card_violates_policy(title: str) -> bool:
    """True if a viewer-facing title would leak internal production labels."""
    if not title:
        return False
    if _INTERNAL_STORY_TITLE.match(title.strip()):
        return True
    if _STORY_PART_ONLY.match(title.strip()):
        return True
    return False
