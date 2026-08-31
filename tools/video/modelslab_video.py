"""ModelsLab Wan 2.2 image-to-video generation."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import requests

from tools.base_tool import (
    BaseTool,
    Determinism,
    ExecutionMode,
    ResourceProfile,
    RetryPolicy,
    ToolResult,
    ToolRuntime,
    ToolStability,
    ToolStatus,
    ToolTier,
)


_TEXT_ENDPOINT = "https://modelslab.com/api/v6/video/text2video_ultra"
_IMAGE_ENDPOINT = "https://modelslab.com/api/v6/video/img2video_ultra"
_MINIMAX_ENDPOINT = "https://modelslab.com/api/v6/video/img2video"
_V7_IMAGE_ENDPOINT = "https://modelslab.com/api/v7/video-fusion/image-to-video"
_V7_TEXT_ENDPOINT = "https://modelslab.com/api/v7/video-fusion/text-to-video"
_V7_FETCH_ENDPOINT = "https://modelslab.com/api/v7/video-fusion/fetch"

_ULTRA_MODELS = {"wan-2.2-i2v", "ltx-2.3"}
_MINIMAX_MODELS = {"h3-minimax-r2v", "h3-minimax-start-end-frame"}
_ALL_MODELS = {"wan-2.2-i2v", "wan2.2", "wan2.1", "ltx-2.3", "h3-minimax-r2v", "h3-minimax-start-end-frame"}
_DEFAULT_I2V_MODEL = "wan-2.2-i2v"
_DEFAULT_T2V_MODEL = "ltx-2.3"

# Single source of truth for the default ModelsLab video timeout.
#
# The educational-chapter section renderer previously duplicated this
# value with a shorter default (180 s) baked into
# ``lib/educational_chapter/section_render.py``, while the tool schema
# advertised 900 s. That mismatch meant every caller had to know which
# module set the effective ceiling. The renderer now imports this
# constant so both sides read the same env var
# (``MODELSLAB_VIDEO_TIMEOUT``) and share one default.
#
# The 180 s default is for generic callers. Educational Wan I2V polls longer
# (``MODELSLAB_I2V_TIMEOUT_SECONDS`` / ``MODELSLAB_VIDEO_I2V_TIMEOUT``).
MODELSLAB_VIDEO_DEFAULT_TIMEOUT_SECONDS: float = float(
    os.environ.get("MODELSLAB_VIDEO_TIMEOUT", "180")
)
MODELSLAB_I2V_TIMEOUT_SECONDS: float = float(
    os.environ.get("MODELSLAB_VIDEO_I2V_TIMEOUT", "900")
)

# First wait before the first poll. Historically this was a hard-coded
# ``max(120, eta)`` sleep that ran *before* the timeout clock started,
# so a 180s deadline had almost nothing left. Both delay and interval
# are now inputs/env, and the clock starts first.
MODELSLAB_VIDEO_DEFAULT_POLL_INTERVAL_SECONDS: float = float(
    os.environ.get("MODELSLAB_VIDEO_POLL_INTERVAL", "5")
)
MODELSLAB_VIDEO_DEFAULT_INITIAL_POLL_DELAY_SECONDS: float = float(
    os.environ.get("MODELSLAB_VIDEO_INITIAL_POLL_DELAY", "5")
)


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def allow_modelslab_model_fallback(inputs: dict[str, Any] | None = None) -> bool:
    """Silent Ultra → seedance hop is off unless the caller/env opts in."""
    if inputs and "allow_model_fallback" in inputs:
        return bool(inputs.get("allow_model_fallback"))
    return _env_flag("MODELSLAB_ALLOW_MODEL_FALLBACK")


def _should_use_ultra(operation: str, model: str, api_variant: str) -> bool:
    variant = str(api_variant or "").strip().lower()
    if variant == "v7" or model in _MINIMAX_MODELS:
        return False
    if model == "wan-2.2-i2v":
        return True
    if operation == "image_to_video" and model in {"wan2.2", "wan2.1"}:
        return _env_flag("MODELSLAB_WAN_I2V_ULTRA")
    if variant == "ultra":
        return True
    return model in _ULTRA_MODELS


def resolve_video_poll_settings(inputs: dict[str, Any] | None = None) -> dict[str, float]:
    """Single source of truth for ModelsLab video poll timing.

    ``timeout_seconds`` is the existing overall deadline
    (``MODELSLAB_VIDEO_TIMEOUT`` / schema default). This function does
    not introduce a second timeout — it only resolves delay/interval
    and clamps the first sleep so it cannot consume the whole budget.
    """
    inputs = inputs or {}
    timeout = float(
        inputs.get("timeout_seconds")
        if inputs.get("timeout_seconds") is not None
        else MODELSLAB_VIDEO_DEFAULT_TIMEOUT_SECONDS
    )
    interval = float(
        inputs.get("poll_interval_seconds")
        if inputs.get("poll_interval_seconds") is not None
        else MODELSLAB_VIDEO_DEFAULT_POLL_INTERVAL_SECONDS
    )
    if inputs.get("initial_poll_delay_seconds") is not None:
        initial = float(inputs.get("initial_poll_delay_seconds"))
    else:
        initial = MODELSLAB_VIDEO_DEFAULT_INITIAL_POLL_DELAY_SECONDS
    timeout = max(1.0, timeout)
    interval = max(0.1, interval)
    initial = max(0.0, initial)
    # Leave at least one poll slot inside the deadline.
    initial = min(initial, max(0.0, timeout - interval))
    return {
        "timeout_seconds": timeout,
        "poll_interval_seconds": interval,
        "initial_poll_delay_seconds": initial,
    }


def run_poll_loop(
    *,
    timeout_seconds: float,
    poll_interval_seconds: float,
    initial_poll_delay_seconds: float,
    poll_once: Callable[[], bool],
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] | None = None,
) -> bool:
    """Poll until ``poll_once`` returns True or the deadline is reached.

    The deadline is ``monotonic() + timeout`` *before* the initial delay,
    so a large first sleep cannot outrun the configured timeout.
    """
    clock = monotonic or time.monotonic
    deadline = clock() + float(timeout_seconds)
    remaining = max(0.0, deadline - clock())
    initial = min(max(0.0, float(initial_poll_delay_seconds)), remaining)
    if initial > 0:
        sleep(initial)
    while True:
        if poll_once():
            return True
        remaining = deadline - clock()
        if remaining <= 0:
            return False
        sleep(min(float(poll_interval_seconds), remaining))


class ModelsLabVideo(BaseTool):
    name = "modelslab_video"
    version = "0.1.0"
    tier = ToolTier.GENERATE
    capability = "video_generation"
    provider = "modelslab"
    stability = ToolStability.BETA
    execution_mode = ExecutionMode.SYNC
    determinism = Determinism.STOCHASTIC
    runtime = ToolRuntime.API

    dependencies = ["env:MODELSLAB_API_KEY"]
    install_instructions = "Set MODELSLAB_API_KEY in OpenMontage/.env."
    agent_skills = ["ai-video-gen"]
    capabilities = ["text_to_video", "image_to_video", "reference_to_video"]
    supports = {"text_to_video": True, "image_to_video": True, "reference_image": True, "native_audio": False}
    best_for = [
        "Wan 2.2 / LTX-2.3 image-to-video clips via ModelsLab Ultra",
        "MiniMax H3 Reference2Video multi-image consistent video generation",
    ]
    not_good_for = ["clips longer than the model frame limit"]
    fallback_tools = ["wan_video", "minimax_video"]

    input_schema = {
        "type": "object",
        "required": ["prompt"],
        "properties": {
            "prompt": {"type": "string"},
            "operation": {
                "type": "string",
                "enum": ["text_to_video", "image_to_video"],
                "default": "image_to_video",
            },
            "model": {
                "type": "string",
                "enum": sorted(_ALL_MODELS),
                "default": "wan-2.2-i2v",
                "description": "ModelsLab model_id. Options: wan-2.2-i2v, h3-minimax-r2v, h3-minimax-start-end-frame, ltx-2.3, wan2.2",
            },
            "reference_image_url": {"type": "string"},
            "image_url": {"type": "string"},
            "init_image": {
                "description": "Single URL string or array of URL strings for reference images",
            },
            "portrait": {"type": "boolean", "default": False},
            "negative_prompt": {"type": "string"},
            "fps": {"type": "integer", "minimum": 16, "maximum": 25, "default": 16},
            "num_frames": {"type": "integer", "minimum": 81, "maximum": 122, "default": 81},
            "duration": {"type": "integer", "minimum": 4, "maximum": 15, "default": 5},
            "resolution": {"type": "integer", "default": 480},
            "output_path": {"type": "string"},
            "poll_interval_seconds": {
                "type": "number",
                "default": MODELSLAB_VIDEO_DEFAULT_POLL_INTERVAL_SECONDS,
            },
            "initial_poll_delay_seconds": {
                "type": "number",
                "default": MODELSLAB_VIDEO_DEFAULT_INITIAL_POLL_DELAY_SECONDS,
                "description": (
                    "Seconds to wait before the first poll. Counts against "
                    "timeout_seconds. Override via MODELSLAB_VIDEO_INITIAL_POLL_DELAY."
                ),
            },
            "timeout_seconds": {
                "type": "number",
                "default": MODELSLAB_VIDEO_DEFAULT_TIMEOUT_SECONDS,
                "description": (
                    "Overall polling deadline in seconds. Falls back to "
                    "MODELSLAB_VIDEO_TIMEOUT env (default 180)."
                ),
            },
            "allow_model_fallback": {
                "type": "boolean",
                "default": False,
                "description": (
                    "If true (or MODELSLAB_ALLOW_MODEL_FALLBACK=1), Ultra "
                    "rejection may retry seedance-i2v. Off by default."
                ),
            },
            "api_variant": {
                "type": "string",
                "enum": ["ultra", "v7", "minimax"],
                "default": "ultra",
                "description": (
                    "ultra = v6 *2video_ultra (ltx-2.3, wan-2.2-i2v). v7 = video-fusion. "
                    "MiniMax models route to /api/v6/video/img2video automatically."
                ),
            },
        },
    }

    resource_profile = ResourceProfile(cpu_cores=1, ram_mb=512, disk_mb=500, network_required=True)
    retry_policy = RetryPolicy(max_retries=2, retryable_errors=["rate_limit", "timeout"])
    idempotency_key_fields = ["prompt", "model", "reference_image_url", "fps", "num_frames"]
    side_effects = ["writes video file to output_path", "calls ModelsLab API"]
    user_visible_verification = ["Watch the clip for motion coherence and character drift"]

    @staticmethod
    def _api_key() -> str | None:
        value = os.environ.get("MODELSLAB_API_KEY", "").strip()
        return value or None

    def get_status(self) -> ToolStatus:
        return ToolStatus.AVAILABLE if self._api_key() else ToolStatus.UNAVAILABLE

    def estimate_cost(self, inputs: dict[str, Any]) -> float:
        return 0.0

    @staticmethod
    def _find_url(value: Any) -> str | None:
        if isinstance(value, str) and value.startswith(("http://", "https://")):
            return value
        if isinstance(value, list) and value:
            return ModelsLabVideo._find_url(value[0])
        if isinstance(value, dict):
            for key in ("video_url", "url", "output", "video"):
                found = ModelsLabVideo._find_url(value.get(key))
                if found:
                    return found
        return None

    def execute(self, inputs: dict[str, Any]) -> ToolResult:
        api_key = self._api_key()
        if not api_key:
            return ToolResult(success=False, error=self.install_instructions)
        operation = str(inputs.get("operation", "image_to_video"))
        model = str(inputs.get("model", _DEFAULT_I2V_MODEL if operation == "image_to_video" else _DEFAULT_T2V_MODEL))
        reference = (
            inputs.get("init_image")
            or inputs.get("reference_image_url")
            or inputs.get("image_url")
        )
        if operation == "image_to_video" and not reference:
            return ToolResult(
                success=False,
                error="ModelsLab image-to-video requires reference_image_url or init_image.",
            )

        started = time.time()
        api_variant = str(inputs.get("api_variant", "ultra")).lower()
        use_ultra = _should_use_ultra(operation, model, api_variant)
        is_minimax = model in _MINIMAX_MODELS
        fps = int(inputs.get("fps", 16))
        num_frames = int(inputs.get("num_frames", 81))
        duration = int(inputs.get("duration", 5))

        payload: dict[str, Any] = {
            "key": api_key,
            "model_id": model,
            "prompt": inputs["prompt"],
            "negative_prompt": inputs.get(
                "negative_prompt",
                "blurry, distorted, inconsistent character, flicker, text, watermark, low quality",
            ),
        }
        if is_minimax:
            endpoint = _MINIMAX_ENDPOINT
            payload["duration"] = str(duration)
            payload["resolution"] = f"{int(inputs.get('resolution', 768))}P" if "768" in str(inputs.get("resolution", "")) else "768P"
            if reference:
                payload["init_image"] = reference if isinstance(reference, list) else [reference]
            if inputs.get("init_video"):
                payload["init_video"] = inputs["init_video"]
            if inputs.get("init_audio"):
                payload["init_audio"] = inputs["init_audio"]
        elif use_ultra:
            # Docs: img2video_ultra wants a string URL, int fps/frames, resolution.
            payload["portrait"] = bool(inputs.get("portrait", False))
            payload["fps"] = fps
            payload["num_frames"] = num_frames
            payload["resolution"] = int(inputs.get("resolution", 480))
            payload["num_inference_steps"] = int(inputs.get("num_inference_steps", 8))
            payload["guidance_scale"] = float(inputs.get("guidance_scale", 1.0))
            if reference:
                payload["init_image"] = reference[0] if isinstance(reference, list) else str(reference)
            endpoint = (
                _IMAGE_ENDPOINT if operation == "image_to_video" else _TEXT_ENDPOINT
            )
        else:
            # origin/dev Wan I2V: v7 fusion, init_image array, string fps/frames.
            payload["output_type"] = "mp4"
            payload["fps"] = str(fps)
            payload["num_frames"] = str(num_frames)
            if reference:
                payload["init_image"] = reference if isinstance(reference, list) else [reference]
            endpoint = (
                _V7_IMAGE_ENDPOINT if operation == "image_to_video" else _V7_TEXT_ENDPOINT
            )

        try:
            response = requests.post(endpoint, json=payload, timeout=120)
            response.raise_for_status()
            data = response.json()
            
            # Extract task info regardless of initial status
            video_url = self._find_url(data.get("output") or data.get("video") or data.get("links") or data)
            task_id = (
                data.get("id") 
                or data.get("taskId")  # camelCase from Ultra API
                or data.get("task_id") 
                or data.get("request_id")
            )
            fetch_url = data.get("fetch_result")
            
            # If we have a task_id, the job is queued - start polling
            if not task_id and str(data.get("status", "")).lower() in {"error", "failed"}:
                # Retry once via v7 Seedance I2V only when the caller opts in.
                if (
                    use_ultra
                    and operation == "image_to_video"
                    and allow_modelslab_model_fallback(inputs)
                ):
                    v7_payload = {
                        "key": api_key,
                        "model_id": "seedance-i2v",
                        "init_image": [reference] if isinstance(reference, str) else reference,
                        "prompt": inputs["prompt"],
                        "negative_prompt": payload["negative_prompt"],
                    }
                    response = requests.post(_V7_IMAGE_ENDPOINT, json=v7_payload, timeout=120)
                    response.raise_for_status()
                    data = response.json()
                    use_ultra = False
                    model = "seedance-i2v"
                    if str(data.get("status", "")).lower() == "error":
                        return ToolResult(
                            success=False,
                            error=f"ModelsLab generation failed: {data}",
                            model=model,
                        )
                    task_id = (
                        data.get("id")
                        or data.get("taskId")
                        or data.get("task_id")
                        or data.get("request_id")
                    )
                    video_url = self._find_url(
                        data.get("output") or data.get("video") or data.get("links") or data
                    )
                    fetch_url = data.get("fetch_result")
                else:
                    return ToolResult(
                        success=False,
                        error=f"ModelsLab generation failed: {data}",
                        model=model,
                    )
            
            future_links = [
                link
                for link in (data.get("future_links") or [])
                if isinstance(link, str) and link.startswith(("http://", "https://"))
            ]
            poll_settings = resolve_video_poll_settings(inputs)
            if not video_url and task_id:
                def _poll_once() -> bool:
                    nonlocal video_url, data
                    for candidate in future_links:
                        try:
                            probe = requests.head(candidate, timeout=10)
                            if probe.status_code == 200:
                                content_type = probe.headers.get("content-type", "")
                                content_length = int(
                                    probe.headers.get("content-length", "0") or 0
                                )
                                if "video" in content_type and content_length > 1000:
                                    video_url = candidate
                                    return True
                        except Exception:
                            pass
                    try:
                        if is_minimax or use_ultra:
                            poll_url = fetch_url or f"https://modelslab.com/api/v6/video/fetch/{task_id}"
                            poll = requests.get(
                                poll_url,
                                params={"key": api_key},
                                timeout=min(60, poll_settings["timeout_seconds"]),
                            )
                        else:
                            poll = requests.post(
                                f"{_V7_FETCH_ENDPOINT}/{task_id}",
                                json={"key": api_key},
                                timeout=min(60, poll_settings["timeout_seconds"]),
                            )
                        if poll.status_code == 200:
                            data = poll.json()
                            video_url = self._find_url(
                                data.get("output") or data.get("video") or data
                            )
                    except Exception:
                        pass
                    status = str(data.get("status", "")).lower()
                    if status in {"failed", "error", "cancelled"}:
                        return True  # stop polling; caller inspects video_url
                    return bool(video_url)

                run_poll_loop(
                    timeout_seconds=poll_settings["timeout_seconds"],
                    poll_interval_seconds=poll_settings["poll_interval_seconds"],
                    initial_poll_delay_seconds=poll_settings["initial_poll_delay_seconds"],
                    poll_once=_poll_once,
                )
                status = str(data.get("status", "")).lower()
                if not video_url and status in {"failed", "error", "cancelled"}:
                    return ToolResult(
                        success=False,
                        error=f"ModelsLab generation failed: {data}",
                        model=model,
                    )
            if not video_url:
                return ToolResult(
                    success=False,
                    error=f"ModelsLab video response had no downloadable URL: {data}",
                    model=model,
                )
            video = requests.get(video_url, timeout=poll_settings["timeout_seconds"])
            video.raise_for_status()
            output_path = Path(inputs.get("output_path", "modelslab_video.mp4"))
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(video.content)
        except Exception as exc:
            return ToolResult(
                success=False,
                error=f"ModelsLab video generation failed: {exc}",
                model=model,
            )

        return ToolResult(
            success=True,
            data={
                "provider": "modelslab",
                "model": model,
                "operation": operation,
                "video_url": video_url,
                "output": str(output_path),
            },
            artifacts=[str(output_path)],
            cost_usd=0.0,
            duration_seconds=round(time.time() - started, 2),
            model=model,
        )