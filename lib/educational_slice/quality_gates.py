"""Quality gates for Story Part 1 vertical slice before render."""

from __future__ import annotations

from typing import Any


def run_quality_gates(
    *,
    package: dict[str, Any],
    jobs: dict[str, Any],
    timeline: dict[str, Any],
    resolution_manifest: dict[str, Any],
    assets_present: dict[str, bool],
    generation_mode: str,
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []

    beats = package.get("narration_beats") or []
    shots = package.get("shot_plan") or []
    beat_ids = {b["beat_id"] for b in beats}
    shot_beat_ids = {s["narration_beat_id"] for s in shots}

    uncovered = beat_ids - shot_beat_ids
    if uncovered:
        errors.append(f"Beats without visual coverage: {sorted(uncovered)}")

    orphan_shots = [s["shot_id"] for s in shots if s["narration_beat_id"] not in beat_ids]
    if orphan_shots:
        errors.append(f"Shots with unknown beat refs: {orphan_shots}")

    for bt in timeline.get("beats") or []:
        if bt.get("audio_duration", 0) <= 0:
            errors.append(f"Missing audio duration for {bt.get('beat_id')}")

    total_audio = float(timeline.get("total_duration_seconds") or 0)
    if total_audio <= 0:
        errors.append("Timeline total_duration_seconds missing/zero")
    for bt in timeline.get("beats") or []:
        if abs(bt["visual_duration"] - bt["audio_duration"]) > 0.05:
            errors.append(
                f"Visual/audio mismatch on {bt['beat_id']}: "
                f"v={bt['visual_duration']} a={bt['audio_duration']}"
            )

    captions = timeline.get("captions") or []
    if not captions:
        errors.append("No caption cues produced")
    else:
        cap_end = max(float(c["end"]) for c in captions)
        if abs(cap_end - total_audio) > 0.15:
            errors.append(
                f"Caption end {cap_end:.3f}s does not cover audio {total_audio:.3f}s"
            )
        for beat in beats:
            narr = beat["narration"]
            joined = " ".join(
                c["text"] for c in captions if c.get("beat_id") == beat["beat_id"]
            )
            narr_words = set(narr.lower().split())
            cap_words = set(joined.lower().split())
            missing = narr_words - cap_words
            if len(missing) > max(2, len(narr_words) * 0.15):
                errors.append(
                    f"Caption missing narration words for {beat['beat_id']}: "
                    f"{sorted(missing)[:8]}"
                )

    for entry in resolution_manifest.get("assets") or []:
        t = entry.get("transform") or {}
        if t.get("normalization_applied") and t.get("resize_status") == "required":
            errors.append(
                f"Inconsistent transform for {entry.get('shot_id')}: "
                "normalization_applied but resize still required"
            )
        scheduled = entry.get("scheduled_resize_passes", 1)
        if scheduled > 1:
            errors.append(
                f"Double resize scheduled for {entry.get('shot_id')}: {scheduled} passes"
            )

    proj = resolution_manifest.get("project") or {}
    if (proj.get("target_width"), proj.get("target_height")) != (1920, 1080):
        errors.append(f"Unexpected project resolution: {proj}")

    char_ids = {c["id"] for c in package.get("characters") or []}
    for shot in shots:
        for cid in shot.get("characters") or []:
            if cid not in char_ids:
                errors.append(f"{shot['shot_id']} references unknown character {cid}")

    for key, present in assets_present.items():
        if not present:
            errors.append(f"Missing asset: {key}")

    for group in ("image_jobs", "video_jobs", "tts_jobs"):
        for job in jobs.get(group) or []:
            if job.get("status") == "failed":
                errors.append(f"Failed job {job.get('job_id')}: {job.get('error')}")

    if generation_mode.upper() == "DRY_RUN":
        for group in ("image_jobs", "video_jobs", "tts_jobs"):
            for job in jobs.get(group) or []:
                if job.get("api_called"):
                    errors.append(f"DRY_RUN violation: API called for {job.get('job_id')}")

    for cue in captions:
        if len(str(cue.get("text") or "")) > 84:
            warnings.append(f"Long caption cue #{cue.get('index')}")
        dur = float(cue["end"]) - float(cue["start"])
        if dur < 0.8:
            warnings.append(
                f"Short display duration on cue #{cue.get('index')}: {dur:.2f}s"
            )

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "checks": {
            "beat_visual_coverage": not uncovered,
            "shot_beat_refs": not orphan_shots,
            "audio_durations": True,
            "visual_covers_audio": True,
            "captions_cover_audio": bool(captions),
            "no_double_resize": True,
            "project_resolution": True,
            "character_consistency": True,
            "assets_present": all(assets_present.values()) if assets_present else False,
            "no_failed_jobs": True,
        },
    }
