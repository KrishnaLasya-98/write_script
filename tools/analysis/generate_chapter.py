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
        "properties": {
            "textbook_lesson_path": {"type": "string"},
            "teaching_plan_path": {"type": "string"},
            "project_dir": {"type": "string"},
            "book_manifest_path": {
                "type": "string",
                "description": "Optional 1–15 chapter book manifest (Step 8 multi-chapter).",
            },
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
        "anyOf": [
            {"required": ["textbook_lesson_path", "teaching_plan_path", "project_dir"]},
            {"required": ["book_manifest_path", "project_dir"]},
        ],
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
        # Use the idempotent, lock-protected wrapper so BaseTool invocations
        # also benefit from stage sentinels and resumability.
        from lib.educational_chapter.chapter_runner import run_chapter_with_stages
        from lib.educational_chapter.production import run_book_production

        for banned in ("target_duration_seconds", "target_duration_minutes", "target_duration"):
            if banned in inputs:
                return ToolResult(
                    success=False,
                    error=f"{banned} is not accepted; duration emerges from content",
                )

        started = time.time()

        if inputs.get("book_manifest_path"):
            report = run_book_production(
                book_manifest_path=Path(inputs["book_manifest_path"]),
                book_project_dir=Path(inputs["project_dir"]),
                generation_mode=str(inputs.get("generation_mode") or "DRY_RUN"),
                resume=bool(inputs.get("resume", True)),
            )
            ok = bool(report.get("success"))
            return ToolResult(
                success=ok,
                data=report,
                artifacts=[
                    str(Path(inputs["project_dir"]) / "meta" / "book_production_report.json")
                ],
                error="; ".join(
                    b
                    for ch in (report.get("chapters") or [])
                    for b in (ch.get("blockers") or [])
                )
                or None,
                duration_seconds=round(time.time() - started, 2),
            )

        lesson = Path(inputs["textbook_lesson_path"])
        plan = Path(inputs["teaching_plan_path"])
        if not lesson.is_file():
            return ToolResult(success=False, error=f"Missing textbook_lesson: {lesson}")
        if not plan.is_file():
            return ToolResult(success=False, error=f"Missing teaching_plan: {plan}")

        report = run_chapter_with_stages(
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
                    report.get("named_chapter_mp4"),
                    report.get("production_report"),
                    str(Path(inputs["project_dir"]) / "meta" / "chapter_report.json"),
                ]
                if p
            ],
            error="; ".join(report.get("blockers") or []) or None,
            duration_seconds=round(time.time() - started, 2),
        )


# ─────────────────────────────────────────────────────────────────────────────
# Agent-friendly CLI (Step 1: run/resume/status/retry-stage)
# ─────────────────────────────────────────────────────────────────────────────
#
# Usage:
#
#   python -m tools.analysis.generate_chapter run \
#       --textbook path/to/textbook_lesson.json \
#       --plan     path/to/teaching_plan.json \
#       --project  path/to/project_dir \
#       [--mode DRY_RUN|LIVE] [--section id1,id2] \
#       [--parallel] [--workers N]
#
#   python -m tools.analysis.generate_chapter resume --project path/to/project_dir
#   python -m tools.analysis.generate_chapter status --project path/to/project_dir
#   python -m tools.analysis.generate_chapter retry-stage --project ... --stage chapter
#
# ``resume`` is intentionally simple: it reads the same textbook/plan paths
# from the last chapter_report.json in the project and re-invokes the
# idempotent wrapper — completed stages are skipped automatically.

def _cli_run(args) -> int:
    from lib.educational_chapter.chapter_runner import run_chapter_with_stages

    report = run_chapter_with_stages(
        textbook_lesson_path=Path(args.textbook),
        teaching_plan_path=Path(args.plan),
        project_dir=Path(args.project),
        generation_mode=args.mode,
        resume=not args.no_resume,
        section_ids=(args.section.split(",") if args.section else None),
        parallel_sections=bool(args.parallel),
        max_parallel_workers=int(args.workers),
        force=bool(args.force),
    )
    import json as _json
    print(_json.dumps(
        {
            "success": bool(report.get("success")),
            "final_chapter_mp4": report.get("final_chapter_mp4"),
            "resumed_from_sentinel": report.get("resumed_from_sentinel", False),
            "inputs_hash": report.get("inputs_hash"),
            "api_calls": report.get("api_calls"),
            "cost_usd": report.get("cost_usd"),
            "blockers": report.get("blockers") or [],
        },
        indent=2,
    ))
    return 0 if report.get("success") else 1


def _cli_resume(args) -> int:
    """Re-run using the paths recorded in the project's last chapter_report."""
    project = Path(args.project)
    report_path = project / "meta" / "chapter_report.json"
    if not report_path.is_file():
        print(
            f"ERROR: {report_path} not found. Cannot resume without a prior "
            "run. Use 'run' with --textbook/--plan the first time."
        )
        return 2

    # We stored the source paths in the section_package files, not directly
    # in chapter_report. Fall back to explicit CLI args if provided, otherwise
    # look for the canonical artifact locations produced by run_chapter.
    if args.textbook and args.plan:
        textbook = Path(args.textbook)
        plan_path = Path(args.plan)
    else:
        candidate_textbook = project / "artifacts" / "textbook_lesson.json"
        candidate_plan = project / "artifacts" / "teaching_plan.json"
        if not candidate_textbook.is_file() or not candidate_plan.is_file():
            print(
                "ERROR: Could not locate prior textbook/plan artifacts.\n"
                "Pass --textbook and --plan explicitly to 'resume', or run "
                "the pipeline from scratch with 'run'."
            )
            return 2
        textbook = candidate_textbook
        plan_path = candidate_plan

    args.textbook = str(textbook)
    args.plan = str(plan_path)
    return _cli_run(args)


def _cli_status(args) -> int:
    from lib.educational_chapter.chapter_runner import get_pipeline_status
    import json as _json
    print(_json.dumps(get_pipeline_status(Path(args.project)), indent=2, default=str))
    return 0


def _cli_retry_stage(args) -> int:
    """Invalidate a stage and every downstream stage, without re-running.

    The next ``run`` / ``resume`` will re-execute the invalidated stages.
    """
    from lib.educational_chapter.chapter_runner import EDUCATIONAL_CHAPTER_STAGES
    from lib.pipeline_state import invalidate_downstream

    removed = invalidate_downstream(
        Path(args.project),
        args.stage,
        EDUCATIONAL_CHAPTER_STAGES,
    )
    import json as _json
    print(_json.dumps({"invalidated": removed, "target": args.stage}, indent=2))
    return 0


def _cli_retry_shot(args) -> int:
    from lib.educational_chapter.shot_retry import retry_shot
    import json as _json

    result = retry_shot(
        Path(args.project),
        args.section,
        args.shot,
        generation_mode=args.mode,
    )
    print(_json.dumps(result, indent=2, default=str))
    return 0 if result.get("success") else 1


def _cli_book(args) -> int:
    from lib.educational_chapter.production import run_book_production
    import json as _json

    report = run_book_production(
        book_manifest_path=Path(args.manifest),
        book_project_dir=Path(args.project),
        generation_mode=args.mode,
        resume=not args.no_resume,
    )
    print(_json.dumps(
        {
            "success": report.get("success"),
            "chapter_count": report.get("chapter_count"),
            "chapters": [
                {
                    "chapter_id": c.get("chapter_id"),
                    "success": c.get("success"),
                    "final_chapter_mp4": c.get("final_chapter_mp4"),
                    "deliverable_filename": c.get("deliverable_filename"),
                }
                for c in (report.get("chapters") or [])
            ],
        },
        indent=2,
    ))
    return 0 if report.get("success") else 1


def _build_arg_parser():
    import argparse
    parser = argparse.ArgumentParser(
        prog="generate_chapter",
        description="Educational chapter pipeline CLI (agent-friendly).",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    def _add_run_args(p):
        p.add_argument("--textbook", required=True, help="Path to textbook_lesson.json")
        p.add_argument("--plan", required=True, help="Path to teaching_plan.json")
        p.add_argument("--project", required=True, help="Project output directory")
        p.add_argument("--mode", default="DRY_RUN", choices=["DRY_RUN", "LIVE"])
        p.add_argument("--section", default=None, help="Comma-separated section IDs")
        p.add_argument("--parallel", action="store_true", help="Render sections in parallel")
        p.add_argument("--workers", default=3, type=int, help="Max parallel workers")
        p.add_argument("--no-resume", action="store_true", help="Disable per-shot resume")
        p.add_argument("--force", action="store_true", help="Invalidate all sentinels and re-run")

    run_p = sub.add_parser("run", help="Run the pipeline")
    _add_run_args(run_p)
    run_p.set_defaults(func=_cli_run)

    resume_p = sub.add_parser("resume", help="Resume a prior run (uses cached sentinels)")
    resume_p.add_argument("--project", required=True)
    resume_p.add_argument("--textbook", default=None, help="Optional; inferred from project when omitted")
    resume_p.add_argument("--plan", default=None, help="Optional; inferred from project when omitted")
    resume_p.add_argument("--mode", default="DRY_RUN", choices=["DRY_RUN", "LIVE"])
    resume_p.add_argument("--section", default=None)
    resume_p.add_argument("--parallel", action="store_true")
    resume_p.add_argument("--workers", default=3, type=int)
    resume_p.add_argument("--no-resume", action="store_true")
    resume_p.add_argument("--force", action="store_true")
    resume_p.set_defaults(func=_cli_resume)

    status_p = sub.add_parser("status", help="Print stage sentinel + lock status")
    status_p.add_argument("--project", required=True)
    status_p.set_defaults(func=_cli_status)

    retry_p = sub.add_parser("retry-stage", help="Invalidate a stage (and downstream stages)")
    retry_p.add_argument("--project", required=True)
    retry_p.add_argument("--stage", required=True, help="Stage name to invalidate")
    retry_p.set_defaults(func=_cli_retry_stage)

    shot_p = sub.add_parser("retry-shot", help="Selectively regenerate one shot (Step 8)")
    shot_p.add_argument("--project", required=True)
    shot_p.add_argument("--section", required=True, help="Section id")
    shot_p.add_argument("--shot", required=True, help="Shot id (e.g. section-01__shot_01)")
    shot_p.add_argument("--mode", default="LIVE", choices=["DRY_RUN", "LIVE"])
    shot_p.set_defaults(func=_cli_retry_shot)

    book_p = sub.add_parser("book", help="Generate 1–15 chapters from a book_manifest")
    book_p.add_argument("--manifest", required=True, help="Path to book_manifest.json")
    book_p.add_argument("--project", required=True, help="Book project root directory")
    book_p.add_argument("--mode", default="DRY_RUN", choices=["DRY_RUN", "LIVE"])
    book_p.add_argument("--no-resume", action="store_true")
    book_p.set_defaults(func=_cli_book)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_arg_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    import sys
    sys.exit(main())
