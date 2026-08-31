"""ModelsLab Flux image generation and image-to-image editing."""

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


_ENDPOINT = "https://modelslab.com/api/v6/images/text2img"
_MODELS = {"flux", "flux-2-dev", "qwen", "krea-2-turbo"}


class ModelsLabImage(BaseTool):
    name = "modelslab_image"
    version = "0.1.0"
    tier = ToolTier.GENERATE
    capability = "image_generation"
    provider = "modelslab"
    stability = ToolStability.BETA
    execution_mode = ExecutionMode.SYNC
    determinism = Determinism.SEEDED
    runtime = ToolRuntime.API

    dependencies = ["env:MODELSLAB_API_KEY"]
    install_instructions = "Set MODELSLAB_API_KEY in OpenMontage/.env."
    agent_skills = ["flux-best-practices"]
    capabilities = ["generate_image", "text_to_image", "image_to_image", "edit_image"]
    supports = {"reference_image": True, "seed": True, "custom_size": True}
    best_for = ["ModelsLab Flux and Flux.2 Dev still images", "reference-guided scene variations"]
    not_good_for = ["offline generation", "guaranteed identity preservation"]
    fallback_tools = ["local_diffusion", "flux_image"]

    input_schema = {
        "type": "object",
        "required": ["prompt"],
        "properties": {
            "prompt": {"type": "string"},
            "model": {"type": "string", "enum": sorted(_MODELS), "default": "flux-2-dev"},
            "image_url": {"type": "string"},
            "init_image": {"type": "string"},
            "negative_prompt": {"type": "string"},
            "width": {"type": "integer", "default": 1024},
            "height": {"type": "integer", "default": 576},
            "seed": {"type": "integer"},
            "strength": {
                "type": "number",
                "description": "I2I prompt strength when init_image is set (lower = keep identity).",
            },
            "output_path": {"type": "string"},
        },
    }

    resource_profile = ResourceProfile(cpu_cores=1, ram_mb=512, disk_mb=100, network_required=True)
    retry_policy = RetryPolicy(max_retries=2, retryable_errors=["rate_limit", "timeout"])
    idempotency_key_fields = ["prompt", "model", "image_url", "init_image", "seed"]
    side_effects = ["writes image file to output_path", "calls ModelsLab API"]
    user_visible_verification = ["Inspect the reference-guided image for character and style consistency"]

    @staticmethod
    def _api_key() -> str | None:
        value = os.environ.get("MODELSLAB_API_KEY", "").strip()
        return value or None

    def get_status(self) -> ToolStatus:
        return ToolStatus.AVAILABLE if self._api_key() else ToolStatus.UNAVAILABLE

    def estimate_cost(self, inputs: dict[str, Any]) -> float:
        return 0.0

    @staticmethod
    def _output_url(data: dict[str, Any]) -> str | None:
        output = data.get("output") or data.get("images") or data.get("image")
        if isinstance(output, list) and output:
            output = output[0]
        if isinstance(output, dict):
            return output.get("url") or output.get("image")
        return output if isinstance(output, str) else None

    def execute(self, inputs: dict[str, Any]) -> ToolResult:
        api_key = self._api_key()
        if not api_key:
            return ToolResult(success=False, error=self.install_instructions)

        started = time.time()
        model = str(inputs.get("model", "flux-2-dev"))
        if model not in _MODELS:
            return ToolResult(success=False, error=f"Unsupported ModelsLab image model: {model}")

        payload: dict[str, Any] = {
            "key": api_key,
            "model_id": model,
            "prompt": inputs["prompt"],
            "negative_prompt": inputs.get("negative_prompt", "blurry, distorted, inconsistent character, text, watermark"),
            "width": int(inputs.get("width", 1024)),
            "height": int(inputs.get("height", 576)),
            "samples": 1,
            "num_inference_steps": int(inputs.get("num_inference_steps", 30)),
            "safety_checker": "no",
        }
        reference = inputs.get("init_image") or inputs.get("image_url")
        if reference:
            payload["init_image"] = reference
            # Lower strength preserves faces/clothes from the cast reference sheet.
            strength = inputs.get("strength")
            if strength is None:
                strength = float(os.environ.get("MODELSLAB_I2I_STRENGTH", "0.45"))
            payload["strength"] = float(strength)
        if inputs.get("seed") is not None:
            payload["seed"] = int(inputs["seed"])

        try:
            response = requests.post(_ENDPOINT, json=payload, timeout=120)
            response.raise_for_status()
            data = response.json()
            image_url = self._output_url(data)
            fetch_url = data.get("fetch_result")
            if not image_url and fetch_url:
                deadline = time.monotonic() + float(inputs.get("timeout_seconds", 900))
                while time.monotonic() < deadline:
                    time.sleep(float(inputs.get("poll_interval_seconds", 5)))
                    poll = requests.post(fetch_url, json={"key": api_key}, timeout=60)
                    poll.raise_for_status()
                    data = poll.json()
                    image_url = self._output_url(data)
                    status = str(data.get("status", "")).lower()
                    if image_url:
                        break
                    if status in {"failed", "error", "cancelled"}:
                        return ToolResult(success=False, error=f"ModelsLab image generation failed: {data}")
            if not image_url:
                return ToolResult(success=False, error=f"ModelsLab image response had no output URL: {data}")
            image = requests.get(image_url, timeout=120)
            image.raise_for_status()
            output_path = Path(inputs.get("output_path", "modelslab_image.png"))
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(image.content)
        except Exception as exc:
            return ToolResult(success=False, error=f"ModelsLab image generation failed: {exc}", model=model)

        return ToolResult(
            success=True,
            data={"provider": "modelslab", "model": model, "image_url": image_url, "output": str(output_path)},
            artifacts=[str(output_path)],
            cost_usd=0.0,
            duration_seconds=round(time.time() - started, 2),
            model=model,
        )