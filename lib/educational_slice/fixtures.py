"""Local fixture media for DRY_RUN (ffmpeg only — no paid APIs)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from lib.educational_slice.resolution import PROJECT_RESOLUTION, build_asset_transform, mark_normalized


def _run_ffmpeg(args: list[str]) -> None:
    cmd = ["ffmpeg", "-y", *args]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr[-2000:] or "ffmpeg failed")


def make_mock_narration_wav(path: Path, duration_seconds: float) -> None:
    """Synthetic mono WAV (soft tone) matching planned narration duration."""
    path.parent.mkdir(parents=True, exist_ok=True)
    dur = max(0.5, float(duration_seconds))
    _run_ffmpeg(
        [
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=220:sample_rate=24000:duration={dur:.3f}",
            "-af",
            "volume=0.15",
            str(path),
        ]
    )


def make_mock_shot_video(
    path: Path,
    *,
    duration_seconds: float,
    label: str,
    color: str = "0x2A4A6A",
) -> dict[str, Any]:
    """Create a 1920x1080 placeholder clip already at project resolution (no second resize)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    w = PROJECT_RESOLUTION["target_width"]
    h = PROJECT_RESOLUTION["target_height"]
    fps = PROJECT_RESOLUTION["fps"]
    dur = max(0.5, float(duration_seconds))
    # Draw label for visual QA of dry-run sync
    safe_label = label.replace(":", " ").replace("'", "")[:40]
    _run_ffmpeg(
        [
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s={w}x{h}:d={dur:.3f}:r={fps}",
            "-vf",
            (
                f"drawtext=text='{safe_label}':fontsize=48:fontcolor=white:"
                f"x=(w-text_w)/2:y=(h-text_h)/2"
            ),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-t",
            f"{dur:.3f}",
            str(path),
        ]
    )
    transform = build_asset_transform(
        asset_kind="video",
        native_width=w,
        native_height=h,
        target_width=w,
        target_height=h,
    )
    # Already at target — mark as normalized without a resize pass
    transform = mark_normalized(transform)
    transform["resize_status"] = "not_required"
    transform["dry_run_fixture"] = True
    return transform


# Distinct colors per shot for dry-run visual debugging
SHOT_COLORS = {
    "shot_01": "0x3D6B4F",
    "shot_02": "0x5A4A2A",
    "shot_03": "0x2A4A6A",
    "shot_04": "0x4A2A5A",
}
