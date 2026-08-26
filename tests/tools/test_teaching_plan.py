"""Tests for Phase 2 teaching_plan planner."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from tools.analysis.teaching_plan import TeachingPlanTool
from tools.analysis.pdf_ingest import PdfIngest
from tools.base_tool import ToolStatus, ToolTier
from tools.tool_registry import ToolRegistry
from schemas.artifacts import validate_artifact
from lib.teaching_plan import split_long_passage

DEFAULT_REFERENCE_PDF = Path(
    r"c:\Users\user\Downloads\RPS - ENGLISH - CLASS 4 - VOLUME - 2 (2026) PRINTFILE-c.pdf"
)


def _reference_pdf() -> Path:
    env = os.environ.get("OPENMONTAGE_REFERENCE_PDF")
    return Path(env) if env else DEFAULT_REFERENCE_PDF


@pytest.fixture(scope="module")
def lesson_artifact_path(tmp_path_factory) -> Path:
    pdf = _reference_pdf()
    if not pdf.is_file():
        pytest.skip(f"Reference PDF not found: {pdf}")
    out_dir = tmp_path_factory.mktemp("phase2")
    lesson_path = out_dir / "lesson12.textbook_lesson.json"
    result = PdfIngest().execute(
        {
            "pdf_path": str(pdf),
            "grade": "4",
            "subject": "English",
            "lesson": "Lesson 12",
            "output_path": str(lesson_path),
        }
    )
    assert result.success, result.error
    return lesson_path


def test_contract_and_registry():
    tool = TeachingPlanTool()
    info = tool.get_info()
    assert info["name"] == "teaching_plan"
    assert info["tier"] == ToolTier.ANALYZE.value
    assert tool.get_status() == ToolStatus.AVAILABLE
    assert tool.estimate_cost({}) == 0.0
    registry = ToolRegistry()
    registry.discover()
    assert registry.get("teaching_plan") is not None


def test_rejects_target_duration(lesson_artifact_path, tmp_path):
    result = TeachingPlanTool().execute(
        {
            "textbook_lesson_path": str(lesson_artifact_path),
            "output_path": str(tmp_path / "plan.json"),
            "target_duration_minutes": 20,
        }
    )
    assert result.success is False
    assert "target_duration" in (result.error or "").lower()


def test_lesson_12_teaching_plan(lesson_artifact_path, tmp_path):
    out = tmp_path / "lesson12.teaching_plan.json"
    result = TeachingPlanTool().execute(
        {
            "textbook_lesson_path": str(lesson_artifact_path),
            "output_path": str(out),
        }
    )
    assert result.success, result.error
    plan = json.loads(out.read_text(encoding="utf-8"))
    validate_artifact("teaching_plan", plan)

    assert plan["lesson_title"]
    assert "secret tunnel" in plan["lesson_title"].lower()
    assert plan["grade"] == "4"
    assert plan["subject"] == "English"
    assert len(plan["learning_objectives"]) >= 3
    assert len(plan["sections"]) >= 5

    for obj in plan["learning_objectives"]:
        assert obj["source_components"]
        assert obj["category"] in {
            "knowledge",
            "comprehension",
            "application",
            "communication",
            "vocabulary",
            "grammar",
            "pronunciation",
            "critical_thinking",
            "life_skills",
        }

    lesson = json.loads(lesson_artifact_path.read_text(encoding="utf-8"))
    important = {
        c["id"]
        for c in lesson["components"]
        if c["id"]
        in {
            "warm_up",
            "read_and_enjoy",
            "glossary",
            "comprehension",
            "speaking",
            "grammar",
            "vocabulary",
            "self_assessment",
        }
    }
    represented = {cid for s in plan["sections"] for cid in s["source_components"]}
    missing = important - represented
    assert not missing, f"Important components missing from sections: {missing}"

    story_sections = [
        s
        for s in plan["sections"]
        if "story" in s["title"].lower() or "read and enjoy" in s["title"].lower()
    ]
    read = next(c for c in lesson["components"] if c["id"] == "read_and_enjoy")
    if len(read.get("raw_text") or "") >= 700:
        assert len(story_sections) >= 2

    for s in plan["sections"]:
        assert s["source_components"]
        assert s["visual_strategies"]
        assert (
            s["estimated_duration"]["min_seconds"]
            <= s["estimated_duration"]["max_seconds"]
        )

    est = plan["estimated_duration"]
    assert est["min_seconds"] > 0
    assert est["max_seconds"] >= est["min_seconds"]
    assert est["min_seconds"] <= est["midpoint_seconds"] <= est["max_seconds"]
    assert "target_duration_minutes" not in plan
    assert "target_duration_seconds" not in plan
    assert plan["metadata"].get("no_target_duration") is True


def test_split_long_passage_beats():
    text = (
        "Intro paragraph one.\n\n"
        "The Mysterious Discovery\n"
        "Ravi found a tunnel under the tile and called his friends.\n"
        "They crawled inside with flashlights.\n\n"
        "The Hidden Room\n"
        "At the end they found a rusty door and a diary.\n"
        "Maps covered the walls of the secret room.\n\n"
        "A Race Against Time\n"
        "Footsteps above made them hide and escape with the diary.\n"
    )
    text = text + (" More detail about the adventure." * 40)
    beats = split_long_passage(text)
    assert len(beats) >= 2


def test_missing_lesson_errors(tmp_path):
    result = TeachingPlanTool().execute(
        {"textbook_lesson_path": str(tmp_path / "missing.json")}
    )
    assert result.success is False
