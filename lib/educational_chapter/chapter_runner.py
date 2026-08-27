"""Full chapter orchestrator: teaching plan sections → one final_chapter.mp4.

Writes the same Backlot stage rail as other OpenMontage pipelines:
research → proposal → idea → script → scene_plan → assets → compose.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from lib.checkpoint import init_project, write_checkpoint
from lib.educational_chapter.scripts import build_section_package
from lib.educational_chapter.characters import build_lesson_cast
from lib.educational_chapter.chapter_qa import run_chapter_qa
from lib.educational_chapter.section_render import render_section
from lib.educational_slice.resolution import PROJECT_RESOLUTION
from lib.paths import PROJECTS_DIR
from lib.pipeline_state import (
    ProjectLock,
    compute_inputs_hash,
    invalidate_downstream,
    stage_is_current,
    write_sentinel,
)

_log = logging.getLogger(__name__)
PIPELINE_TYPE = "educational-chapter"
STYLE = "clean-professional"

# Ordered stages for the educational-chapter pipeline.
#
# ``scene_plan`` = Step 7 offline storyboard (plan_chapter_scenes).
# ``chapter`` = assets + compose (paid generation when LIVE).
EDUCATIONAL_CHAPTER_STAGES: list[str] = ["scene_plan", "chapter"]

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
        "research",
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
        "proposal",
        "completed",
        {"teaching_plan_path": str(plan_dest)},
        pipeline_type=PIPELINE_TYPE,
        style_playbook=STYLE,
        human_approval_required=False,
        human_approved=True,
    )
    _safe_checkpoint(
        pipeline_dir,
        pid,
        "idea",
        "completed",
        {"cast_note": "Grade-4 ages locked in character bible"},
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
                cam = shot.get("camera") or {}
                intents = shot.get("intents") or {}
                scene_entry: dict[str, Any] = {
                    "id": f"{sid}_{shot['shot_id']}",
                    "type": _scene_type(str(shot.get("visual_type") or "")),
                    "description": str(
                        shot.get("description") or shot.get("visual_type") or title
                    )[:500],
                    "start_seconds": round(shot_t, 3),
                    "end_seconds": round(shot_t + sd, 3),
                    "script_section_id": sid,
                    "shot_language": {
                        "shot_size": cam.get("shot_size"),
                        "camera_movement": cam.get("movement"),
                        "angle": cam.get("angle"),
                    },
                    "narrative_role": shot.get("narrative_intent")
                    or intents.get("narrative_intent"),
                    "shot_intent": shot.get("description") or intents.get("visual_intent"),
                    "character_actions": shot.get("intents", {}).get("character_action")
                    or shot.get("character_action")
                    or [],
                    "animation_intent": shot.get("animation_intent")
                    or intents.get("animation_intent"),
                    "render_backend": (shot.get("generation") or {}).get("render_backend"),
                    "required_assets": [
                        {
                            "type": "image",
                            "description": "Still for I2V / parallax",
                            "source": "generate",
                        },
                        {
                            "type": "video",
                            "description": "Story motion from still (I2V or parallax)",
                            "source": "generate",
                        },
                        {
                            "type": "narration",
                            "description": "local Piper TTS narration (piper_tts)",
                            "source": "generate",
                        },
                    ],
                }
                scenes.append(scene_entry)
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
            ("image", section_dir / "assets" / "images" / f"{shot_id}.png", tool_img, "qwen"),
            ("video", section_dir / "assets" / "videos" / f"{shot_id}_fixture.mp4", tool_vid, "wan2.2"),
            ("video", section_dir / "assets" / "videos" / f"{shot_id}.mp4", tool_vid, "wan2.2"),
            ("video", section_dir / "assets" / "segments" / f"{shot_id}_muxed.mp4", tool_vid, "wan2.2"),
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
                "auto_normalize": False,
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
    parallel_sections: bool = False,
    max_parallel_workers: int = 3,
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
            "research",
            "proposal",
            "idea",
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
            "image": "qwen",
            "video": "wan2.2",
            "video_default_operation": "image_to_video",
            "tts": "piper_tts",
            "tts_model": "en_US-lessac-medium",
            "tts_note": "Set EDUCATIONAL_TTS_PROVIDER=modelslab to use qwen-tts instead",
            "audio_led": True,
        },
        "voice_locked": True,
        "aspect_ratio": "16:9",
        "sections": [s.get("id") for s in plan_sections],
    }
    _write_json(meta / "chapter_manifest.json", chapter_manifest)

    # ── script + scene_plan from approved storyboard (Step 7 SoT) ──
    from lib.educational_chapter.production import (
        chapter_qa_max_retries,
        deterministic_chapter_filename,
        failed_shots_from_reports,
        prepare_packages_for_generation,
        run_final_video_qa,
        selective_retry_and_recompose,
        write_production_report,
    )

    cast = build_lesson_cast(textbook)
    prep = prepare_packages_for_generation(
        project_dir=project_dir,
        textbook=textbook,
        plan=plan,
        plan_sections=plan_sections,
        generation_mode=mode,
        section_ids=section_ids,
        lesson_cast=cast,
    )
    packages = list(prep["packages"])
    storyboard = prep.get("storyboard")
    chapter_report["storyboard_source"] = {
        "source": prep.get("source"),
        "chapter_id": (storyboard or {}).get("chapter_id"),
        "hash": prep.get("storyboard_hash"),
        "path": str(meta / "chapter_storyboard.json") if storyboard else None,
    }
    chapter_report["storyboard_hash"] = prep.get("storyboard_hash")
    chapter_report["invalidated_shots"] = prep.get("invalidated_shots") or []

    grade = (
        (textbook.get("source") or {}).get("grade")
        or (storyboard or {}).get("lesson", {}).get("grade")
        or "4"
    )
    chapter_index = int((storyboard or {}).get("chapter_index") or 0)
    deliverable_name = deterministic_chapter_filename(
        grade=grade,
        chapter_index=chapter_index,
        lesson_title=str(lesson_title),
        chapter_id=(storyboard or {}).get("chapter_id"),
    )
    chapter_report["deliverable_filename"] = deliverable_name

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
                "Portrait sheets under cast/ + Qwen I2I continuity lock faces across shots. "
                "Grade-4 ages: Swami 50-55 (beard, no mustache); Devotee 12-13 (no facial hair)."
            ),
        },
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
    
    if parallel_sections and len(packages) > 1:
        # Parallel processing for multiple sections
        _log.info(f"Processing {len(packages)} sections in parallel (max {max_parallel_workers} workers)")
        
        def render_section_worker(package: dict[str, Any]) -> tuple[str, dict[str, Any]]:
            """Worker function for parallel section rendering."""
            sid = package["section"]["id"]
            section_dir = sections_root / sid
            sec_report = render_section(
                package=package,
                section_dir=section_dir,
                generation_mode=mode,
                resume=resume,
            )
            return sid, sec_report
        
        # Track section reports in order
        section_reports = {}
        
        with ThreadPoolExecutor(max_workers=min(max_parallel_workers, len(packages))) as executor:
            # Submit all section render tasks
            future_to_sid = {
                executor.submit(render_section_worker, pkg): pkg["section"]["id"]
                for pkg in packages
            }
            
            # Collect results as they complete
            for future in as_completed(future_to_sid):
                sid = future_to_sid[future]
                
                try:
                    sid_result, sec_report = future.result()
                    section_reports[sid_result] = sec_report
                    _log.info(f"Section {sid} completed: success={sec_report.get('success')}")
                    
                except Exception as exc:
                    _log.error(f"Section {sid} failed with exception: {exc}")
                    section_reports[sid] = {
                        "success": False,
                        "blockers": [str(exc)],
                    }
        
        # Process results in original order
        for package in packages:
            sid = package["section"]["id"]
            sec_report = section_reports.get(sid, {"success": False, "blockers": ["Not processed"]})
            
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
                    "warnings": sec_report.get("warnings") or [],
                    "shots_detail": sec_report.get("shots") or [],
                    "resumed": sec_report.get("resumed", False),
                    "has_title_card": sec_report.get("has_title_card", False),
                    "has_closed_captions": sec_report.get("has_closed_captions", False),
                    "has_text_overlays": sec_report.get("has_text_overlays", False),
                    "title_card_mode": sec_report.get("title_card_mode"),
                    "title_card_title": sec_report.get("title_card_title"),
                    "title_card_duration": sec_report.get("title_card_duration"),
                    "caption_delivery": sec_report.get("caption_delivery"),
                }
            )
            
            if not sec_report.get("success"):
                chapter_report["blockers"].append(
                    f"{sid} failed: {'; '.join(sec_report.get('blockers') or [])}"
                )
            else:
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
                if sec_report.get("section_mp4"):
                    section_mp4s.append(Path(sec_report["section_mp4"]))
    
    else:
        # Sequential processing (original behavior)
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
                    "warnings": sec_report.get("warnings") or [],
                    "shots_detail": sec_report.get("shots") or [],
                    "resumed": sec_report.get("resumed", False),
                    "has_title_card": sec_report.get("has_title_card", False),
                    "has_closed_captions": sec_report.get("has_closed_captions", False),
                    "has_text_overlays": sec_report.get("has_text_overlays", False),
                    "title_card_mode": sec_report.get("title_card_mode"),
                    "title_card_title": sec_report.get("title_card_title"),
                    "title_card_duration": sec_report.get("title_card_duration"),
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

        # ── compose: Remotion EducationalChapter (or FFmpeg stitch fallback)
        _safe_checkpoint(
            pipeline_dir,
            project_id,
            "compose",
            "in_progress",
            {"compose_progress": {"status": "composing"}},
            pipeline_type=PIPELINE_TYPE,
            style_playbook=STYLE,
            human_approval_required=True,
            human_approved=False,
            cost_snapshot={"total_spent_usd": float(chapter_report["cost_usd"])},
        )
        final = renders / "final_chapter.mp4"
        named_final = renders / deliverable_name
        from lib.educational_chapter.remotion_compose import compose_final_chapter

        compose_report = compose_final_chapter(
            project_dir,
            final,
            section_mp4s=section_mp4s,
            stitch_fn=_stitch_sections,
        )
        # Deterministic deliverable copy (keep final_chapter.mp4 for resume paths)
        if final.is_file():
            try:
                shutil.copy2(final, named_final)
            except OSError as exc:
                _log.warning("Could not write named deliverable %s: %s", named_final, exc)

        duration = _ffprobe_duration(final) if final.is_file() else 0.0
        qa = run_chapter_qa(
            project_dir=project_dir,
            final_mp4=final,
            section_reports=chapter_report["sections"],
            chapter_manifest=chapter_manifest,
        )
        final_video_qa = run_final_video_qa(
            project_dir=project_dir,
            final_mp4=final,
            chapter_report=chapter_report,
        )
        _write_json(meta / "final_video_qa.json", final_video_qa)

        retry_history: list[dict[str, Any]] = []
        max_retries = chapter_qa_max_retries()
        attempt = 0
        while (
            attempt < max_retries
            and (
                not qa.get("passed")
                or not final_video_qa.get("passed")
                or failed_shots_from_reports(chapter_report["sections"], qa)
            )
        ):
            failed = failed_shots_from_reports(chapter_report["sections"], qa)
            # Also pull weak shots from final video critical findings mentioning shot ids
            if not failed and not qa.get("passed"):
                # Recompose-only path when no shot mapping — break to avoid infinite loop
                if attempt > 0:
                    break
            if not failed:
                break
            attempt += 1
            _log.info(
                "Chapter QA retry %s/%s for %s failed shots",
                attempt,
                max_retries,
                len(failed),
            )
            retry_result = selective_retry_and_recompose(
                project_dir=project_dir,
                failed_shots=failed,
                generation_mode=mode,
                section_mp4s=section_mp4s,
                stitch_fn=_stitch_sections,
                final_path=final,
            )
            retry_history.append(
                {
                    "attempt": attempt,
                    "failed_shots": failed,
                    "retries": retry_result.get("retries"),
                }
            )
            if final.is_file():
                try:
                    shutil.copy2(final, named_final)
                except OSError:
                    pass
            duration = _ffprobe_duration(final) if final.is_file() else 0.0
            qa = run_chapter_qa(
                project_dir=project_dir,
                final_mp4=final,
                section_reports=chapter_report["sections"],
                chapter_manifest=chapter_manifest,
            )
            final_video_qa = run_final_video_qa(
                project_dir=project_dir,
                final_mp4=final,
                chapter_report=chapter_report,
            )
            _write_json(meta / "final_video_qa.json", final_video_qa)
            compose_report = retry_result.get("compose_report") or compose_report

        chapter_report["qa"] = qa
        chapter_report["final_video_qa"] = final_video_qa
        chapter_report["retry_history"] = retry_history
        chapter_report["final_chapter_mp4"] = str(final)
        chapter_report["named_chapter_mp4"] = (
            str(named_final) if named_final.is_file() else str(final)
        )
        chapter_report["actual_duration_seconds"] = duration
        chapter_report["success"] = bool(qa.get("passed")) and bool(
            final_video_qa.get("passed")
        )
        chapter_report["closed_captions"] = (
            "remotion_burned_plus_soft"
            if compose_report.get("compose_engine") == "remotion"
            else "section_ffmpeg_burn_plus_soft"
        )
        chapter_report["title_cards"] = True
        chapter_report["text_overlays"] = True
        chapter_report["compose_engine"] = compose_report.get(
            "compose_engine", "ffmpeg_pillow"
        )
        chapter_report["compose_report"] = compose_report
        chapter_report["caption_delivery"] = compose_report.get("caption_delivery")
        chapter_report["note"] = (
            "Step 8: consumes Step 7 chapter_storyboard.json as source of truth. "
            "Remotion owns learner text/CC; Qwen/Wan never paint educational text. "
            "Audio-led timing; single-pass resize; selective shot retry on QA fail."
        )
        render_report = {
            "version": "1.0",
            "outputs": [
                {
                    "path": _rel(project_dir, final),
                    "named_path": _rel(project_dir, named_final)
                    if named_final.is_file()
                    else None,
                    "format": "mp4",
                    "codec": "h264",
                    "audio_codec": "aac",
                    "resolution": (
                        f"{PROJECT_RESOLUTION['target_width']}x"
                        f"{PROJECT_RESOLUTION['target_height']}"
                    ),
                    "fps": PROJECT_RESOLUTION["fps"],
                    "duration_seconds": duration,
                    "platform_target": "educational_chapter",
                }
            ],
            "render_time_seconds": round(time.time() - started, 2),
            "verification_notes": [
                "One final_chapter.mp4 + deterministic Class_N_Chapter_NN_Title.mp4",
                (
                    "Remotion CaptionOverlay + chapter SRT soft mux"
                    if compose_report.get("compose_engine") == "remotion"
                    else "Section FFmpeg burned captions + soft track"
                ),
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
            f"Assembled {len(section_mp4s)}/{len(packages)} sections"
        )

    chapter_report["elapsed_seconds"] = round(time.time() - started, 2)
    prod_path = write_production_report(project_dir, chapter_report)
    chapter_report["production_report"] = str(prod_path)
    _write_json(meta / "chapter_report.json", chapter_report)
    return chapter_report


# ─────────────────────────────────────────────────────────────────────────────
# Step 7 — offline scene/shot planning (no paid APIs)
# ─────────────────────────────────────────────────────────────────────────────


def plan_chapter_scenes(
    *,
    textbook_lesson_path: Path,
    teaching_plan_path: Path,
    project_dir: Path,
    section_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Full chapter scene/shot plan from textbook + teaching plan.

    Does not call Qwen, Wan, or TTS. Writes storyboard + section packages
    that later generation stages consume directly.
    """
    from lib.educational_chapter.storyboard import build_and_validate_chapter_storyboard

    project_dir = Path(project_dir)
    meta = project_dir / "meta"
    sections_root = project_dir / "sections"
    artifacts_dir = project_dir / "artifacts"
    for d in (meta, sections_root, artifacts_dir):
        d.mkdir(parents=True, exist_ok=True)

    textbook = json.loads(Path(textbook_lesson_path).read_text(encoding="utf-8"))
    plan = json.loads(Path(teaching_plan_path).read_text(encoding="utf-8"))
    if section_ids:
        wanted = set(section_ids)
        plan = {
            **plan,
            "sections": [s for s in (plan.get("sections") or []) if s.get("id") in wanted],
        }

    lesson_title = (
        plan.get("lesson_title")
        or (textbook.get("lesson") or {}).get("title")
        or "Lesson"
    )
    started = time.time()
    bundle = build_and_validate_chapter_storyboard(
        textbook_lesson=textbook,
        teaching_plan=plan,
        project_dir=project_dir,
    )
    packages = list(bundle.get("packages") or [])
    script, scene_plan = _build_script_and_scene_plan(
        lesson_title=str(lesson_title),
        packages=packages,
    )
    _write_json(artifacts_dir / "script.json", script)
    _write_json(artifacts_dir / "scene_plan.json", scene_plan)

    qa = bundle.get("qa") or {}
    storyboard = bundle.get("storyboard") or {}
    report = {
        "stage": "scene_plan",
        "success": not bool(qa.get("blocking")),
        "paid_api_called": False,
        "lesson_title": lesson_title,
        "chapter_id": storyboard.get("chapter_id"),
        "totals": storyboard.get("totals"),
        "qa": {
            "status": qa.get("status"),
            "passed": qa.get("passed"),
            "blocking": qa.get("blocking"),
            "errors": qa.get("errors"),
            "warnings": qa.get("warnings"),
        },
        "artifacts": {
            **(bundle.get("artifacts") or {}),
            "script": str(artifacts_dir / "script.json"),
            "scene_plan": str(artifacts_dir / "scene_plan.json"),
        },
        "no_target_duration": True,
        "duration_seconds": round(time.time() - started, 2),
    }
    _write_json(meta / "scene_plan_report.json", report)
    return report


# ─────────────────────────────────────────────────────────────────────────────
# Idempotent / resumable wrapper (Step 1 of the resumable-pipeline plan)
#
# This wrapper is what CLIs and agents should call. It preserves the exact
# signature of ``run_chapter`` and adds:
#
#   1. A cross-platform project lock (only one runner per project at a time).
#   2. Stage sentinels: if the ``chapter`` stage's inputs_hash matches an
#      existing completed sentinel and the outputs still exist on disk, we
#      return the cached report and make zero API calls.
#   3. Manual retry: ``retry_stages`` invalidates the named stages plus any
#      downstream stages before running.
#
# The wrapper deliberately does NOT change any generation, prompt, TTS,
# render, or model behavior — those are Steps 2+ of the plan.
# ─────────────────────────────────────────────────────────────────────────────

# Files the ``chapter`` stage produces on success. Missing outputs
# force a re-run even if the sentinel says the stage completed.
def _chapter_outputs(project_dir: Path) -> dict[str, Path]:
    return {
        "final_chapter_mp4": project_dir / "renders" / "final_chapter.mp4",
        "chapter_report": project_dir / "meta" / "chapter_report.json",
    }


def _chapter_inputs_hash(
    *,
    textbook_lesson_path: Path,
    teaching_plan_path: Path,
    generation_mode: str,
    section_ids: list[str] | None,
    parallel_sections: bool,
    max_parallel_workers: int,
    storyboard_hash: str | None = None,
) -> str:
    """Deterministic hash of the inputs to the ``chapter`` stage."""
    return compute_inputs_hash(
        {
            "textbook_lesson_path": Path(textbook_lesson_path),
            "teaching_plan_path": Path(teaching_plan_path),
            "generation_mode": generation_mode.upper(),
            "section_ids": sorted(section_ids) if section_ids else None,
            "parallel_sections": bool(parallel_sections),
            "max_parallel_workers": int(max_parallel_workers),
            "storyboard_hash": storyboard_hash,
        },
        file_keys={"textbook_lesson_path", "teaching_plan_path"},
    )


def run_chapter_with_stages(
    *,
    textbook_lesson_path: Path,
    teaching_plan_path: Path,
    project_dir: Path,
    generation_mode: str = "DRY_RUN",
    resume: bool = True,
    section_ids: list[str] | None = None,
    parallel_sections: bool = False,
    max_parallel_workers: int = 3,
    retry_stages: list[str] | None = None,
    force: bool = False,
    stale_lock_seconds: float | None = None,
) -> dict[str, Any]:
    """Idempotent, resumable, lock-protected wrapper around :func:`run_chapter`.

    Parameters mirror ``run_chapter`` plus:

    ``retry_stages``
        Named stages to invalidate before running (downstream stages are also
        invalidated).
    ``force``
        Ignore any existing sentinel and re-run from scratch. Equivalent to
        ``retry_stages=EDUCATIONAL_CHAPTER_STAGES``.
    ``stale_lock_seconds``
        Override the default stale-lock threshold (useful for tests).
    """
    project_dir = Path(project_dir)
    textbook_lesson_path = Path(textbook_lesson_path)
    teaching_plan_path = Path(teaching_plan_path)

    if not textbook_lesson_path.is_file():
        raise FileNotFoundError(f"textbook_lesson_path not found: {textbook_lesson_path}")
    if not teaching_plan_path.is_file():
        raise FileNotFoundError(f"teaching_plan_path not found: {teaching_plan_path}")

    project_dir.mkdir(parents=True, exist_ok=True)

    lock_kwargs: dict[str, Any] = {"stage_hint": "chapter"}
    if stale_lock_seconds is not None:
        lock_kwargs["stale_after_seconds"] = stale_lock_seconds

    with ProjectLock(project_dir, **lock_kwargs):
        # 1) Manual invalidation.
        if force:
            retry_stages = list(EDUCATIONAL_CHAPTER_STAGES)
        for stage in retry_stages or []:
            invalidate_downstream(project_dir, stage, EDUCATIONAL_CHAPTER_STAGES)

        # 2) Compute inputs hash for the chapter stage (includes storyboard SoT).
        from lib.educational_chapter.production import (
            load_approved_storyboard,
            storyboard_inputs_hash,
        )

        sb_hash = None
        try:
            sb = load_approved_storyboard(project_dir, require_qa_pass=False)
            sb_hash = storyboard_inputs_hash(sb)
        except (ValueError, OSError, json.JSONDecodeError):
            sb_hash = None

        inputs_hash = _chapter_inputs_hash(
            textbook_lesson_path=textbook_lesson_path,
            teaching_plan_path=teaching_plan_path,
            generation_mode=generation_mode,
            section_ids=section_ids,
            parallel_sections=parallel_sections,
            max_parallel_workers=max_parallel_workers,
            storyboard_hash=sb_hash,
        )
        outputs = _chapter_outputs(project_dir)

        # 3) Skip when a completed sentinel matches and outputs exist.
        if stage_is_current(
            project_dir,
            "chapter",
            inputs_hash,
            required_outputs=outputs.values(),
        ):
            _log.info(
                "Stage 'chapter' is current (inputs_hash=%s); "
                "skipping generation and returning cached report.",
                inputs_hash[:12],
            )
            report_path = outputs["chapter_report"]
            try:
                cached = json.loads(report_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                cached = {}
            cached["resumed_from_sentinel"] = True
            cached["api_calls"] = 0
            cached["inputs_hash"] = inputs_hash
            return cached

        # 4) Run the stage. ``run_chapter`` still performs its own
        #    per-section / per-shot resume internally.
        started = time.time()
        try:
            report = run_chapter(
                textbook_lesson_path=textbook_lesson_path,
                teaching_plan_path=teaching_plan_path,
                project_dir=project_dir,
                generation_mode=generation_mode,
                resume=resume,
                section_ids=section_ids,
                parallel_sections=parallel_sections,
                max_parallel_workers=max_parallel_workers,
            )
        except Exception as exc:  # noqa: BLE001
            # Record a failed sentinel so ``status`` can report it. The
            # sentinel status="failed" means the next run will re-execute.
            write_sentinel(
                project_dir,
                "chapter",
                inputs_hash=inputs_hash,
                status="failed",
                started_at=started,
                ended_at=time.time(),
                errors=[repr(exc)],
            )
            raise

        # 5) Write the sentinel iff the report claims success AND the outputs
        #    are actually on disk. Anything else = failed sentinel.
        outputs_present = all(p.exists() for p in outputs.values())
        if bool(report.get("success")) and outputs_present:
            write_sentinel(
                project_dir,
                "chapter",
                inputs_hash=inputs_hash,
                status="completed",
                started_at=started,
                ended_at=time.time(),
                outputs={k: str(v) for k, v in outputs.items()},
                warnings=list(report.get("blockers") or []),
            )
        else:
            write_sentinel(
                project_dir,
                "chapter",
                inputs_hash=inputs_hash,
                status="failed",
                started_at=started,
                ended_at=time.time(),
                errors=list(report.get("blockers") or []) or ["outputs missing on disk"],
            )

        report["inputs_hash"] = inputs_hash
        return report


def get_pipeline_status(project_dir: Path) -> dict[str, Any]:
    """Return a compact status snapshot for the ``status`` CLI.

    Includes each stage sentinel, plus lock state if a run is in progress.
    Kept import-free of Backlot checkpoint validation so a stale project
    with a broken schema can still be inspected.
    """
    from lib.pipeline_state import LOCK_FILENAME, LockInfo, list_stage_sentinels  # local

    project_dir = Path(project_dir)
    stages = list_stage_sentinels(project_dir)

    lock_path = project_dir / LOCK_FILENAME
    lock: dict[str, Any] | None = None
    if lock_path.is_file():
        try:
            data = json.loads(lock_path.read_text(encoding="utf-8"))
            lock = {
                "pid": data.get("pid"),
                "host": data.get("host"),
                "acquired_at": data.get("acquired_at"),
                "stage_hint": data.get("stage_hint"),
            }
        except (json.JSONDecodeError, OSError):
            lock = {"error": "unreadable"}

    outputs = _chapter_outputs(project_dir)
    return {
        "project_dir": str(project_dir),
        "known_stages": list(EDUCATIONAL_CHAPTER_STAGES),
        "sentinels": stages,
        "lock": lock,
        "outputs_present": {k: v.exists() for k, v in outputs.items()},
    }

