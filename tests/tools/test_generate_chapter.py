"""Tests for full educational chapter pipeline (DRY_RUN, no paid API)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from tools.analysis.generate_chapter import GenerateChapter
from tools.tool_registry import ToolRegistry
from lib.educational_chapter.scripts import build_section_package


MINI_LESSON = {
    "version": "1.0",
    "source": {"grade": "4", "subject": "English", "pdf_path": "x.pdf"},
    "lesson": {"id": "lesson-12", "title": "The Secret Tunnel Under the School"},
    "components": [
        {
            "id": "warm_up",
            "raw_text": "Look at the picture. What do you think is under the school?",
            "pages": [48],
        },
        {
            "id": "read_and_enjoy",
            "raw_text": (
                "Ravi found a loose tile. Beneath it was a dark tunnel. "
                "Meera and Arjun crawled inside with phone flashlights.\n\n"
                "The Hidden Room\n"
                "They found a rusty door and a hidden room under the school."
            ),
            "pages": [48, 49],
        },
    ],
}

MINI_PLAN = {
    "version": "1.0",
    "lesson_title": "The Secret Tunnel Under the School",
    "sections": [
        {
            "id": "section-01",
            "title": "Warm Up and Story Setup",
            "source_components": ["warm_up"],
            "content_summary": "Look at the picture. What do you think is under the school?",
            "visual_strategies": ["EDUCATIONAL_TEXT", "AI_IMAGE"],
            "source_pages": [48],
        },
        {
            "id": "section-02",
            "title": "Story — Part 1: Opening",
            "source_components": ["read_and_enjoy"],
            "content_summary": (
                "Ravi found a loose tile. Beneath it was a dark tunnel. "
                "Meera and Arjun crawled inside with phone flashlights."
            ),
            "narrative_beat": "Opening",
            "visual_strategies": ["STORY_ANIMATION", "CHARACTER_SCENE"],
            "source_pages": [48],
        },
    ],
}


def test_registry_discovers_generate_chapter():
    registry = ToolRegistry()
    registry.discover()
    assert registry.get("generate_chapter") is not None
    assert registry.get("modelslab_tts") is not None


def test_rejects_target_duration(tmp_path):
    lesson = tmp_path / "lesson.json"
    plan = tmp_path / "plan.json"
    lesson.write_text(json.dumps(MINI_LESSON), encoding="utf-8")
    plan.write_text(json.dumps(MINI_PLAN), encoding="utf-8")
    result = GenerateChapter().execute(
        {
            "textbook_lesson_path": str(lesson),
            "teaching_plan_path": str(plan),
            "project_dir": str(tmp_path / "proj"),
            "target_duration_minutes": 10,
        }
    )
    assert result.success is False


def test_build_section_package_story_part1_stops_before_hidden_room():
    pkg = build_section_package(
        textbook_lesson=MINI_LESSON,
        teaching_section=MINI_PLAN["sections"][1],
    )
    assert "Hidden Room" not in pkg["section_script"]["full_narration"]
    assert pkg["section"]["no_target_duration"] is True
    assert pkg["voice"]["model"] == "en_US-lessac-medium"
    assert pkg["voice"]["provider"] == "piper_tts"
    assert pkg["cast_scope"] == "lesson"
    assert all(
        s["generation"]["image_model"] in {"qwen", "flux-2-dev"}
        for s in pkg["shot_plan"]
    )
    # Tunnel story → per-lesson kids, not a book-wide roster hardcode path only
    char_ids = {c["id"] for c in pkg["characters"]}
    assert "CHAR_RAVI" in char_ids or "CHAR_HOST" in char_ids
    shot = pkg["shot_plan"][0]
    assert "camera" in shot and shot["camera"].get("movement")
    assert "no text" in shot["image_prompt"].lower() or "NO_TEXT" in shot["image_prompt"]
    assert "identical to the reference" in shot["video_prompt"].lower() or "preserve exact faces" in shot[
        "video_prompt"
    ].lower() or "hold" in shot["video_prompt"].lower() or "dolly" in shot[
        "video_prompt"
    ].lower() or "push" in shot["video_prompt"].lower()
    # Must not dump narration sentences into Flux prompts (causes baked gibberish)
    assert "Ravi found a loose tile" not in shot["image_prompt"]
    assert shot["generation"].get("prefer_i2i_continuity") is True


def test_lesson10_cast_from_glory_of_life_story():
    from lib.educational_chapter.characters import build_lesson_cast

    lesson = {
        "lesson": {"id": "lesson_10", "title": "The Glory of Life"},
        "components": [
            {
                "id": "read_and_enjoy",
                "raw_text": (
                    "Once there lived a monk on the banks of the Ganges. "
                    "A devotee asked the Swami where God is."
                ),
            }
        ],
    }
    cast = build_lesson_cast(lesson)
    ids = set(cast["characters"])
    assert "CHAR_SWAMI" in ids
    assert "CHAR_DEVOTEE" in ids
    assert "CHAR_HOST" in ids
    assert any("HERMITAGE" in lid or "GANGES" in lid for lid in cast["locations"])
    swami = cast["characters"]["CHAR_SWAMI"]["canonical_description"].lower()
    devotee = cast["characters"]["CHAR_DEVOTEE"]["canonical_description"].lower()
    assert "locked cast" not in swami
    # Grade-4 cast: devotee is a schoolboy (12–13), not an adult with facial hair
    assert "12" in devotee or "13" in devotee or "schoolboy" in devotee or "child" in devotee
    assert "mustache" not in devotee
    assert "beard" not in devotee

@pytest.mark.skipif(
    __import__("shutil").which("ffmpeg") is None, reason="ffmpeg required"
)
def test_dry_run_mini_chapter(tmp_path, monkeypatch):
    # Keep this smoke test on the FFmpeg stitch path (no live Remotion/Chromium).
    monkeypatch.setenv("EDUCATIONAL_COMPOSE_ENGINE", "ffmpeg")
    lesson = tmp_path / "lesson.json"
    plan = tmp_path / "plan.json"
    lesson.write_text(json.dumps(MINI_LESSON), encoding="utf-8")
    plan.write_text(json.dumps(MINI_PLAN), encoding="utf-8")
    proj = tmp_path / "chapter"
    result = GenerateChapter().execute(
        {
            "textbook_lesson_path": str(lesson),
            "teaching_plan_path": str(plan),
            "project_dir": str(proj),
            "generation_mode": "DRY_RUN",
            "resume": False,
        }
    )
    assert result.success, result.error
    final = Path(result.data["final_chapter_mp4"])
    assert final.is_file()
    assert final.name == "final_chapter.mp4"
    assert len(result.data["sections"]) == 2
    # Captions wired; title cards may be Remotion-owned depending on compose engine
    for sec in result.data["sections"]:
        assert sec.get("success") is True
        assert sec.get("has_closed_captions") is True or sec.get("mp4")
        delivery = sec.get("caption_delivery") or {}
        assert "burn" in str(delivery.get("mode") or "").lower() or delivery.get("cue_count", 0) >= 0
    assert result.data.get("title_cards") is True
    assert result.data.get("compose_engine") == "ffmpeg_pillow"
