"""Capability-based provider abstraction for model-agnostic generation."""

from lib.capabilities.provider_abstraction import (
    Capability,
    ProviderRequirement,
    ProviderRouter,
)
from lib.capabilities.prompt_adapter import (
    PromptAdapter,
    adapter_for_capability,
    get_prompt_adapter,
)

__all__ = [
    "Capability",
    "ProviderRequirement",
    "ProviderRouter",
    "PromptAdapter",
    "adapter_for_capability",
    "get_prompt_adapter",
]
