"""ModelsLab Qwen TTS (qwen-tts) via voice text_to_audio.

Uses a locked init_audio reference for chapter-wide voice consistency.
Narration text is sent as `prompt` (max 1000 chars per ModelsLab llms.txt).
"""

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

# Public sample from ModelsLab qwen-tts llms.txt — default locked chapter voice.
_DEFAULT_INIT_AUDIO = (
    "https://assets.modelslab.ai/generations/d5b64159-b9cc-4342-996e-ebde7e7e35c0.mp3"
)
_ENDPOINT = "https://modelslab.com/api/v6/voice/text_to_audio"
_MAX_CHARS = 1000


class ModelsLabTTS(BaseTool):
    name = "modelslab_tts"
    version = "0.1.0"
    tier = ToolTier.VOICE
    capability = "tts"
    provider = "modelslab"
    stability = ToolStability.EXPERIMENTAL
    execution_mode = ExecutionMode.SYNC
    determinism = Determinism.STOCHASTIC
    runtime = ToolRuntime.API

    dependencies = ["env:MODELSLAB_API_KEY"]
    install_instructions = "Set MODELSLAB_API_KEY in .env."
    agent_skills = ["text-to-speech"]
    capabilities = ["text_to_speech", "voice_cloning"]
    supports = {
        "voice_cloning": True,
        "multilingual": True,
        "offline": False,
        "native_audio": True,
    }
    best_for = ["chapter narration with locked Qwen TTS voice clone"]
    not_good_for = ["offline production without a reference clip"]
    fallback_tools = ["piper_tts", "dashscope_tts"]

    input_schema = {
        "type": "object",
        "required": ["text"],
        "properties": {
            "text": {
                "type": "string",
                "description": "Narration text (ModelsLab prompt field, max 1000 chars).",
            },
            "model": {"type": "string", "default": "qwen-tts"},
            "language": {
                "type": "string",
                "default": "english",
                "enum": [
                    "english",
                    "chinese",
                    "hindi",
                    "french",
                    "german",
                    "italian",
                    "korean",
                    "portuguese",
                    "brazilian",
                    "russian",
                    "turkish",
                ],
            },
            "init_audio": {
                "type": "string",
                "description": "Reference voice URL/path for cloning. Locked for chapter.",
            },
            "output_path": {"type": "string"},
            "poll_interval_seconds": {"type": "number", "default": 3},
            "timeout_seconds": {
                "type": "number",
                "default": 45,
                "description": "Fail fast so callers can fall back to piper_tts.",
            },
        },
    }

    resource_profile = ResourceProfile(cpu_cores=1, ram_mb=256, disk_mb=50, network_required=True)
    retry_policy = RetryPolicy(max_retries=2, retryable_errors=["rate_limit", "timeout"])
    idempotency_key_fields = ["text", "model", "language", "init_audio"]
    side_effects = ["writes audio file", "calls ModelsLab voice API"]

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
            return ModelsLabTTS._find_url(value[0])
        if isinstance(value, dict):
            for key in ("audio_url", "url", "output", "proxy_link"):
                found = ModelsLabTTS._find_url(value.get(key))
                if found:
                    return found
        return None

    def execute(self, inputs: dict[str, Any]) -> ToolResult:
        api_key = self._api_key()
        if not api_key:
            return ToolResult(success=False, error=self.install_instructions)

        text = str(inputs["text"]).strip()
        if not text:
            return ToolResult(success=False, error="text is required")
        if len(text) > _MAX_CHARS:
            return ToolResult(
                success=False,
                error=f"text exceeds ModelsLab qwen-tts limit of {_MAX_CHARS} chars",
            )

        init_audio = (
            inputs.get("init_audio")
            or os.environ.get("MODELSLAB_QWEN_TTS_INIT_AUDIO")
            or _DEFAULT_INIT_AUDIO
        )
        model = str(inputs.get("model") or "qwen-tts")
        language = str(inputs.get("language") or "english")
        started = time.time()

        payload = {
            "key": api_key,
            "model_id": model,
            "init_audio": init_audio,
            "prompt": text,
            "language": language,
        }
        try:
            response = requests.post(_ENDPOINT, json=payload, timeout=120)
            response.raise_for_status()
            data = response.json()
            audio_url = self._find_url(data.get("output") or data.get("proxy_links") or data)
            task_id = data.get("id") or data.get("task_id")
            status = str(data.get("status", "")).lower()
            if not audio_url and task_id:
                deadline = time.monotonic() + float(inputs.get("timeout_seconds", 45))
                while time.monotonic() < deadline:
                    time.sleep(float(inputs.get("poll_interval_seconds", 3)))
                    poll = requests.get(
                        f"https://modelslab.com/api/v6/voice/fetch/{task_id}",
                        params={"key": api_key},
                        timeout=60,
                    )
                    if poll.status_code != 200:
                        continue
                    data = poll.json()
                    audio_url = self._find_url(
                        data.get("output") or data.get("proxy_links") or data
                    )
                    status = str(data.get("status", "")).lower()
                    if audio_url or status in {"failed", "error", "cancelled"}:
                        break
            if not audio_url:
                return ToolResult(
                    success=False,
                    error=f"ModelsLab TTS had no audio URL: {data}",
                    model=model,
                )
            audio = requests.get(audio_url, timeout=120)
            audio.raise_for_status()
            output_path = Path(inputs.get("output_path") or "modelslab_tts.wav")
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(audio.content)
        except Exception as exc:
            return ToolResult(
                success=False,
                error=f"ModelsLab TTS failed: {exc}",
                model=model,
            )

        return ToolResult(
            success=True,
            data={
                "provider": "modelslab",
                "model": model,
                "language": language,
                "init_audio": init_audio,
                "audio_url": audio_url,
                "output": str(output_path),
                "char_count": len(text),
            },
            artifacts=[str(output_path)],
            duration_seconds=round(time.time() - started, 2),
            model=model,
        )
