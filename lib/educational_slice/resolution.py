"""Project resolution and single-pass transform governance for educational slices."""

from __future__ import annotations

from typing import Any


# Final project canvas for Story Part 1 vertical slice (chosen once).
PROJECT_RESOLUTION = {
    "target_width": 1920,
    "target_height": 1080,
    "aspect_ratio": "16:9",
    "fps": 30,
}

# Native generation sizes for LIVE providers (documented; DRY_RUN fixtures match target).
GENERATION_NATIVE = {
    "image": {"native_width": 1024, "native_height": 576, "aspect_ratio": "16:9"},
    "video": {"native_width": 1024, "native_height": 576, "aspect_ratio": "16:9"},
}


def build_asset_transform(
    *,
    asset_kind: str,
    native_width: int,
    native_height: int,
    target_width: int | None = None,
    target_height: int | None = None,
) -> dict[str, Any]:
    """Decide whether a single normalize step is required. Never schedule double resize."""
    tw = int(target_width or PROJECT_RESOLUTION["target_width"])
    th = int(target_height or PROJECT_RESOLUTION["target_height"])
    needs_scale = (native_width, native_height) != (tw, th)
    return {
        "asset_kind": asset_kind,
        "native_width": native_width,
        "native_height": native_height,
        "target_width": tw,
        "target_height": th,
        "aspect_ratio": PROJECT_RESOLUTION["aspect_ratio"],
        "resize_status": "required" if needs_scale else "not_required",
        "normalization_applied": False,  # flipped true after the single normalize pass
        "upscale_required": needs_scale and (native_width < tw or native_height < th),
        "transform_once": {
            "mode": "scale_pad" if needs_scale else "identity",
            "filter": (
                f"scale={tw}:{th}:force_original_aspect_ratio=decrease,"
                f"pad={tw}:{th}:(ow-iw)/2:(oh-ih)/2,setsar=1"
                if needs_scale
                else None
            ),
        },
        "forbid_downstream_resize": True,
    }


def mark_normalized(transform: dict[str, Any]) -> dict[str, Any]:
    out = dict(transform)
    out["normalization_applied"] = True
    out["resize_status"] = "applied_once"
    return out


def assert_no_double_resize(transform: dict[str, Any], *, stage: str) -> None:
    if transform.get("normalization_applied") and stage in {
        "edit",
        "compose",
        "stitch",
        "remotion",
    }:
        raise ValueError(
            f"Double resize blocked at stage={stage}: asset already normalized "
            f"to {transform.get('target_width')}x{transform.get('target_height')}"
        )
