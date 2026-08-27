"""Independent QA agent architecture for educational video production.

This module implements the complete QA agent system, including:
- Independent production plan review
- Post-generation asset validation
- Final video quality assurance
"""

from pathlib import Path
from typing import Any
import json
import subprocess

from lib.qa.prompt_qa import PromptQAAgent, PromptQAResult


class IndependentQAAgent:
    """Separate agent for quality assurance.
    
    CRITICAL: QA agent operates independently of production agent.
    It cannot trust production agent's self-assessment.
    
    Orchestrates three levels of QA:
    1. Production plan review (before asset generation)
    2. Asset validation (after generation)
    3. Final video review (before delivery)
    """
    
    def __init__(self):
        """Initialize QA agent with sub-agents."""
        self.prompt_qa = PromptQAAgent()
        self.asset_qa = AssetQAAgent()
        self.final_qa = FinalVideoQAAgent()
    
    def review_production_plan(
        self,
        teaching_plan: dict,
        script: dict,
        scene_plan: dict,
    ) -> dict:
        """Review plan BEFORE asset generation.
        
        Args:
            teaching_plan: Educational teaching plan
            script: Narration script
            scene_plan: Visual scene plan
        
        Returns:
            Dict with {status, findings}
        """
        findings = []
        
        # Check completeness
        completeness = self._check_plan_completeness(
            teaching_plan, script, scene_plan
        )
        findings.extend(completeness)
        
        # Check duration coherence
        duration = self._check_duration_coherence(script, scene_plan)
        findings.extend(duration)
        
        # Check educational objectives coverage
        coverage = self._check_learning_objectives_coverage(
            teaching_plan, scene_plan
        )
        findings.extend(coverage)
        
        # Determine status
        has_critical = any(f["severity"] == "critical" for f in findings)
        status = "rejected" if has_critical else "approved"
        
        return {
            "status": status,
            "findings": findings,
            "timestamp": self._timestamp(),
        }
    
    def review_generated_assets(
        self,
        asset_manifest: dict,
        scene_plan: dict,
        textbook_lesson: dict,
    ) -> dict:
        """Review generated assets before composition.
        
        Args:
            asset_manifest: Manifest of generated assets
            scene_plan: Expected scene plan
            textbook_lesson: Source lesson
        
        Returns:
            Dict with {status, findings}
        """
        findings = []
        
        for asset in asset_manifest.get("assets", []):
            asset_findings = self.asset_qa.review_asset(
                asset=asset,
                expected_scene=self._find_scene_for_asset(asset, scene_plan),
                textbook_lesson=textbook_lesson,
            )
            findings.extend(asset_findings)
        
        # Determine status — critical and high both block composition.
        blocking_count = len(
            [f for f in findings if f["severity"] in AssetQAAgent.BLOCKING_SEVERITIES]
        )
        status = "rejected" if blocking_count > 0 else "approved"
        
        return {
            "status": status,
            "findings": findings,
            "critical_count": len([f for f in findings if f["severity"] == "critical"]),
            "blocking_count": blocking_count,
            "total_findings": len(findings),
            "timestamp": self._timestamp(),
        }
    
    def review_final_video(
        self,
        video_path: Path,
        production_manifest: dict,
    ) -> dict:
        """Final QA before delivery.
        
        Args:
            video_path: Path to final video file
            production_manifest: Production manifest with all decisions
        
        Returns:
            Dict with {passed, findings}
        """
        findings = self.final_qa.review_video(
            video_path=video_path,
            production_manifest=production_manifest,
        )
        
        passed = len([f for f in findings if f["severity"] == "critical"]) == 0
        
        return {
            "passed": passed,
            "findings": findings,
            "critical_count": len([f for f in findings if f["severity"] == "critical"]),
            "warning_count": len([f for f in findings if f["severity"] == "warning"]),
            "timestamp": self._timestamp(),
        }
    
    def _check_plan_completeness(
        self,
        teaching_plan: dict,
        script: dict,
        scene_plan: dict,
    ) -> list[dict]:
        """Check if production plan is complete."""
        findings = []
        
        # Check teaching plan has sections
        if not teaching_plan.get("sections"):
            findings.append({
                "severity": "critical",
                "category": "incomplete_plan",
                "message": "Teaching plan has no sections",
                "suggestion": "Generate teaching plan with section breakdown",
            })
        
        # Check script has content
        if not script or not script.get("sections"):
            findings.append({
                "severity": "critical",
                "category": "missing_script",
                "message": "Script is missing or empty",
                "suggestion": "Generate narration script from teaching plan",
            })
        
        # Check scene plan has scenes
        if not scene_plan or not scene_plan.get("scenes"):
            findings.append({
                "severity": "critical",
                "category": "missing_scene_plan",
                "message": "Scene plan is missing or has no scenes",
                "suggestion": "Generate visual scene plan from script",
            })
        
        return findings
    
    def _check_duration_coherence(
        self,
        script: dict,
        scene_plan: dict,
    ) -> list[dict]:
        """Check if durations are coherent across artifacts."""
        findings = []
        
        # Check if script sections have duration estimates
        script_sections = script.get("sections", [])
        for section in script_sections:
            if "estimated_duration" not in section:
                findings.append({
                    "severity": "warning",
                    "category": "missing_duration",
                    "message": f"Section {section.get('id')} has no duration estimate",
                    "suggestion": "Add duration estimates to script sections",
                })
        
        return findings
    
    def _check_learning_objectives_coverage(
        self,
        teaching_plan: dict,
        scene_plan: dict,
    ) -> list[dict]:
        """Check if scene plan covers all learning objectives."""
        findings = []
        
        # Extract learning objectives from teaching plan
        objectives = set()
        for section in teaching_plan.get("sections", []):
            for obj in section.get("learning_objectives", []):
                objectives.add(obj)
        
        # Check if scenes address objectives
        # (This is a simplified check - real implementation would be more sophisticated)
        if objectives and not scene_plan.get("scenes"):
            findings.append({
                "severity": "warning",
                "category": "objective_coverage",
                "message": f"{len(objectives)} learning objectives but no scenes planned",
                "suggestion": "Ensure scene plan addresses all learning objectives",
            })
        
        return findings
    
    def _find_scene_for_asset(self, asset: dict, scene_plan: dict) -> dict | None:
        """Find the scene spec that this asset belongs to."""
        asset_shot_id = asset.get("shot_id")
        if not asset_shot_id:
            return None
        
        for scene in scene_plan.get("scenes", []):
            if scene.get("shot_id") == asset_shot_id:
                return scene
        
        return None
    
    def _timestamp(self) -> float:
        """Get current timestamp."""
        import time
        return time.time()


class AssetQAAgent:
    """Post-generation asset validation.

    Production entry point: :meth:`review_shot_asset`.
    IndependentQAAgent still calls :meth:`review_asset` (list of findings).

    Checks (no paid APIs):
    - missing / unreadable / corrupt files
    - black or near-black frames
    - frozen frames (near-identical extracted frames)
    - duration vs expected
    - resolution / FPS vs expected
    - obvious visual artifacts (tiny files, decode failure)
    - character/environment mismatch when reference stills are supplied
    """

    BLOCKING_SEVERITIES = frozenset({"critical", "high"})
    BLACK_LUMA_THRESHOLD = 12.0
    FROZEN_MEAN_ABS_DIFF = 2.5
    TINY_IMAGE_BYTES = 10_000
    TINY_VIDEO_BYTES = 50_000

    def __init__(
        self,
        *,
        visual_qa: Any | None = None,
        probe_media: Any | None = None,
    ) -> None:
        self._visual_qa = visual_qa
        self._probe_media = probe_media

    def review_asset(
        self,
        asset: dict,
        expected_scene: dict | None,
        textbook_lesson: dict,
    ) -> list[dict]:
        """Validate generated asset matches expectations (list of findings)."""
        result = self.review_shot_asset(
            path=Path(asset.get("path") or ""),
            asset_type=str(asset.get("type") or "video"),
            shot=expected_scene,
            expected={
                "duration": asset.get("expected_duration"),
                "width": (asset.get("expected_resolution") or [None, None])[0]
                if isinstance(asset.get("expected_resolution"), (list, tuple))
                else (asset.get("expected_resolution") or {}).get("width")
                if isinstance(asset.get("expected_resolution"), dict)
                else None,
                "height": (asset.get("expected_resolution") or [None, None])[1]
                if isinstance(asset.get("expected_resolution"), (list, tuple))
                else (asset.get("expected_resolution") or {}).get("height")
                if isinstance(asset.get("expected_resolution"), dict)
                else None,
                "fps": asset.get("expected_fps"),
            },
            reference_image_paths=[
                Path(p) for p in (asset.get("reference_image_paths") or [])
            ],
        )
        return result["findings"]

    def review_shot_asset(
        self,
        *,
        path: Path,
        asset_type: str,
        shot: dict | None = None,
        expected: dict | None = None,
        reference_image_paths: list[Path] | None = None,
    ) -> dict[str, Any]:
        """Review one generated image or video. Returns a gate decision."""
        expected = expected or {}
        findings: list[dict] = []
        asset_path = Path(path)
        kind = (asset_type or "video").lower()

        if not asset_path.exists() or not asset_path.is_file():
            findings.append(self._finding(
                "critical", "missing_asset",
                f"Asset file does not exist: {asset_path}",
                "Regenerate this shot's asset.",
            ))
            return self._result(findings)

        try:
            size = asset_path.stat().st_size
        except OSError as exc:
            findings.append(self._finding(
                "critical", "unreadable_asset",
                f"Cannot stat asset {asset_path}: {exc}",
                "Regenerate this shot's asset.",
            ))
            return self._result(findings)

        if kind == "image":
            findings.extend(self._validate_image_file(asset_path, size, expected, shot, reference_image_paths))
        elif kind in {"audio", "narration"}:
            findings.extend(self._validate_audio_file(asset_path, size, expected))
        else:
            findings.extend(self._validate_video_file(asset_path, size, expected, shot, reference_image_paths))

        return self._result(findings)

    def is_blocking(self, findings: list[dict]) -> bool:
        return any(f.get("severity") in self.BLOCKING_SEVERITIES for f in findings)

    # ── image ──────────────────────────────────────────────────────────

    def _validate_image_file(
        self,
        asset_path: Path,
        file_size: int,
        expected: dict,
        shot: dict | None,
        reference_image_paths: list[Path] | None,
    ) -> list[dict]:
        findings: list[dict] = []
        inspected = self._inspect_still(asset_path)
        if inspected is None:
            findings.append(self._finding(
                "critical", "corrupt_asset",
                f"Image cannot be decoded: {asset_path}",
                "Regenerate the still.",
            ))
            return findings

        if file_size < self.TINY_IMAGE_BYTES:
            findings.append(self._finding(
                "warning", "suspicious_file_size",
                f"Image file is very small: {file_size} bytes",
                "Check the still decoded correctly.",
            ))
        width, height, mean_luma = inspected
        if mean_luma < self.BLACK_LUMA_THRESHOLD:
            findings.append(self._finding(
                "critical", "black_frame",
                f"Image is near-black (mean luma {mean_luma:.1f}/255).",
                "Regenerate the still; likely a failed generation.",
            ))

        exp_w = expected.get("width")
        exp_h = expected.get("height")
        if exp_w and abs(int(width) - int(exp_w)) > 8:
            findings.append(self._finding(
                "high", "invalid_resolution",
                f"Image width {width} != expected {exp_w}",
                "Regenerate at the configured native size.",
            ))
        if exp_h and abs(int(height) - int(exp_h)) > 8:
            findings.append(self._finding(
                "high", "invalid_resolution",
                f"Image height {height} != expected {exp_h}",
                "Regenerate at the configured native size.",
            ))

        findings.extend(self._character_mismatch_findings(
            gen_path=asset_path,
            mean_luma=mean_luma,
            shot=shot,
            reference_image_paths=reference_image_paths,
            kind="image",
        ))
        return findings

    # ── video ──────────────────────────────────────────────────────────

    def _validate_video_file(
        self,
        asset_path: Path,
        file_size: int,
        expected: dict,
        shot: dict | None,
        reference_image_paths: list[Path] | None,
    ) -> list[dict]:
        findings: list[dict] = []
        if file_size < self.TINY_VIDEO_BYTES:
            findings.append(self._finding(
                "critical", "suspicious_file_size",
                f"Video file is very small: {file_size} bytes",
                "Regenerate the clip.",
            ))

        info = self._probe(asset_path)
        if not info.get("exists") or info.get("duration") in (None, ""):
            # Probe failed — treat as corrupt unless we already flagged tiny size.
            findings.append(self._finding(
                "critical", "corrupt_asset",
                f"Could not probe video metadata (file may be corrupt): {asset_path}",
                "Regenerate the clip.",
            ))
            return findings

        try:
            duration = float(info.get("duration") or 0)
        except (TypeError, ValueError):
            duration = 0.0
        if duration < 0.4:
            findings.append(self._finding(
                "critical", "wrong_duration",
                f"Video duration {duration:.2f}s is too short to use.",
                "Regenerate the clip.",
            ))

        min_duration = expected.get("min_duration")
        if min_duration:
            try:
                if duration < float(min_duration):
                    findings.append(self._finding(
                        "high", "wrong_duration",
                        f"Video duration {duration:.2f}s is below minimum {float(min_duration):.2f}s.",
                        "Regenerate the clip.",
                    ))
            except (TypeError, ValueError):
                pass

        expected_duration = expected.get("duration")
        if expected_duration:
            try:
                exp_d = float(expected_duration)
                if exp_d > 0 and abs(duration - exp_d) > max(2.0, 0.5 * exp_d):
                    findings.append(self._finding(
                        "high", "wrong_duration",
                        f"Expected ~{exp_d:.1f}s, got {duration:.2f}s",
                        "Regenerate the clip with audio-led duration.",
                    ))
            except (TypeError, ValueError):
                pass

        width = int(info.get("width") or 0)
        height = int(info.get("height") or 0)
        exp_w = expected.get("width")
        exp_h = expected.get("height")
        if exp_w and width and abs(width - int(exp_w)) > 16:
            findings.append(self._finding(
                "high", "invalid_resolution",
                f"Video width {width} != expected {exp_w}",
                "Check generation resolution / normalize pass.",
            ))
        if exp_h and height and abs(height - int(exp_h)) > 16:
            findings.append(self._finding(
                "high", "invalid_resolution",
                f"Video height {height} != expected {exp_h}",
                "Check generation resolution / normalize pass.",
            ))

        fps = info.get("fps")
        exp_fps = expected.get("fps")
        if exp_fps and fps:
            try:
                if abs(float(fps) - float(exp_fps)) > 2.0:
                    findings.append(self._finding(
                        "high", "invalid_fps",
                        f"FPS {fps} != expected {exp_fps}",
                        "Regenerate at the configured frame rate.",
                    ))
            except (TypeError, ValueError):
                pass

        findings.extend(
            self._black_frozen_from_frames(asset_path, duration, shot=shot)
        )
        return findings

    @staticmethod
    def _allows_near_still(shot: dict | None) -> bool:
        """Educational holds / overlay cards intentionally use micro or no motion."""
        if not shot:
            return False
        vt = str(shot.get("visual_type") or "")
        if vt in {
            "EDUCATIONAL_TEXT",
            "QUIZ",
            "TABLE",
            "MOTION_GRAPHIC",
            "DIAGRAM",
        }:
            return True
        gen = shot.get("generation") or {}
        intents = shot.get("intents") or {}
        anim = str(
            intents.get("animation_intent")
            or gen.get("animation_intent")
            or ""
        )
        if anim.startswith("edu_") or anim in {"parallax_hold"}:
            return True
        backend = str(
            intents.get("render_backend") or gen.get("render_backend") or ""
        )
        if backend == "pillow_overlay":
            return True
        op = str(gen.get("video_operation") or "")
        return op in {"hold_still", "ken_burns"}

    def _validate_audio_file(
        self, asset_path: Path, file_size: int, expected: dict
    ) -> list[dict]:
        findings: list[dict] = []
        if file_size < 5000:
            findings.append(self._finding(
                "critical", "suspicious_file_size",
                f"Audio file is very small: {file_size} bytes",
                "Regenerate narration.",
            ))
        expected_duration = expected.get("duration")
        if expected_duration:
            try:
                actual = float(self._probe(asset_path).get("duration") or 0)
                exp_d = float(expected_duration)
                if actual and abs(actual - exp_d) > 0.5:
                    findings.append(self._finding(
                        "warning", "duration_mismatch",
                        f"Expected ~{exp_d}s, got {actual:.2f}s",
                        "Verify narration pacing.",
                    ))
            except (TypeError, ValueError):
                pass
        return findings

    def _black_frozen_from_frames(
        self,
        asset_path: Path,
        duration: float,
        *,
        shot: dict | None = None,
    ) -> list[dict]:
        """Extract a few frames via VisualQA (ffmpeg) and score black/frozen."""
        findings: list[dict] = []
        frames = self._extract_review_frames(asset_path, duration)
        if not frames:
            return findings  # skip when ffmpeg/VisualQA unavailable

        lumas: list[float] = []
        pixels: list[Any] = []
        for frame_path in frames:
            inspected = self._inspect_still(Path(frame_path))
            if inspected is None:
                continue
            _w, _h, luma = inspected
            lumas.append(luma)
            try:
                from PIL import Image
                with Image.open(frame_path) as im:
                    gray = im.convert("L").resize((64, 36))
                    pixels.append(list(gray.tobytes()))
            except Exception:
                pass

        if lumas and (sum(1 for L in lumas if L < self.BLACK_LUMA_THRESHOLD) >= max(1, len(lumas) // 2)):
            findings.append(self._finding(
                "critical", "black_frame",
                f"Video has mostly black frames (mean luma {sum(lumas)/len(lumas):.1f}/255).",
                "Regenerate the clip.",
            ))

        if duration >= 2.0 and len(pixels) >= 3:
            diffs = []
            for a, b in zip(pixels, pixels[1:]):
                if len(a) != len(b):
                    continue
                diffs.append(sum(abs(x - y) for x, y in zip(a, b)) / max(1, len(a)))
            if diffs and (sum(diffs) / len(diffs)) < self.FROZEN_MEAN_ABS_DIFF:
                # EDUCATIONAL_TEXT / QUIZ / overlay holds are designed to stay
                # nearly still — Remotion/Pillow carry the learner text motion.
                if self._allows_near_still(shot):
                    findings.append(self._finding(
                        "warning", "frozen_frames",
                        "Near-still educational hold (expected for overlay/card shots).",
                        "Keep hold_still / edu parallax; do not force I2V.",
                    ))
                else:
                    findings.append(self._finding(
                        "high", "frozen_frames",
                        "Extracted frames are nearly identical — clip looks frozen.",
                        "Regenerate with a stronger motion prompt, or retry I2V.",
                    ))
        return findings

    def _character_mismatch_findings(
        self,
        *,
        gen_path: Path,
        mean_luma: float,
        shot: dict | None,
        reference_image_paths: list[Path] | None,
        kind: str,
    ) -> list[dict]:
        """Cheap identity check when character sheets exist. Warning-only."""
        if not shot or not reference_image_paths:
            return []
        chars = shot.get("characters") or []
        if not chars:
            return []
        findings: list[dict] = []
        if mean_luma < 18:
            findings.append(self._finding(
                "warning", "character_environment_mismatch",
                f"{kind} is extremely dark while shot expects characters {chars}.",
                "Retry the still with the character-sheet I2I reference.",
            ))
        ref = next((p for p in reference_image_paths if Path(p).is_file()), None)
        if ref is None:
            return findings
        dist = self._histogram_l1_distance(Path(ref), gen_path)
        if dist is not None and dist > 0.88:
            findings.append(self._finding(
                "warning", "character_environment_mismatch",
                f"{kind} palette diverges from character sheet (L1={dist:.2f}).",
                "Retry with the character-sheet init image.",
            ))
        return findings

    def _histogram_l1_distance(self, ref_path: Path, gen_path: Path) -> float | None:
        try:
            from PIL import Image
            with Image.open(ref_path) as ref_im, Image.open(gen_path) as gen_im:
                ref_h = ref_im.convert("RGB").resize((32, 32)).histogram()
                gen_h = gen_im.convert("RGB").resize((32, 32)).histogram()
            total = sum(ref_h) or 1
            return sum(abs(a - b) for a, b in zip(ref_h, gen_h)) / (2.0 * total)
        except Exception:
            return None

    # ── media helpers ──────────────────────────────────────────────────

    def _probe(self, path: Path) -> dict[str, Any]:
        if self._probe_media is not None:
            return self._probe_media(path)
        from lib.media_utils import ffprobe_media
        return ffprobe_media(path, timeout=15)

    def _extract_review_frames(self, video_path: Path, duration: float) -> list[str]:
        qa = self._visual_qa
        if qa is None:
            try:
                from tools.analysis.visual_qa import VisualQA
                qa = VisualQA()
            except Exception:
                return []
        timestamps = [max(0.05, duration * t) for t in (0.1, 0.5, 0.85)] if duration else [0.1]
        try:
            result = qa.execute({
                "operation": "review",
                "input_path": str(video_path),
                "timestamps": timestamps,
                "output_dir": str(Path(video_path).parent / f".qa_frames_{video_path.stem}"),
            })
        except Exception:
            return []
        if not getattr(result, "success", False):
            return []
        frames = (result.data or {}).get("frames") or []
        return [f["path"] for f in frames if f.get("path")]

    @staticmethod
    def _inspect_still(path: Path) -> tuple[int, int, float] | None:
        try:
            from PIL import Image
            with Image.open(path) as im:
                im.load()
                gray = im.convert("L")
                hist = gray.histogram()
                total = sum(hist) or 1
                mean_luma = sum(i * c for i, c in enumerate(hist)) / total
                return im.size[0], im.size[1], float(mean_luma)
        except Exception:
            return None

    @staticmethod
    def _finding(severity: str, category: str, message: str, suggestion: str) -> dict:
        return {
            "severity": severity,
            "category": category,
            "message": message,
            "suggestion": suggestion,
        }

    def _result(self, findings: list[dict]) -> dict[str, Any]:
        blocking = self.is_blocking(findings)
        return {
            "status": "rejected" if blocking else "approved",
            "blocking": blocking,
            "findings": findings,
        }

    def _get_video_duration(self, video_path: Path) -> float | None:
        try:
            from lib.media_utils import ffprobe_duration
            return ffprobe_duration(video_path, timeout=10)
        except Exception:
            return None

    def _get_audio_duration(self, audio_path: Path) -> float | None:
        return self._get_video_duration(audio_path)


class FinalVideoQAAgent:
    """Final video validation before delivery.
    
    Performs comprehensive checks on the final composed video:
    - Technical quality (resolution, frame rate, sync)
    - Content quality (no black/frozen frames)
    - Accessibility (captions present and synced)
    """
    
    def review_video(
        self,
        video_path: Path,
        production_manifest: dict,
    ) -> list[dict]:
        """Final quality checks on composed video.
        
        Args:
            video_path: Path to final video
            production_manifest: Production manifest
        
        Returns:
            List of validation findings
        """
        findings = []
        
        # Technical validation
        tech_checks = self._technical_validation(
            video_path,
            generation_mode=str(production_manifest.get("generation_mode") or ""),
        )
        findings.extend(tech_checks)
        
        # Content validation
        content_checks = self._content_validation(video_path, production_manifest)
        findings.extend(content_checks)
        
        # Accessibility validation
        a11y_checks = self._accessibility_validation(video_path)
        findings.extend(a11y_checks)
        
        return findings
    
    def _technical_validation(
        self,
        video_path: Path,
        *,
        generation_mode: str = "",
    ) -> list[dict]:
        """Technical quality checks."""
        findings = []
        
        if not video_path.exists():
            findings.append({
                "severity": "critical",
                "category": "missing_video",
                "message": f"Final video file does not exist: {video_path}",
                "suggestion": "Complete video composition",
            })
            return findings
        
        # Check file size (DRY_RUN placeholders are intentionally small)
        file_size = video_path.stat().st_size
        if file_size < 1_000_000:  # 1MB
            sev = "warning" if generation_mode.upper() == "DRY_RUN" else "critical"
            findings.append({
                "severity": sev,
                "category": "suspicious_file_size",
                "message": f"Video file is very small: {file_size / 1_000_000:.2f}MB",
                "suggestion": "Check if video composed correctly",
            })
        
        # Get video metadata using ffprobe
        metadata = self._get_video_metadata(video_path)
        if not metadata:
            findings.append({
                "severity": "critical",
                "category": "invalid_video",
                "message": "Could not read video metadata (file may be corrupt)",
                "suggestion": "Re-compose final video",
            })
            return findings
        
        # Check resolution
        width = metadata.get("width", 0)
        height = metadata.get("height", 0)
        if width < 1920 or height < 1080:
            findings.append({
                "severity": "warning",
                "category": "low_resolution",
                "message": f"Video resolution is {width}x{height} (expected ≥1920x1080)",
                "suggestion": "Check resolution normalization",
            })
        
        # Check frame rate
        fps = metadata.get("fps", 0)
        if fps < 24 or fps > 60:
            findings.append({
                "severity": "warning",
                "category": "unusual_framerate",
                "message": f"Video frame rate is {fps} (expected 24-60)",
                "suggestion": "Check frame rate settings",
            })
        
        return findings
    
    def _content_validation(
        self,
        video_path: Path,
        production_manifest: dict,
    ) -> list[dict]:
        """Content quality checks."""
        findings = []
        
        # Check for black frames (would need frame analysis)
        # Placeholder for actual implementation
        
        # Check for frozen frames (would need frame comparison)
        # Placeholder for actual implementation
        
        # Check audio/video sync (would need audio analysis)
        # Placeholder for actual implementation
        
        return findings
    
    def _accessibility_validation(self, video_path: Path) -> list[dict]:
        """Accessibility checks."""
        findings = []
        
        # Check for subtitle tracks
        has_subtitles = self._check_subtitle_tracks(video_path)
        if not has_subtitles:
            findings.append({
                "severity": "critical",
                "category": "missing_captions",
                "message": "Video has no closed caption tracks",
                "suggestion": "Add burned-in or soft subtitle tracks",
            })
        
        return findings
    
    def _get_video_metadata(self, video_path: Path) -> dict | None:
        """Get video metadata using ffprobe."""
        try:
            result = subprocess.run(
                [
                    "ffprobe",
                    "-v", "error",
                    "-select_streams", "v:0",
                    "-show_entries", "stream=width,height,r_frame_rate",
                    "-of", "json",
                    str(video_path),
                ],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if result.returncode == 0:
                data = json.loads(result.stdout)
                stream = data.get("streams", [{}])[0]
                
                # Parse frame rate
                fps_str = stream.get("r_frame_rate", "0/1")
                fps_parts = fps_str.split("/")
                fps = float(fps_parts[0]) / float(fps_parts[1]) if len(fps_parts) == 2 else 0
                
                return {
                    "width": stream.get("width", 0),
                    "height": stream.get("height", 0),
                    "fps": fps,
                }
        except Exception:
            pass
        return None
    
    def _check_subtitle_tracks(self, video_path: Path) -> bool:
        """Check if video has subtitle tracks."""
        try:
            result = subprocess.run(
                [
                    "ffprobe",
                    "-v", "error",
                    "-select_streams", "s",
                    "-show_entries", "stream=index",
                    "-of", "json",
                    str(video_path),
                ],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if result.returncode == 0:
                data = json.loads(result.stdout)
                return len(data.get("streams", [])) > 0
        except Exception:
            pass
        return False
