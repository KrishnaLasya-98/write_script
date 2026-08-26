"""Tests for Phase 3 Story Part 1 vertical slice (planning only; no API)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from tools.analysis.educational_section_slice import EducationalSectionSlice
from tools.base_tool import ToolStatus, ToolTier
from tools.tool_registry import ToolRegistry
from lib.educational_slice.story_part1 import (
    build_story_part1_package,
    extract_story_part1_text,
)


STORY_PART1_FIXTURE = {
    "version": "1.0",
    "source": {
        "grade": "4",
        "subject": "English",
        "pdf_path": "fixture.pdf",
    },
    "lesson": {
        "id": "lesson-12",
        "title": "The Secret Tunnel Under the School",
    },
    "components": [
        {
            "id": "read_and_enjoy",
            "pages": [48, 49],
            "source": {"pdf_path": "fixture.pdf"},
            "raw_text": (
                "Ravi and his friends never expected that an ordinary school day "
                "would turn into the most exciting adventure of their lives. "
                "It all started when their football rolled into the old storeroom "
                "behind the library.\n\n"
                "The Mysterious Discovery\n"
                "As Ravi bent down to pick up the ball, he noticed a loose tile "
                "on the floor. Curious, he pushed it aside and gasped. Beneath it "
                "was a dark, narrow tunnel leading underground.\n\n"
                "Excited and a little nervous, Ravi called his best friends, "
                "Meera and Arjun. “Should we go inside?” Meera whispered. "
                "With their phone flashlights on, the three friends crawled "
                "into the tunnel.\n\n"
                "The walls were damp, and the air smelled of old books and earth. "
                "Further ahead they found strange markings—ancient symbols and "
                "drawings of their school. “This tunnel must have been built a "
                "long time ago,” Arjun said, tracing the markings. Suddenly, "
                "they heard a noise. Was someone else down here?\n\n"
                "The Hidden Room\n"
                "They crawled further and found a hidden room under the school."
            ),
        }
    ],
}


@pytest.fixture
def lesson_path(tmp_path: Path) -> Path:
    path = tmp_path / "lesson12.textbook_lesson.json"
    path.write_text(json.dumps(STORY_PART1_FIXTURE), encoding="utf-8")
    return path


def test_contract_and_registry():
    tool = EducationalSectionSlice()
    info = tool.get_info()
    assert info["name"] == "educational_section_slice"
    assert info["tier"] == ToolTier.GENERATE.value
    assert tool.get_status() == ToolStatus.AVAILABLE
    registry = ToolRegistry()
    registry.discover()
    assert registry.get("educational_section_slice") is not None


def test_rejects_target_duration(lesson_path, tmp_path):
    result = EducationalSectionSlice().execute(
        {
            "textbook_lesson_path": str(lesson_path),
            "project_dir": str(tmp_path / "proj"),
            "target_duration_seconds": 60,
        }
    )
    assert result.success is False
    assert "target_duration" in (result.error or "").lower()


def test_extract_stops_before_hidden_room():
    src = extract_story_part1_text(STORY_PART1_FIXTURE)
    assert "The Hidden Room" not in src["part1_text"]
    assert "loose tile" in src["part1_text"]
    assert src["part1_end_before"] == "The Hidden Room"


def test_package_has_beats_characters_shots_no_target_duration(lesson_path):
    lesson = json.loads(lesson_path.read_text(encoding="utf-8"))
    package = build_story_part1_package(lesson)
    assert package["slice"]["no_target_duration"] is True
    assert "target_duration_seconds" not in package
    assert len(package["narration_beats"]) >= 3
    assert len(package["shot_plan"]) == len(package["narration_beats"])
    char_ids = {c["id"] for c in package["characters"]}
    assert {"CHAR_RAVI", "CHAR_MEERA", "CHAR_ARJUN"} <= char_ids
    loc_ids = {loc["id"] for loc in package["locations"]}
    assert "LOC_SECRET_TUNNEL" in loc_ids
    for shot in package["shot_plan"]:
        assert shot["generation"]["image_model"] == "flux-2-dev"
        assert shot["generation"]["video_model"] == "ltx-2.3"
        assert "CHAR_RAVI" in shot["image_prompt"] or "Ravi" in shot["image_prompt"]
    assert package["voice"]["provider"] == "dashscope_tts"
    assert package["voice"]["locked"] is True


def test_planning_only_writes_artifacts_without_api(lesson_path, tmp_path):
    project = tmp_path / "lesson12_story_part1"
    result = EducationalSectionSlice().execute(
        {
            "textbook_lesson_path": str(lesson_path),
            "project_dir": str(project),
            "generate_media": False,
        }
    )
    assert result.success, result.error
    package_path = Path(result.data["package_path"])
    assert package_path.is_file()
    package = json.loads(package_path.read_text(encoding="utf-8"))
    assert package["section_script"]["full_narration"]
    assert result.data.get("final_mp4") is None
    assert "Planning artifacts only" in (result.data.get("note") or "")
    # No media dirs needed to be populated for planning
    assert not list((project / "assets" / "images").glob("*"))
