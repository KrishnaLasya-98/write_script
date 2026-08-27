"""Step 7 — full chapter scene/shot planning (offline, no paid APIs)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from lib.educational_chapter.chapter_runner import plan_chapter_scenes
from lib.educational_chapter.storyboard import (
    MAX_CHAPTERS,
    build_book_storyboard,
    build_chapter_storyboard,
    resolve_chapter_jobs,
    shot_fingerprint,
)
from lib.educational_chapter.storyboard_qa import run_storyboard_qa
from tools.analysis.generate_chapter_storyboard import GenerateChapterStoryboard
from tools.tool_registry import ToolRegistry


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

MINI_LESSON_B = {
    "version": "1.0",
    "source": {"grade": "4", "subject": "English", "pdf_path": "y.pdf"},
    "lesson": {"id": "lesson-13", "title": "The School Garden"},
    "components": [
        {
            "id": "read_and_enjoy",
            "raw_text": "Priya planted marigold seeds. The class watered them every morning.",
            "pages": [52],
        }
    ],
}

MINI_PLAN_B = {
    "version": "1.0",
    "lesson_title": "The School Garden",
    "sections": [
        {
            "id": "section-01",
            "title": "Story — Planting",
            "source_components": ["read_and_enjoy"],
            "content_summary": (
                "Priya planted marigold seeds. The class watered them every morning."
            ),
            "narrative_beat": "Opening",
            "visual_strategies": ["STORY_ANIMATION"],
            "source_pages": [52],
        }
    ],
}


def test_registry_discovers_storyboard_tool():
    registry = ToolRegistry()
    registry.discover()
    assert registry.get("generate_chapter_storyboard") is not None


def test_single_chapter_storyboard_has_required_shot_fields():
    board = build_chapter_storyboard(
        textbook_lesson=MINI_LESSON,
        teaching_plan=MINI_PLAN,
    )
    assert board["kind"] == "educational_chapter_storyboard"
    assert board["paid_generation"] is False
    assert board["no_target_duration"] is True
    assert board["totals"]["section_count"] == 2
    assert board["totals"]["shot_count"] >= 2
    assert "storybook" in (board.get("style") or {}).get("image_style", "").lower() or (
        "cinematic" in (board.get("style") or {}).get("image_style", "").lower()
    )

    for shot in board["shots"]:
        assert shot["shot_id"]
        assert shot["fingerprint"] == shot_fingerprint(shot)
        assert shot["timing"]["no_target_duration"] is True
        assert shot["timing"]["audio_led"] is True
        assert "target_duration" not in shot["timing"]
        assert (shot.get("narration") or {}).get("text")
        assert (shot.get("visual") or {}).get("image_prompt")
        assert (shot.get("visual") or {}).get("video_prompt")
        assert shot.get("camera")
        assert shot.get("image_prompt_intent") or (shot.get("visual") or {}).get("description")
        assert shot.get("wan_motion_intent")
        assert (shot.get("location") or {}).get("id")
        assert (shot.get("source_mapping") or {}).get("section_id")
        edu = (shot.get("educational_overlays") or {}).get("animation_plan") or {}
        assert edu.get("generativeMediaRendersText") is False
        assert edu.get("learnerTextRenderer") == "remotion_deterministic"
        # No narration dump into image prompts
        narr = (shot.get("narration") or {}).get("text") or ""
        img = ((shot.get("visual") or {}).get("image_prompt") or "").lower()
        if len(narr.split()) >= 8:
            phrase = " ".join(narr.split()[:8]).lower()
            assert phrase not in img


def test_storyboard_qa_passes_for_mini_lesson():
    board = build_chapter_storyboard(
        textbook_lesson=MINI_LESSON,
        teaching_plan=MINI_PLAN,
    )
    qa = run_storyboard_qa(board, teaching_plan=MINI_PLAN, textbook_lesson=MINI_LESSON)
    assert qa["paid_api_called"] is False
    assert qa["status"] in {"approved", "requires_revision"}
    assert qa["blocking"] is False, qa.get("errors")


def test_plan_chapter_scenes_writes_consumable_json(tmp_path):
    lesson = tmp_path / "lesson.json"
    plan = tmp_path / "plan.json"
    lesson.write_text(json.dumps(MINI_LESSON), encoding="utf-8")
    plan.write_text(json.dumps(MINI_PLAN), encoding="utf-8")
    proj = tmp_path / "proj"

    report = plan_chapter_scenes(
        textbook_lesson_path=lesson,
        teaching_plan_path=plan,
        project_dir=proj,
    )
    assert report["paid_api_called"] is False
    assert report["stage"] == "scene_plan"
    assert report["success"] is True, report.get("qa")

    sb = proj / "meta" / "chapter_storyboard.json"
    assert sb.is_file()
    board = json.loads(sb.read_text(encoding="utf-8"))
    assert board["totals"]["shot_count"] >= 2

    pkg = proj / "sections" / "section-02" / "meta" / "section_package.json"
    assert pkg.is_file()
    package = json.loads(pkg.read_text(encoding="utf-8"))
    assert package["shot_plan"]
    assert package["style"]["learner_text_renderer"] == "remotion_deterministic"

    assert (proj / "artifacts" / "scene_plan.json").is_file()
    assert (proj / "artifacts" / "script.json").is_file()
    assert (proj / "artifacts" / "character_bible.json").is_file()
    assert (proj / "meta" / "chapter_storyboard.md").is_file()


def test_tool_rejects_target_duration(tmp_path):
    tool = GenerateChapterStoryboard()
    lesson = tmp_path / "lesson.json"
    plan = tmp_path / "plan.json"
    lesson.write_text(json.dumps(MINI_LESSON), encoding="utf-8")
    plan.write_text(json.dumps(MINI_PLAN), encoding="utf-8")
    result = tool.execute(
        {
            "project_dir": str(tmp_path / "out"),
            "textbook_lesson_path": str(lesson),
            "teaching_plan_path": str(plan),
            "target_duration": 60,
        }
    )
    assert result.success is False
    assert "target_duration" in (result.error or "")


def test_tool_single_chapter_offline(tmp_path):
    tool = GenerateChapterStoryboard()
    lesson = tmp_path / "lesson.json"
    plan = tmp_path / "plan.json"
    lesson.write_text(json.dumps(MINI_LESSON), encoding="utf-8")
    plan.write_text(json.dumps(MINI_PLAN), encoding="utf-8")
    result = tool.execute(
        {
            "project_dir": str(tmp_path / "out"),
            "textbook_lesson_path": str(lesson),
            "teaching_plan_path": str(plan),
        }
    )
    assert result.success is True, result.error
    assert result.data["paid_api_called"] is False
    assert (tmp_path / "out" / "meta" / "chapter_storyboard.json").is_file()


def test_multi_chapter_book_manifest(tmp_path):
    a_lesson = tmp_path / "a_lesson.json"
    a_plan = tmp_path / "a_plan.json"
    b_lesson = tmp_path / "b_lesson.json"
    b_plan = tmp_path / "b_plan.json"
    a_lesson.write_text(json.dumps(MINI_LESSON), encoding="utf-8")
    a_plan.write_text(json.dumps(MINI_PLAN), encoding="utf-8")
    b_lesson.write_text(json.dumps(MINI_LESSON_B), encoding="utf-8")
    b_plan.write_text(json.dumps(MINI_PLAN_B), encoding="utf-8")

    manifest = {
        "version": "1.0",
        "title": "Grade 4 English — Sample Book",
        "chapters": [
            {
                "id": "lesson-12",
                "textbook_lesson_path": str(a_lesson),
                "teaching_plan_path": str(a_plan),
            },
            {
                "id": "lesson-13",
                "textbook_lesson_path": str(b_lesson),
                "teaching_plan_path": str(b_plan),
            },
        ],
    }
    man_path = tmp_path / "book_manifest.json"
    man_path.write_text(json.dumps(manifest), encoding="utf-8")

    jobs = resolve_chapter_jobs(book_manifest_path=man_path, base_dir=tmp_path)
    assert len(jobs) == 2
    assert jobs[0]["chapter_id"] == "lesson-12"
    assert jobs[1]["chapter_id"] == "lesson-13"

    book = build_book_storyboard(jobs=jobs)
    assert book["kind"] == "educational_book_storyboard"
    assert book["chapter_count"] == 2
    assert book["paid_generation"] is False
    assert book["totals"]["shot_count"] >= 3

    qa = run_storyboard_qa(book)
    assert qa["blocking"] is False, qa.get("errors")

    tool = GenerateChapterStoryboard()
    result = tool.execute(
        {
            "project_dir": str(tmp_path / "book_proj"),
            "book_manifest_path": str(man_path),
        }
    )
    assert result.success is True, result.error
    assert (tmp_path / "book_proj" / "meta" / "book_storyboard.json").is_file()
    assert result.data["paid_api_called"] is False


def test_book_manifest_rejects_more_than_max_chapters(tmp_path):
    chapters = []
    for i in range(MAX_CHAPTERS + 1):
        lesson = tmp_path / f"l{i}.json"
        plan = tmp_path / f"p{i}.json"
        lesson.write_text(json.dumps(MINI_LESSON_B), encoding="utf-8")
        plan.write_text(json.dumps(MINI_PLAN_B), encoding="utf-8")
        chapters.append(
            {
                "id": f"ch-{i:02d}",
                "textbook_lesson_path": str(lesson),
                "teaching_plan_path": str(plan),
            }
        )
    man = tmp_path / "too_many.json"
    man.write_text(
        json.dumps({"version": "1.0", "title": "Too many", "chapters": chapters}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match=str(MAX_CHAPTERS)):
        resolve_chapter_jobs(book_manifest_path=man, base_dir=tmp_path)


def test_shot_ids_deterministic_across_rebuilds():
    a = build_chapter_storyboard(textbook_lesson=MINI_LESSON, teaching_plan=MINI_PLAN)
    b = build_chapter_storyboard(textbook_lesson=MINI_LESSON, teaching_plan=MINI_PLAN)
    assert [s["shot_id"] for s in a["shots"]] == [s["shot_id"] for s in b["shots"]]
    assert [s["fingerprint"] for s in a["shots"]] == [s["fingerprint"] for s in b["shots"]]
