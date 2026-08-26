"""Full chapter orchestrator: teaching plan sections → one final_chapter.mp4.

Writes the same Backlot stage rail as other OpenMontage pipelines:
source → plan → script → scene_plan → assets → compose.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from lib.checkpoint import init_project, write_checkpoint
from lib.educational_chapter.scripts import build_section_package
from lib.educational_chapter.characters import build_lesson_cast
from lib.educational_chapter.section_render import render_section
from lib.educational_slice.resolution import PROJECT_RESOLUTION
from lib.paths import PROJECTS_DIR

_log = logging.getLogger(__name__)
PIPELINE_TYPE = "educational-chapter"
STYLE = "clean-professional"

_VISUAL_TO_SCENE = {
    "STORY_ANIMATION": "animation",
    "CHARACTER_SCENE": "character_scene",
    "ROLEPLAY": "character_scene",
    "EDUCATIONAL_TEXT": "text_card",
    "QUIZ": "text_card",
    "TABLE": "text_card",
    "DIAGRAM": "diagram",
    "MOTION_GRAPHIC": "diagram",
    "AI_IMAGE": "generated",
    "STOCK_BROLL": "broll",
}


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def _project_id(project_dir: Path) -> str:
    return project_dir.resolve().name


def _pipeline_dir(project_dir: Path) -> Path:
    parent = project_dir.resolve().parent
    if parent == PROJECTS_DIR.resolve():
        return PROJECTS_DIR
    return parent


def _safe_checkpoint(
    pipeline_dir: Path,
    project_id: str,
    stage: str,
    status: str,
    artifacts: dict[str, Any],
    **kwargs: Any,
) -> None:
    try:
        write_checkpoint(
            pipeline_dir,
            project_id,
            stage,
            status,
            artifacts,
            **kwargs,
        )
    except Exception as exc:  # noqa: BLE001
        _log.warning("Backlot checkpoint write skipped (%s/%s): %s", stage, status, exc)


def _rel(project_dir: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(project_dir.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _bootstrap_backlot(
    *,
    project_dir: Path,
    lesson_title: str,
    textbook_lesson_path: Path,
    teaching_plan_path: Path,
) -> tuple[Path, str]:
    pid = _project_id(project_dir)
    pipeline_dir = _pipeline_dir(project_dir)
    init_project(
        pid,
        title=lesson_title or pid,
        pipeline_type=PIPELINE_TYPE,
        pipeline_dir=pipeline_dir,
        style_playbook=STYLE,
    )
    artifacts_dir = project_dir / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    lesson_dest = artifacts_dir / "textbook_lesson.json"
    plan_dest = artifacts_dir / "teaching_plan.json"
    for src, dest in (
        (textbook_lesson_path, lesson_dest),
        (teaching_plan_path, plan_dest),
    ):
        try:
            if src.resolve() != dest.resolve():
                shutil.copy2(src, dest)
        except OSError:
            pass

    _safe_checkpoint(
        pipeline_dir,
        pid,
        "source",
        "completed",
        {"textbook_lesson_path": str(lesson_dest)},
        pipeline_type=PIPELINE_TYPE,
        style_playbook=STYLE,
        human_approval_required=False,
        human_approved=True,
    )
    _safe_checkpoint(
        pipeline_dir,
        pid,
        "plan",
        "completed",
        {"teaching_plan_path": str(plan_dest)},
        pipeline_type=PIPELINE_TYPE,
        style_playbook=STYLE,
        human_approval_required=False,
        human_approved=True,
    )
    return pipeline_dir, pid


def _scene_type(visual_type: str) -> str:
    return _VISUAL_TO_SCENE.get(str(visual_type or "").upper(), "generated")


def _build_script_and_scene_plan(
    *,
    lesson_title: str,
    packages: list[dict[str, Any]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    sections: list[dict[str, Any]] = []
    scenes: list[dict[str, Any]] = []
    t = 0.0
    for package in packages:
        sid = package["section"]["id"]
        title = package["section"].get("title") or sid
        narration = (
            (package.get("section_script") or {}).get("full_narration")
            or " ".join(
                str(b.get("narration") or "") for b in package.get("narration_beats") or []
            )
        ).strip() or title
        beats = package.get("narration_beats") or []
        dur = sum(float(b.get("estimated_duration_seconds") or 8) for b in beats) or 8.0
        start, end = t, t + dur
        sections.append(
            {
                "id": sid,
                "label": title,
                "text": narration[:4000],
                "start_seconds": round(start, 3),
                "end_seconds": round(end, 3),
            }
        )
        shots = package.get("shot_plan") or []
        if not shots:
            scenes.append(
                {
                    "id": f"{sid}_shot_01",
                    "type": "generated",
                    "description": title,
                    "start_seconds": round(start, 3),
                    "end_seconds": round(end, 3),
                    "script_section_id": sid,
                }
            )
        else:
            shot_t = start
            for shot in shots:
                sd = float(shot.get("duration") or (dur / max(1, len(shots))))
                scenes.append(
                    {
                        "id": f"{sid}_{shot['shot_id']}",
                        "type": _scene_type(str(shot.get("visual_type") or "")),
                        "description": str(
                            shot.get("description") or shot.get("visual_type") or title
                        )[:500],
                        "start_seconds": round(shot_t, 3),
                        "end_seconds": round(shot_t + sd, 3),
                        "script_section_id": sid,
                        "required_assets": [
                            {
                                "type": "image",
                                "description": "Still for I2V / hold",
                                "source": "generate",
                            },
                            {
                                "type": "video",
                                "description": "LTX motion from still",
                                "source": "generate",
                            },
                            {
                                "type": "narration",
                                "description": "local Piper TTS narration (piper_tts)",
                                "source": "generate",
                            },
                        ],
                    }
                )
                shot_t += sd
        t = end

    total = max(1.0, t)
    script = {
        "version": "1.0",
        "title": lesson_title,
        "total_duration_seconds": total,
        "voice_performance": {
            "performance_intent": "Grade 4 educational narration, warm and clear",
            "pacing_profile": "conversational",
        },
        "sections": sections,
    }
    scene_plan = {
        "version": "1.0",
        "style_playbook": STYLE,
        "scenes": scenes,
        "metadata": {"total_duration_seconds": total},
    }
    return script, scene_plan


def _collect_section_assets(
    *,
    project_dir: Path,
    section_id: str,
    package: dict[str, Any],
    mode: str,
) -> list[dict[str, Any]]:
    """Build asset_manifest entries for one finished section (filmstrip)."""
    section_dir = project_dir / "sections" / section_id
    assets: list[dict[str, Any]] = []
    tool_img = "modelslab_image" if mode == "LIVE" else "fixture"
    tool_vid = "modelslab_video" if mode == "LIVE" else "fixture"
    tool_tts = "piper_tts" if mode == "LIVE" else "fixture"
    tts_model = "en_US-lessac-medium" if mode == "LIVE" else "fixture"

    for shot in package.get("shot_plan") or []:
        shot_id = shot["shot_id"]
        scene_id = f"{section_id}_{shot_id}"
        candidates = [
            ("image", section_dir / "assets" / "images" / f"{shot_id}.png", tool_img, "flux-2-dev"),
            ("video", section_dir / "assets" / "videos" / f"{shot_id}_fixture.mp4", tool_vid, "ltx-2.3"),
            ("video", section_dir / "assets" / "videos" / f"{shot_id}.mp4", tool_vid, "ltx-2.3"),
            ("video", section_dir / "assets" / "segments" / f"{shot_id}_muxed.mp4", tool_vid, "ltx-2.3"),
            ("narration", section_dir / "assets" / "audio" / f"{shot_id}.wav", tool_tts, tts_model),
        ]
        seen_types: set[str] = set()
        for atype, path, tool, model in candidates:
            if atype in seen_types:
                continue
            if not path.is_file():
                continue
            seen_types.add(atype)
            assets.append(
                {
                    "id": f"{scene_id}_{atype}",
                    "type": atype,
                    "path": _rel(project_dir, path),
                    "source_tool": tool,
                    "scene_id": scene_id,
                    "model": model,
                    "cost_usd": 0.0,
                    "resolution": "1920x1080",
                }
            )

    title_png = section_dir / "assets" / "titles" / "section_title.png"
    if title_png.is_file():
        assets.append(
            {
                "id": f"{section_id}_title",
                "type": "image",
                "path": _rel(project_dir, title_png),
                "source_tool": "pillow_overlay",
                "scene_id": f"{section_id}_shot_01",
                "model": "pillow",
                "cost_usd": 0.0,
                "resolution": "1920x1080",
            }
        )
    return assets


def _write_assets_checkpoint(
    *,
    pipeline_dir: Path,
    project_id: str,
    project_dir: Path,
    manifest: dict[str, Any],
    completed_scene_ids: list[str],
    total_scenes: int,
    cost_usd: float,
    status: str = "in_progress",
    error: str | None = None,
) -> None:
    art_path = project_dir / "artifacts" / "asset_manifest.json"
    _write_json(art_path, manifest)
    _safe_checkpoint(
        pipeline_dir,
        project_id,
        "assets",
        status,
        {"asset_manifest": manifest},
        pipeline_type=PIPELINE_TYPE,
        style_playbook=STYLE,
        human_approval_required=False,
        human_approved=True,
        cost_snapshot={"total_spent_usd": float(cost_usd)},
        error=error,
        metadata={
            "partial_progress": {
                "completed_scene_ids": list(completed_scene_ids),
                "total_scenes": total_scenes,
                "completed_count": len(completed_scene_ids),
            }
        },
    )


def _ffprobe_duration(path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        text=True,
    ).strip()
    return float(out)


def _run_ffmpeg(args: list[str]) -> None:
    proc = subprocess.run(["ffmpeg", "-y", *args], capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr[-2000:] or "ffmpeg failed")


def _stitch_sections(section_mp4s: list[Path], output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        from tools.video.video_stitch import VideoStitch

        result = VideoStitch().execute(
            {
                "operation": "stitch",
                "clips": [str(p) for p in section_mp4s],
                "output_path": str(output),
                "transition": "cut",
                "auto_normalize": True,
                "target_resolution": (
                    f"{PROJECT_RESOLUTION['target_width']}x"
                    f"{PROJECT_RESOLUTION['target_height']}"
                ),
            }
        )
        if result.success:
            return
    except Exception:
        pass
    lst = output.parent / "chapter_concat.txt"
    with lst.open("w", encoding="utf-8") as f:
        for p in section_mp4s:
            path = p.resolve().as_posix().replace("'", "'\\''")
            f.write(f"file '{path}'\n")
    _run_ffmpeg(["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(output)])


def run_chapter(
    *,
    textbook_lesson_path: Path,
    teaching_plan_path: Path,
    project_dir: Path,
    generation_mode: str = "DRY_RUN",
    resume: bool = True,
    section_ids: list[str] | None = None,
) -> dict[str, Any]:
    mode = generation_mode.upper()
    if mode not in {"DRY_RUN", "LIVE"}:
        raise ValueError("generation_mode must be DRY_RUN or LIVE")

    project_dir = Path(project_dir)
    meta = project_dir / "meta"
    sections_root = project_dir / "sections"
    renders = project_dir / "renders"
    artifacts_dir = project_dir / "artifacts"
    for d in (meta, sections_root, renders, artifacts_dir):
        d.mkdir(parents=True, exist_ok=True)

    textbook = json.loads(Path(textbook_lesson_path).read_text(encoding="utf-8"))
    plan = json.loads(Path(teaching_plan_path).read_text(encoding="utf-8"))
    plan_sections = list(plan.get("sections") or [])
    if section_ids:
        wanted = set(section_ids)
        plan_sections = [s for s in plan_sections if s.get("id") in wanted]

    started = time.time()
    lesson_title = (
        plan.get("lesson_title")
        or (textbook.get("lesson") or {}).get("title")
        or "Lesson"
    )
    pipeline_dir, project_id = _bootstrap_backlot(
        project_dir=project_dir,
        lesson_title=str(lesson_title),
        textbook_lesson_path=Path(textbook_lesson_path),
        teaching_plan_path=Path(teaching_plan_path),
    )
    chapter_report: dict[str, Any] = {
        "generation_mode": mode,
        "lesson_title": lesson_title,
        "project_resolution": dict(PROJECT_RESOLUTION),
        "no_target_duration": True,
        "user_facing_parts": False,
        "sections": [],
        "final_chapter_mp4": None,
        "success": False,
        "api_calls": 0,
        "cost_usd": 0.0,
        "blockers": [],
        "backlot_project_id": project_id,
        "backlot_stages": [
            "source",
            "plan",
            "script",
            "scene_plan",
            "assets",
            "compose",
        ],
    }

    chapter_manifest = {
        "version": "1.0",
        "deliverable": "final_chapter.mp4",
        "internal_sections_only": True,
        "models": {
            "image": "flux-2-dev",
            "video": "ltx-2.3",
            "video_default_operation": "image_to_video",
            "tts": "piper_tts",
            "tts_model": "en_US-lessac-medium",
            "tts_note": "Set EDUCATIONAL_TTS_PROVIDER=modelslab to use qwen-tts instead",
        },
        "voice_locked": True,
        "aspect_ratio": "16:9",
        "sections": [s.get("id") for s in plan_sections],
    }
    _write_json(meta / "chapter_manifest.json", chapter_manifest)

    # ── script + scene_plan (Backlot filmstrip source) ──────────────
    cast = build_lesson_cast(textbook)
    _write_json(
        artifacts_dir / "character_bible.json",
        {
            "scope": "lesson",
            "lesson_id": (textbook.get("lesson") or {}).get("id"),
            "lesson_title": lesson_title,
            "characters": list(cast["characters"].values()),
            "locations": list(cast["locations"].values()),
            "note": (
                "Cast is derived from this lesson only — not shared across the book. "
                "Portrait sheets under cast/ + Flux I2I continuity lock faces across shots."
            ),
        },
    )
    packages: list[dict[str, Any]] = []
    for section in plan_sections:
        package = build_section_package(
            textbook_lesson=textbook,
            teaching_section=section,
            lesson_cast=cast,
        )
        packages.append(package)
        _write_json(
            sections_root / section["id"] / "meta" / "section_package.json",
            package,
        )

    script, scene_plan = _build_script_and_scene_plan(
        lesson_title=str(lesson_title),
        packages=packages,
    )
    _write_json(artifacts_dir / "script.json", script)
    _write_json(artifacts_dir / "scene_plan.json", scene_plan)
    _safe_checkpoint(
        pipeline_dir,
        project_id,
        "script",
        "completed",
        {"script": script},
        pipeline_type=PIPELINE_TYPE,
        style_playbook=STYLE,
        human_approval_required=False,
        human_approved=True,
    )
    _safe_checkpoint(
        pipeline_dir,
        project_id,
        "scene_plan",
        "completed",
        {"scene_plan": scene_plan},
        pipeline_type=PIPELINE_TYPE,
        style_playbook=STYLE,
        human_approval_required=False,
        human_approved=True,
    )

    all_scene_ids = [s["id"] for s in scene_plan["scenes"]]
    asset_manifest: dict[str, Any] = {
        "version": "1.0",
        "assets": [],
        "total_cost_usd": 0.0,
        "metadata": {"generation_mode": mode},
    }
    completed_scene_ids: list[str] = []
    _write_assets_checkpoint(
        pipeline_dir=pipeline_dir,
        project_id=project_id,
        project_dir=project_dir,
        manifest=asset_manifest,
        completed_scene_ids=completed_scene_ids,
        total_scenes=len(all_scene_ids),
        cost_usd=0.0,
        status="in_progress",
    )

    # ── assets: per-section image / video / TTS ─────────────────────
    section_mp4s: list[Path] = []
    for package in packages:
        sid = package["section"]["id"]
        section_dir = sections_root / sid
        sec_report = render_section(
            package=package,
            section_dir=section_dir,
            generation_mode=mode,
            resume=resume,
        )
        chapter_report["api_calls"] += int(sec_report.get("api_calls") or 0)
        chapter_report["cost_usd"] += float(sec_report.get("cost_usd") or 0)
        chapter_report["sections"].append(
            {
                "section_id": sid,
                "title": package["section"].get("title"),
                "success": sec_report.get("success"),
                "mp4": sec_report.get("section_mp4"),
                "duration_seconds": sec_report.get("actual_duration_seconds"),
                "beats": len(package.get("narration_beats") or []),
                "shots": len(package.get("shot_plan") or []),
                "blockers": sec_report.get("blockers") or [],
                "resumed": sec_report.get("resumed", False),
                "has_title_card": sec_report.get("has_title_card", False),
                "has_closed_captions": sec_report.get("has_closed_captions", False),
                "has_text_overlays": sec_report.get("has_text_overlays", False),
                "caption_delivery": sec_report.get("caption_delivery"),
            }
        )
        if not sec_report.get("success"):
            chapter_report["blockers"].append(
                f"{sid} failed: {'; '.join(sec_report.get('blockers') or [])}"
            )
            _write_assets_checkpoint(
                pipeline_dir=pipeline_dir,
                project_id=project_id,
                project_dir=project_dir,
                manifest=asset_manifest,
                completed_scene_ids=completed_scene_ids,
                total_scenes=len(all_scene_ids),
                cost_usd=float(chapter_report["cost_usd"]),
                status="failed",
                error="; ".join(chapter_report["blockers"]),
            )
            break

        new_assets = _collect_section_assets(
            project_dir=project_dir,
            section_id=sid,
            package=package,
            mode=mode,
        )
        asset_manifest["assets"].extend(new_assets)
        asset_manifest["total_cost_usd"] = float(chapter_report["cost_usd"])
        for shot in package.get("shot_plan") or []:
            completed_scene_ids.append(f"{sid}_{shot['shot_id']}")
        section_mp4s.append(Path(sec_report["section_mp4"]))
        _write_assets_checkpoint(
            pipeline_dir=pipeline_dir,
            project_id=project_id,
            project_dir=project_dir,
            manifest=asset_manifest,
            completed_scene_ids=completed_scene_ids,
            total_scenes=len(all_scene_ids),
            cost_usd=float(chapter_report["cost_usd"]),
            status="in_progress",
        )

    if len(section_mp4s) == len(plan_sections) and section_mp4s:
        _write_assets_checkpoint(
            pipeline_dir=pipeline_dir,
            project_id=project_id,
            project_dir=project_dir,
            manifest=asset_manifest,
            completed_scene_ids=completed_scene_ids,
            total_scenes=len(all_scene_ids),
            cost_usd=float(chapter_report["cost_usd"]),
            status="completed",
        )

        # ── compose: stitch → final_chapter.mp4 ─────────────────────
        _safe_checkpoint(
            pipeline_dir,
            project_id,
            "compose",
            "in_progress",
            {"compose_progress": {"status": "stitching"}},
            pipeline_type=PIPELINE_TYPE,
            style_playbook=STYLE,
            human_approval_required=True,
            human_approved=False,
            cost_snapshot={"total_spent_usd": float(chapter_report["cost_usd"])},
        )
        final = renders / "final_chapter.mp4"
        _stitch_sections(section_mp4s, final)
        duration = _ffprobe_duration(final)
        chapter_report["final_chapter_mp4"] = str(final)
        chapter_report["actual_duration_seconds"] = duration
        chapter_report["success"] = True
        chapter_report["closed_captions"] = "burned_in_plus_soft_track"
        chapter_report["title_cards"] = True
        chapter_report["text_overlays"] = True
        chapter_report["compose_engine"] = "ffmpeg_pillow"
        chapter_report["note"] = (
            "Backlot stages: source → plan → script → scene_plan → assets → compose. "
            "Titles/overlays/CC use Pillow + ffmpeg."
        )
        render_report = {
            "version": "1.0",
            "outputs": [
                {
                    "path": _rel(project_dir, final),
                    "format": "mp4",
                    "codec": "h264",
                    "audio_codec": "aac",
                    "resolution": (
                        f"{PROJECT_RESOLUTION['target_width']}x"
                        f"{PROJECT_RESOLUTION['target_height']}"
                    ),
                    "fps": 24,
                    "duration_seconds": duration,
                    "platform_target": "educational_chapter",
                }
            ],
            "render_time_seconds": round(time.time() - started, 2),
            "verification_notes": [
                "One final_chapter.mp4",
                "Closed captions burned + soft track where supported",
            ],
        }
        _write_json(artifacts_dir / "render_report.json", render_report)
        _safe_checkpoint(
            pipeline_dir,
            project_id,
            "compose",
            "awaiting_human",
            {"render_report": render_report, "final_chapter": str(final)},
            pipeline_type=PIPELINE_TYPE,
            style_playbook=STYLE,
            human_approval_required=True,
            human_approved=False,
            cost_snapshot={"total_spent_usd": float(chapter_report["cost_usd"])},
        )
    else:
        chapter_report["blockers"].append(
            f"Assembled {len(section_mp4s)}/{len(plan_sections)} sections"
        )

    chapter_report["elapsed_seconds"] = round(time.time() - started, 2)
    _write_json(meta / "chapter_report.json", chapter_report)
    return chapter_report
