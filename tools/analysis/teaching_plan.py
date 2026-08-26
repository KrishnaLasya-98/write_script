"""Build a dynamic educational teaching_plan from a textbook_lesson artifact.

Phase 2 only — no script, scenes, assets, TTS, or render.
Duration is estimated as a range (OUTPUT), never a fixed target.
"""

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


class TeachingPlanTool(BaseTool):
    name = "teaching_plan"
    version = "0.1.0"
    tier = ToolTier.ANALYZE
    capability = "analysis"
    provider = "local"
    stability = ToolStability.EXPERIMENTAL
    execution_mode = ExecutionMode.SYNC
    determinism = Determinism.DETERMINISTIC

    dependencies = []
    install_instructions = "No extra dependencies (uses Phase 1 textbook_lesson JSON)."

    capabilities = [
        "analyze_textbook_components",
        "generate_learning_objectives",
        "group_teaching_sections",
        "estimate_teaching_duration_range",
        "teaching_plan_artifact",
    ]

    input_schema = {
        "type": "object",
        "required": ["textbook_lesson_path"],
        "properties": {
            "textbook_lesson_path": {
                "type": "string",
                "description": "Path to a Phase 1 textbook_lesson JSON artifact",
            },
            "output_path": {
                "type": "string",
                "description": "Where to write teaching_plan JSON",
            },
        },
    }

    resource_profile = ResourceProfile(
        cpu_cores=1,
        ram_mb=256,
        vram_mb=0,
        disk_mb=20,
        network_required=False,
    )
    idempotency_key_fields = ["textbook_lesson_path"]
    side_effects = ["writes teaching_plan JSON to output_path"]
    user_visible_verification = [
        "Review sections, objectives, and source mapping before generation",
        "Confirm estimated duration is a range (not a forced target)",
        "Confirm important textbook components are represented or explicitly omitted",
    ]

    def get_status(self) -> ToolStatus:
        return ToolStatus.AVAILABLE

    def estimate_cost(self, inputs: dict[str, Any]) -> float:
        return 0.0

    def execute(self, inputs: dict[str, Any]) -> ToolResult:
        from lib.teaching_plan import build_teaching_plan
        from schemas.artifacts import validate_artifact

        path = Path(inputs["textbook_lesson_path"])
        if not path.is_file():
            return ToolResult(
                success=False, error=f"textbook_lesson not found: {path}"
            )

        start = time.time()
        try:
            lesson_artifact = json.loads(path.read_text(encoding="utf-8"))
            # Reject accidental target duration inputs if present in payload wrappers
            if "target_duration_minutes" in inputs or "target_duration_seconds" in inputs:
                return ToolResult(
                    success=False,
                    error=(
                        "target_duration_* is not accepted. "
                        "Teaching duration is estimated from content (output only)."
                    ),
                )
            plan = build_teaching_plan(
                lesson_artifact,
                textbook_lesson_path=str(path.resolve()),
            )
            validate_artifact("teaching_plan", plan)
        except Exception as exc:
            return ToolResult(
                success=False,
                error=str(exc),
                duration_seconds=round(time.time() - start, 2),
            )

        output_path = inputs.get("output_path")
        if not output_path:
            output_path = str(
                path.with_name(path.stem.replace(".textbook_lesson", "") + ".teaching_plan.json")
            )
            if output_path == str(path):
                output_path = str(path.with_suffix("")) + ".teaching_plan.json"

        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(plan, indent=2, ensure_ascii=False), encoding="utf-8")

        est = plan["estimated_duration"]
        section_summary = [
            {
                "id": s["id"],
                "title": s["title"],
                "source_components": s["source_components"],
                "visual_strategies": s["visual_strategies"],
                "min_s": s["estimated_duration"]["min_seconds"],
                "max_s": s["estimated_duration"]["max_seconds"],
                "priority": s["content_priority"],
            }
            for s in plan["sections"]
        ]

        return ToolResult(
            success=True,
            data={
                "output": str(out),
                "lesson_id": plan["lesson_id"],
                "lesson_title": plan["lesson_title"],
                "section_count": len(plan["sections"]),
                "objective_count": len(plan["learning_objectives"]),
                "sections": section_summary,
                "estimated_duration": est,
                "omissions": plan.get("omissions") or [],
                "warnings": plan.get("warnings") or [],
            },
            artifacts=[str(out)],
            duration_seconds=round(time.time() - start, 2),
        )
