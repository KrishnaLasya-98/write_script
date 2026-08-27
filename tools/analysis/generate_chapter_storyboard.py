"""Build educational chapter/book storyboards offline (Step 7) — no paid APIs."""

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


class GenerateChapterStoryboard(BaseTool):
    name = "generate_chapter_storyboard"
    version = "1.0.0"
    tier = ToolTier.GENERATE
    capability = "analysis"
    provider = "local"
    stability = ToolStability.EXPERIMENTAL
    execution_mode = ExecutionMode.SYNC
    determinism = Determinism.DETERMINISTIC

    dependencies: list[str] = []
    install_instructions = (
        "Local-only. Provide textbook_lesson + teaching_plan JSON, or a book_manifest "
        "listing 1–N chapter pairs. Never calls Qwen/Wan/TTS."
    )
    capabilities = [
        "educational_storyboard",
        "multi_chapter_storyboard",
        "storyboard_qa",
        "audio_led",
        "no_paid_apis",
    ]

    input_schema = {
        "type": "object",
        "properties": {
            "project_dir": {"type": "string"},
            "textbook_lesson_path": {"type": "string"},
            "teaching_plan_path": {"type": "string"},
            "book_manifest_path": {
                "type": "string",
                "description": "Optional multi-chapter manifest (1–15 lessons).",
            },
            "section_ids": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Optional subset of sections for a single chapter.",
            },
        },
        "required": ["project_dir"],
    }

    resource_profile = ResourceProfile(
        cpu_cores=1, ram_mb=512, disk_mb=200, network_required=False
    )
    side_effects = [
        "writes meta/chapter_storyboard.json (+ QA/md) or meta/book_storyboard.json"
    ]
    user_visible_verification = [
        "Open meta/chapter_storyboard.md (or book_storyboard.md) and review every shot",
    ]

    def get_status(self) -> ToolStatus:
        return ToolStatus.AVAILABLE

    def estimate_cost(self, inputs: dict[str, Any]) -> float:
        return 0.0

    def execute(self, inputs: dict[str, Any]) -> ToolResult:
        from lib.educational_chapter.storyboard import (
            build_book_storyboard,
            resolve_chapter_jobs,
            write_storyboard_artifacts,
        )
        from lib.educational_chapter.storyboard_qa import run_storyboard_qa

        for banned in ("target_duration_seconds", "target_duration_minutes", "target_duration"):
            if banned in inputs:
                return ToolResult(
                    success=False,
                    error=f"{banned} is not accepted; duration emerges from TTS",
                )

        project_dir = Path(inputs["project_dir"])
        project_dir.mkdir(parents=True, exist_ok=True)
        started = time.time()

        try:
            jobs = resolve_chapter_jobs(
                textbook_lesson_path=(
                    Path(inputs["textbook_lesson_path"])
                    if inputs.get("textbook_lesson_path")
                    else None
                ),
                teaching_plan_path=(
                    Path(inputs["teaching_plan_path"])
                    if inputs.get("teaching_plan_path")
                    else None
                ),
                book_manifest_path=(
                    Path(inputs["book_manifest_path"])
                    if inputs.get("book_manifest_path")
                    else None
                ),
                base_dir=project_dir,
            )
        except (ValueError, OSError, json.JSONDecodeError) as exc:
            return ToolResult(success=False, error=str(exc))

        if len(jobs) == 1 and not inputs.get("book_manifest_path"):
            from lib.educational_chapter.chapter_runner import plan_chapter_scenes

            report = plan_chapter_scenes(
                textbook_lesson_path=jobs[0]["textbook_lesson_path"],
                teaching_plan_path=jobs[0]["teaching_plan_path"],
                project_dir=project_dir,
                section_ids=inputs.get("section_ids"),
            )
            qa = report.get("qa") or {}
            data = {
                "kind": "educational_chapter_storyboard",
                "storyboard": {
                    "chapter_id": report.get("chapter_id"),
                    "totals": report.get("totals"),
                },
                "qa": qa,
                "artifacts": report.get("artifacts"),
                "paid_api_called": False,
                "stage": "scene_plan",
            }
            ok = bool(report.get("success"))
            art = report.get("artifacts") or {}
            art_list = [
                p
                for p in [
                    art.get("storyboard_json"),
                    art.get("storyboard_md"),
                    art.get("scene_plan"),
                    art.get("script"),
                ]
                if p
            ]
            if isinstance(art.get("section_packages"), list):
                art_list.extend(art["section_packages"])
            return ToolResult(
                success=ok,
                data=data,
                artifacts=art_list,
                error="; ".join(qa.get("errors") or []) or None,
                duration_seconds=round(time.time() - started, 2),
            )

        book = build_book_storyboard(jobs=jobs)
        qa = run_storyboard_qa(book)
        artifacts = write_storyboard_artifacts(
            project_dir, book, qa, prefix="book"
        )
        # Also write per-chapter boards for agent resume granularity.
        chapter_paths: list[str] = []
        for ch in book.get("chapters") or []:
            cid = str(ch.get("chapter_id") or "chapter").replace("/", "_")
            ch_qa = run_storyboard_qa(ch)
            paths = write_storyboard_artifacts(
                project_dir, ch, ch_qa, prefix=f"chapter_{cid}"
            )
            chapter_paths.append(paths["storyboard_json"])

        data = {
            "kind": "educational_book_storyboard",
            "chapter_count": book.get("chapter_count"),
            "totals": book.get("totals"),
            "qa": {
                "status": qa.get("status"),
                "passed": qa.get("passed"),
                "blocking": qa.get("blocking"),
                "error_count": len(qa.get("errors") or []),
                "warning_count": len(qa.get("warnings") or []),
                "errors": qa.get("errors"),
                "warnings": qa.get("warnings"),
            },
            "artifacts": artifacts,
            "chapter_storyboard_paths": chapter_paths,
            "paid_api_called": False,
        }
        ok = not bool(qa.get("blocking"))
        return ToolResult(
            success=ok,
            data=data,
            artifacts=list(artifacts.values()) + chapter_paths,
            error="; ".join(qa.get("errors") or []) or None,
            duration_seconds=round(time.time() - started, 2),
        )
