"""Model-specific prompt adaptation layer.

This module provides adapters that translate model-independent shot
specifications into model-specific prompts optimized for each provider.

Callers in the educational pipeline MUST go through
:func:`adapter_for_capability` / :func:`get_prompt_adapter` — they must
not import adapter classes or provider tool modules.
"""

from __future__ import annotations

import os
import re
from typing import Any, Protocol

from lib.capabilities.provider_abstraction import Capability


class PromptAdapter(Protocol):
    """Protocol for model-specific prompt adapters.
    
    Each adapter implements translation from base prompts to
    provider-specific formats and conventions.
    """
    
    def adapt_image_prompt(
        self,
        shot_spec: dict,
        base_prompt: str,
        model_info: dict,
    ) -> str:
        """Adapt base prompt for specific image model.
        
        Args:
            shot_spec: Shot specification with visual intent, camera, etc.
            base_prompt: Model-independent base prompt
            model_info: Provider metadata and capabilities
        
        Returns:
            Adapted prompt string optimized for this model
        """
        ...
    
    def adapt_video_prompt(
        self,
        shot_spec: dict,
        base_prompt: str,
        model_info: dict,
        reference_image_url: str | None = None,
    ) -> str:
        """Adapt base prompt for specific video model.
        
        Args:
            shot_spec: Shot specification with animation intent, camera, etc.
            base_prompt: Model-independent base prompt
            model_info: Provider metadata and capabilities
            reference_image_url: Optional reference image for I2V
        
        Returns:
            Adapted prompt string optimized for this model
        """
        ...


class PassthroughPromptAdapter:
    """Default adapter that passes through prompts unchanged.
    
    Used for models without specific prompt requirements.
    """
    
    def adapt_image_prompt(
        self,
        shot_spec: dict,
        base_prompt: str,
        model_info: dict,
    ) -> str:
        """Return base prompt unchanged."""
        return base_prompt
    
    def adapt_video_prompt(
        self,
        shot_spec: dict,
        base_prompt: str,
        model_info: dict,
        reference_image_url: str | None = None,
    ) -> str:
        """Return base prompt unchanged."""
        return base_prompt


def _canonical_aspect_ratio(raw: Any) -> str:
    """Normalize 1920:1080-style pixel pairs to a simple ratio like 16:9."""
    text = str(raw or "16:9").strip()
    if text in {"16:9", "9:16", "1:1", "4:3", "3:4"}:
        return text
    if ":" in text:
        try:
            w_s, h_s = text.split(":", 1)
            w, h = int(w_s), int(h_s)
            if w > 0 and h > 0:
                from math import gcd
                g = gcd(w, h)
                return f"{w // g}:{h // g}"
        except ValueError:
            pass
    return "16:9"


class QwenPromptAdapter:
    """Qwen-specific prompt adaptations.

    Qwen preferences:
    - Explicit aspect ratio
    - Quality tokens at the end
    - Preserve character/location identity already in the base prompt
    - No negative prompts (not supported)
    """

    def adapt_image_prompt(
        self,
        shot_spec: dict,
        base_prompt: str,
        model_info: dict,
    ) -> str:
        """Adapt the source-grounded base prompt for Qwen.

        Does not rebuild the prompt. The base builder already locks
        character/location identity; this only adds Qwen syntax.
        """
        adapted = base_prompt.strip()

        aspect_ratio = _canonical_aspect_ratio(
            shot_spec.get("aspect_ratio")
            or (shot_spec.get("shot_language") or {}).get("aspect_ratio")
            or "16:9"
        )
        if f"--ar {aspect_ratio}" not in adapted:
            adapted += f" --ar {aspect_ratio}"

        if "highly detailed" not in adapted.lower():
            adapted += ", highly detailed, professional quality"

        # Do not re-append the full visual_style blob: the base prompt
        # already starts with IMAGE_STYLE. A short extra style token is
        # only added when the shot names a distinct style *and* it is
        # not already present.
        style = shot_spec.get("style")
        if style and str(style).lower() not in adapted.lower():
            adapted += f", {style} style"

        lighting = (shot_spec.get("shot_language") or {}).get("lighting_key")
        if lighting and lighting not in adapted.lower():
            adapted += f", {lighting} lighting"

        return adapted
    
    def adapt_video_prompt(
        self,
        shot_spec: dict,
        base_prompt: str,
        model_info: dict,
        reference_image_url: str | None = None,
    ) -> str:
        """Qwen doesn't generate video, pass through for compatibility."""
        return base_prompt


class Wan22PromptAdapter:
    """Wan 2.2 I2V specific adaptations.
    
    Wan 2.2 preferences:
    - Short, focused motion descriptions
    - Camera movement prioritized at start
    - Focus on what moves, not static elements
    - Duration hints via motion descriptors
    """
    
    def adapt_image_prompt(
        self,
        shot_spec: dict,
        base_prompt: str,
        model_info: dict,
    ) -> str:
        """Wan 2.2 is video-only, pass through for compatibility."""
        return base_prompt
    
    # Soft length target for Wan 2.2 I2V (QA warns above 220, hard at 500).
    WAN_SOFT_LIMIT = 420

    def adapt_video_prompt(
        self,
        shot_spec: dict,
        base_prompt: str,
        model_info: dict,
        reference_image_url: str | None = None,
    ) -> str:
        """Adapt the motion-focused base prompt for Wan 2.2.

        Wan 2.2 responds to camera wording at the front of the prompt.
        The base builder already describes subject motion and continuity;
        this adapter must not throw that away.
        """
        body = (base_prompt or "").strip()
        animation_intent = str(shot_spec.get("animation_intent") or "")
        camera_key = self._camera_key(shot_spec)
        wan_cam = self._format_camera_movement(camera_key) if camera_key else ""
        # Character I2V: do not put camera motion first — Wan then only pans.
        if animation_intent.startswith("i2v_") or animation_intent.startswith("edu_"):
            wan_cam = ""

        parts: list[str] = []
        if wan_cam and wan_cam.lower() not in body.lower():
            parts.append(wan_cam)
        if body:
            parts.append(body)
        else:
            fallback = self._extract_motion_keywords(body, shot_spec)
            if fallback:
                parts.append(fallback)

        duration = float(shot_spec.get("duration") or 5.0)
        if duration <= 3.0 and "quick motion" not in " ".join(parts).lower():
            parts.append("quick motion")
        elif duration >= 7.0 and "slow smooth motion" not in " ".join(parts).lower():
            parts.append("slow smooth motion")

        joined = ", ".join(p.rstrip(" ,") for p in parts if p)
        if len(joined) > self.WAN_SOFT_LIMIT:
            joined = joined[: self.WAN_SOFT_LIMIT].rsplit(" ", 1)[0]
        return joined.strip()

    def _camera_key(self, shot_spec: dict) -> str:
        camera = shot_spec.get("camera") or {}
        if isinstance(camera, dict):
            move = camera.get("movement") or camera.get("camera_movement")
            if move:
                return str(move)
        lang = shot_spec.get("shot_language") or {}
        if isinstance(lang, dict) and lang.get("camera_movement"):
            return str(lang["camera_movement"])
        return ""

    def _format_camera_movement(self, camera: str) -> str:
        """Map pipeline camera keys to Wan 2.2 motion notation."""
        key = re.sub(r"[\s-]+", "_", (camera or "").strip().lower())
        camera_map = {
            "push_in": "camera slowly pushing forward",
            "slow_push": "camera slowly pushing forward",
            "pull_out": "camera slowly pulling back",
            "pan_left": "camera panning left",
            "pan_right": "camera panning right",
            "static": "static camera",
            "handheld": "handheld camera movement",
            "dolly": "smooth dolly movement",
            "slow_dolly_in": "camera slowly dollying in",
            "slow_orbit": "camera gently orbiting the subject",
            "tilt_up": "camera tilting up",
            "tilt_down": "camera tilting down",
        }
        return camera_map.get(key, camera.replace("_", " "))

    def _extract_motion_keywords(self, base_prompt: str, shot_spec: dict) -> str:
        """Fallback when the base prompt is empty: use shot actions."""
        motion_verbs = {
            "walking", "running", "jumping", "flying", "falling",
            "opening", "closing", "turning", "reaching", "pointing",
            "looking", "moving", "swaying", "flowing", "drifting",
            "spinning", "rotating", "dancing", "waving", "gesturing",
            "push", "dolly", "orbit", "pan", "tilt",
        }
        motion_phrases: list[str] = []
        for sentence in re.split(r"[.!,]", base_prompt or ""):
            sentence = sentence.strip().lower()
            if any(verb in sentence for verb in motion_verbs):
                motion_phrases.append(sentence)
        if not motion_phrases:
            char_actions = shot_spec.get("character_actions") or []
            actions_text = ", ".join(
                (action.get("action") or "") for action in char_actions
                if isinstance(action, dict)
            ).strip()
            if actions_text:
                motion_phrases.append(actions_text)
        return " ".join(motion_phrases[:2])


class LTXPromptAdapter:
    """LTX 2.3 specific adaptations.
    
    LTX 2.3 preferences:
    - Natural language descriptions
    - Camera and motion guidance
    - Style consistency
    """
    
    def adapt_image_prompt(
        self,
        shot_spec: dict,
        base_prompt: str,
        model_info: dict,
    ) -> str:
        """LTX is primarily video, but can do T2I."""
        adapted = base_prompt.strip()
        
        # Add composition guidance
        shot_size = shot_spec.get("shot_language", {}).get("shot_size")
        if shot_size:
            composition_map = {
                "extreme_close_up": "extreme close-up composition",
                "close_up": "close-up framing",
                "medium": "medium shot composition",
                "wide": "wide shot composition",
                "establishing": "establishing wide shot",
            }
            comp = composition_map.get(shot_size)
            if comp and comp not in adapted.lower():
                adapted = f"{comp}, {adapted}"
        
        return adapted
    
    def adapt_video_prompt(
        self,
        shot_spec: dict,
        base_prompt: str,
        model_info: dict,
        reference_image_url: str | None = None,
    ) -> str:
        """Adapt prompt for LTX 2.3 video generation.
        
        Adaptations:
        - Natural descriptive language
        - Camera movement guidance
        - Motion intent clear
        """
        adapted = base_prompt.strip()
        
        # Add camera movement if specified
        camera = shot_spec.get("shot_language", {}).get("camera_movement")
        if camera and camera not in adapted.lower():
            adapted = f"{camera}, {adapted}"
        
        # Add animation intent if specified
        animation_intent = shot_spec.get("animation_intent")
        if animation_intent:
            intent_map = {
                "character_action": "character performing action",
                "environmental": "environmental movement",
                "camera_only": "camera movement only",
                "parallax": "parallax depth effect",
            }
            intent_desc = intent_map.get(animation_intent, animation_intent)
            adapted += f", {intent_desc}"
        
        return adapted


class FluxPromptAdapter:
    """Flux model specific adaptations.
    
    Flux preferences:
    - Natural descriptive language
    - Style and aesthetic guidance
    - Quality and detail modifiers
    """
    
    def adapt_image_prompt(
        self,
        shot_spec: dict,
        base_prompt: str,
        model_info: dict,
    ) -> str:
        """Adapt prompt for Flux image generation."""
        adapted = base_prompt.strip()
        
        # Add quality modifiers
        adapted += ", high quality, detailed"
        
        # Add style if specified
        style = shot_spec.get("visual_style") or shot_spec.get("style")
        if style:
            adapted += f", {style} aesthetic"
        
        # Add mood/atmosphere
        mood = shot_spec.get("mood") or shot_spec.get("narrative_intent")
        if mood:
            adapted += f", {mood} atmosphere"
        
        return adapted
    
    def adapt_video_prompt(
        self,
        shot_spec: dict,
        base_prompt: str,
        model_info: dict,
        reference_image_url: str | None = None,
    ) -> str:
        """Flux is primarily image, pass through for compatibility."""
        return base_prompt


# Registry of prompt adapters
PROMPT_ADAPTERS = {
    "qwen": QwenPromptAdapter(),
    "wan2.2": Wan22PromptAdapter(),
    "wan22": Wan22PromptAdapter(),
    "ltx": LTXPromptAdapter(),
    "ltx-2.3": LTXPromptAdapter(),
    "ltx2.3": LTXPromptAdapter(),
    "flux": FluxPromptAdapter(),
    "passthrough": PassthroughPromptAdapter(),
}


# Default adapter keys per capability. Model names live HERE, not in
# educational-chapter scripts. Override with EDUCATIONAL_IMAGE_MODEL /
# EDUCATIONAL_VIDEO_MODEL or an explicit ``override`` argument.
_CAPABILITY_ADAPTER_ENV = {
    Capability.IMAGE_TEXT_TO_IMAGE: "EDUCATIONAL_IMAGE_MODEL",
    Capability.IMAGE_IMAGE_TO_IMAGE: "EDUCATIONAL_IMAGE_MODEL",
    Capability.VIDEO_IMAGE_TO_VIDEO: "EDUCATIONAL_VIDEO_MODEL",
    Capability.VIDEO_TEXT_TO_VIDEO: "EDUCATIONAL_VIDEO_MODEL",
}
_CAPABILITY_ADAPTER_DEFAULT = {
    Capability.IMAGE_TEXT_TO_IMAGE: "qwen",
    Capability.IMAGE_IMAGE_TO_IMAGE: "qwen",
    Capability.VIDEO_IMAGE_TO_VIDEO: "wan2.2",
    Capability.VIDEO_TEXT_TO_VIDEO: "wan2.2",
}


def adapter_for_capability(
    capability: Capability | str,
    *,
    override: str | None = None,
) -> tuple[str, PromptAdapter]:
    """Resolve (adapter_name, adapter) for a capability.

    This is the model-agnostic entry point the educational pipeline uses.
    """
    if isinstance(capability, str):
        try:
            capability = Capability(capability)
        except ValueError:
            return "passthrough", PROMPT_ADAPTERS["passthrough"]
    env_key = _CAPABILITY_ADAPTER_ENV.get(capability)
    env_val = os.environ.get(env_key, "").strip() if env_key else ""
    name = override or env_val or _CAPABILITY_ADAPTER_DEFAULT.get(
        capability, "passthrough"
    )
    return name, get_prompt_adapter(name)


def get_prompt_adapter(provider_name: str) -> PromptAdapter:
    """Get prompt adapter for provider.
    
    Maps provider tool names to appropriate prompt adapters.
    Falls back to passthrough adapter for unknown providers.
    
    Args:
        provider_name: Tool name from provider registry
    
    Returns:
        PromptAdapter instance for this provider
    """
    provider_lower = provider_name.lower()
    
    # Check for exact matches first
    for key, adapter in PROMPT_ADAPTERS.items():
        if key in provider_lower:
            return adapter
    
    # Special case mappings
    if "qwen" in provider_lower or "qvq" in provider_lower:
        return PROMPT_ADAPTERS["qwen"]
    elif "wan" in provider_lower or "w22" in provider_lower:
        return PROMPT_ADAPTERS["wan2.2"]
    elif "ltx" in provider_lower:
        return PROMPT_ADAPTERS["ltx"]
    elif "flux" in provider_lower:
        return PROMPT_ADAPTERS["flux"]
    
    # Default passthrough for unknown providers
    return PROMPT_ADAPTERS["passthrough"]


def register_adapter(name: str, adapter: PromptAdapter) -> None:
    """Register a custom prompt adapter.
    
    Allows extending the system with new adapters without
    modifying this file.
    
    Args:
        name: Adapter identifier
        adapter: PromptAdapter implementation
    """
    PROMPT_ADAPTERS[name] = adapter
