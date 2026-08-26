"""Generation job manifests (DRY_RUN writes jobs; LIVE executes them)."""

from __future__ import annotations

from typing import Any

from lib.educational_slice.resolution import GENERATION_NATIVE, PROJECT_RESOLUTION, build_asset_transform


def build_generation_jobs(package: dict[str, Any], *, generation_mode: str) -> dict[str, Any]:
    """Build image / video / TTS job manifests from the shot plan. No API calls."""
    mode = generation_mode.upper()
    voice = package["voice"]
    jobs: dict[str, Any] = {
        "generation_mode": mode,
        "project_resolution": dict(PROJECT_RESOLUTION),
        "image_jobs": [],
        "video_jobs": [],
        "tts_jobs": [],
        "character_reference_job": None,
    }

    jobs["character_reference_job"] = {
        "job_id": "job_char_ref",
        "status": "planned" if mode == "DRY_RUN" else "pending",
        "provider": "modelslab_image",
        "model": "flux-2-dev",
        "operation": "text_to_image",
        "output_relpath": "assets/images/character_reference.png",
        "prompt": (
            f"{package['style']['image_style']}. Character reference sheet of three "
            "Grade-4 Indian schoolchildren: "
            + "; ".join(c["canonical_description"] for c in package["characters"])
        ),
        "negative_prompt": package["style"]["negative_prompt"],
        "transform": build_asset_transform(
            asset_kind="image",
            native_width=GENERATION_NATIVE["image"]["native_width"],
            native_height=GENERATION_NATIVE["image"]["native_height"],
        ),
        "execute_in_dry_run": False,
    }

    beats = {b["beat_id"]: b for b in package["narration_beats"]}
    for shot in package["shot_plan"]:
        beat = beats[shot["narration_beat_id"]]
        shot_id = shot["shot_id"]
        img_transform = build_asset_transform(
            asset_kind="image",
            native_width=GENERATION_NATIVE["image"]["native_width"],
            native_height=GENERATION_NATIVE["image"]["native_height"],
        )
        vid_transform = build_asset_transform(
            asset_kind="video",
            native_width=GENERATION_NATIVE["video"]["native_width"],
            native_height=GENERATION_NATIVE["video"]["native_height"],
        )
        jobs["image_jobs"].append(
            {
                "job_id": f"job_img_{shot_id}",
                "shot_id": shot_id,
                "status": "planned" if mode == "DRY_RUN" else "pending",
                "provider": "modelslab_image",
                "model": "flux-2-dev",
                "operation": "text_to_image",
                "prompt": shot["image_prompt"],
                "negative_prompt": package["style"]["negative_prompt"],
                "width": GENERATION_NATIVE["image"]["native_width"],
                "height": GENERATION_NATIVE["image"]["native_height"],
                "output_relpath": f"assets/images/{shot_id}.png",
                "normalized_relpath": f"assets/images_normalized/{shot_id}.png",
                "character_ids": shot["characters"],
                "location_id": shot["environment"],
                "transform": img_transform,
                "execute_in_dry_run": False,
            }
        )
        jobs["video_jobs"].append(
            {
                "job_id": f"job_vid_{shot_id}",
                "shot_id": shot_id,
                "status": "planned" if mode == "DRY_RUN" else "pending",
                "provider": "modelslab_video",
                "model": "ltx-2.3",
                "operation": "image_to_video",
                "prompt": shot["video_prompt"],
                "depends_on": [f"job_img_{shot_id}"],
                "reference_image_relpath": f"assets/images/{shot_id}.png",
                "fps": 16,
                "num_frames": 81,
                "output_relpath": f"assets/videos/{shot_id}.mp4",
                "normalized_relpath": f"assets/videos_normalized/{shot_id}.mp4",
                "transform": vid_transform,
                "execute_in_dry_run": False,
            }
        )
        jobs["tts_jobs"].append(
            {
                "job_id": f"job_tts_{shot_id}",
                "shot_id": shot_id,
                "beat_id": beat["beat_id"],
                "status": "planned" if mode == "DRY_RUN" else "pending",
                "provider": voice["provider"],
                "model": voice["model"],
                "voice": voice["voice"],
                "language_type": voice["language_type"],
                "text": beat["narration"],
                "estimated_duration_seconds": beat["estimated_duration_seconds"],
                "output_relpath": f"assets/audio/{shot_id}.wav",
                "locked_voice": True,
                "execute_in_dry_run": False,
                "dry_run_fixture": True,
            }
        )
    return jobs
