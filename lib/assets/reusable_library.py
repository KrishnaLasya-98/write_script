"""Persistent reusable asset system for character and environment continuity.

This module provides a library for managing reusable visual assets across
multiple lessons, chapters, and projects, ensuring consistency.
"""

from pathlib import Path
from typing import Literal
import json
import hashlib
import shutil
import time


class AssetLibrary:
    """Persistent reusable asset system.
    
    Manages characters, environments, and props with persistent IDs,
    enabling visual consistency across multiple videos.
    """
    
    def __init__(self, library_root: Path):
        """Initialize asset library.
        
        Args:
            library_root: Root directory for asset library storage
        """
        self.root = Path(library_root)
        self.characters_dir = self.root / "characters"
        self.environments_dir = self.root / "environments"
        self.props_dir = self.root / "props"
        self.voices_dir = self.root / "voices"
        
        # Create directories
        for d in [
            self.characters_dir,
            self.environments_dir,
            self.props_dir,
            self.voices_dir,
        ]:
            d.mkdir(parents=True, exist_ok=True)
    
    def register_character(
        self,
        character_id: str,
        name: str,
        visual_description: dict,
        portrait_sheet_path: Path | None = None,
        reference_images: list[Path] | None = None,
        metadata: dict | None = None,
    ) -> dict:
        """Register a character for reuse across lessons/chapters.
        
        Args:
            character_id: Unique character identifier
            name: Character name
            visual_description: Dict with appearance details
            portrait_sheet_path: Path to portrait sheet (multi-angle reference)
            reference_images: List of reference image paths
            metadata: Additional metadata (first_appearance, etc.)
        
        Returns:
            Character definition dict
        """
        char_dir = self.characters_dir / character_id
        char_dir.mkdir(exist_ok=True)
        
        # Copy portrait sheet to library
        portrait_dest = None
        if portrait_sheet_path and portrait_sheet_path.exists():
            portrait_dest = char_dir / "portrait_sheet.png"
            shutil.copy2(portrait_sheet_path, portrait_dest)
        
        # Copy reference images
        ref_dests = []
        if reference_images:
            for i, img_path in enumerate(reference_images):
                if img_path.exists():
                    dest = char_dir / f"reference_{i}{img_path.suffix}"
                    shutil.copy2(img_path, dest)
                    ref_dests.append(str(dest))
        
        # Compute visual hash for identity tracking
        visual_hash = None
        if portrait_sheet_path and portrait_sheet_path.exists():
            visual_hash = self._compute_visual_hash(portrait_sheet_path)
        
        # Store character definition
        char_def = {
            "id": character_id,
            "name": name,
            "visual_description": visual_description,
            "portrait_sheet": str(portrait_dest) if portrait_dest else None,
            "reference_images": ref_dests,
            "visual_hash": visual_hash,
            "registered_at": time.time(),
            "updated_at": time.time(),
            "metadata": metadata or {},
        }
        
        (char_dir / "character.json").write_text(
            json.dumps(char_def, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        
        return char_def
    
    def get_character(self, character_id: str) -> dict | None:
        """Retrieve character definition.
        
        Args:
            character_id: Character identifier
        
        Returns:
            Character definition dict if found, None otherwise
        """
        char_file = self.characters_dir / character_id / "character.json"
        if not char_file.exists():
            return None
        return json.loads(char_file.read_text(encoding="utf-8"))
    
    def get_character_portrait_sheet(self, character_id: str) -> Path | None:
        """Get path to character portrait sheet for I2I continuity.
        
        Args:
            character_id: Character identifier
        
        Returns:
            Path to portrait sheet if available
        """
        char = self.get_character(character_id)
        if not char:
            return None
        
        if not char.get("portrait_sheet"):
            return None
        
        portrait_path = Path(char["portrait_sheet"])
        return portrait_path if portrait_path.exists() else None
    
    def get_character_reference_images(self, character_id: str) -> list[Path]:
        """Get all reference images for a character.
        
        Args:
            character_id: Character identifier
        
        Returns:
            List of paths to reference images
        """
        char = self.get_character(character_id)
        if not char:
            return []
        
        ref_paths = []
        for ref_str in char.get("reference_images", []):
            ref_path = Path(ref_str)
            if ref_path.exists():
                ref_paths.append(ref_path)
        
        return ref_paths
    
    def update_character(
        self,
        character_id: str,
        updates: dict,
    ) -> dict | None:
        """Update character definition.
        
        Args:
            character_id: Character identifier
            updates: Dict of field updates
        
        Returns:
            Updated character definition or None if not found
        """
        char = self.get_character(character_id)
        if not char:
            return None
        
        # Apply updates
        for key, value in updates.items():
            if key in char:
                char[key] = value
        
        char["updated_at"] = time.time()
        
        # Save updated definition
        char_file = self.characters_dir / character_id / "character.json"
        char_file.write_text(
            json.dumps(char, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        
        return char
    
    def list_characters(self) -> list[dict]:
        """List all registered characters.
        
        Returns:
            List of character definitions
        """
        characters = []
        for char_dir in self.characters_dir.iterdir():
            if char_dir.is_dir():
                char = self.get_character(char_dir.name)
                if char:
                    characters.append(char)
        return characters
    
    def register_environment(
        self,
        environment_id: str,
        name: str,
        description: str,
        reference_images: list[Path],
        metadata: dict | None = None,
    ) -> dict:
        """Register an environment/location for reuse.
        
        Args:
            environment_id: Unique environment identifier
            name: Environment name
            description: Text description
            reference_images: List of reference image paths
            metadata: Additional metadata
        
        Returns:
            Environment definition dict
        """
        env_dir = self.environments_dir / environment_id
        env_dir.mkdir(exist_ok=True)
        
        # Copy reference images
        refs = []
        for i, img_path in enumerate(reference_images):
            if img_path.exists():
                dest = env_dir / f"reference_{i}{img_path.suffix}"
                shutil.copy2(img_path, dest)
                refs.append(str(dest))
        
        env_def = {
            "id": environment_id,
            "name": name,
            "description": description,
            "reference_images": refs,
            "registered_at": time.time(),
            "updated_at": time.time(),
            "metadata": metadata or {},
        }
        
        (env_dir / "environment.json").write_text(
            json.dumps(env_def, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        
        return env_def
    
    def get_environment(self, environment_id: str) -> dict | None:
        """Retrieve environment definition.
        
        Args:
            environment_id: Environment identifier
        
        Returns:
            Environment definition dict if found
        """
        env_file = self.environments_dir / environment_id / "environment.json"
        if not env_file.exists():
            return None
        return json.loads(env_file.read_text(encoding="utf-8"))
    
    def get_environment_reference_images(self, environment_id: str) -> list[Path]:
        """Get reference images for environment.
        
        Args:
            environment_id: Environment identifier
        
        Returns:
            List of reference image paths
        """
        env = self.get_environment(environment_id)
        if not env:
            return []
        
        ref_paths = []
        for ref_str in env.get("reference_images", []):
            ref_path = Path(ref_str)
            if ref_path.exists():
                ref_paths.append(ref_path)
        
        return ref_paths
    
    def list_environments(self) -> list[dict]:
        """List all registered environments.
        
        Returns:
            List of environment definitions
        """
        environments = []
        for env_dir in self.environments_dir.iterdir():
            if env_dir.is_dir():
                env = self.get_environment(env_dir.name)
                if env:
                    environments.append(env)
        return environments
    
    def register_prop(
        self,
        prop_id: str,
        name: str,
        description: str,
        reference_images: list[Path],
        metadata: dict | None = None,
    ) -> dict:
        """Register a prop/object for reuse.
        
        Args:
            prop_id: Unique prop identifier
            name: Prop name
            description: Text description
            reference_images: List of reference image paths
            metadata: Additional metadata
        
        Returns:
            Prop definition dict
        """
        prop_dir = self.props_dir / prop_id
        prop_dir.mkdir(exist_ok=True)
        
        # Copy reference images
        refs = []
        for i, img_path in enumerate(reference_images):
            if img_path.exists():
                dest = prop_dir / f"reference_{i}{img_path.suffix}"
                shutil.copy2(img_path, dest)
                refs.append(str(dest))
        
        prop_def = {
            "id": prop_id,
            "name": name,
            "description": description,
            "reference_images": refs,
            "registered_at": time.time(),
            "updated_at": time.time(),
            "metadata": metadata or {},
        }
        
        (prop_dir / "prop.json").write_text(
            json.dumps(prop_def, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        
        return prop_def
    
    def get_prop(self, prop_id: str) -> dict | None:
        """Retrieve prop definition.
        
        Args:
            prop_id: Prop identifier
        
        Returns:
            Prop definition dict if found
        """
        prop_file = self.props_dir / prop_id / "prop.json"
        if not prop_file.exists():
            return None
        return json.loads(prop_file.read_text(encoding="utf-8"))
    
    def list_props(self) -> list[dict]:
        """List all registered props.
        
        Returns:
            List of prop definitions
        """
        props = []
        for prop_dir in self.props_dir.iterdir():
            if prop_dir.is_dir():
                prop = self.get_prop(prop_dir.name)
                if prop:
                    props.append(prop)
        return props
    
    def register_voice(
        self,
        voice_id: str,
        name: str,
        provider: str,
        reference_audio: Path | None = None,
        metadata: dict | None = None,
    ) -> dict:
        """Register a voice profile for narrator consistency.
        
        Args:
            voice_id: Unique voice identifier
            name: Voice name/description
            provider: TTS provider (piper, elevenlabs, etc.)
            reference_audio: Path to reference audio sample
            metadata: Additional metadata (model_id, settings, etc.)
        
        Returns:
            Voice profile dict
        """
        voice_dir = self.voices_dir / voice_id
        voice_dir.mkdir(exist_ok=True)
        
        # Copy reference audio if provided
        ref_audio_dest = None
        if reference_audio and reference_audio.exists():
            ref_audio_dest = voice_dir / f"reference{reference_audio.suffix}"
            shutil.copy2(reference_audio, ref_audio_dest)
        
        voice_def = {
            "id": voice_id,
            "name": name,
            "provider": provider,
            "reference_audio": str(ref_audio_dest) if ref_audio_dest else None,
            "registered_at": time.time(),
            "updated_at": time.time(),
            "metadata": metadata or {},
        }
        
        (voice_dir / "voice.json").write_text(
            json.dumps(voice_def, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        
        return voice_def
    
    def get_voice(self, voice_id: str) -> dict | None:
        """Retrieve voice profile.
        
        Args:
            voice_id: Voice identifier
        
        Returns:
            Voice profile dict if found
        """
        voice_file = self.voices_dir / voice_id / "voice.json"
        if not voice_file.exists():
            return None
        return json.loads(voice_file.read_text(encoding="utf-8"))
    
    def list_voices(self) -> list[dict]:
        """List all registered voices.
        
        Returns:
            List of voice profiles
        """
        voices = []
        for voice_dir in self.voices_dir.iterdir():
            if voice_dir.is_dir():
                voice = self.get_voice(voice_dir.name)
                if voice:
                    voices.append(voice)
        return voices
    
    def _compute_visual_hash(self, image_path: Path) -> str:
        """Compute hash of image for identity tracking.
        
        Uses simple file hash. Could be enhanced with perceptual hash
        (pHash) for robust visual identity tracking.
        
        Args:
            image_path: Path to image file
        
        Returns:
            Hash string (16 hex chars)
        """
        return hashlib.sha256(image_path.read_bytes()).hexdigest()[:16]
    
    def export_manifest(self) -> dict:
        """Export complete library manifest.
        
        Returns:
            Dict with all registered assets
        """
        return {
            "library_root": str(self.root),
            "characters": self.list_characters(),
            "environments": self.list_environments(),
            "props": self.list_props(),
            "voices": self.list_voices(),
            "exported_at": time.time(),
        }
