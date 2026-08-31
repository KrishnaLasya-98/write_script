"""Render router — dispatch shots to I2V, T2V, or purposeful parallax motion.

Replaces one-size-fits-all Ken Burns with narration-motivated animation profiles.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Callable

from lib.educational_slice.resolution import PROJECT_RESOLUTION

RunFfmpeg = Callable[[list[str]], None]
RunI2v = Callable[..., Any]
RunT2v = Callable[..., Any]


def _parallax_filter(profile: str, *, duration: float, fps: int) -> str:
    """Build ffmpeg zoompan filter for purposeful 2.5D motion."""
    frames = max(int(fps * 2), int(duration * fps))
    base = "scale=2200:1238:force_original_aspect_ratio=increase,"

    profiles: dict[str, tuple[str, str, str]] = {
        # z_expr, x_expr, y_expr
        "parallax_push_in": (
            f"min(1.15,1+0.15*on/{frames})",
            "iw/2-(iw/zoom/2)",
            "ih/2-(ih/zoom/2)",
        ),
        "parallax_close_push": (
            f"min(1.22,1+0.22*on/{frames})",
            "iw/2-(iw/zoom/2)+20*sin(on/40)",
            "ih/2-(ih/zoom/2)",
        ),
        "parallax_pull_out": (
            f"max(1.0,1.15-0.12*on/{frames})",
            "iw/2-(iw/zoom/2)",
            "ih/2-(ih/zoom/2)",
        ),
        "parallax_establish": (
            f"min(1.10,1+0.10*on/{frames})",
            f"max(0,(iw-iw/zoom)*on/{frames})",
            "ih/2-(ih/zoom/2)",
        ),
        "parallax_pan_left": (
            "1.08",
            f"max(0,(iw-iw/zoom)*on/{frames})",
            "ih/2-(ih/zoom/2)",
        ),
        "parallax_pan_right": (
            "1.08",
            f"max(0,(iw-iw/zoom)*(1-on/{frames}))",
            "ih/2-(ih/zoom/2)",
        ),
        "parallax_reveal_up": (
            f"min(1.12,1+0.08*on/{frames})",
            "iw/2-(iw/zoom/2)",
            f"max(0,(ih-ih/zoom)*(1-on/{frames}))",
        ),
        "parallax_orbit": (
            f"min(1.12,1+0.08*on/{frames})",
            f"iw/2-(iw/zoom/2)+30*sin(on/30)",
            "ih/2-(ih/zoom/2)+15*cos(on/45)",
        ),
        "parallax_hold": (
            "1.02",
            "iw/2-(iw/zoom/2)",
            "ih/2-(ih/zoom/2)",
        ),
        "edu_card_hold": (
            "1.01",
            "iw/2-(iw/zoom/2)",
            "ih/2-(ih/zoom/2)",
        ),
    }

    key = profile if profile in profiles else "parallax_push_in"
    z, x, y = profiles[key]
    return (
        f"{base}zoompan=z='{z}':x='{x}':y='{y}':"
        f"d={frames}:s=1920x1080:fps={fps},setsar=1"
    )


def render_parallax_from_still(
    img_path: Path,
    vid_path: Path,
    *,
    profile: str,
    duration: float,
    run_ffmpeg: RunFfmpeg,
) -> None:
    """Purposeful 2.5D camera move from a still — not generic Ken Burns."""
    dur = max(2.5, float(duration))
    fps = int(PROJECT_RESOLUTION["fps"])
    vf = _parallax_filter(profile, duration=dur, fps=fps)
    run_ffmpeg(
        [
            "-loop",
            "1",
            "-i",
            str(img_path),
            "-t",
            f"{dur:.3f}",
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(vid_path),
        ]
    )


def resolve_parallax_profile(animation_intent: str, camera: dict[str, str] | None) -> str:
    """Map animation_intent to parallax profile; fall back to camera movement."""
    if animation_intent.startswith("parallax_"):
        return animation_intent
    if animation_intent in {"edu_card_hold", "edu_vocab_reveal", "edu_comprehension", "edu_grammar_build"}:
        return "edu_card_hold"
    cam = camera or {}
    move = cam.get("movement") or "slow_push"
    size = cam.get("shot_size") or "medium"
    if size in {"close", "medium_close", "extreme_close"}:
        return "parallax_close_push"
    if move == "slow_orbit":
        return "parallax_orbit"
    if move == "slow_dolly_in":
        return "parallax_establish"
    return "parallax_push_in"


def render_shot_video(
    *,
    shot: dict[str, Any],
    beat: dict[str, Any],
    img_path: Path,
    vid_path: Path,
    image_url: str | None,
    duration: float,
    neg: str,
    i2v_disabled: bool,
    run_ffmpeg: RunFfmpeg,
    run_i2v: RunI2v,
    run_t2v: RunT2v | None = None,
    resume_has_video: bool = False,
) -> dict[str, Any]:
    """Route one shot to the appropriate motion backend."""
    gen = shot.get("generation") or {}
    intents = beat.get("intents") or shot.get("intents") or {}
    animation_intent = str(
        intents.get("animation_intent") or gen.get("animation_intent") or "parallax_push_in"
    )
    render_backend = str(intents.get("render_backend") or gen.get("render_backend") or "ffmpeg_parallax")
    camera = shot.get("camera") or {}
    op = gen.get("video_operation") or "hold_still"
    shot_id = shot.get("shot_id") or "?"

    if resume_has_video and vid_path.is_file():
        return {"status": "resumed", "backend": render_backend, "api_called": False}

    # Educational holds — minimal motion, overlay carries teaching
    if render_backend == "pillow_overlay" or animation_intent.startswith("edu_"):
        profile = resolve_parallax_profile(animation_intent, camera)
        render_parallax_from_still(
            img_path, vid_path, profile=profile, duration=duration, run_ffmpeg=run_ffmpeg
        )
        return {"status": "edu_parallax", "backend": "ffmpeg_parallax", "profile": profile, "api_called": False}

    # T2V for atmosphere / environment without characters
    if render_backend == "modelslab_t2v" and run_t2v and not i2v_disabled:
        t2v_prompt = shot.get("video_prompt") or shot.get("image_prompt") or ""
        result = run_t2v(
            prompt=t2v_prompt,
            vid_path=vid_path,
            neg=neg,
        )
        if getattr(result, "success", False):
            return {
                "status": "t2v",
                "backend": "modelslab_t2v",
                "model": (getattr(result, "data", None) or {}).get("t2v_model"),
                "api_called": True,
            }

    # I2V for character / story motion
    if (
        render_backend == "modelslab_i2v"
        and op == "image_to_video"
        and image_url
        and not i2v_disabled
    ):
        result = run_i2v(
            shot=shot,
            image_url=image_url,
            vid_path=vid_path,
            neg=neg,
        )
        if getattr(result, "success", False):
            return {
                "status": "i2v",
                "backend": "modelslab_i2v",
                "model": (getattr(result, "data", None) or {}).get("i2v_model"),
                "animation_intent": animation_intent,
                "api_called": True,
            }
        err = getattr(result, "error", None)
        return {
            "status": "i2v_failed",
            "backend": "modelslab_i2v",
            "error": err,
            "animation_intent": animation_intent,
            "api_called": True,
        }
    else:
        err = "i2v skipped" if i2v_disabled else "no image_url"

    if render_backend == "modelslab_i2v":
        return {
            "status": "i2v_failed",
            "backend": "modelslab_i2v",
            "error": err,
            "animation_intent": animation_intent,
            "api_called": False,
        }

    # Fallback: purposeful parallax for shots that were never meant to be I2V
    profile = resolve_parallax_profile(animation_intent, camera)
    render_parallax_from_still(
        img_path, vid_path, profile=profile, duration=duration, run_ffmpeg=run_ffmpeg
    )
    return {
        "status": "parallax_fallback",
        "backend": "ffmpeg_parallax",
        "profile": profile,
        "animation_intent": animation_intent,
        "error": err,
        "api_called": False,
    }


def ffprobe_duration(path: Path) -> float:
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
