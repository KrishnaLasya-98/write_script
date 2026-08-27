"""Chapter-level QA before marking final_chapter.mp4 complete."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from lib.educational_chapter.display_titles import title_card_violates_policy
from lib.educational_slice.resolution import PROJECT_RESOLUTION

_INTERNAL_LABEL = re.compile(r"Story\s*[—\-]\s*Part\s*\d+\s*:\s*Story", re.I)


def _ffprobe(path: Path) -> dict[str, Any]:
    out: dict[str, Any] = {"path": str(path)}
    if not path.is_file():
        out["exists"] = False
        return out
    out["exists"] = True
    for key, args in (
        ("duration", ["-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1"]),
        ("width", ["-select_streams", "v:0", "-show_entries", "stream=width", "-of", "default=noprint_wrappers=1:nokey=1"]),
        ("height", ["-select_streams", "v:0", "-show_entries", "stream=height", "-of", "default=noprint_wrappers=1:nokey=1"]),
        ("fps", ["-select_streams", "v:0", "-show_entries", "stream=avg_frame_rate,r_frame_rate", "-of", "json"]),
    ):
        proc = subprocess.run(
            ["ffprobe", "-v", "error", *args, str(path)],
            capture_output=True,
            text=True,
        )
        if key == "fps":
            try:
                data = json.loads(proc.stdout)
                streams = data.get("streams") or [{}]
                st = streams[0]
                parsed: float | None = None
                for field in ("avg_frame_rate", "r_frame_rate"):
                    parsed = _parse_fps(str(st.get(field) or ""))
                    if parsed and parsed < 90:
                        break
                    parsed = None
                out[key] = str(parsed) if parsed else None
            except json.JSONDecodeError:
                out[key] = None
        else:
            out[key] = proc.stdout.strip() if proc.returncode == 0 else None
    return out


def _parse_fps(fps_str: str | None) -> float | None:
    if not fps_str or fps_str == "0/0":
        return None
    if "/" in fps_str:
        num, den = fps_str.split("/", 1)
        try:
            return float(num) / float(den)
        except (ValueError, ZeroDivisionError):
            return None
    try:
        return float(fps_str)
    except ValueError:
        return None


def run_chapter_qa(
    *,
    project_dir: Path,
    final_mp4: Path | None,
    section_reports: list[dict[str, Any]],
    chapter_manifest: dict[str, Any] | None = None,
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    fixed_checks: list[str] = []

    project_dir = Path(project_dir)
    pre_existing: list[str] = []
    weak_shots: list[str] = []
    quality_scores: list[float] = []
    parallax_profiles: set[str] = set()
    animation_intents: set[str] = set()

    # Pre-revision failures (detected from prior run metadata)
    for rep in section_reports:
        sid = rep.get("section_id") or "?"
        for w in rep.get("warnings") or []:
            if "I2V" in w or "hold_still" in w or "Ken Burns" in w:
                pre_existing.append(f"{sid}: {w[:120]}")
        shot_rows = rep.get("shots") or []
        if not isinstance(shot_rows, list):
            shot_rows = []
        for shot in shot_rows:
            if not isinstance(shot, dict):
                continue
            if shot.get("video_op") in {"ken_burns", "hold_still"}:
                pre_existing.append(
                    f"{sid}/{shot.get('shot_id')}: fallback {shot.get('video_op')}"
                )
            vq = shot.get("visual_quality") or {}
            if vq.get("score") is not None:
                quality_scores.append(float(vq["score"]))
            if vq.get("weak_shot"):
                weak_shots.append(f"{sid}/{shot.get('shot_id')}: score={vq.get('score')}")
            if shot.get("parallax_profile"):
                parallax_profiles.add(str(shot["parallax_profile"]))
            if shot.get("animation_intent"):
                animation_intents.add(str(shot["animation_intent"]))
            op = shot.get("video_op") or ""
            if op in {"parallax_fallback", "ken_burns", "hold_still"}:
                if str(shot.get("animation_intent") or "").startswith("i2v"):
                    warnings.append(
                        f"{sid}/{shot.get('shot_id')}: I2V intent but got {op} fallback"
                    )
        title = rep.get("title_card_title") or ""
        if title_card_violates_policy(str(title)):
            pre_existing.append(f"{sid}: leaked internal title '{title}'")
        if rep.get("title_card_duration", 0) > 2.0:
            pre_existing.append(f"{sid}: long title card {rep.get('title_card_duration')}s")

    if quality_scores and sum(quality_scores) / len(quality_scores) < 0.55:
        warnings.append(
            f"Low average visual quality score: {sum(quality_scores)/len(quality_scores):.2f}"
        )
    if len(parallax_profiles) <= 1 and len(quality_scores) > 8:
        warnings.append("Repetitive parallax motion — only one profile used across chapter")

    for rep in section_reports:
        sid = rep.get("section_id") or "?"
        if rep.get("has_title_card") and rep.get("title_card_mode") == "none":
            warnings.append(f"{sid}: title card flag inconsistent")
        for w in rep.get("warnings") or []:
            if "wallet exhausted" in w.lower():
                warnings.append(f"{sid}: {w[:100]}")

    if final_mp4 and final_mp4.is_file():
        probe = _ffprobe(final_mp4)
        dur = float(probe.get("duration") or 0)
        w = int(probe.get("width") or 0)
        h = int(probe.get("height") or 0)
        fps = _parse_fps(probe.get("fps"))
        if (w, h) != (1920, 1080):
            errors.append(f"Final resolution {w}x{h}, expected 1920x1080")
        else:
            fixed_checks.append("resolution_1920x1080")
        if fps and abs(fps - PROJECT_RESOLUTION["fps"]) > 1.0:
            errors.append(f"Final fps {fps:.2f}, expected {PROJECT_RESOLUTION['fps']}")
        else:
            fixed_checks.append("fps_standard")
        if dur <= 0:
            errors.append("Final video duration zero/missing")
    else:
        errors.append("final_chapter.mp4 missing")

    # Scan section reports for policy compliance
    for rep in section_reports:
        sid = rep.get("section_id") or "?"
        mode = rep.get("title_card_mode")
        if mode == "chapter_opener" and sid != "section-01":
            warnings.append(f"{sid}: chapter opener on non-first section")
        if rep.get("title_card_duration", 0) > 1.6 and mode == "section_transition":
            errors.append(f"{sid}: section transition too long ({rep['title_card_duration']:.1f}s)")
        if not rep.get("has_closed_captions"):
            errors.append(f"{sid}: missing CC")
        if rep.get("success") is False:
            errors.append(f"{sid}: section render failed")

    qa_path = project_dir / "meta" / "chapter_qa.json"
    result = {
        "passed": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "pre_revision_failures": pre_existing,
        "fixed_checks": fixed_checks,
        "visual_quality": {
            "average_score": round(sum(quality_scores) / len(quality_scores), 3)
            if quality_scores
            else None,
            "weak_shots": weak_shots[:20],
            "unique_parallax_profiles": sorted(parallax_profiles),
            "unique_animation_intents": sorted(animation_intents),
        },
        "final_probe": _ffprobe(final_mp4) if final_mp4 else {},
    }
    qa_path.parent.mkdir(parents=True, exist_ok=True)
    qa_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result
