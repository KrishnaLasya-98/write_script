"""Production manifest system for complete observability.

This module provides comprehensive traceability for every shot in a video,
enabling deep observability and audit trails from source material through
final composition.
"""

from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any
import json
import time


@dataclass
class ShotProvenance:
    """Complete provenance chain for one shot.
    
    Captures every decision point from source material through
    final composition, enabling "why does this frame exist?" queries.
    """
    shot_id: str
    
    # Source tracing
    textbook_pdf: str
    pdf_hash: str
    source_pages: list[int]
    lesson_id: str
    lesson_title: str
    section_id: str
    section_title: str
    beat_id: str
    narration_text: str
    learning_objectives: list[str] = field(default_factory=list)
    
    # Planning decisions
    visual_intent: str = ""
    narrative_intent: str = ""
    animation_intent: str = ""
    camera: dict = field(default_factory=dict)
    character_actions: list[dict] = field(default_factory=list)
    
    # Model selection
    capability_requirement: dict = field(default_factory=dict)
    selected_provider: str = ""
    provider_info: dict = field(default_factory=dict)
    fallback_providers: list[str] = field(default_factory=list)
    
    # Prompt generation
    base_prompt: str = ""
    adapted_prompt: str = ""
    prompt_adapter: str = ""
    
    # QA results
    prompt_qa: dict = field(default_factory=dict)
    asset_qa: dict = field(default_factory=dict)
    
    # Asset generation
    assets: list[dict] = field(default_factory=list)
    # Each asset: {type, path, cost_usd, generation_params, retries, timestamp}
    
    # Final composition
    timeline_position: dict = field(default_factory=dict)  # {start_sec, end_sec, audio_sync}
    final_frame_range: tuple[int, int] | None = None  # (start_frame, end_frame)
    
    # Metadata
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    
    def to_dict(self) -> dict:
        """Convert to dictionary for JSON serialization."""
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data: dict) -> "ShotProvenance":
        """Create from dictionary."""
        # Handle optional final_frame_range tuple
        if "final_frame_range" in data and data["final_frame_range"]:
            data["final_frame_range"] = tuple(data["final_frame_range"])
        return cls(**data)


class ProductionManifest:
    """Complete production observability tracker.
    
    Provides queryable audit trail for entire chapter production,
    enabling cost analysis, quality tracking, and debugging.
    """
    
    def __init__(self, project_dir: Path):
        """Initialize manifest for a project.
        
        Args:
            project_dir: Root directory for project artifacts
        """
        self.project_dir = Path(project_dir)
        self.manifest_file = self.project_dir / "meta" / "production_manifest.json"
        self.shots: dict[str, ShotProvenance] = {}
        
        # Load existing manifest if present
        if self.manifest_file.exists():
            self._load()
    
    def add_shot(self, shot_provenance: ShotProvenance) -> None:
        """Record shot provenance.
        
        Args:
            shot_provenance: Complete provenance for shot
        """
        shot_provenance.updated_at = time.time()
        self.shots[shot_provenance.shot_id] = shot_provenance
        self._save()
    
    def update_shot(self, shot_id: str, updates: dict[str, Any]) -> None:
        """Update specific fields of a shot.
        
        Args:
            shot_id: Shot identifier
            updates: Dict of field updates
        """
        if shot_id not in self.shots:
            raise ValueError(f"Shot {shot_id} not in manifest")
        
        shot = self.shots[shot_id]
        for key, value in updates.items():
            if hasattr(shot, key):
                setattr(shot, key, value)
        shot.updated_at = time.time()
        self._save()
    
    def get_shot(self, shot_id: str) -> ShotProvenance | None:
        """Retrieve shot provenance.
        
        Args:
            shot_id: Shot identifier
        
        Returns:
            ShotProvenance if found, None otherwise
        """
        return self.shots.get(shot_id)
    
    def query_frame_origin(self, frame_number: int) -> ShotProvenance | None:
        """Answer: 'Why does frame X exist?'
        
        Args:
            frame_number: Frame number in final video
        
        Returns:
            ShotProvenance for the shot containing this frame
        """
        for shot_id, shot in self.shots.items():
            if shot.final_frame_range:
                start, end = shot.final_frame_range
                if start <= frame_number <= end:
                    return shot
        return None
    
    def query_source_pages(self, shot_id: str) -> list[int]:
        """Answer: 'Which textbook pages caused this shot?'
        
        Args:
            shot_id: Shot identifier
        
        Returns:
            List of source page numbers
        """
        shot = self.shots.get(shot_id)
        return shot.source_pages if shot else []
    
    def query_cost_by_provider(self) -> dict[str, float]:
        """Answer: 'How much did each provider cost?'
        
        Returns:
            Dict mapping provider name to total cost USD
        """
        provider_costs: dict[str, float] = {}
        
        for shot in self.shots.values():
            provider = shot.selected_provider
            if not provider:
                continue
            
            shot_cost = sum(
                asset.get("cost_usd", 0.0)
                for asset in shot.assets
            )
            provider_costs[provider] = provider_costs.get(provider, 0.0) + shot_cost
        
        return provider_costs
    
    def query_retry_statistics(self) -> dict[str, dict[str, int]]:
        """Answer: 'Which providers failed most often?'
        
        Returns:
            Dict mapping provider to {attempts, failures} stats
        """
        stats: dict[str, dict[str, int]] = {}
        
        for shot in self.shots.values():
            provider = shot.selected_provider
            if not provider:
                continue
            
            if provider not in stats:
                stats[provider] = {"attempts": 0, "failures": 0}
            
            for asset in shot.assets:
                retries = asset.get("retries", 0)
                stats[provider]["attempts"] += 1 + retries
                stats[provider]["failures"] += retries
        
        return stats
    
    def query_shots_by_section(self, section_id: str) -> list[ShotProvenance]:
        """Get all shots for a section.
        
        Args:
            section_id: Section identifier
        
        Returns:
            List of ShotProvenance for section
        """
        return [
            shot for shot in self.shots.values()
            if shot.section_id == section_id
        ]
    
    def query_shots_by_provider(self, provider_name: str) -> list[ShotProvenance]:
        """Get all shots generated by a provider.
        
        Args:
            provider_name: Provider tool name
        
        Returns:
            List of ShotProvenance using this provider
        """
        return [
            shot for shot in self.shots.values()
            if shot.selected_provider == provider_name
        ]
    
    def query_failed_shots(self) -> list[ShotProvenance]:
        """Get shots with generation failures.
        
        Returns:
            List of ShotProvenance with retry count > 0
        """
        failed = []
        for shot in self.shots.values():
            total_retries = sum(
                asset.get("retries", 0)
                for asset in shot.assets
            )
            if total_retries > 0:
                failed.append(shot)
        return failed
    
    def export_audit_trail(self) -> str:
        """Export human-readable audit trail.
        
        Returns:
            Markdown formatted audit trail
        """
        lines = ["# Production Audit Trail", ""]
        lines.append(f"**Project**: {self.project_dir}")
        lines.append(f"**Total Shots**: {len(self.shots)}")
        lines.append("")
        
        # Cost summary
        costs = self.query_cost_by_provider()
        if costs:
            lines.append("## Cost by Provider")
            for provider, cost in sorted(costs.items(), key=lambda x: x[1], reverse=True):
                lines.append(f"- **{provider}**: ${cost:.2f}")
            lines.append("")
        
        # Retry summary
        retries = self.query_retry_statistics()
        if retries:
            lines.append("## Retry Statistics")
            for provider, stats in sorted(retries.items()):
                failure_rate = stats["failures"] / stats["attempts"] if stats["attempts"] > 0 else 0
                lines.append(
                    f"- **{provider}**: {stats['failures']}/{stats['attempts']} "
                    f"failures ({failure_rate:.1%})"
                )
            lines.append("")
        
        # Shot details
        lines.append("## Shot Details")
        lines.append("")
        
        for shot_id in sorted(self.shots.keys()):
            shot = self.shots[shot_id]
            lines.append(f"### Shot: {shot_id}")
            lines.append(f"**Section**: {shot.section_title} ({shot.section_id})")
            lines.append(f"**Source**: Pages {shot.source_pages}")
            lines.append(f"**Narration**: {shot.narration_text[:100]}...")
            lines.append(f"**Visual Intent**: {shot.visual_intent}")
            lines.append(f"**Provider**: {shot.selected_provider}")
            
            if shot.base_prompt:
                lines.append(f"**Prompt**: {shot.adapted_prompt[:150]}...")
            
            if shot.assets:
                asset_types = [a.get("type", "unknown") for a in shot.assets]
                lines.append(f"**Assets**: {', '.join(asset_types)}")
            
            if shot.timeline_position:
                lines.append(f"**Timeline**: {shot.timeline_position}")
            
            lines.append("")
        
        return "\n".join(lines)
    
    def export_cost_report(self) -> str:
        """Export detailed cost breakdown.
        
        Returns:
            Markdown formatted cost report
        """
        lines = ["# Cost Report", ""]
        
        # Total cost
        total_cost = sum(self.query_cost_by_provider().values())
        lines.append(f"**Total Cost**: ${total_cost:.2f}")
        lines.append("")
        
        # By provider
        lines.append("## By Provider")
        for provider, cost in sorted(
            self.query_cost_by_provider().items(),
            key=lambda x: x[1],
            reverse=True
        ):
            shot_count = len(self.query_shots_by_provider(provider))
            avg_cost = cost / shot_count if shot_count > 0 else 0
            lines.append(
                f"- **{provider}**: ${cost:.2f} "
                f"({shot_count} shots, ${avg_cost:.2f}/shot)"
            )
        lines.append("")
        
        # By section
        lines.append("## By Section")
        sections: dict[str, float] = {}
        for shot in self.shots.values():
            section_cost = sum(a.get("cost_usd", 0) for a in shot.assets)
            sections[shot.section_id] = sections.get(shot.section_id, 0) + section_cost
        
        for section_id, cost in sorted(sections.items(), key=lambda x: x[1], reverse=True):
            lines.append(f"- **{section_id}**: ${cost:.2f}")
        
        return "\n".join(lines)
    
    def _save(self) -> None:
        """Save manifest to disk."""
        data = {
            "version": "1.0",
            "project_dir": str(self.project_dir),
            "created_at": min((shot.created_at for shot in self.shots.values()), default=time.time()),
            "updated_at": time.time(),
            "shot_count": len(self.shots),
            "shots": {
                shot_id: shot.to_dict()
                for shot_id, shot in self.shots.items()
            }
        }
        
        self.manifest_file.parent.mkdir(parents=True, exist_ok=True)
        self.manifest_file.write_text(
            json.dumps(data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
    
    def _load(self) -> None:
        """Load manifest from disk."""
        if not self.manifest_file.exists():
            return
        
        data = json.loads(self.manifest_file.read_text(encoding="utf-8"))
        
        # Load shots
        self.shots = {}
        for shot_id, shot_data in data.get("shots", {}).items():
            try:
                self.shots[shot_id] = ShotProvenance.from_dict(shot_data)
            except Exception as e:
                # Log error but continue loading other shots
                print(f"Warning: Failed to load shot {shot_id}: {e}")
                continue
