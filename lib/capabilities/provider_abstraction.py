"""Model-agnostic provider abstraction layer.

This module implements capability-based routing for generation models,
allowing the system to be model-agnostic and swap providers without
code changes in the educational pipeline.
"""

from enum import Enum
from typing import Any, Protocol


class Capability(str, Enum):
    """Model-agnostic capability types.
    
    Each capability represents a type of generation operation
    independent of the specific model/provider that implements it.
    """
    IMAGE_TEXT_TO_IMAGE = "image_text_to_image"
    IMAGE_IMAGE_TO_IMAGE = "image_image_to_image"
    VIDEO_TEXT_TO_VIDEO = "video_text_to_video"
    VIDEO_IMAGE_TO_VIDEO = "video_image_to_video"
    TTS = "tts"
    VOICE_CLONING = "voice_cloning"
    MUSIC_GENERATION = "music_generation"
    SFX_GENERATION = "sfx_generation"
    UPSCALE = "upscale"


class ProviderRequirement:
    """Capability requirement specification for a shot.
    
    Defines what capabilities are needed and how to score/filter providers.
    """
    
    def __init__(
        self,
        capability: Capability,
        constraints: dict[str, Any] | None = None,
        preferences: dict[str, Any] | None = None,
    ):
        """Initialize provider requirement.
        
        Args:
            capability: Required capability type
            constraints: Hard requirements that MUST be satisfied
            preferences: Soft requirements used for scoring (SHOULD satisfy)
        
        Example constraints:
            {
                "min_resolution": (1920, 1080),
                "max_duration_seconds": 5.0,
                "supports_reference_image": True,
            }
        
        Example preferences:
            {
                "preferred_style": "3d_cartoon",
                "cost_tier": "low",  # low/medium/high
                "quality_tier": "high",  # low/medium/high
            }
        """
        self.capability = capability
        self.constraints = constraints or {}
        self.preferences = preferences or {}


class ProviderRouter:
    """Routes capability requests to available providers.
    
    Selects the best available provider based on:
    - Capability match
    - Hard constraints satisfaction
    - Preference scoring (cost, quality, recent success)
    """
    
    def __init__(self, registry):
        """Initialize router with tool registry.
        
        Args:
            registry: ToolRegistry instance with available providers
        """
        self.registry = registry
        self._capability_map = self._build_capability_map()
    
    def _build_capability_map(self) -> dict[Capability, list[dict]]:
        """Build map of capabilities to available providers.
        
        Returns:
            Dict mapping each Capability to list of provider info dicts
        """
        capability_map: dict[Capability, list[dict]] = {}
        
        # Get all available tools from registry
        tools = self.registry.list_tools()
        
        for tool_info in tools:
            # Extract capabilities from tool metadata
            tool_capabilities = tool_info.get("capabilities", [])
            
            for cap_str in tool_capabilities:
                try:
                    capability = Capability(cap_str)
                    if capability not in capability_map:
                        capability_map[capability] = []
                    
                    capability_map[capability].append({
                        "tool_name": tool_info["name"],
                        "supports": tool_info.get("supports", {}),
                        "cost_tier": tool_info.get("cost_tier", "medium"),
                        "quality_tier": tool_info.get("quality_tier", "medium"),
                        "status": tool_info.get("status", "AVAILABLE"),
                        "metadata": tool_info,
                    })
                except ValueError:
                    # Unknown capability string, skip
                    continue
        
        return capability_map
    
    def select_provider(
        self,
        requirement: ProviderRequirement,
        context: dict[str, Any] | None = None,
    ) -> tuple[str, dict[str, Any]]:
        """Select best available provider for requirement.
        
        Args:
            requirement: ProviderRequirement specifying needs
            context: Optional context for scoring (e.g., recent failures)
        
        Returns:
            Tuple of (provider_tool_name, adapted_params)
        
        Raises:
            ValueError: If no provider meets constraints
        """
        candidates = self._capability_map.get(requirement.capability, [])
        
        if not candidates:
            raise ValueError(
                f"No providers available for capability: {requirement.capability}"
            )
        
        # Filter by hard constraints
        viable = [
            c for c in candidates
            if self._satisfies_constraints(c, requirement.constraints)
        ]
        
        if not viable:
            raise ValueError(
                f"No provider available for {requirement.capability} "
                f"with constraints {requirement.constraints}"
            )
        
        # Score by preferences and context
        scored = [
            (self._score_provider(c, requirement.preferences, context), c)
            for c in viable
        ]
        scored.sort(reverse=True, key=lambda x: x[0])  # Highest score first
        
        best_provider = scored[0][1]
        return best_provider["tool_name"], best_provider
    
    def _satisfies_constraints(self, provider: dict, constraints: dict) -> bool:
        """Check if provider satisfies all hard constraints.
        
        Args:
            provider: Provider info dict
            constraints: Dict of constraint requirements
        
        Returns:
            True if provider meets all constraints
        """
        supports = provider.get("supports", {})
        
        # Check resolution constraint
        if "min_resolution" in constraints:
            required_width, required_height = constraints["min_resolution"]
            supported_res = supports.get("max_resolution")
            if supported_res:
                max_width, max_height = supported_res
                if max_width < required_width or max_height < required_height:
                    return False
        
        # Check reference image support
        if constraints.get("supports_reference_image"):
            if not supports.get("reference_image"):
                return False
        
        # Check max duration
        if "max_duration_seconds" in constraints:
            required_duration = constraints["max_duration_seconds"]
            supported_duration = supports.get("max_duration_seconds")
            if supported_duration and supported_duration < required_duration:
                return False
        
        # Check minimum quality tier
        if "min_quality_tier" in constraints:
            tiers = {"low": 0, "medium": 1, "high": 2}
            required_tier = tiers.get(constraints["min_quality_tier"], 0)
            provider_tier = tiers.get(provider.get("quality_tier", "medium"), 1)
            if provider_tier < required_tier:
                return False
        
        return True
    
    def _score_provider(
        self,
        provider: dict,
        preferences: dict,
        context: dict | None,
    ) -> float:
        """Score provider based on preferences and context.
        
        Scoring factors:
        - Cost tier preference (0-10 points)
        - Quality tier preference (0-10 points)
        - Recent success rate from context (0-5 points)
        - Availability status (0-5 points)
        
        Args:
            provider: Provider info dict
            preferences: Dict of preferences to score against
            context: Optional context with success rates, etc.
        
        Returns:
            Total score (higher is better)
        """
        score = 0.0
        
        # Cost tier preference
        if "cost_tier" in preferences:
            provider_cost = provider.get("cost_tier", "medium")
            if provider_cost == preferences["cost_tier"]:
                score += 10.0
            elif self._cost_tier_close(provider_cost, preferences["cost_tier"]):
                score += 5.0
        
        # Quality tier preference
        if "quality_tier" in preferences:
            provider_quality = provider.get("quality_tier", "medium")
            if provider_quality == preferences["quality_tier"]:
                score += 10.0
            elif self._quality_tier_close(provider_quality, preferences["quality_tier"]):
                score += 5.0
        
        # Style preference
        if "style" in preferences:
            supported_styles = provider.get("supports", {}).get("styles", [])
            if preferences["style"] in supported_styles:
                score += 5.0
        
        # Recent success rate (from context)
        if context and "provider_success_rates" in context:
            success_rate = context["provider_success_rates"].get(
                provider["tool_name"], 0.95  # Default to high success
            )
            score += success_rate * 5.0
        
        # Availability bonus
        if provider.get("status") == "AVAILABLE":
            score += 5.0
        elif provider.get("status") == "DEGRADED":
            score += 2.0
        
        return score
    
    def _cost_tier_close(self, tier1: str, tier2: str) -> bool:
        """Check if two cost tiers are adjacent."""
        tiers = ["low", "medium", "high"]
        try:
            idx1 = tiers.index(tier1)
            idx2 = tiers.index(tier2)
            return abs(idx1 - idx2) == 1
        except ValueError:
            return False
    
    def _quality_tier_close(self, tier1: str, tier2: str) -> bool:
        """Check if two quality tiers are adjacent."""
        tiers = ["low", "medium", "high"]
        try:
            idx1 = tiers.index(tier1)
            idx2 = tiers.index(tier2)
            return abs(idx1 - idx2) == 1
        except ValueError:
            return False
    
    def get_fallback_providers(
        self,
        requirement: ProviderRequirement,
        primary_provider: str,
        context: dict[str, Any] | None = None,
    ) -> list[str]:
        """Get ordered list of fallback providers.
        
        Useful for retry logic when primary provider fails.
        
        Args:
            requirement: Original requirement
            primary_provider: Provider to exclude from fallbacks
            context: Optional context for scoring
        
        Returns:
            List of provider tool names, ordered by score
        """
        candidates = self._capability_map.get(requirement.capability, [])
        
        # Filter viable candidates (excluding primary)
        viable = [
            c for c in candidates
            if c["tool_name"] != primary_provider
            and self._satisfies_constraints(c, requirement.constraints)
        ]
        
        # Score and sort
        scored = [
            (self._score_provider(c, requirement.preferences, context), c)
            for c in viable
        ]
        scored.sort(reverse=True, key=lambda x: x[0])
        
        return [c["tool_name"] for _, c in scored]
