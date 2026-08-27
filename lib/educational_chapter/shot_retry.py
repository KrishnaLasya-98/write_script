"""Shot-level resume and retry capabilities for long-form orchestration.

This module enables granular control over shot regeneration without
needing to regenerate entire sections.

INTEGRATION STATUS:
The shot-level checkpoint system is integrated directly into render_section()
via setup_shot_level_resume(). When render_section is called with resume=True,
it will automatically skip completed shots and continue from the last failure point.

For explicit single-shot retry, use the retry_shot() function which will
re-run render_section for that specific section after resetting the shot's
completion status.
"""

from pathlib import Path
from typing import Any
import json
import os


ASSET_QA_MAX_ATTEMPTS_ENV = "EDUCATIONAL_ASSET_QA_MAX_ATTEMPTS"
ASSET_QA_ALLOW_MODEL_FALLBACK_ENV = "EDUCATIONAL_ASSET_QA_ALLOW_MODEL_FALLBACK"
DEFAULT_ASSET_QA_MAX_ATTEMPTS = 2

_SECTION_DOWNSTREAM_RELATIVE = (
    "meta/timeline.json",
    "assets/captions/section.srt",
    "assets/captions/section.vtt",
    "assets/captions/section.subtitle_gen.srt",
    "renders/section.mp4",
)


def max_asset_qa_attempts() -> int:
    """Bounded retries: 1 generate + (N-1) targeted retries. Default 2."""
    raw = os.environ.get(ASSET_QA_MAX_ATTEMPTS_ENV, str(DEFAULT_ASSET_QA_MAX_ATTEMPTS))
    try:
        return max(1, int(str(raw).strip()))
    except (TypeError, ValueError):
        return DEFAULT_ASSET_QA_MAX_ATTEMPTS


def allow_asset_qa_model_fallback() -> bool:
    """False unless the operator explicitly allows model/provider hopping."""
    return os.environ.get(ASSET_QA_ALLOW_MODEL_FALLBACK_ENV, "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def shot_artifact_paths(section_dir: Path, shot_id: str) -> dict[str, Path]:
    """Every on-disk artifact owned by one shot (not shared section outputs)."""
    root = Path(section_dir)
    return {
        "image": root / "assets" / "images" / f"{shot_id}.png",
        "image_url": root / "assets" / "images" / f"{shot_id}.url.txt",
        "video": root / "assets" / "videos" / f"{shot_id}.mp4",
        "video_norm": root / "assets" / "videos_normalized" / f"{shot_id}.mp4",
        "segment": root / "assets" / "segments" / f"{shot_id}_muxed.mp4",
        "overlay": root / "assets" / "overlays" / f"{shot_id}_edu_muxed.mp4",
    }


def _unlink_quiet(path: Path) -> bool:
    try:
        if path.is_file():
            path.unlink()
            return True
    except OSError:
        return False
    return False


def invalidate_shot_artifacts(
    section_dir: Path,
    shot_id: str,
    *,
    include_image: bool = False,
    include_video: bool = True,
) -> list[str]:
    """Delete only this shot's generated files. Does not touch other shots."""
    paths = shot_artifact_paths(section_dir, shot_id)
    deleted: list[str] = []
    image_keys = {"image", "image_url"}
    video_keys = {"video", "video_norm", "segment", "overlay"}
    for key, path in paths.items():
        if key in image_keys and not include_image:
            continue
        if key in video_keys and not include_video:
            continue
        if _unlink_quiet(path):
            deleted.append(str(path))
    return deleted


def invalidate_shot_downstream(
    section_dir: Path,
    shot_id: str,
    *,
    include_image: bool = False,
    include_video: bool = True,
) -> dict[str, Any]:
    """Drop this shot's assets plus section timeline/compositor outputs.

    Project-level ``chapter`` sentinel is also cleared so a later compose
    cannot reuse a stitch that still contains the old clip. Other sections'
    shot checkpoints are left alone.
    """
    deleted = invalidate_shot_artifacts(
        section_dir,
        shot_id,
        include_image=include_image,
        include_video=include_video,
    )
    section_dir = Path(section_dir)
    for rel in _SECTION_DOWNSTREAM_RELATIVE:
        if _unlink_quiet(section_dir / rel):
            deleted.append(str(section_dir / rel))

    checkpoint = _load_shot_checkpoint(section_dir)
    completed = set(checkpoint.get("completed_shots", []))
    if shot_id in completed:
        completed.discard(shot_id)
        _save_shot_checkpoint(section_dir, completed)

    chapter_stages: list[str] = []
    project_dir = section_dir.parent.parent
    try:
        from lib.pipeline_state import invalidate_downstream
        from lib.educational_chapter.chapter_runner import EDUCATIONAL_CHAPTER_STAGES

        chapter_stages = invalidate_downstream(
            project_dir, "chapter", list(EDUCATIONAL_CHAPTER_STAGES)
        )
    except Exception:
        pass

    return {
        "shot_id": shot_id,
        "deleted": deleted,
        "completed_shots": sorted(completed),
        "invalidated_stages": chapter_stages,
    }


def asset_qa_log_path(section_dir: Path, shot_id: str) -> Path:
    return Path(section_dir) / "meta" / "asset_qa" / f"{shot_id}.json"


def load_asset_qa_log(section_dir: Path, shot_id: str) -> dict[str, Any]:
    path = asset_qa_log_path(section_dir, shot_id)
    if not path.is_file():
        return {"shot_id": shot_id, "attempts": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("shot_id", shot_id)
            data.setdefault("attempts", [])
            return data
    except Exception:
        pass
    return {"shot_id": shot_id, "attempts": []}


def record_asset_qa_attempt(
    section_dir: Path,
    *,
    shot_id: str,
    attempt: int,
    asset_type: str,
    provider: str | None,
    model: str | None,
    result: str,
    findings: list[dict] | None = None,
    failure_reason: str | None = None,
) -> dict[str, Any]:
    """Append one QA/retry attempt. Bounded by ``max_asset_qa_attempts`` at the caller."""
    log = load_asset_qa_log(section_dir, shot_id)
    entry = {
        "shot_id": shot_id,
        "attempt": int(attempt),
        "asset_type": asset_type,
        "provider": provider,
        "model": model,
        "result": result,
        "failure_reason": failure_reason,
        "findings": list(findings or []),
        "timestamp": _timestamp(),
    }
    log["attempts"].append(entry)
    path = asset_qa_log_path(section_dir, shot_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(log, indent=2, ensure_ascii=False), encoding="utf-8")
    return entry


def _load_section_package(section_dir: Path) -> dict[str, Any]:
    package_file = Path(section_dir) / "meta" / "section_package.json"
    if not package_file.is_file():
        raise FileNotFoundError(f"Section package not found: {package_file}")
    return json.loads(package_file.read_text(encoding="utf-8"))


def retry_shot(
    project_dir: Path,
    section_id: str,
    shot_id: str,
    generation_mode: str = "LIVE",
    override_params: dict | None = None,
) -> dict:
    """Retry generation of a single failed shot.

    Works for shots that never reached ``completed_shots`` (Asset QA failure)
    and for shots that did complete but need a targeted redo. Only this
    shot's artifacts and the affected timeline/compositor/QA state are
    invalidated. Other shots stay on disk.

    ``override_params`` may request a different image/video model only when
    ``EDUCATIONAL_ASSET_QA_ALLOW_MODEL_FALLBACK`` is set. Otherwise the
    original models on the package are reused.
    """
    section_dir = Path(project_dir) / "sections" / section_id
    try:
        package = _load_section_package(section_dir)
    except FileNotFoundError as exc:
        return {"success": False, "error": str(exc)}

    shot_ids = {s.get("shot_id") for s in package.get("shot_plan") or []}
    if shot_id not in shot_ids:
        return {
            "success": False,
            "error": f"Shot {shot_id} is not in section {section_id}",
        }

    if override_params and allow_asset_qa_model_fallback():
        for shot in package.get("shot_plan") or []:
            if shot.get("shot_id") != shot_id:
                continue
            gen = dict(shot.get("generation") or {})
            if override_params.get("image_model"):
                gen["image_model"] = override_params["image_model"]
            if override_params.get("video_model"):
                gen["video_model"] = override_params["video_model"]
            shot["generation"] = gen
            break

    invalidation = invalidate_shot_downstream(
        section_dir, shot_id, include_image=True, include_video=True
    )

    try:
        from lib.educational_chapter.section_render import render_section

        result = render_section(
            package=package,
            section_dir=section_dir,
            generation_mode=generation_mode,
            resume=True,
        )
        ok = bool(result.get("success"))
        record_asset_qa_attempt(
            section_dir,
            shot_id=shot_id,
            attempt=len(load_asset_qa_log(section_dir, shot_id).get("attempts") or []) + 1,
            asset_type="shot",
            provider=None,
            model=None,
            result="passed" if ok else "failed",
            failure_reason=None if ok else (
                (result.get("blockers") or ["Render failed"])[0]
                if isinstance(result.get("blockers"), list)
                else "Render failed"
            ),
        )
        if ok:
            return {
                "success": True,
                "report": result,
                "invalidation": invalidation,
            }
        return {
            "success": False,
            "error": (
                (result.get("blockers") or ["Unknown error"])[0]
                if result.get("blockers")
                else "Render failed"
            ),
            "report": result,
            "invalidation": invalidation,
        }
    except Exception as e:
        return {
            "success": False,
            "error": str(e),
            "invalidation": invalidation,
        }


def resume_section_from_shot(
    project_dir: Path,
    section_id: str,
    start_shot_id: str | None = None,
    generation_mode: str = "LIVE",
) -> dict:
    """Resume section generation from a specific shot.
    
    Useful when section generation was interrupted or failed
    partway through.
    
    Args:
        project_dir: Root directory for project
        section_id: Section identifier
        start_shot_id: Shot to resume from (None = find last completed)
        generation_mode: "LIVE" or "DRY_RUN"
    
    Returns:
        Dict with section render report
    """
    section_dir = project_dir / "sections" / section_id
    
    # Load shot checkpoint
    checkpoint = _load_shot_checkpoint(section_dir)
    completed_shots = set(checkpoint.get("completed_shots", []))
    
    if start_shot_id:
        # Remove start_shot_id and all subsequent shots from completed set
        # so they will be re-rendered
        package_file = section_dir / "meta" / "section_package.json"
        if package_file.exists():
            package = json.loads(package_file.read_text(encoding="utf-8"))
            shots = package.get("shot_plan", [])
            found = False
            for shot in shots:
                shot_id = shot.get("shot_id")
                if shot_id == start_shot_id:
                    found = True
                if found and shot_id in completed_shots:
                    completed_shots.discard(shot_id)
            
            _save_shot_checkpoint(section_dir, completed_shots)
    
    try:
        package = _load_section_package(section_dir)
    except FileNotFoundError as exc:
        return {"success": False, "error": str(exc)}

    # Re-run render_section with resume=True
    try:
        from lib.educational_chapter.section_render import render_section

        result = render_section(
            package=package,
            section_dir=section_dir,
            generation_mode=generation_mode,
            resume=True,
        )

        return result

    except Exception as e:
        return {
            "success": False,
            "error": str(e),
        }


def get_section_progress(
    project_dir: Path,
    section_id: str,
) -> dict:
    """Get progress status for a section.
    
    Args:
        project_dir: Root directory for project
        section_id: Section identifier
    
    Returns:
        Dict with progress stats
    """
    section_dir = project_dir / "sections" / section_id
    
    # Load section package
    package_file = section_dir / "meta" / "section_package.json"
    if not package_file.exists():
        return {
            "error": f"Section package not found: {package_file}",
        }
    
    package = json.loads(package_file.read_text(encoding="utf-8"))
    shots = package.get("shot_plan", [])
    total_shots = len(shots)
    
    # Load checkpoint
    checkpoint = _load_shot_checkpoint(section_dir)
    completed_shots = set(checkpoint.get("completed_shots", []))
    completed_count = len(completed_shots)
    
    # Calculate progress
    progress_pct = (completed_count / total_shots * 100) if total_shots > 0 else 0
    
    return {
        "section_id": section_id,
        "total_shots": total_shots,
        "completed_shots": completed_count,
        "remaining_shots": total_shots - completed_count,
        "progress_percentage": progress_pct,
        "is_complete": completed_count == total_shots,
        "completed_shot_ids": list(completed_shots),
    }


def _load_shot_checkpoint(section_dir: Path) -> dict:
    """Load shot-level checkpoint data.
    
    Args:
        section_dir: Section directory
    
    Returns:
        Checkpoint data dict
    """
    checkpoint_file = section_dir / "meta" / "shot_progress.json"
    
    if not checkpoint_file.exists():
        return {"completed_shots": []}
    
    try:
        return json.loads(checkpoint_file.read_text(encoding="utf-8"))
    except Exception:
        return {"completed_shots": []}


def _save_shot_checkpoint(section_dir: Path, completed_shots: set[str]) -> None:
    """Save shot-level checkpoint data.
    
    Args:
        section_dir: Section directory
        completed_shots: Set of completed shot IDs
    """
    checkpoint_file = section_dir / "meta" / "shot_progress.json"
    checkpoint_file.parent.mkdir(parents=True, exist_ok=True)
    
    checkpoint_data = {
        "completed_shots": sorted(completed_shots),
        "last_updated": _timestamp(),
    }
    
    checkpoint_file.write_text(
        json.dumps(checkpoint_data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def _mark_shot_complete(section_dir: Path, shot_id: str) -> None:
    """Mark a single shot as complete in checkpoint.
    
    Args:
        section_dir: Section directory
        shot_id: Shot identifier
    """
    checkpoint = _load_shot_checkpoint(section_dir)
    completed = set(checkpoint.get("completed_shots", []))
    completed.add(shot_id)
    _save_shot_checkpoint(section_dir, completed)


def _timestamp() -> float:
    """Get current timestamp."""
    import time
    return time.time()


# Integration helper for section_render.py
def setup_shot_level_resume(section_dir: Path) -> tuple[set[str], callable]:
    """Setup shot-level resume for a section render.
    
    Call this at the start of section rendering to enable
    shot-level checkpointing.
    
    Args:
        section_dir: Section directory
    
    Returns:
        Tuple of (completed_shots_set, mark_complete_callback)
    
    Usage in section_render.py:
        completed_shots, mark_complete = setup_shot_level_resume(section_dir)
        
        for shot in shots:
            if shot['shot_id'] in completed_shots:
                continue  # Skip completed
            
            # Render shot...
            mark_complete(shot['shot_id'])
    """
    checkpoint = _load_shot_checkpoint(section_dir)
    completed_shots = set(checkpoint.get("completed_shots", []))
    
    def mark_complete(shot_id: str):
        _mark_shot_complete(section_dir, shot_id)
    
    return completed_shots, mark_complete
