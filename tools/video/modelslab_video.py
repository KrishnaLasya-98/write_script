"""ModelsLab Wan 2.2 image-to-video generation."""

from __future__ import annotations

import os
import time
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
_V7_IMAGE_ENDPOINT = "https://modelslab.com/api/v7/video-fusion/image-to-video"
_V7_TEXT_ENDPOINT = "https://modelslab.com/api/v7/video-fusion/text-to-video"
_V7_FETCH_ENDPOINT = "https://modelslab.com/api/v7/video-fusion/fetch"

# Ultra endpoints support wan2.2 + ltx-2.3; v7 fusion supports many model_ids.
_ULTRA_MODELS = {"wan2.2", "wan2.1", "ltx-2.3"}
_DEFAULT_I2V_MODEL = "ltx-2.3"
_DEFAULT_T2V_MODEL = "ltx-2.3"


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
    capabilities = ["text_to_video", "image_to_video"]
    supports = {"text_to_video": True, "image_to_video": True, "reference_image": True, "native_audio": False}
    best_for = ["LTX 2.3 / Wan image-to-video and text-to-video clips via ModelsLab"]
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
                "enum": ["ltx-2.3", "wan2.2", "wan2.1"],
                "default": "ltx-2.3",
                "description": "ModelsLab Ultra model_id. Prefer ltx-2.3 for educational I2V.",
            },
            "reference_image_url": {"type": "string"},
            "image_url": {"type": "string"},
            "portrait": {"type": "boolean", "default": False},
            "negative_prompt": {"type": "string"},
            "fps": {"type": "integer", "minimum": 16, "maximum": 25, "default": 16},
            "num_frames": {"type": "integer", "minimum": 81, "maximum": 120, "default": 81},
            "output_path": {"type": "string"},
            "poll_interval_seconds": {"type": "number", "default": 5},
            "timeout_seconds": {"type": "number", "default": 900},
            "api_variant": {
                "type": "string",
                "enum": ["ultra", "v7"],
                "default": "ultra",
                "description": "ultra = v6 *2video_ultra (ltx-2.3/wan). v7 = video-fusion.",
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
        reference = inputs.get("reference_image_url") or inputs.get("image_url")
        if operation == "image_to_video" and not reference:
            return ToolResult(
                success=False,
                error="ModelsLab image-to-video requires reference_image_url.",
            )

        started = time.time()
        api_variant = str(inputs.get("api_variant", "ultra")).lower()
        # Prefer Ultra for ltx-2.3 / wan; v7 for other fusion models.
        use_ultra = api_variant == "ultra" or model in _ULTRA_MODELS

        # Ultra body (docs): key, model_id, prompt, init_image (string URL),
        # negative_prompt, resolution, num_frames, fps, portrait, …
        payload: dict[str, Any] = {
            "key": api_key,
            "model_id": model,
            "prompt": inputs["prompt"],
            "portrait": bool(inputs.get("portrait", False)),
            "negative_prompt": inputs.get(
                "negative_prompt",
                "blurry, distorted, inconsistent character, flicker, text, watermark",
            ),
            "fps": int(inputs.get("fps", 16)),
            "num_frames": int(inputs.get("num_frames", 81)),
            "resolution": int(inputs.get("resolution", 480)),
        }
        if reference:
            # Ultra docs: init_image is a single URL string.
            # v7 fusion: init_image is an array of URLs.
            payload["init_image"] = reference if use_ultra else [reference]

        if use_ultra:
            endpoint = (
                _IMAGE_ENDPOINT if operation == "image_to_video" else _TEXT_ENDPOINT
            )
        else:
            endpoint = (
                _V7_IMAGE_ENDPOINT if operation == "image_to_video" else _V7_TEXT_ENDPOINT
            )

        try:
            response = requests.post(endpoint, json=payload, timeout=120)
            response.raise_for_status()
            data = response.json()
            
            # Extract task info regardless of initial status
            # ModelsLab uses camelCase "taskId" not snake_case "task_id"
            video_url = self._find_url(data.get("output") or data.get("video") or data.get("links") or data)
            task_id = (
                data.get("id") 
                or data.get("taskId")  # camelCase from Ultra API
                or data.get("task_id") 
                or data.get("request_id")
            )
            fetch_url = data.get("fetch_result")
            
            # If we have a task_id, the job is queued - start polling
            # Don't fail immediately on "error" or "queued" status if task_id exists
            if not task_id and str(data.get("status", "")).lower() in {"error", "failed"}:
                # Retry once via v7 Seedance I2V if Ultra rejects the request
                if use_ultra and operation == "image_to_video":
                    v7_payload = {
                        "key": api_key,
                        "model_id": "seedance-i2v",
                        "init_image": [reference],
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
                else:
                    return ToolResult(
                        success=False,
                        error=f"ModelsLab generation failed: {data}",
                        model=model,
                    )
            
            # Continue with polling if we have task_id
            future_links = [
                link
                for link in (data.get("future_links") or [])
                if isinstance(link, str) and link.startswith(("http://", "https://"))
            ]
            if not video_url and task_id:
                # Wait 120s min, 300s (5min) max before polling
                eta = data.get("eta", 120)
                initial_wait = max(120, min(eta, 300))
                time.sleep(initial_wait)
                
                # Poll future_links directly instead of fetch endpoint
                if future_links:
                    deadline = time.monotonic() + float(inputs.get("timeout_seconds", 900))
                    while time.monotonic() < deadline:
                        time.sleep(15)  # Poll every 15s
                        for candidate in future_links:
                            try:
                                probe = requests.head(candidate, timeout=10)
                                if probe.status_code == 200:
                                    content_type = probe.headers.get("content-type", "")
                                    content_length = int(probe.headers.get("content-length", "0"))
                                    if "video" in content_type and content_length > 1000:
                                        video_url = candidate
                                        break
                            except Exception:
                                pass
                        if video_url:
                            break
                
                # Fallback: use fetch endpoint if direct URL polling failed
                if not video_url:
                    deadline = time.monotonic() + float(inputs.get("timeout_seconds", 900))
                while time.monotonic() < deadline:
                    time.sleep(float(inputs.get("poll_interval_seconds", 5)))
                    if future_links:
                        for candidate in future_links:
                            probe = requests.get(candidate, timeout=30)
                            if probe.status_code == 200 and probe.headers.get(
                                "content-type", ""
                            ).startswith("video/"):
                                video_url = candidate
                                break
                    if not video_url:
                        if use_ultra:
                            poll = requests.get(
                                fetch_url
                                or f"https://modelslab.com/api/v6/video/fetch/{task_id}",
                                params={"key": api_key},
                                timeout=60,
                            )
                        else:
                            poll = requests.post(
                                f"{_V7_FETCH_ENDPOINT}/{task_id}",
                                json={"key": api_key},
                                timeout=60,
                            )
                        if poll.status_code == 200:
                            data = poll.json()
                            video_url = self._find_url(
                                data.get("output") or data.get("video") or data
                            )
                    status = str(data.get("status", "")).lower()
                    if video_url:
                        break
                    if status in {"failed", "error", "cancelled"}:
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
            video = requests.get(video_url, timeout=180)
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