"""Step 8 — storyboard consumption, naming, selective retry, production report."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from lib.educational_chapter.chapter_runner import plan_chapter_scenes
from lib.educational_chapter.production import (
    apply_storyboard_to_packages,
    deterministic_chapter_filename,
    failed_shots_from_reports,
    load_section_packages_from_disk,
    prepare_packages_for_generation,
    storyboard_inputs_hash,
    write_production_report,
)
from lib.educational_chapter.shot_retry import allow_asset_qa_model_fallback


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
                "Meera and Arjun crawled inside with phone flashlights."
            ),
            "pages": [48],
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


def test_deterministic_chapter_filename():
    name = deterministic_chapter_filename(
        grade="4",
        chapter_index=0,
        lesson_title="The Secret Tunnel Under the School",
    )
    assert name == "Class_4_Chapter_01_The_Secret_Tunnel_Under_the_School.mp4"


def test_prepare_packages_consumes_storyboard(tmp_path):
    lesson = tmp_path / "lesson.json"
    plan = tmp_path / "plan.json"
    lesson.write_text(json.dumps(MINI_LESSON), encoding="utf-8")
    plan.write_text(json.dumps(MINI_PLAN), encoding="utf-8")
    proj = tmp_path / "proj"

    plan_chapter_scenes(
        textbook_lesson_path=lesson,
        teaching_plan_path=plan,
        project_dir=proj,
    )
    textbook = json.loads(lesson.read_text(encoding="utf-8"))
    teaching = json.loads(plan.read_text(encoding="utf-8"))

    prep = prepare_packages_for_generation(
        project_dir=proj,
        textbook=textbook,
        plan=teaching,
        plan_sections=list(teaching["sections"]),
        generation_mode="DRY_RUN",
    )
    assert prep["source"] == "storyboard"
    assert prep["storyboard_hash"]
    assert prep["packages"]
    # Storyboard fingerprints stamped onto shots
    stamped = 0
    for pkg in prep["packages"]:
        assert pkg.get("storyboard", {}).get("source_of_truth") is True
        for shot in pkg.get("shot_plan") or []:
            if shot.get("storyboard_fingerprint"):
                stamped += 1
    assert stamped >= 1


def test_live_requires_storyboard(tmp_path, monkeypatch):
    monkeypatch.setenv("EDUCATIONAL_REQUIRE_STORYBOARD", "1")
    textbook = MINI_LESSON
    plan = MINI_PLAN
    with pytest.raises(ValueError, match="chapter_storyboard"):
        prepare_packages_for_generation(
            project_dir=tmp_path / "empty",
            textbook=textbook,
            plan=plan,
            plan_sections=list(plan["sections"]),
            generation_mode="LIVE",
        )


def test_apply_storyboard_overlays_prompts():
    packages = [
        {
            "section": {"id": "section-01"},
            "shot_plan": [
                {
                    "shot_id": "section-01__shot_01",
                    "image_prompt": "OLD",
                    "video_prompt": "OLD_V",
                }
            ],
        }
    ]
    board = {
        "chapter_id": "lesson-12",
        "version": "1.1",
        "shots": [
            {
                "shot_id": "section-01__shot_01",
                "fingerprint": "abc123",
                "visual": {
                    "image_prompt": "NEW_FROM_STORYBOARD",
                    "video_prompt": "NEW_VIDEO",
                },
                "image_prompt_intent": "peek into tunnel",
                "wan_motion_intent": "i2v_character_action",
                "camera": {"movement": "slow_push"},
            }
        ],
    }
    out = apply_storyboard_to_packages(packages, board)
    shot = out[0]["shot_plan"][0]
    assert shot["image_prompt"] == "NEW_FROM_STORYBOARD"
    assert shot["video_prompt"] == "NEW_VIDEO"
    assert shot["storyboard_fingerprint"] == "abc123"
    assert shot["animation_intent"] == "i2v_character_action"


def test_failed_shots_from_reports():
    reports = [
        {
            "section_id": "section-02",
            "shots_detail": [
                {"shot_id": "section-02__shot_01", "success": True},
                {"shot_id": "section-02__shot_02", "success": False},
            ],
        }
    ]
    failed = failed_shots_from_reports(reports)
    assert {"section_id": "section-02", "shot_id": "section-02__shot_02"} in failed


def test_model_fallback_is_explicit(monkeypatch):
    monkeypatch.delenv("EDUCATIONAL_ASSET_QA_ALLOW_MODEL_FALLBACK", raising=False)
    assert allow_asset_qa_model_fallback() is False
    monkeypatch.setenv("EDUCATIONAL_ASSET_QA_ALLOW_MODEL_FALLBACK", "1")
    assert allow_asset_qa_model_fallback() is True


def test_production_report_written(tmp_path):
    report = {
        "lesson_title": "Tunnel",
        "generation_mode": "DRY_RUN",
        "success": True,
        "final_chapter_mp4": str(tmp_path / "final.mp4"),
        "deliverable_filename": "Class_4_Chapter_01_Tunnel.mp4",
        "api_calls": 0,
        "cost_usd": 0.0,
        "sections": [{"section_id": "section-01", "success": True}],
        "storyboard_source": {"chapter_id": "lesson-12"},
        "retry_history": [],
    }
    path = write_production_report(tmp_path, report)
    assert path.is_file()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["kind"] == "educational_chapter_production_report"
    assert data["audio_led"] is True
    assert data["single_pass_resize"] is True
    assert data["learner_text_renderer"] == "remotion_deterministic"


def test_storyboard_hash_stable():
    board = {
        "chapter_id": "x",
        "version": "1.1",
        "shots": [
            {"shot_id": "a", "fingerprint": "f1"},
            {"shot_id": "b", "fingerprint": "f2"},
        ],
    }
    assert storyboard_inputs_hash(board) == storyboard_inputs_hash(board)


def test_dry_run_with_storyboard_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setenv("EDUCATIONAL_COMPOSE_ENGINE", "ffmpeg")
    monkeypatch.setenv("EDUCATIONAL_CHAPTER_QA_MAX_RETRIES", "0")
    lesson = tmp_path / "lesson.json"
    plan = tmp_path / "plan.json"
    lesson.write_text(json.dumps(MINI_LESSON), encoding="utf-8")
    plan.write_text(json.dumps(MINI_PLAN), encoding="utf-8")
    proj = tmp_path / "chapter"

    # Step 7 first
    plan_report = plan_chapter_scenes(
        textbook_lesson_path=lesson,
        teaching_plan_path=plan,
        project_dir=proj,
    )
    assert plan_report["success"] is True

    from tools.analysis.generate_chapter import GenerateChapter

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
    data = result.data
    assert data.get("storyboard_source", {}).get("source") == "storyboard"
    assert data.get("deliverable_filename", "").startswith("Class_4_Chapter_01_")
    assert Path(data["final_chapter_mp4"]).is_file()
    assert (proj / "meta" / "production_report.json").is_file()
    named = data.get("named_chapter_mp4")
    if named:
        assert Path(named).is_file()


def test_multi_chapter_book_dry_run(tmp_path, monkeypatch):
    monkeypatch.setenv("EDUCATIONAL_COMPOSE_ENGINE", "ffmpeg")
    monkeypatch.setenv("EDUCATIONAL_CHAPTER_QA_MAX_RETRIES", "0")

    lesson_a = tmp_path / "a_lesson.json"
    plan_a = tmp_path / "a_plan.json"
    lesson_b = tmp_path / "b_lesson.json"
    plan_b = tmp_path / "b_plan.json"
    lesson_a.write_text(json.dumps(MINI_LESSON), encoding="utf-8")
    plan_a.write_text(json.dumps(MINI_PLAN), encoding="utf-8")
    lesson_b_data = {
        **MINI_LESSON,
        "lesson": {"id": "lesson-13", "title": "The School Garden"},
    }
    plan_b_data = {
        **MINI_PLAN,
        "lesson_title": "The School Garden",
        "sections": [MINI_PLAN["sections"][1]],
    }
    lesson_b.write_text(json.dumps(lesson_b_data), encoding="utf-8")
    plan_b.write_text(json.dumps(plan_b_data), encoding="utf-8")

    manifest = {
        "version": "1.0",
        "title": "Grade 4 Book",
        "chapters": [
            {
                "id": "lesson-12",
                "textbook_lesson_path": str(lesson_a),
                "teaching_plan_path": str(plan_a),
            },
            {
                "id": "lesson-13",
                "textbook_lesson_path": str(lesson_b),
                "teaching_plan_path": str(plan_b),
            },
        ],
    }
    man = tmp_path / "book.json"
    man.write_text(json.dumps(manifest), encoding="utf-8")

    from tools.analysis.generate_chapter import GenerateChapter

    result = GenerateChapter().execute(
        {
            "book_manifest_path": str(man),
            "project_dir": str(tmp_path / "book_out"),
            "generation_mode": "DRY_RUN",
        }
    )
    assert result.success, result.error
    assert result.data["chapter_count"] == 2
    assert (tmp_path / "book_out" / "meta" / "book_production_report.json").is_file()


def test_selective_retry_invokes_retry_shot(tmp_path):
    from lib.educational_chapter.production import selective_retry_and_recompose

    with patch(
        "lib.educational_chapter.shot_retry.retry_shot",
        return_value={"success": True},
    ) as mock_retry, patch(
        "lib.educational_chapter.remotion_compose.compose_final_chapter",
        return_value={"compose_engine": "ffmpeg"},
    ):
        out = selective_retry_and_recompose(
            project_dir=tmp_path,
            failed_shots=[{"section_id": "section-01", "shot_id": "section-01__shot_01"}],
            generation_mode="DRY_RUN",
            section_mp4s=[],
            stitch_fn=MagicMock(),
            final_path=tmp_path / "final.mp4",
        )
    assert mock_retry.called
    assert out["retries"][0]["success"] is True
