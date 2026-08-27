"""Narration must use full textbook component text, not 240-char teasers."""

from __future__ import annotations

from lib.educational_chapter.scripts import (
    _source_text_for_section,
    build_section_package,
    narration_covers_source,
)
from lib.educational_chapter.intent_planner import decompose_story_beats
from lib.educational_chapter.spoken_text import prepare_spoken_line, rewrite_for_tts


FULL_STORY = (
    "Read and Enjoy :\n"
    "It is common for every one of us to see some images in our dreams. "
    "When we wake up, all such images disappear. Then we feel “Oh! It’s a dream”.\n"
    "The word “Dream” gives us another meaning. That is ‘aim’ or ‘objective’ or "
    "sometimes ‘goal’.\n"
    "Once a teacher asked a boy, “what’s your dream”? The boy replied, "
    "“To serve my country, Sir.” So the word “Dream” refers to ‘aim’.\n"
    "We should strive to get our dream fulfilled."
)

LESSON = {
    "version": "1.0",
    "source": {"grade": "4", "subject": "English", "pdf_path": "x.pdf"},
    "lesson": {"id": "lesson_9", "title": "Dreams", "lesson_number": 9},
    "components": [
        {
            "id": "warm_up",
            "label": "Warm Up",
            "raw_text": "Warm Up\nHopes & Dreams\nI want to\nI will\nI hope\nI wish",
        },
        {"id": "read_and_enjoy", "label": "Read and Enjoy", "raw_text": FULL_STORY},
        {
            "id": "glossary",
            "label": "Glossary",
            "raw_text": "Glossary\nindicates : points\ncherished : formed and maintained",
        },
        {
            "id": "comprehension",
            "label": "Comprehending Ability",
            "raw_text": (
                "Comprehending Ability\n"
                "A. Answer the following\n"
                "1. What does the word “Dreams” indicate in the lesson?\n"
                "2. What are the steps recommended for the fulfillment of a dream?"
            ),
        },
    ],
}


def test_story_section_uses_full_raw_not_240_char_summary():
    section = {
        "id": "section-02",
        "title": "Story — Part 1: Opening",
        "source_components": ["read_and_enjoy"],
        "narrative_beat": "Opening",
        "content_summary": "Read and Enjoy : It is common for every one of us to see some images in our dreams. When we",
        "visual_strategies": ["STORY_ANIMATION"],
    }
    text = _source_text_for_section(section, LESSON)
    assert "To serve my country" in text
    assert "strive to get our dream fulfilled" in text
    assert len(text) > len(section["content_summary"])


def test_package_narration_keeps_comprehension_questions():
    pkg = build_section_package(
        textbook_lesson=LESSON,
        teaching_section={
            "id": "section-05",
            "title": "Comprehending Ability",
            "source_components": ["comprehension"],
            "content_summary": "Comprehending Ability A. Answer the following 1. What does the word",
            "visual_strategies": ["EDUCATIONAL_TEXT", "QUIZ"],
        },
    )
    narr = pkg["section_script"]["full_narration"]
    assert "steps recommended" in narr.lower()
    assert "What does the word" in narr


def test_read_and_enjoy_package_keeps_every_textbook_word():
    pkg = build_section_package(
        textbook_lesson=LESSON,
        teaching_section={
            "id": "section-01",
            "title": "Read and Enjoy",
            "source_components": ["read_and_enjoy"],
            "narrative_beat": "Full passage",
            "content_summary": "Read and Enjoy : It is common for every one of us",
            "visual_strategies": ["STORY_ANIMATION"],
        },
    )
    full = pkg["section_script"]["full_narration"]
    assert narration_covers_source(FULL_STORY, full)
    assert "To serve my country" in full
    assert pkg["section"]["no_target_duration"] is True


def test_story_tts_is_verbatim_textbook():
    line = 'The boy replied, "To serve my country, Sir."'
    rewritten = rewrite_for_tts(line, section_title="Read and Enjoy")
    assert rewritten["spoken"] == line
    prepared = prepare_spoken_line(line, section_title="Read and Enjoy", use_llm=True)
    assert prepared["spoken"] == line
    assert prepared["original"] == line


def test_decompose_story_beats_never_drops_a_long_clause():
    clause = (
        "By means of proper planning we have decided to start going on then the most "
        "recommendable thing is hard work and this is the only tool we have to hold."
    )
    assert len(clause) > 72
    beats = decompose_story_beats([clause], max_chars=72)
    joined = " ".join(beats)
    assert joined.split() == clause.split()
    assert all(len(b) <= 80 for b in beats)  # wrap, not silent truncate

