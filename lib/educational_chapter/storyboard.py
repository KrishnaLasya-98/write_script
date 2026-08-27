"""Full-chapter educational storyboard (Step 7) — offline, pre-generation.

Builds a shot-complete storyboard from textbook_lesson + teaching_plan
(and optional multi-chapter book manifests) **before** any paid API call.

Every shot records narration, visual, character/action/expression, camera,
Qwen/Wan/Remotion routing, CC plan, educational overlays, transitions,
timing estimates, and source mapping. Learner-facing text stays Remotion-owned.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from lib.educational_chapter.characters import (
    STYLE_SCENE_ANTI_COPY,
    style_package_meta,
    style_reference_path,
)
from lib.educational_chapter.remotion_compose import (
    _transition_for_index,
    transition_duration_seconds,
)
from lib.educational_chapter.scripts import build_section_package
from lib.educational_chapter.subject_animation import (
    LEARNER_TEXT_POLICY,
    LEARNER_TEXT_RENDERER,
    assert_no_generative_learner_text,
    build_shot_animation_plan,
)
from lib.educational_slice.resolution import PROJECT_RESOLUTION

STORYBOARD_VERSION = "1.1"

# Hard cap for book manifests (Step 7: support 1–15 chapters dynamically).
MAX_CHAPTERS = 15

# Rough English narration rate for pre-TTS timing estimates (audio leads later).
_WORDS_PER_SECOND = 2.4

# Fields used to decide whether a shot must be regenerated after a storyboard revise.
_SHOT_FINGERPRINT_KEYS = (
    "narration.text",
    "visual.visual_type",
    "visual.description",
    "visual.image_prompt",
    "visual.video_prompt",
    "image_prompt_intent",
    "wan_motion_intent",
    "location.id",
    "camera.shot_size",
    "camera.movement",
    "transition.in",
)


def estimate_narration_seconds(text: str) -> float:
    words = [w for w in re.split(r"\s+", (text or "").strip()) if w]
    if not words:
        return 2.0
    return round(max(2.0, len(words) / _WORDS_PER_SECOND), 3)


def _estimate_cc_cues(narration: str, duration: float) -> list[dict[str, Any]]:
    """Pre-TTS closed-caption plan — Remotion burns these; generative media must not paint them."""
    words = [w for w in re.split(r"\s+", (narration or "").strip()) if w]
    if not words:
        return []
    dur = max(0.5, float(duration))
    step = dur / len(words)
    cues: list[dict[str, Any]] = []
    t = 0.0
    for w in words:
        start = round(t, 3)
        end = round(min(dur, t + step), 3)
        cues.append(
            {
                "word": w,
                "startSeconds": start,
                "endSeconds": max(end, start + 0.05),
                "channel": "closed_caption",
                "timing": "estimated_pre_tts",
            }
        )
        t = end
    return cues


def _pipeline_choice(shot: dict[str, Any]) -> dict[str, Any]:
    gen = shot.get("generation") if isinstance(shot.get("generation"), dict) else {}
    adapters = shot.get("prompt_adapters") if isinstance(shot.get("prompt_adapters"), dict) else {}
    image_model = (
        gen.get("image_model")
        or (adapters.get("image") or {}).get("model")
        or "qwen"
    )
    video_model = (
        gen.get("video_model")
        or (adapters.get("video") or {}).get("model")
        or "wan2.2"
    )
    op = str(gen.get("video_operation") or "image_to_video")
    backend = str(gen.get("render_backend") or "")
    use_wan = op == "image_to_video"
    return {
        "image": {"provider": "modelslab", "model": image_model, "role": "still_for_i2v_or_plate"},
        "video": {
            "provider": "modelslab" if use_wan else "local_hold",
            "model": video_model if use_wan else "hold_still",
            "operation": op,
            "role": "story_motion" if use_wan else "educational_hold",
        },
        "tts": {"provider": "piper_tts", "model": "en_US-lessac-medium", "role": "audio_led_timeline"},
        "remotion": {
            "role": "learner_text_cc_overlays_transitions_compose",
            "learnerTextRenderer": LEARNER_TEXT_RENDERER,
            "render_backend_hint": backend,
        },
    }


def _character_block(shot: dict[str, Any], package: dict[str, Any]) -> list[dict[str, Any]]:
    intents = shot.get("intents") if isinstance(shot.get("intents"), dict) else {}
    actions = list(intents.get("character_action") or [])
    cast_by_id = {
        c.get("id"): c for c in (package.get("characters") or []) if c.get("id")
    }
    out: list[dict[str, Any]] = []
    if actions:
        for a in actions:
            cid = a.get("character_id") or ""
            cast = cast_by_id.get(cid) or {}
            out.append(
                {
                    "character_id": cid,
                    "name": a.get("name") or cast.get("name") or cid,
                    "action": a.get("action") or "",
                    "gesture": a.get("gesture") or "",
                    "expression": a.get("expression") or "",
                    "eyes": a.get("eyes") or "",
                    "canonical_description": (cast.get("canonical_description") or "")[:240],
                }
            )
        return out
    for cid in shot.get("characters") or []:
        cast = cast_by_id.get(cid) or {}
        out.append(
            {
                "character_id": cid,
                "name": cast.get("name") or cid,
                "action": "in scene natural pose",
                "gesture": "",
                "expression": "neutral warm",
                "eyes": "",
                "canonical_description": (cast.get("canonical_description") or "")[:240],
            }
        )
    return out


def _source_mapping(
    *,
    package: dict[str, Any],
    beat: dict[str, Any],
    teaching_section: dict[str, Any] | None,
) -> dict[str, Any]:
    section = package.get("section") or {}
    grounding = package.get("source_grounding") or {}
    ts = teaching_section or {}
    return {
        "lesson_id": (package.get("lesson") or {}).get("id"),
        "lesson_title": (package.get("lesson") or {}).get("title"),
        "section_id": section.get("id"),
        "section_title": section.get("display_title") or section.get("title"),
        "source_components": list(
            section.get("source_components") or ts.get("source_components") or []
        ),
        "source_pages": list(ts.get("source_pages") or []),
        "beat_id": beat.get("beat_id"),
        "narrative_beat": ts.get("narrative_beat"),
        "section_source_excerpt": (grounding.get("section_source_text") or "")[:400],
    }


def _dig(obj: dict[str, Any], dotted: str) -> Any:
    cur: Any = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def shot_fingerprint(shot: dict[str, Any]) -> str:
    """Stable hash so agents can regenerate only changed shots."""
    import hashlib

    payload = {k: _dig(shot, k) for k in _SHOT_FINGERPRINT_KEYS}
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def diff_storyboard_shots(
    previous: dict[str, Any] | None,
    current: dict[str, Any],
) -> dict[str, Any]:
    """Compare chapter storyboards; list added/removed/changed shot_ids."""
    prev_shots = {
        s.get("shot_id"): s
        for s in ((previous or {}).get("shots") or [])
        if s.get("shot_id")
    }
    cur_shots = {
        s.get("shot_id"): s for s in (current.get("shots") or []) if s.get("shot_id")
    }
    added = sorted(set(cur_shots) - set(prev_shots))
    removed = sorted(set(prev_shots) - set(cur_shots))
    changed = sorted(
        sid
        for sid in set(cur_shots) & set(prev_shots)
        if shot_fingerprint(cur_shots[sid]) != shot_fingerprint(prev_shots[sid])
    )
    unchanged = sorted(set(cur_shots) & set(prev_shots) - set(changed))
    return {
        "added": added,
        "removed": removed,
        "changed": changed,
        "unchanged": unchanged,
        "regenerate_shot_ids": sorted(set(added) | set(changed)),
    }


def _location_block(shot: dict[str, Any], package: dict[str, Any]) -> dict[str, Any]:
    loc_id = str(shot.get("environment") or shot.get("location") or "")
    loc_map = {
        loc.get("id"): loc for loc in (package.get("locations") or []) if loc.get("id")
    }
    loc = loc_map.get(loc_id) or {}
    return {
        "id": loc_id or None,
        "name": loc.get("name") or loc_id or None,
        "canonical_description": (loc.get("canonical_description") or "")[:320],
    }


def enrich_shot_card(
    *,
    package: dict[str, Any],
    shot: dict[str, Any],
    beat: dict[str, Any],
    chapter_shot_index: int,
    section_shot_index: int,
    chapter_time_start: float,
    teaching_section: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """One storyboard shot card — complete production brief, no media generation."""
    narration = str(beat.get("narration") or "")
    est_dur = float(shot.get("duration") or estimate_narration_seconds(narration))
    if est_dur < 1.5:
        est_dur = estimate_narration_seconds(narration)

    overlay = shot.get("overlay_spec") if isinstance(shot.get("overlay_spec"), dict) else {}
    subject = str((package.get("lesson") or {}).get("subject") or "English")
    section_title = str(
        (package.get("section") or {}).get("display_title")
        or (package.get("section") or {}).get("title")
        or ""
    )
    animation_plan = build_shot_animation_plan(
        subject=subject,
        section_title=section_title,
        shot=shot,
        overlay=overlay,
        narration=narration,
        words=[],
        shot_start=0.0,
        duration=est_dur,
        beat_index=section_shot_index,
    )
    assert_no_generative_learner_text(animation_plan)

    visual_type = str(shot.get("visual_type") or "")
    t_kind = _transition_for_index(chapter_shot_index, visual_type)
    t_dur = transition_duration_seconds(t_kind, est_dur)
    camera = shot.get("camera") if isinstance(shot.get("camera"), dict) else {}
    intents = shot.get("intents") if isinstance(shot.get("intents"), dict) else {}
    chars = _character_block(shot, package)
    location = _location_block(shot, package)
    pipeline = _pipeline_choice(shot)
    style = package.get("style") if isinstance(package.get("style"), dict) else style_package_meta()
    cc_cues = _estimate_cc_cues(narration, est_dur)

    image_prompt_intent = (
        intents.get("visual_intent")
        or shot.get("description")
        or ""
    )
    wan_motion_intent = (
        shot.get("animation_intent")
        or intents.get("animation_intent")
        or (camera.get("movement") if camera else None)
        or "i2v_character_action"
    )
    action_summary = "; ".join(
        f"{c.get('name')}: {c.get('action') or 'pose'}"
        + (f" ({c.get('expression')})" if c.get("expression") else "")
        for c in chars
    ) or (image_prompt_intent or "hold scene")

    card = {
        "shot_id": shot.get("shot_id"),
        "global_index": chapter_shot_index,
        "section_index": section_shot_index,
        "section_id": (package.get("section") or {}).get("id"),
        "section": {
            "id": (package.get("section") or {}).get("id"),
            "title": (package.get("section") or {}).get("display_title")
            or (package.get("section") or {}).get("title"),
            "is_story_section": (package.get("section") or {}).get("is_story_section"),
        },
        "timing": {
            "estimated_duration_seconds": round(est_dur, 3),
            "chapter_start_seconds": round(chapter_time_start, 3),
            "chapter_end_seconds": round(chapter_time_start + est_dur, 3),
            "audio_led": True,
            "no_target_duration": True,
            "note": "Final length follows Piper TTS; estimates are storyboard-only.",
        },
        "narration": {
            "text": narration,
            "beat_id": beat.get("beat_id") or shot.get("narration_beat_id"),
            "emotional_intent": intents.get("emotional_tone") or beat.get("emotional_intent"),
        },
        "action": {
            "summary": action_summary,
            "character_actions": chars,
        },
        "location": location,
        "visual": {
            "visual_type": visual_type,
            "description": shot.get("description") or intents.get("visual_intent") or "",
            "environment": shot.get("environment"),
            "image_prompt": shot.get("image_prompt"),
            "video_prompt": shot.get("video_prompt"),
            "image_prompt_base": shot.get("image_prompt_base"),
            "video_prompt_base": shot.get("video_prompt_base"),
            "style_key": (style.get("image_style") or "")[:160],
            "style_anti_copy": STYLE_SCENE_ANTI_COPY,
        },
        "image_prompt_intent": image_prompt_intent,
        "wan_motion_intent": wan_motion_intent,
        "characters": chars,
        "camera": {
            "shot_size": camera.get("shot_size"),
            "angle": camera.get("angle"),
            "movement": camera.get("movement"),
            "intent": camera.get("intent"),
            "framing": f"{camera.get('shot_size') or 'medium'} / {camera.get('angle') or 'eye_level'}",
            "remotion_motion": animation_plan.get("cameraMotion"),
        },
        "pipeline": pipeline,
        "closed_captions": {
            "channel": "closed_caption",
            "renderer": LEARNER_TEXT_RENDERER,
            "cues_estimated": cc_cues,
            "cue_count_estimated": len(cc_cues),
            "policy": "CC from narration/TTS word timings; never painted by Qwen/Wan.",
        },
        "educational_overlays": {
            "overlay_spec": overlay,
            "animation_plan": {
                "domain": animation_plan.get("domain"),
                "mode": animation_plan.get("mode"),
                "remotionCutType": animation_plan.get("remotionCutType"),
                "remotionOverlayType": animation_plan.get("remotionOverlayType"),
                "storyBeat": animation_plan.get("storyBeat"),
                "events": animation_plan.get("events"),
                "keywords": animation_plan.get("keywords"),
                "learnerTextRenderer": animation_plan.get("learnerTextRenderer"),
                "generativeMediaRendersText": False,
            },
        },
        "transition": {
            "in": t_kind,
            "duration_seconds": t_dur,
        },
        "source_mapping": _source_mapping(
            package=package, beat=beat, teaching_section=teaching_section
        ),
        "continuity": animation_plan.get("continuity"),
        "intents": {
            "narrative": shot.get("narrative_intent") or intents.get("narrative_intent"),
            "animation": shot.get("animation_intent") or intents.get("animation_intent"),
            "visual": intents.get("visual_intent"),
        },
        "learner_text_policy": LEARNER_TEXT_POLICY,
    }
    card["fingerprint"] = shot_fingerprint(card)
    return card


def _pkg_lesson_grade(packages: list[dict[str, Any]]) -> str:
    if not packages:
        return "4"
    return str((packages[0].get("lesson") or {}).get("grade") or "4")


def build_chapter_storyboard(
    *,
    textbook_lesson: dict[str, Any],
    teaching_plan: dict[str, Any],
    packages: list[dict[str, Any]] | None = None,
    chapter_id: str | None = None,
    chapter_index: int = 0,
) -> dict[str, Any]:
    """Build one chapter storyboard from plan sections (dynamic N sections)."""
    plan_sections = list(teaching_plan.get("sections") or [])
    if not plan_sections:
        raise ValueError("teaching_plan has no sections")

    section_by_id = {s.get("id"): s for s in plan_sections if s.get("id")}
    if packages is None:
        packages = [
            build_section_package(
                textbook_lesson=textbook_lesson,
                teaching_section=section,
            )
            for section in plan_sections
        ]

    lesson = textbook_lesson.get("lesson") or {}
    lesson_title = teaching_plan.get("lesson_title") or lesson.get("title") or "Lesson"
    chapter_key = chapter_id or str(lesson.get("id") or f"chapter-{chapter_index + 1:02d}")

    shots_out: list[dict[str, Any]] = []
    sections_out: list[dict[str, Any]] = []
    t = 0.0
    global_i = 0

    for pkg in packages:
        sid = (pkg.get("section") or {}).get("id")
        ts = section_by_id.get(sid) or {}
        beats = {b["beat_id"]: b for b in (pkg.get("narration_beats") or [])}
        narr_beats = pkg.get("narration_beats") or []
        section_shots: list[dict[str, Any]] = []
        section_start = t
        for si, shot in enumerate(pkg.get("shot_plan") or []):
            beat = beats.get(shot.get("narration_beat_id")) or {}
            if not beat.get("narration"):
                beat = narr_beats[si] if si < len(narr_beats) else {
                    "beat_id": shot.get("narration_beat_id"),
                    "narration": "",
                }
            card = enrich_shot_card(
                package=pkg,
                shot=shot,
                beat=beat,
                chapter_shot_index=global_i,
                section_shot_index=si,
                chapter_time_start=t,
                teaching_section=ts,
            )
            dur = float(card["timing"]["estimated_duration_seconds"])
            t += dur
            global_i += 1
            section_shots.append(card)
            shots_out.append(card)

        sections_out.append(
            {
                "section_id": sid,
                "title": (pkg.get("section") or {}).get("display_title")
                or (pkg.get("section") or {}).get("title"),
                "is_story_section": (pkg.get("section") or {}).get("is_story_section"),
                "source_components": (pkg.get("section") or {}).get("source_components"),
                "shot_count": len(section_shots),
                "estimated_duration_seconds": round(t - section_start, 3),
                "shot_ids": [s["shot_id"] for s in section_shots],
            }
        )

    style = style_package_meta()
    previous_path = None  # filled by write helper when resuming
    board = {
        "version": STORYBOARD_VERSION,
        "kind": "educational_chapter_storyboard",
        "chapter_id": chapter_key,
        "chapter_index": chapter_index,
        "lesson": {
            "id": lesson.get("id"),
            "title": lesson_title,
            "grade": (textbook_lesson.get("source") or {}).get("grade")
            or _pkg_lesson_grade(packages),
            "subject": (textbook_lesson.get("source") or {}).get("subject")
            or ((packages[0].get("lesson") or {}).get("subject") if packages else "English"),
        },
        "style": style,
        "style_reference_image": style_reference_path() or None,
        "project_resolution": dict(PROJECT_RESOLUTION),
        "learner_text_renderer": LEARNER_TEXT_RENDERER,
        "learner_text_policy": LEARNER_TEXT_POLICY,
        "paid_generation": False,
        "audio_led": True,
        "no_target_duration": True,
        "sections": sections_out,
        "shots": shots_out,
        "totals": {
            "section_count": len(sections_out),
            "shot_count": len(shots_out),
            "estimated_duration_seconds": round(t, 3),
            "estimated_cc_words": sum(
                int((s.get("closed_captions") or {}).get("cue_count_estimated") or 0)
                for s in shots_out
            ),
        },
        "source_of_truth": {
            "textbook_lesson_id": lesson.get("id"),
            "teaching_plan_sections": [s.get("id") for s in plan_sections],
            "pdf_path": (textbook_lesson.get("source") or {}).get("pdf_path"),
        },
        "resume": {
            "previous_storyboard_path": previous_path,
            "shot_diff": None,
        },
    }
    return board


def load_book_manifest(path: Path) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("book_manifest must be a JSON object")
    return data


def resolve_chapter_jobs(
    *,
    textbook_lesson_path: Path | None = None,
    teaching_plan_path: Path | None = None,
    book_manifest_path: Path | None = None,
    base_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Normalize 1–N chapter jobs from a single lesson pair or a book manifest.

    Book manifest shape::

        {
          "version": "1.0",
          "title": "Grade 4 English",
          "chapters": [
            {
              "id": "lesson-01",
              "textbook_lesson_path": "meta/lesson01_textbook.json",
              "teaching_plan_path": "meta/lesson01_plan.json"
            }
          ]
        }

    Supports 1–15 chapters; order is preserved.
    """
    base = Path(base_dir) if base_dir else Path(".")
    if book_manifest_path:
        manifest = load_book_manifest(book_manifest_path)
        chapters = list(manifest.get("chapters") or [])
        if not chapters:
            raise ValueError("book_manifest.chapters is empty")
        if len(chapters) > MAX_CHAPTERS:
            raise ValueError(
                f"book_manifest has {len(chapters)} chapters; "
                f"max supported is {MAX_CHAPTERS}"
            )
        jobs: list[dict[str, Any]] = []
        for i, ch in enumerate(chapters):
            tp = Path(ch["textbook_lesson_path"])
            pp = Path(ch["teaching_plan_path"])
            if not tp.is_file():
                tp = (base / tp).resolve()
            if not pp.is_file():
                pp = (base / pp).resolve()
            jobs.append(
                {
                    "chapter_id": ch.get("id") or f"chapter-{i + 1:02d}",
                    "chapter_index": i,
                    "textbook_lesson_path": tp,
                    "teaching_plan_path": pp,
                    "book_title": manifest.get("title"),
                }
            )
        return jobs

    if not textbook_lesson_path or not teaching_plan_path:
        raise ValueError(
            "Provide textbook_lesson_path + teaching_plan_path, or book_manifest_path"
        )
    lesson = json.loads(Path(textbook_lesson_path).read_text(encoding="utf-8"))
    lid = (lesson.get("lesson") or {}).get("id") or "chapter-01"
    return [
        {
            "chapter_id": str(lid),
            "chapter_index": 0,
            "textbook_lesson_path": Path(textbook_lesson_path),
            "teaching_plan_path": Path(teaching_plan_path),
            "book_title": None,
        }
    ]


def build_book_storyboard(*, jobs: list[dict[str, Any]]) -> dict[str, Any]:
    """Build storyboards for every chapter in a PDF/book (1–N)."""
    chapters: list[dict[str, Any]] = []
    for job in jobs:
        textbook = json.loads(Path(job["textbook_lesson_path"]).read_text(encoding="utf-8"))
        plan = json.loads(Path(job["teaching_plan_path"]).read_text(encoding="utf-8"))
        board = build_chapter_storyboard(
            textbook_lesson=textbook,
            teaching_plan=plan,
            chapter_id=job.get("chapter_id"),
            chapter_index=int(job.get("chapter_index") or 0),
        )
        chapters.append(board)

    total_shots = sum(int((c.get("totals") or {}).get("shot_count") or 0) for c in chapters)
    total_dur = sum(
        float((c.get("totals") or {}).get("estimated_duration_seconds") or 0)
        for c in chapters
    )
    return {
        "version": STORYBOARD_VERSION,
        "kind": "educational_book_storyboard",
        "book_title": jobs[0].get("book_title") if jobs else None,
        "chapter_count": len(chapters),
        "chapters": chapters,
        "totals": {
            "chapter_count": len(chapters),
            "shot_count": total_shots,
            "estimated_duration_seconds": round(total_dur, 3),
        },
        "paid_generation": False,
        "learner_text_renderer": LEARNER_TEXT_RENDERER,
        "style": style_package_meta(),
    }


def render_storyboard_markdown(
    storyboard: dict[str, Any],
    qa: dict[str, Any] | None = None,
) -> str:
    """Human-readable storyboard report."""
    lines: list[str] = []
    kind = storyboard.get("kind") or "storyboard"
    if kind == "educational_book_storyboard":
        lines.append(f"# Book storyboard — {storyboard.get('book_title') or 'Untitled'}")
        lines.append("")
        totals = storyboard.get("totals") or {}
        lines.append(
            f"- Chapters: **{totals.get('chapter_count')}** · "
            f"Shots: **{totals.get('shot_count')}** · "
            f"Est. duration: **{totals.get('estimated_duration_seconds')}s**"
        )
        lines.append("- Paid generation: **no** (storyboard-only)")
        lines.append("")
        for ch in storyboard.get("chapters") or []:
            lines.append(render_storyboard_markdown(ch, qa=None))
            lines.append("")
        if qa:
            lines.append(_qa_md(qa))
        return "\n".join(lines).rstrip() + "\n"

    lesson = storyboard.get("lesson") or {}
    totals = storyboard.get("totals") or {}
    lines.append(f"# Chapter storyboard — {lesson.get('title') or storyboard.get('chapter_id')}")
    lines.append("")
    lines.append(
        f"- Chapter id: `{storyboard.get('chapter_id')}` · "
        f"Grade {lesson.get('grade')} · {lesson.get('subject')}"
    )
    lines.append(
        f"- Sections: **{totals.get('section_count')}** · "
        f"Shots: **{totals.get('shot_count')}** · "
        f"Est. duration: **{totals.get('estimated_duration_seconds')}s**"
    )
    lines.append(f"- Learner text: Remotion (`{storyboard.get('learner_text_renderer')}`)")
    ref = storyboard.get("style_reference_image")
    if ref:
        lines.append(f"- Style bible: `{ref}` (prompt clause only — never init_image)")
    lines.append("")

    for sec in storyboard.get("sections") or []:
        lines.append(f"## {sec.get('title') or sec.get('section_id')}")
        lines.append(
            f"_Section `{sec.get('section_id')}` · "
            f"{sec.get('shot_count')} shots · "
            f"~{sec.get('estimated_duration_seconds')}s_"
        )
        lines.append("")
        for shot in storyboard.get("shots") or []:
            if shot.get("section_id") != sec.get("section_id"):
                continue
            lines.extend(_shot_md(shot))
        lines.append("")

    if qa:
        lines.append(_qa_md(qa))
    return "\n".join(lines).rstrip() + "\n"


def _shot_md(shot: dict[str, Any]) -> list[str]:
    cam = shot.get("camera") or {}
    pipe = shot.get("pipeline") or {}
    vis = shot.get("visual") or {}
    narr = shot.get("narration") or {}
    timing = shot.get("timing") or {}
    trans = shot.get("transition") or {}
    edu = (shot.get("educational_overlays") or {}).get("animation_plan") or {}
    src = shot.get("source_mapping") or {}
    chars = shot.get("characters") or []
    char_line = "; ".join(
        f"{c.get('name')}: {c.get('action') or 'pose'} [{c.get('expression') or '—'}]"
        for c in chars
    ) or "(no characters)"
    return [
        f"### {shot.get('shot_id')} (#{shot.get('global_index')})",
        f"- **Timing:** {timing.get('chapter_start_seconds')}s → "
        f"{timing.get('chapter_end_seconds')}s "
        f"(~{timing.get('estimated_duration_seconds')}s, audio-led)",
        f"- **Narration:** {narr.get('text') or '—'}",
        f"- **Action:** {(shot.get('action') or {}).get('summary') or '—'}",
        f"- **Location:** {(shot.get('location') or {}).get('name') or (shot.get('location') or {}).get('id') or '—'}",
        f"- **Visual:** `{vis.get('visual_type')}` — {vis.get('description') or '—'}",
        f"- **Image intent:** {shot.get('image_prompt_intent') or '—'}",
        f"- **Wan motion intent:** {shot.get('wan_motion_intent') or '—'}",
        f"- **Characters:** {char_line}",
        f"- **Camera:** {cam.get('framing') or cam.get('shot_size')}/{cam.get('angle')}, "
        f"move={cam.get('movement')}, remotion={cam.get('remotion_motion')}",
        f"- **Pipeline:** Qwen `{((pipe.get('image') or {}).get('model'))}` · "
        f"Wan `{((pipe.get('video') or {}).get('model'))}` "
        f"({(pipe.get('video') or {}).get('operation')}) · Remotion overlays/CC",
        f"- **CC:** ~{(shot.get('closed_captions') or {}).get('cue_count_estimated')} "
        f"estimated words → Remotion channel",
        f"- **Overlays:** mode=`{edu.get('mode')}` cut=`{edu.get('remotionCutType')}` "
        f"overlay=`{edu.get('remotionOverlayType')}`",
        f"- **Transition in:** `{trans.get('in')}` ({trans.get('duration_seconds')}s)",
        f"- **Fingerprint:** `{shot.get('fingerprint')}`",
        f"- **Source:** components={src.get('source_components')} "
        f"pages={src.get('source_pages')} beat=`{src.get('beat_id')}`",
        "",
    ]


def _qa_md(qa: dict[str, Any]) -> str:
    lines = ["## Storyboard QA", ""]
    lines.append(f"- Status: **{qa.get('status')}**")
    lines.append(
        f"- Errors: {len(qa.get('errors') or [])} · "
        f"Warnings: {len(qa.get('warnings') or [])}"
    )
    lines.append("")
    for e in qa.get("errors") or []:
        lines.append(f"- ERROR: {e}")
    for w in qa.get("warnings") or []:
        lines.append(f"- WARN: {w}")
    checks = qa.get("checks") or {}
    if checks:
        lines.append("")
        lines.append("### Checks")
        for k, v in checks.items():
            lines.append(f"- `{k}`: {v}")
    return "\n".join(lines)


def write_storyboard_artifacts(
    project_dir: Path,
    storyboard: dict[str, Any],
    qa: dict[str, Any],
    *,
    prefix: str = "chapter",
) -> dict[str, str]:
    """Write canonical + versioned storyboard JSON/QA/markdown under meta/."""
    from datetime import datetime, timezone

    project_dir = Path(project_dir)
    meta = project_dir / "meta"
    meta.mkdir(parents=True, exist_ok=True)
    versions = meta / "storyboards"
    versions.mkdir(parents=True, exist_ok=True)

    json_path = meta / f"{prefix}_storyboard.json"
    qa_path = meta / f"{prefix}_storyboard_qa.json"
    md_path = meta / f"{prefix}_storyboard.md"

    previous = None
    if json_path.is_file():
        try:
            previous = json.loads(json_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            previous = None

    if storyboard.get("kind") == "educational_chapter_storyboard":
        diff = diff_storyboard_shots(previous, storyboard)
        resume = dict(storyboard.get("resume") or {})
        resume["previous_storyboard_path"] = str(json_path) if previous else None
        resume["shot_diff"] = diff
        storyboard = {**storyboard, "resume": resume}

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    ver = str(storyboard.get("version") or STORYBOARD_VERSION).replace(".", "_")
    versioned_json = versions / f"{prefix}_storyboard_v{ver}_{stamp}.json"
    versioned_qa = versions / f"{prefix}_storyboard_qa_v{ver}_{stamp}.json"

    payload = json.dumps(storyboard, indent=2, ensure_ascii=False)
    qa_payload = json.dumps(qa, indent=2, ensure_ascii=False)
    json_path.write_text(payload, encoding="utf-8")
    qa_path.write_text(qa_payload, encoding="utf-8")
    versioned_json.write_text(payload, encoding="utf-8")
    versioned_qa.write_text(qa_payload, encoding="utf-8")
    md_path.write_text(render_storyboard_markdown(storyboard, qa), encoding="utf-8")
    return {
        "storyboard_json": str(json_path),
        "storyboard_qa_json": str(qa_path),
        "storyboard_md": str(md_path),
        "storyboard_json_versioned": str(versioned_json),
        "storyboard_qa_json_versioned": str(versioned_qa),
    }


def write_section_packages(
    project_dir: Path,
    packages: list[dict[str, Any]],
) -> list[str]:
    """Persist section_package.json files for later generation stages to consume."""
    project_dir = Path(project_dir)
    paths: list[str] = []
    for pkg in packages:
        sid = str((pkg.get("section") or {}).get("id") or "").strip()
        if not sid:
            continue
        out = project_dir / "sections" / sid / "meta" / "section_package.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(pkg, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        paths.append(str(out))
    return paths


def build_and_validate_chapter_storyboard(
    *,
    textbook_lesson: dict[str, Any],
    teaching_plan: dict[str, Any],
    packages: list[dict[str, Any]] | None = None,
    project_dir: Path | None = None,
    chapter_id: str | None = None,
    chapter_index: int = 0,
    lesson_cast: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build storyboard, run QA, optionally persist artifacts. No paid APIs."""
    from lib.educational_chapter.characters import build_lesson_cast
    from lib.educational_chapter.storyboard_qa import run_storyboard_qa

    cast = lesson_cast or build_lesson_cast(textbook_lesson)
    plan_sections = list(teaching_plan.get("sections") or [])
    if packages is None:
        packages = [
            build_section_package(
                textbook_lesson=textbook_lesson,
                teaching_section=section,
                lesson_cast=cast,
            )
            for section in plan_sections
        ]

    board = build_chapter_storyboard(
        textbook_lesson=textbook_lesson,
        teaching_plan=teaching_plan,
        packages=packages,
        chapter_id=chapter_id,
        chapter_index=chapter_index,
    )
    qa = run_storyboard_qa(
        board,
        teaching_plan=teaching_plan,
        textbook_lesson=textbook_lesson,
    )
    paths: dict[str, Any] = {}
    package_paths: list[str] = []
    if project_dir is not None:
        project_dir = Path(project_dir)
        package_paths = write_section_packages(project_dir, packages)
        # Character bible for continuity across generation
        meta = project_dir / "meta"
        artifacts = project_dir / "artifacts"
        meta.mkdir(parents=True, exist_ok=True)
        artifacts.mkdir(parents=True, exist_ok=True)
        bible_path = artifacts / "character_bible.json"
        bible_path.write_text(
            json.dumps(
                {
                    "scope": "lesson",
                    "lesson_id": (textbook_lesson.get("lesson") or {}).get("id"),
                    "lesson_title": teaching_plan.get("lesson_title")
                    or (textbook_lesson.get("lesson") or {}).get("title"),
                    "characters": list(cast["characters"].values()),
                    "locations": list(cast["locations"].values()),
                    "note": (
                        "Cast is derived from this lesson only. "
                        "Preserve identity, clothing, hairstyle, age, and proportions "
                        "across all shots. Style bible is prompt-only — never init_image."
                    ),
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        paths = write_storyboard_artifacts(
            project_dir, board, qa, prefix="chapter"
        )
        paths["character_bible"] = str(bible_path)
        paths["section_packages"] = package_paths
        # Reload board so resume.shot_diff is present after write.
        board = json.loads(Path(paths["storyboard_json"]).read_text(encoding="utf-8"))
    return {
        "storyboard": board,
        "qa": qa,
        "artifacts": paths,
        "packages": packages,
        "cast": cast,
        "paid_api_called": False,
    }
