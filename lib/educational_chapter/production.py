"""Step 8 — production generation from approved storyboard (source of truth).

LIVE consumes ``meta/chapter_storyboard.json`` + section packages written by
Step 7. Does not rebuild shot plans from textbook unless explicitly allowed
for DRY_RUN without a storyboard.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from pathlib import Path
from typing import Any

_log = logging.getLogger(__name__)

STORYBOARD_REQUIRE_ENV = "EDUCATIONAL_REQUIRE_STORYBOARD"
CHAPTER_QA_MAX_RETRIES_ENV = "EDUCATIONAL_CHAPTER_QA_MAX_RETRIES"
DEFAULT_CHAPTER_QA_MAX_RETRIES = 2


def chapter_qa_max_retries() -> int:
    raw = os.environ.get(CHAPTER_QA_MAX_RETRIES_ENV, str(DEFAULT_CHAPTER_QA_MAX_RETRIES))
    try:
        return max(0, int(str(raw).strip()))
    except (TypeError, ValueError):
        return DEFAULT_CHAPTER_QA_MAX_RETRIES


def require_storyboard_for_live() -> bool:
    """LIVE defaults to requiring an approved storyboard (Step 7)."""
    raw = os.environ.get(STORYBOARD_REQUIRE_ENV, "1").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def _slug_title(text: str, *, max_len: int = 48) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", (text or "").strip())
    s = re.sub(r"_+", "_", s).strip("_")
    return (s[:max_len] or "Chapter").rstrip("_")


def deterministic_chapter_filename(
    *,
    grade: str | int | None,
    chapter_index: int,
    lesson_title: str,
    chapter_id: str | None = None,
) -> str:
    """e.g. Class_4_Chapter_01_The_Secret_Tunnel.mp4"""
    g = str(grade or "4").strip() or "4"
    # Normalize "Grade 4" / "4" → digit
    m = re.search(r"(\d+)", g)
    g_num = m.group(1) if m else g.replace(" ", "_")
    idx = max(1, int(chapter_index) + 1) if chapter_index >= 0 else 1
    title = _slug_title(lesson_title or chapter_id or "Lesson")
    return f"Class_{g_num}_Chapter_{idx:02d}_{title}.mp4"


def storyboard_path(project_dir: Path) -> Path:
    return Path(project_dir) / "meta" / "chapter_storyboard.json"


def storyboard_qa_path(project_dir: Path) -> Path:
    return Path(project_dir) / "meta" / "chapter_storyboard_qa.json"


def load_approved_storyboard(
    project_dir: Path,
    *,
    require_qa_pass: bool = True,
) -> dict[str, Any] | None:
    """Load chapter storyboard; optionally require non-blocking Step 7 QA."""
    path = storyboard_path(project_dir)
    if not path.is_file():
        return None
    board = json.loads(path.read_text(encoding="utf-8"))
    kind = board.get("kind")
    if kind and kind != "educational_chapter_storyboard":
        raise ValueError(f"Unexpected storyboard kind: {kind}")
    qa_path = storyboard_qa_path(project_dir)
    if require_qa_pass and qa_path.is_file():
        qa = json.loads(qa_path.read_text(encoding="utf-8"))
        if qa.get("blocking"):
            raise ValueError(
                "Storyboard QA is blocking; revise Step 7 plan before LIVE generation. "
                f"Errors: {'; '.join((qa.get('errors') or [])[:5])}"
            )
    return board


def storyboard_inputs_hash(storyboard: dict[str, Any] | None) -> str | None:
    if not storyboard:
        return None
    payload = {
        "chapter_id": storyboard.get("chapter_id"),
        "version": storyboard.get("version"),
        "fingerprints": [
            s.get("fingerprint") for s in (storyboard.get("shots") or []) if s.get("shot_id")
        ],
        "shot_ids": [s.get("shot_id") for s in (storyboard.get("shots") or [])],
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def load_section_packages_from_disk(
    project_dir: Path,
    *,
    section_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Load generation-ready packages written by Step 7."""
    sections_root = Path(project_dir) / "sections"
    if not sections_root.is_dir():
        return []
    packages: list[dict[str, Any]] = []
    wanted = set(section_ids) if section_ids else None
    # Prefer storyboard section order when available
    dirs = sorted(
        [p for p in sections_root.iterdir() if p.is_dir()],
        key=lambda p: p.name,
    )
    for section_dir in dirs:
        sid = section_dir.name
        if wanted is not None and sid not in wanted:
            continue
        pkg_path = section_dir / "meta" / "section_package.json"
        if not pkg_path.is_file():
            continue
        packages.append(json.loads(pkg_path.read_text(encoding="utf-8")))
    return packages


def apply_storyboard_to_packages(
    packages: list[dict[str, Any]],
    storyboard: dict[str, Any],
) -> list[dict[str, Any]]:
    """Overlay approved storyboard prompts/intents onto section packages.

    Packages remain the generation contract; storyboard is authoritative for
    image/video prompts, intents, and fingerprints.
    """
    shots_by_id = {
        s.get("shot_id"): s for s in (storyboard.get("shots") or []) if s.get("shot_id")
    }
    out: list[dict[str, Any]] = []
    for pkg in packages:
        pkg = json.loads(json.dumps(pkg))  # deep copy via JSON
        plan = list(pkg.get("shot_plan") or [])
        for shot in plan:
            sid = shot.get("shot_id")
            card = shots_by_id.get(sid)
            if not card:
                continue
            vis = card.get("visual") or {}
            if vis.get("image_prompt"):
                shot["image_prompt"] = vis["image_prompt"]
            if vis.get("video_prompt"):
                shot["video_prompt"] = vis["video_prompt"]
            if card.get("image_prompt_intent"):
                intents = dict(shot.get("intents") or {})
                intents["visual_intent"] = card["image_prompt_intent"]
                shot["intents"] = intents
            if card.get("wan_motion_intent"):
                shot["animation_intent"] = card["wan_motion_intent"]
            if card.get("camera"):
                cam = dict(shot.get("camera") or {})
                for k in ("shot_size", "angle", "movement", "intent"):
                    if (card.get("camera") or {}).get(k):
                        cam[k] = card["camera"][k]
                shot["camera"] = cam
            shot["storyboard_fingerprint"] = card.get("fingerprint")
            edu = (card.get("educational_overlays") or {}).get("animation_plan")
            if edu:
                shot["animation_plan_preview"] = edu
        pkg["shot_plan"] = plan
        pkg["storyboard"] = {
            "chapter_id": storyboard.get("chapter_id"),
            "version": storyboard.get("version"),
            "source_of_truth": True,
        }
        out.append(pkg)
    return out


def invalidate_regenerate_shots(
    project_dir: Path,
    storyboard: dict[str, Any],
) -> list[dict[str, str]]:
    """Invalidate only shots listed in storyboard resume.shot_diff.regenerate_shot_ids."""
    from lib.educational_chapter.shot_retry import invalidate_shot_downstream

    resume = storyboard.get("resume") or {}
    diff = resume.get("shot_diff") or {}
    regen = list(diff.get("regenerate_shot_ids") or [])
    if not regen:
        return []

    shots_by_id = {
        s.get("shot_id"): s for s in (storyboard.get("shots") or []) if s.get("shot_id")
    }
    done: list[dict[str, str]] = []
    for shot_id in regen:
        card = shots_by_id.get(shot_id) or {}
        section_id = str(card.get("section_id") or "")
        if not section_id:
            # Parse ``section-01__shot_01``
            if "__" in shot_id:
                section_id = shot_id.split("__", 1)[0]
        if not section_id:
            _log.warning("Cannot map regenerate shot %s to a section", shot_id)
            continue
        section_dir = Path(project_dir) / "sections" / section_id
        if not section_dir.is_dir():
            continue
        invalidate_shot_downstream(
            section_dir, shot_id, include_image=True, include_video=True
        )
        done.append({"section_id": section_id, "shot_id": shot_id})
    return done


def failed_shots_from_reports(
    section_reports: list[dict[str, Any]],
    qa: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Extract {section_id, shot_id} pairs that need selective retry."""
    failed: list[dict[str, str]] = []
    seen: set[str] = set()

    def _add(section_id: str, shot_id: str) -> None:
        key = f"{section_id}/{shot_id}"
        if key in seen or not section_id or not shot_id:
            return
        seen.add(key)
        failed.append({"section_id": section_id, "shot_id": shot_id})

    for rep in section_reports:
        sid = str(rep.get("section_id") or "")
        for shot in rep.get("shots_detail") or rep.get("shots") or []:
            if not isinstance(shot, dict):
                continue
            shot_id = str(shot.get("shot_id") or "")
            status = str(shot.get("status") or shot.get("qa_status") or "").lower()
            if shot.get("success") is False or status in {"failed", "rejected"}:
                _add(sid, shot_id)
            vq = shot.get("visual_quality") or {}
            if vq.get("weak_shot") or vq.get("retry"):
                _add(sid, shot_id)
        for blocker in rep.get("blockers") or []:
            # Patterns like ``section-01__shot_02 Asset QA failed``
            m = re.search(r"((?:section-[\w-]+__)shot_\d+|shot_[\w-]+)", str(blocker), re.I)
            if m:
                token = m.group(1)
                if "__" in token:
                    sec, sh = token.split("__", 1)
                    _add(sec, token if token.startswith("section") else f"{sid}__{sh}")
                elif sid:
                    # Prefer full id from package if blocker only has shot_NN
                    _add(sid, token if "__" in token else f"{sid}__{token}" if token.startswith("shot_") else token)

    for err in (qa or {}).get("errors") or []:
        m = re.search(
            r"(section-[\w-]+)[/:]((?:section-[\w-]+__)?shot_[\w-]+)",
            str(err),
            re.I,
        )
        if m:
            _add(m.group(1), m.group(2))

    return failed


def run_final_video_qa(
    *,
    project_dir: Path,
    final_mp4: Path,
    chapter_report: dict[str, Any],
) -> dict[str, Any]:
    """Run IndependentQAAgent final-video review + chapter QA merge."""
    from lib.qa.qa_agent import IndependentQAAgent

    manifest = {
        "project_dir": str(project_dir),
        "lesson_title": chapter_report.get("lesson_title"),
        "generation_mode": chapter_report.get("generation_mode"),
        "sections": chapter_report.get("sections") or [],
        "compose_engine": chapter_report.get("compose_engine"),
        "caption_delivery": chapter_report.get("caption_delivery"),
        "storyboard": chapter_report.get("storyboard_source"),
        "single_pass_resize": True,
        "audio_led": True,
        "learner_text_renderer": "remotion_deterministic",
    }
    agent = IndependentQAAgent()
    result = agent.review_final_video(Path(final_mp4), manifest)
    return {
        "version": "1.0",
        "passed": bool(result.get("passed")),
        "findings": result.get("findings") or [],
        "critical_count": result.get("critical_count") or 0,
        "warning_count": result.get("warning_count") or 0,
        "paid_api_called": False,
    }


def selective_retry_and_recompose(
    *,
    project_dir: Path,
    failed_shots: list[dict[str, str]],
    generation_mode: str,
    section_mp4s: list[Path],
    stitch_fn: Any,
    final_path: Path,
) -> dict[str, Any]:
    """Retry only failed shots, then recompose final chapter."""
    from lib.educational_chapter.remotion_compose import compose_final_chapter
    from lib.educational_chapter.shot_retry import retry_shot

    retries: list[dict[str, Any]] = []
    mode = generation_mode.upper()
    for item in failed_shots:
        sid = item["section_id"]
        shot_id = item["shot_id"]
        if mode == "DRY_RUN":
            # DRY_RUN: invalidate + re-render section without paid APIs
            result = retry_shot(
                Path(project_dir), sid, shot_id, generation_mode="DRY_RUN"
            )
        else:
            result = retry_shot(
                Path(project_dir), sid, shot_id, generation_mode="LIVE"
            )
        retries.append(
            {
                "section_id": sid,
                "shot_id": shot_id,
                "success": bool(result.get("success")),
                "error": result.get("error"),
            }
        )
        # Refresh section mp4 path if re-rendered
        sec_mp4 = Path(project_dir) / "sections" / sid / "renders" / "section.mp4"
        if sec_mp4.is_file():
            # Keep order: replace matching path in section_mp4s
            replaced = False
            for i, p in enumerate(section_mp4s):
                if Path(p).parent.parent.name == sid or sid in str(p):
                    section_mp4s[i] = sec_mp4
                    replaced = True
                    break
            if not replaced:
                section_mp4s.append(sec_mp4)

    compose_report = compose_final_chapter(
        Path(project_dir),
        Path(final_path),
        section_mp4s=section_mp4s,
        stitch_fn=stitch_fn,
    )
    return {"retries": retries, "compose_report": compose_report}


def write_production_report(
    project_dir: Path,
    chapter_report: dict[str, Any],
) -> Path:
    """Persist agent-friendly production report for Step 8."""
    meta = Path(project_dir) / "meta"
    meta.mkdir(parents=True, exist_ok=True)
    report = {
        "version": "1.0",
        "kind": "educational_chapter_production_report",
        "lesson_title": chapter_report.get("lesson_title"),
        "chapter_id": (chapter_report.get("storyboard_source") or {}).get("chapter_id"),
        "generation_mode": chapter_report.get("generation_mode"),
        "success": chapter_report.get("success"),
        "final_chapter_mp4": chapter_report.get("final_chapter_mp4"),
        "deliverable_filename": chapter_report.get("deliverable_filename"),
        "storyboard_hash": chapter_report.get("storyboard_hash"),
        "api_calls": chapter_report.get("api_calls"),
        "cost_usd": chapter_report.get("cost_usd"),
        "compose_engine": chapter_report.get("compose_engine"),
        "qa": chapter_report.get("qa"),
        "final_video_qa": chapter_report.get("final_video_qa"),
        "retry_history": chapter_report.get("retry_history") or [],
        "invalidated_shots": chapter_report.get("invalidated_shots") or [],
        "sections_completed": [
            s.get("section_id")
            for s in (chapter_report.get("sections") or [])
            if s.get("success")
        ],
        "sections_failed": [
            s.get("section_id")
            for s in (chapter_report.get("sections") or [])
            if not s.get("success")
        ],
        "blockers": chapter_report.get("blockers") or [],
        "audio_led": True,
        "learner_text_renderer": "remotion_deterministic",
        "single_pass_resize": True,
        "elapsed_seconds": chapter_report.get("elapsed_seconds"),
    }
    path = meta / "production_report.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def prepare_packages_for_generation(
    *,
    project_dir: Path,
    textbook: dict[str, Any],
    plan: dict[str, Any],
    plan_sections: list[dict[str, Any]],
    generation_mode: str,
    section_ids: list[str] | None = None,
    lesson_cast: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve packages from approved storyboard (preferred) or rebuild for DRY_RUN."""
    from lib.educational_chapter.characters import build_lesson_cast
    from lib.educational_chapter.scripts import build_section_package

    mode = generation_mode.upper()
    project_dir = Path(project_dir)
    storyboard = None
    try:
        storyboard = load_approved_storyboard(
            project_dir,
            require_qa_pass=(mode == "LIVE" and require_storyboard_for_live()),
        )
    except ValueError:
        raise

    packages = load_section_packages_from_disk(project_dir, section_ids=section_ids)
    source = "disk_packages"

    if storyboard and packages:
        # Order packages by storyboard section order
        order = [s.get("section_id") for s in (storyboard.get("sections") or [])]
        by_id = {(p.get("section") or {}).get("id"): p for p in packages}
        ordered = [by_id[sid] for sid in order if sid in by_id]
        # Append any leftover
        for sid, p in by_id.items():
            if sid not in order:
                ordered.append(p)
        packages = apply_storyboard_to_packages(ordered, storyboard)
        source = "storyboard"
    elif storyboard and not packages:
        # Storyboard exists but packages missing — rebuild once from plan then overlay
        cast = lesson_cast or build_lesson_cast(textbook)
        packages = [
            build_section_package(
                textbook_lesson=textbook,
                teaching_section=section,
                lesson_cast=cast,
            )
            for section in plan_sections
        ]
        packages = apply_storyboard_to_packages(packages, storyboard)
        source = "storyboard_rebuilt_packages"
    else:
        if mode == "LIVE" and require_storyboard_for_live():
            raise ValueError(
                "LIVE generation requires meta/chapter_storyboard.json from Step 7. "
                "Run generate_chapter_storyboard first, or set "
                f"{STORYBOARD_REQUIRE_ENV}=0 to allow rebuild (not recommended)."
            )
        cast = lesson_cast or build_lesson_cast(textbook)
        packages = [
            build_section_package(
                textbook_lesson=textbook,
                teaching_section=section,
                lesson_cast=cast,
            )
            for section in plan_sections
        ]
        source = "rebuilt_dry_run"

    invalidated: list[dict[str, str]] = []
    if storyboard:
        invalidated = invalidate_regenerate_shots(project_dir, storyboard)

    # Persist packages for resume
    for pkg in packages:
        sid = (pkg.get("section") or {}).get("id")
        if not sid:
            continue
        out = project_dir / "sections" / sid / "meta" / "section_package.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(pkg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return {
        "packages": packages,
        "storyboard": storyboard,
        "source": source,
        "storyboard_hash": storyboard_inputs_hash(storyboard),
        "invalidated_shots": invalidated,
    }


def run_book_production(
    *,
    book_manifest_path: Path,
    book_project_dir: Path,
    generation_mode: str = "DRY_RUN",
    resume: bool = True,
) -> dict[str, Any]:
    """Generate each chapter independently from a book manifest (1–15)."""
    from lib.educational_chapter.chapter_runner import run_chapter_with_stages
    from lib.educational_chapter.storyboard import (
        MAX_CHAPTERS,
        build_and_validate_chapter_storyboard,
        resolve_chapter_jobs,
    )

    book_project_dir = Path(book_project_dir)
    book_project_dir.mkdir(parents=True, exist_ok=True)
    jobs = resolve_chapter_jobs(
        book_manifest_path=Path(book_manifest_path),
        base_dir=book_project_dir,
    )
    if len(jobs) > MAX_CHAPTERS:
        raise ValueError(f"Max {MAX_CHAPTERS} chapters supported")

    chapters_out: list[dict[str, Any]] = []
    for job in jobs:
        cid = str(job.get("chapter_id") or f"chapter-{int(job.get('chapter_index') or 0) + 1:02d}")
        ch_dir = book_project_dir / "chapters" / _slug_title(cid, max_len=64)
        ch_dir.mkdir(parents=True, exist_ok=True)
        textbook = json.loads(Path(job["textbook_lesson_path"]).read_text(encoding="utf-8"))
        plan = json.loads(Path(job["teaching_plan_path"]).read_text(encoding="utf-8"))
        # Ensure Step 7 storyboard exists for this chapter
        if not storyboard_path(ch_dir).is_file():
            build_and_validate_chapter_storyboard(
                textbook_lesson=textbook,
                teaching_plan=plan,
                project_dir=ch_dir,
                chapter_id=cid,
                chapter_index=int(job.get("chapter_index") or 0),
            )
        report = run_chapter_with_stages(
            textbook_lesson_path=Path(job["textbook_lesson_path"]),
            teaching_plan_path=Path(job["teaching_plan_path"]),
            project_dir=ch_dir,
            generation_mode=generation_mode,
            resume=resume,
        )
        chapters_out.append(
            {
                "chapter_id": cid,
                "chapter_index": job.get("chapter_index"),
                "project_dir": str(ch_dir),
                "success": report.get("success"),
                "final_chapter_mp4": report.get("final_chapter_mp4"),
                "deliverable_filename": report.get("deliverable_filename"),
                "api_calls": report.get("api_calls"),
                "cost_usd": report.get("cost_usd"),
                "blockers": report.get("blockers") or [],
            }
        )

    book_report = {
        "version": "1.0",
        "kind": "educational_book_production_report",
        "generation_mode": generation_mode.upper(),
        "chapter_count": len(chapters_out),
        "chapters": chapters_out,
        "success": all(c.get("success") for c in chapters_out) if chapters_out else False,
        "paid_api_called": generation_mode.upper() == "LIVE",
    }
    out = book_project_dir / "meta" / "book_production_report.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(book_report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return book_report
