"""Build per-section narration packages from textbook_lesson + teaching_plan.

No target duration. Source textbook is authoritative. Sections are internal only.
"""

from __future__ import annotations

import re
from typing import Any

from lib.educational_chapter.characters import (
    IMAGE_STYLE,
    NEGATIVE,
    build_image_prompt,
    build_lesson_cast,
    build_video_prompt,
    camera_for_beat,
    pick_characters_for_beat,
    pick_location_for_beat,
)
from lib.educational_slice.resolution import (
    GENERATION_NATIVE,
    PROJECT_RESOLUTION,
    build_asset_transform,
)

_TEXTBOOK_HEADERS = re.compile(
    r"(?i)^(read and enjoy|warm[- ]?up|let'?s talk|new words|"
    r"comprehension|vocabulary|speaking|listening)[:.\s]*"
)


def _component_map(textbook_lesson: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {c.get("id"): c for c in (textbook_lesson.get("components") or []) if c.get("id")}


def _heal_truncated_summary(summary: str, raw: str) -> str:
    """Complete mid-sentence teaching-plan summaries from full component text.

    teaching_plan often hard-cuts content_summary (e.g. ends with \"problems of the\").
    Captions/TTS must never ship that truncation — heal to the next sentence end.
    """
    s = re.sub(r"\s+", " ", (summary or "")).strip()
    r = re.sub(r"\s+", " ", (raw or "")).strip()
    if not s:
        return r
    if not r:
        return s
    # Already a clean sentence / dialogue beat
    if re.search(r'[.!?…]["\']?\s*$', s):
        return s
    # Locate summary start inside raw (tolerate header / whitespace drift)
    key = re.sub(r"(?i)^read and enjoy[:.\s]*", "", s)[:48].strip()
    idx = r.find(key) if key else -1
    if idx < 0:
        idx = r.find(s[:48]) if len(s) >= 12 else -1
    if idx < 0:
        return s
    # Extend at least to the truncated length, then to next sentence end
    min_end = idx + max(len(s), 120)
    window = r[min_end:]
    m = re.search(r"[.!?…][\"']?", window)
    if m:
        end = min_end + m.end()
    else:
        end = min(len(r), idx + max(len(s) + 80, 280))
    healed = r[idx:end].strip()
    return healed or s


def _source_text_for_section(
    section: dict[str, Any],
    textbook_lesson: dict[str, Any],
) -> str:
    comps = _component_map(textbook_lesson)
    summary = (section.get("content_summary") or "").strip()
    raw_parts: list[str] = []
    for cid in section.get("source_components") or []:
        raw = (comps.get(cid) or {}).get("raw_text") or ""
        if raw and raw not in raw_parts:
            raw_parts.append(raw)
    raw_joined = "\n\n".join(raw_parts).strip()

    # Story narrative beats: use summary (split) but heal mid-sentence cuts from raw
    if section.get("narrative_beat") and summary:
        text = _heal_truncated_summary(summary, raw_joined)
    elif summary:
        text = summary if not raw_joined else _heal_truncated_summary(summary, raw_joined)
        if raw_joined and raw_joined not in text:
            # Non-story: summary + full raw when summary is only a teaser
            if len(summary) < 80 and len(raw_joined) > len(summary) + 40:
                text = raw_joined
    else:
        text = raw_joined

    text = text.strip()
    # Story part filters (other lessons)
    title = section.get("title") or ""
    if "Part 1" in title or (section.get("narrative_beat") or "").lower() in {
        "opening",
        "the mysterious discovery",
    }:
        m = re.search(r"(?im)^\s*The Hidden Room\s*$", text)
        if m:
            text = text[: m.start()].strip()
    if "Part 2" in title or "Hidden Room" in (section.get("narrative_beat") or ""):
        m = re.search(r"(?im)^\s*The Hidden Room\s*$", text)
        if m:
            text = text[m.start() :].strip()
    return text


def _split_into_beats(text: str, *, max_chars: int = 420) -> list[str]:
    """Split source into Grade-4 narration beats without inventing plot."""
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    # Prefer sentence boundaries
    sentences = re.split(r"(?<=[.!?])\s+", text)
    beats: list[str] = []
    buf = ""
    for sent in sentences:
        sent = sent.strip()
        if not sent:
            continue
        trial = f"{buf} {sent}".strip() if buf else sent
        if len(trial) <= max_chars:
            buf = trial
        else:
            if buf:
                beats.append(buf)
            # Hard-wrap very long sentences
            if len(sent) > max_chars:
                words = sent.split()
                cur: list[str] = []
                for w in words:
                    t2 = " ".join(cur + [w])
                    if len(t2) > max_chars and cur:
                        beats.append(" ".join(cur))
                        cur = [w]
                    else:
                        cur.append(w)
                buf = " ".join(cur)
            else:
                buf = sent
    if buf:
        beats.append(buf)
    return beats or [text[:max_chars]]


def _estimate_seconds(narration: str) -> float:
    words = max(1, len(narration.split()))
    # ~2.4 words/sec Grade-4 paced English narration
    return max(6.0, round(words / 2.4, 1))


def _clean_narration(text: str) -> str:
    """Script text for TTS + captions — strip textbook section headers only."""
    t = re.sub(r"\s+", " ", (text or "")).strip()
    t = _TEXTBOOK_HEADERS.sub("", t).strip()
    return t


def _visual_type(section: dict[str, Any], beat_index: int) -> str:
    strategies = section.get("visual_strategies") or []
    if "STORY_ANIMATION" in strategies:
        return "STORY_ANIMATION"
    if "QUIZ" in strategies and beat_index > 0:
        return "QUIZ"
    if "ROLEPLAY" in strategies:
        return "ROLEPLAY"
    if "TABLE" in strategies:
        return "TABLE"
    if "MOTION_GRAPHIC" in strategies:
        return "MOTION_GRAPHIC"
    if "EDUCATIONAL_TEXT" in strategies:
        return "EDUCATIONAL_TEXT"
    return strategies[0] if strategies else "AI_IMAGE"


def _scene_action(*, camera: dict[str, str], visual_type: str) -> str:
    """Visual staging only — never paste narration (Flux paints gibberish captions)."""
    intent = camera.get("intent") or "clear staging"
    size = camera.get("shot_size") or "medium"
    if visual_type in {"EDUCATIONAL_TEXT", "QUIZ", "TABLE", "MOTION_GRAPHIC"}:
        return (
            f"{size} classroom staging for Grade 4, {intent}, "
            "simple props only, blank surfaces with no writing"
        )
    return (
        f"{size} story staging for Grade 4, {intent}, "
        "natural poses and small gestures, blank of any writing or signs"
    )


def build_section_package(
    *,
    textbook_lesson: dict[str, Any],
    teaching_section: dict[str, Any],
    lesson_cast: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cast = lesson_cast or build_lesson_cast(textbook_lesson)
    characters_map = cast["characters"]
    locations_map = cast["locations"]

    source_text = _source_text_for_section(teaching_section, textbook_lesson)
    raw_beats = _split_into_beats(source_text)
    # Cap extremely long sections for production reliability (content-preserving chunks)
    if len(raw_beats) > 24:
        merged: list[str] = []
        i = 0
        while i < len(raw_beats):
            if i + 1 < len(raw_beats) and len(raw_beats[i]) + len(raw_beats[i + 1]) < 900:
                merged.append(f"{raw_beats[i]} {raw_beats[i + 1]}")
                i += 2
            else:
                merged.append(raw_beats[i])
                i += 1
        raw_beats = merged

    lesson = textbook_lesson.get("lesson") or {}
    source_meta = textbook_lesson.get("source") or {}
    section_title = str(teaching_section.get("title") or "")
    beats: list[dict[str, Any]] = []
    shots: list[dict[str, Any]] = []

    for i, raw_narr in enumerate(raw_beats, start=1):
        narr = _clean_narration(raw_narr) or raw_narr.strip()
        beat_id = f"beat_{i:02d}"
        shot_id = f"shot_{i:02d}"
        vtype = _visual_type(teaching_section, i - 1)
        char_ids = pick_characters_for_beat(
            cast,
            narration=narr,
            visual_type=vtype,
            section_title=section_title,
        )
        loc_id = pick_location_for_beat(
            cast,
            narration=narr,
            visual_type=vtype,
            section_title=section_title,
        )
        char_objs = [characters_map[c] for c in char_ids if c in characters_map]
        loc_obj = locations_map[loc_id]
        emotional = (
            "calm, wise, and warm"
            if "story" in section_title.lower() or vtype == "STORY_ANIMATION"
            else "encouraging and clear"
        )
        camera = camera_for_beat(
            visual_type=vtype, narration=narr, beat_index=i - 1
        )
        visual_intent = _scene_action(camera=camera, visual_type=vtype)
        dur = _estimate_seconds(narr)
        beats.append(
            {
                "beat_id": beat_id,
                "source_reference": {
                    "section_id": teaching_section.get("id"),
                    "source_components": teaching_section.get("source_components") or [],
                    "pages": teaching_section.get("source_pages") or [],
                },
                "narration": narr,
                "estimated_duration_seconds": dur,
                "characters": char_ids,
                "location": loc_id,
                "emotional_intent": emotional,
                "visual_intent": visual_intent,
                "camera": camera,
            }
        )
        img_t = build_asset_transform(
            asset_kind="image",
            native_width=GENERATION_NATIVE["image"]["native_width"],
            native_height=GENERATION_NATIVE["image"]["native_height"],
        )
        vid_t = build_asset_transform(
            asset_kind="video",
            native_width=GENERATION_NATIVE["video"]["native_width"],
            native_height=GENERATION_NATIVE["video"]["native_height"],
        )
        use_i2v = vtype in {
            "STORY_ANIMATION",
            "CHARACTER_SCENE",
            "AI_VIDEO",
            "IMAGE_TO_VIDEO",
            "ROLEPLAY",
        }
        image_prompt = build_image_prompt(
            visual_type=vtype,
            narration=narr,
            characters=char_objs,
            location=loc_obj,
            visual_intent=visual_intent,
            camera=camera,
        )
        video_prompt = build_video_prompt(
            visual_type=vtype,
            narration=narr,
            camera=camera,
            emotional_intent=emotional,
            characters=char_objs,
        )
        shots.append(
            {
                "shot_id": shot_id,
                "narration_beat_id": beat_id,
                "duration": dur,
                "visual_type": vtype,
                "description": visual_intent,
                "characters": char_ids,
                "environment": loc_id,
                "camera": camera,
                "image_prompt": image_prompt,
                "video_prompt": video_prompt,
                "continuity_notes": (
                    "Per-lesson cast: generate CHAR_* portrait sheets once, then "
                    "Flux I2I from sheet/prior shot (not independent T2I). "
                    "Never bake captions into stills — burn script SRT later."
                ),
                "generation": {
                    "image_model": "qwen",
                    "video_model": "wan2.2",
                    "video_operation": "image_to_video" if use_i2v else "hold_still",
                    "prefer_i2i_continuity": True,
                    "i2i_strength": 0.45,  # Qwen: better character + scene transformation
                },
                "resolution": {
                    "project": dict(PROJECT_RESOLUTION),
                    "image": img_t,
                    "video": vid_t,
                    "scheduled_resize_passes": 1,
                },
            }
        )

    used_char_ids = sorted({c for b in beats for c in b["characters"]})
    used_loc_ids = sorted({b["location"] for b in beats})
    return {
        "version": "1.0",
        "section": {
            "id": teaching_section.get("id"),
            "title": teaching_section.get("title"),
            "internal_only": True,
            "no_target_duration": True,
            "source_components": teaching_section.get("source_components") or [],
            "visual_strategies": teaching_section.get("visual_strategies") or [],
        },
        "lesson": {
            "id": lesson.get("id"),
            "title": lesson.get("title"),
            "grade": source_meta.get("grade") or "4",
            "subject": source_meta.get("subject") or "English",
        },
        "characters": [characters_map[c] for c in used_char_ids if c in characters_map],
        "locations": [locations_map[loc] for loc in used_loc_ids if loc in locations_map],
        "cast_scope": "lesson",
        "style": {"image_style": IMAGE_STYLE, "negative_prompt": NEGATIVE},
        "voice": {
            "provider": "piper_tts",
            "model": "en_US-lessac-medium",
            "language": "english",
            "locked": True,
            "note": (
                "Primary narration is local Piper (OpenMontage piper_tts). "
                "ModelsLab TTS is opt-in only via EDUCATIONAL_TTS_PROVIDER=modelslab."
            ),
        },
        "project_resolution": dict(PROJECT_RESOLUTION),
        "section_script": {
            "title": teaching_section.get("title"),
            "audience": "Grade 4",
            "full_narration": " ".join(b["narration"] for b in beats),
            "source_text_excerpt": source_text[:2000],
        },
        "narration_beats": beats,
        "shot_plan": shots,
        "estimated_section_duration": {
            "midpoint_seconds": sum(b["estimated_duration_seconds"] for b in beats),
            "note": "Estimate only; final length follows TTS audio.",
        },
    }
