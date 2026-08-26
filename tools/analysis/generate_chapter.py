"""Generate one complete educational chapter video from textbook + teaching plan.

User-facing deliverable: final_chapter.mp4 only.
Internal sections are intermediate assets (not separate products).
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from tools.base_tool import (
    BaseTool,
    Determinism,
    ExecutionMode,
    ResourceProfile,
    ToolResult,
    ToolStability,
    ToolStatus,
    ToolTier,
)


class GenerateChapter(BaseTool):
    name = "generate_chapter"
    version = "0.1.0"
    tier = ToolTier.GENERATE
    capability = "analysis"
    provider = "local"
    stability = ToolStability.EXPERIMENTAL
    execution_mode = ExecutionMode.SYNC
    determinism = Determinism.STOCHASTIC

    dependencies = ["cmd:ffmpeg"]
    install_instructions = (
        "Install ffmpeg. For LIVE mode set MODELSLAB_API_KEY "
        "(Flux 2 Dev, LTX 2.3, qwen-tts)."
    )
    capabilities = [
        "full_chapter_video",
        "audio_led_timeline",
        "closed_captions",
        "dry_run",
        "live_modelslab",
    ]

    input_schema = {
        "type": "object",
        "required": ["textbook_lesson_path", "teaching_plan_path", "project_dir"],
        "properties": {
            "textbook_lesson_path": {"type": "string"},
            "teaching_plan_path": {"type": "string"},
            "project_dir": {"type": "string"},
            "generation_mode": {
                "type": "string",
                "enum": ["DRY_RUN", "LIVE"],
                "default": "DRY_RUN",
            },
            "resume": {"type": "boolean", "default": True},
            "section_ids": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Optional subset for debugging; omit for full chapter.",
            },
        },
    }

    resource_profile = ResourceProfile(
        cpu_cores=2, ram_mb=2048, disk_mb=5000, network_required=True
    )
    side_effects = ["writes section assets and renders/final_chapter.mp4"]
    user_visible_verification = [
        "Play renders/final_chapter.mp4 — one complete chapter with captions",
    ]

    def get_status(self) -> ToolStatus:
        return ToolStatus.AVAILABLE

    def estimate_cost(self, inputs: dict[str, Any]) -> float:
        return 0.0

    def execute(self, inputs: dict[str, Any]) -> ToolResult:
        from lib.educational_chapter.chapter_runner import run_chapter

        for banned in ("target_duration_seconds", "target_duration_minutes", "target_duration"):
            if banned in inputs:
                return ToolResult(
                    success=False,
                    error=f"{banned} is not accepted; duration emerges from content",
                )

        lesson = Path(inputs["textbook_lesson_path"])
        plan = Path(inputs["teaching_plan_path"])
        if not lesson.is_file():
            return ToolResult(success=False, error=f"Missing textbook_lesson: {lesson}")
        if not plan.is_file():
            return ToolResult(success=False, error=f"Missing teaching_plan: {plan}")

        started = time.time()
        report = run_chapter(
            textbook_lesson_path=lesson,
            teaching_plan_path=plan,
            project_dir=Path(inputs["project_dir"]),
            generation_mode=str(inputs.get("generation_mode") or "DRY_RUN"),
            resume=bool(inputs.get("resume", True)),
            section_ids=inputs.get("section_ids"),
        )
        ok = bool(report.get("success"))
        return ToolResult(
            success=ok,
            data=report,
            artifacts=[
                p
                for p in [
                    report.get("final_chapter_mp4"),
                    str(Path(inputs["project_dir"]) / "meta" / "chapter_report.json"),
                ]
                if p
            ],
            error="; ".join(report.get("blockers") or []) or None,
            duration_seconds=round(time.time() - started, 2),
        )
