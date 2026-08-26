"""Subject-aware component catalogs for textbook structure detection.

These are *hints*, not a universal curriculum schema. Detection still
works when catalogs miss headings by combining:

1. Subject/default hint catalogs (this module)
2. Auto-discovered short headings repeated across the book
3. Font/bold cues from the PDF text layer (when available)

Callers may pass an explicit ``component_catalog`` to override entirely.
"""

from __future__ import annotations

from typing import Optional

# Shared pedagogical sections seen across many Indian primary textbooks.
COMMON_COMPONENT_HINTS: tuple[str, ...] = (
    "Warm Up",
    "Warm-up",
    "Let's Begin",
    "Introduction",
    "Glossary",
    "Activity",
    "Activities",
    "Exercise",
    "Exercises",
    "Practice",
    "Revision",
    "Summary",
    "Key Points",
    "Remember",
    "Do You Know",
    "Life Skills",
    "Self Assessment",
    "Self-Assessment",
    "Assessment",
    "Project",
    "Project Work",
)

ENGLISH_COMPONENT_HINTS: tuple[str, ...] = COMMON_COMPONENT_HINTS + (
    "Read and Enjoy",
    "Comprehending Ability",
    "Speaking Ability",
    "Grammar",
    "Vocabulary",
    "Pronunciation",
    "Creative Ability",
    "Listening Ability",
    "The Drive",
    "The Poem",
    "The Gist",
    "Poetic Ability",
    "Writing Ability",
    "Reading Ability",
)

MATH_COMPONENT_HINTS: tuple[str, ...] = COMMON_COMPONENT_HINTS + (
    "Learn",
    "Let's Learn",
    "Concept",
    "Concepts",
    "Example",
    "Examples",
    "Try These",
    "Try This",
    "Workout",
    "Work Out",
    "Mental Maths",
    "Mental Math",
    "Word Problems",
    "Problem Solving",
    "Lab Activity",
    "Math Lab",
    "Challenge",
    "Hot Questions",
    "Higher Order Thinking",
)

EVS_COMPONENT_HINTS: tuple[str, ...] = COMMON_COMPONENT_HINTS + (
    "Observe",
    "Explore",
    "Discuss",
    "Find Out",
    "Do and Learn",
    "Things to Do",
    "New Words",
    "Interesting Facts",
    "Know More",
    "Science Corner",
    "Nature Watch",
    "Let's Recap",
)

SOCIAL_COMPONENT_HINTS: tuple[str, ...] = COMMON_COMPONENT_HINTS + (
    "Recall",
    "New Words",
    "Map Work",
    "Map Skill",
    "Timeline",
    "Source",
    "Case Study",
    "Discuss",
    "Things to Do",
    "Higher Order Thinking Skills",
    "HOTS",
    "Values",
)

GK_COMPONENT_HINTS: tuple[str, ...] = COMMON_COMPONENT_HINTS + (
    "Did You Know",
    "Fact File",
    "Quiz",
    "Quick Quiz",
    "Brain Teaser",
    "Interesting Facts",
    "Know More",
    "Test Yourself",
)

# Semantic types when a known label matches; unknown → slug(label).
TYPE_ALIASES: dict[str, str] = {
    "warm up": "warm_up",
    "warm-up": "warm_up",
    "let's begin": "warm_up",
    "introduction": "introduction",
    "read and enjoy": "read_and_enjoy",
    "glossary": "glossary",
    "new words": "glossary",
    "comprehending ability": "comprehension",
    "speaking ability": "speaking",
    "grammar": "grammar",
    "vocabulary": "vocabulary",
    "pronunciation": "pronunciation",
    "creative ability": "creative",
    "listening ability": "listening",
    "writing ability": "writing",
    "reading ability": "reading",
    "life skills": "life_skills",
    "self assessment": "self_assessment",
    "self-assessment": "self_assessment",
    "assessment": "assessment",
    "the drive": "poem_drive",
    "the poem": "poem",
    "the gist": "poem_gist",
    "poetic ability": "poetic_ability",
    "activity": "activity",
    "activities": "activity",
    "exercise": "exercise",
    "exercises": "exercise",
    "practice": "practice",
    "example": "example",
    "examples": "example",
    "try these": "try_these",
    "try this": "try_these",
    "word problems": "word_problems",
    "mental maths": "mental_math",
    "mental math": "mental_math",
    "map work": "map_work",
    "map skill": "map_work",
    "quiz": "quiz",
    "test yourself": "assessment",
    "summary": "summary",
    "key points": "summary",
    "revision": "revision",
    "project": "project",
    "project work": "project",
}

_SUBJECT_ALIASES: dict[str, str] = {
    "english": "english",
    "eng": "english",
    "language": "english",
    "math": "math",
    "maths": "math",
    "mathematics": "math",
    "evs": "evs",
    "environmental studies": "evs",
    "environmental science": "evs",
    "science": "evs",
    "social": "social",
    "social science": "social",
    "social studies": "social",
    "sst": "social",
    "history": "social",
    "geography": "social",
    "civics": "social",
    "gk": "gk",
    "general knowledge": "gk",
    "general awareness": "gk",
}

_SUBJECT_CATALOGS: dict[str, tuple[str, ...]] = {
    "english": ENGLISH_COMPONENT_HINTS,
    "math": MATH_COMPONENT_HINTS,
    "evs": EVS_COMPONENT_HINTS,
    "social": SOCIAL_COMPONENT_HINTS,
    "gk": GK_COMPONENT_HINTS,
}


def normalize_subject(subject: Optional[str]) -> Optional[str]:
    if not subject:
        return None
    key = " ".join(subject.strip().lower().split())
    return _SUBJECT_ALIASES.get(key, key)


def catalog_for_subject(subject: Optional[str]) -> tuple[str, ...]:
    """Return hint catalog for a subject; unknown subjects get common + all known."""
    norm = normalize_subject(subject)
    if norm and norm in _SUBJECT_CATALOGS:
        return _SUBJECT_CATALOGS[norm]
    # Unknown / unspecified: union of common + all subject catalogs (deduped, stable)
    seen: set[str] = set()
    out: list[str] = []
    for catalog in (
        COMMON_COMPONENT_HINTS,
        ENGLISH_COMPONENT_HINTS,
        MATH_COMPONENT_HINTS,
        EVS_COMPONENT_HINTS,
        SOCIAL_COMPONENT_HINTS,
        GK_COMPONENT_HINTS,
    ):
        for label in catalog:
            low = label.lower()
            if low not in seen:
                seen.add(low)
                out.append(label)
    return tuple(out)


def merge_catalogs(*catalogs: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    out: list[str] = []
    for catalog in catalogs:
        for label in catalog:
            label = (label or "").strip()
            if not label:
                continue
            low = label.lower()
            if low not in seen:
                seen.add(low)
                out.append(label)
    # Longer labels first so regex alternation prefers "Comprehending Ability"
    # over a shorter accidental substring match if any.
    out.sort(key=lambda s: (-len(s), s.lower()))
    return tuple(out)


def resolve_component_catalog(
    *,
    subject: Optional[str] = None,
    explicit: Optional[list[str]] = None,
    discovered: Optional[list[str]] = None,
) -> tuple[str, ...]:
    """Build the effective catalog for structure detection."""
    if explicit:
        return merge_catalogs(explicit, discovered or [])
    return merge_catalogs(catalog_for_subject(subject), discovered or [])
