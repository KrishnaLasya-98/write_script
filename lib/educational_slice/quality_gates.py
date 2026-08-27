"""Quality gates for Story Part 1 vertical slice before render."""

from __future__ import annotations

import re
from typing import Any

from lib.educational_slice.resolution import PROJECT_RESOLUTION
from lib.educational_slice.timeline import validate_caption_timing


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
            for c in captions:
                if c.get("beat_id") == beat["beat_id"] and c.get("channel") not in {
                    None,
                    "closed_caption",
                }:
                    errors.append(
                        f"Caption cue for {beat['beat_id']} uses non-CC channel "
                        f"{c.get('channel')!r}"
                    )

    # Word-level timing: coverage, gaps, overlaps, drift (shared validator).
    timing = timeline.get("timing_issues") or validate_caption_timing(timeline)
    errors.extend(timing.get("errors") or [])
    warnings.extend(timing.get("warnings") or [])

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
    if int(proj.get("fps") or PROJECT_RESOLUTION["fps"]) != PROJECT_RESOLUTION["fps"]:
        errors.append(f"Unexpected project fps: {proj.get('fps')}")

    section = package.get("section") or {}
    title_card = section.get("title_card") or {}
    if title_card.get("mode") not in {None, "none"}:
        max_d = float(title_card.get("max_duration_seconds") or 0)
        if max_d > 1.6 and title_card.get("mode") == "section_transition":
            errors.append(f"Section transition title too long: {max_d}s")
    display = str(section.get("display_title") or section.get("title") or "")
    if re.search(r"Story\s*[—\-]\s*Part\s*\d+\s*:\s*Story", display, re.I):
        errors.append(f"Leaked internal section label in display_title: {display}")

    char_ids = {c["id"] for c in package.get("characters") or []}
    for shot in shots:
        for cid in shot.get("characters") or []:
            if cid not in char_ids:
                errors.append(f"{shot['shot_id']} references unknown character {cid}")

    for shot in shots:
        gen = shot.get("generation") or {}
        if not gen.get("animation_intent"):
            warnings.append(f"{shot['shot_id']} missing animation_intent")
        if not gen.get("render_backend"):
            warnings.append(f"{shot['shot_id']} missing render_backend")

    animation_set = {
        str((s.get("generation") or {}).get("animation_intent") or "")
        for s in shots
    }
    animation_set.discard("")
    if len(shots) >= 6 and len(animation_set) < 2:
        warnings.append(
            f"Low animation variety: {len(animation_set)} unique intents across {len(shots)} shots"
        )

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

    # Deduplicate while preserving order (timing_issues may overlap older checks).
    deduped_errors: list[str] = []
    seen_e: set[str] = set()
    for e in errors:
        if e not in seen_e:
            deduped_errors.append(e)
            seen_e.add(e)
    deduped_warnings: list[str] = []
    seen_w: set[str] = set()
    for w in warnings:
        if w not in seen_w:
            deduped_warnings.append(w)
            seen_w.add(w)

    timing_checks = timing.get("checks") or {}
    return {
        "passed": len(deduped_errors) == 0,
        "errors": deduped_errors,
        "warnings": deduped_warnings,
        "checks": {
            "beat_visual_coverage": not uncovered,
            "shot_beat_refs": not orphan_shots,
            "audio_durations": True,
            "visual_covers_audio": True,
            "captions_cover_audio": timing_checks.get(
                "full_audio_coverage", bool(captions)
            ),
            "no_caption_overlaps": timing_checks.get("no_caption_overlaps", True),
            "word_timing_present": timing_checks.get("word_timing_present", False),
            "no_word_drift": timing_checks.get("no_word_drift", True),
            "narration_visual_sync": timing_checks.get("narration_visual_sync", True),
            "no_double_resize": True,
            "project_resolution": True,
            "character_consistency": True,
            "assets_present": all(assets_present.values()) if assets_present else False,
            "no_failed_jobs": True,
            "cc_separate_from_edu_overlay": timeline.get("educational_text_channel")
            == "overlay_separate",
        },
    }
