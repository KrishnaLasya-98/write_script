"""Phase 3 vertical slice tool: Story Part 1 only."""

from __future__ import annotations

import json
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


class EducationalSectionSlice(BaseTool):
    name = "educational_section_slice"
    version = "0.1.0"
    tier = ToolTier.GENERATE
    capability = "analysis"
    provider = "local"
    stability = ToolStability.EXPERIMENTAL
    execution_mode = ExecutionMode.SYNC
    determinism = Determinism.STOCHASTIC

    dependencies = ["env:MODELSLAB_API_KEY", "env:DASHSCOPE_API_KEY", "cmd:ffmpeg"]
    install_instructions = (
        "Set MODELSLAB_API_KEY and DASHSCOPE_API_KEY in .env. Install ffmpeg."
    )
    capabilities = [
        "story_part1_script",
        "flux_story_images",
        "ltx_image_to_video",
        "qwen_tts",
        "audio_led_rough_cut",
    ]

    input_schema = {
        "type": "object",
        "required": ["textbook_lesson_path", "project_dir"],
        "properties": {
            "textbook_lesson_path": {"type": "string"},
            "project_dir": {"type": "string"},
            "generate_media": {
                "type": "boolean",
                "default": False,
                "description": (
                    "If true, call Flux/LTX/Qwen APIs (needs keys). "
                    "Default false = planning artifacts only."
                ),
            },
            "section": {
                "type": "string",
                "const": "story_part1",
                "default": "story_part1",
            },
        },
    }

    resource_profile = ResourceProfile(
        cpu_cores=2, ram_mb=1024, disk_mb=2000, network_required=True
    )
    side_effects = ["writes project assets and rough MP4 under project_dir"]
    user_visible_verification = [
        "Play the rough MP4 and check story fidelity + character consistency",
    ]

    def get_status(self) -> ToolStatus:
        # Planning always works; media needs keys (checked at execute).
        return ToolStatus.AVAILABLE

    def estimate_cost(self, inputs: dict[str, Any]) -> float:
        return 0.0

    def execute(self, inputs: dict[str, Any]) -> ToolResult:
        from lib.educational_slice.run_story_part1 import run_story_part1_slice

        lesson_path = Path(inputs["textbook_lesson_path"])
        if not lesson_path.is_file():
            return ToolResult(success=False, error=f"Not found: {lesson_path}")
        if inputs.get("section", "story_part1") != "story_part1":
            return ToolResult(
                success=False,
                error="This Phase 3 tool only supports section=story_part1",
            )
        # Reject target duration if accidentally passed
        for banned in ("target_duration_seconds", "target_duration_minutes"):
            if banned in inputs:
                return ToolResult(
                    success=False,
                    error=f"{banned} is not accepted for educational slices",
                )

        started = time.time()
        generate_media = bool(inputs.get("generate_media", False))
        report = run_story_part1_slice(
            textbook_lesson_path=lesson_path,
            project_dir=Path(inputs["project_dir"]),
            generate_media=generate_media,
        )
        # Planning-only: package written, no API calls.
        if not generate_media:
            ok = bool(report.get("package_path"))
            return ToolResult(
                success=ok,
                data=report,
                artifacts=[
                    p
                    for p in [
                        report.get("package_path"),
                        report.get("report_path"),
                    ]
                    if p
                ],
                error=None if ok else "Failed to write planning package",
                duration_seconds=round(time.time() - started, 2),
            )

        blockers = list(report.get("blockers") or [])
        ok = bool(report.get("success")) and not blockers
        return ToolResult(
            success=ok,
            data=report,
            artifacts=[
                p
                for p in [
                    report.get("package_path"),
                    report.get("final_mp4"),
                    report.get("report_path"),
                ]
                if p
            ],
            error="; ".join(blockers) or None,
            duration_seconds=round(time.time() - started, 2),
        )
