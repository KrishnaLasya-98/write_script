"""Build per-section narration packages from textbook_lesson + teaching_plan.

No target duration. Source textbook is authoritative. Sections are internal only.
"""

from __future__ import annotations

import re
from typing import Any

from lib.educational_chapter.display_titles import (
    build_title_card_policy,
    clean_section_title,
    is_story_section,
)
from lib.educational_chapter.edu_overlays import infer_overlay_spec
from lib.educational_chapter.characters import (
    build_image_prompt,
    build_lesson_cast,
    build_video_prompt,
    camera_for_beat,
    pick_characters_for_beat,
    pick_location_for_beat,
    style_package_meta,
    visual_intent_from_narration,
)
from lib.educational_chapter.intent_planner import (
    decompose_story_beats,
    plan_beat_intents,
)
from lib.educational_slice.resolution import (
    GENERATION_NATIVE,
    PROJECT_RESOLUTION,
    build_asset_transform,
)
# Model-specific prompt adapters are looked up through the capability
# registry — no direct provider imports here. Adapters translate base
# (model-agnostic) prompts into model-tuned prompts and are the only
# place allowed to know about "qwen" / "wan2.2" quirks.
from lib.capabilities import Capability, adapter_for_capability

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


_RELATED_COMPONENTS = {
    "warm_up": ("under_the_school",),
    "comprehension": ("b_think_and_answer", "let_s_discuss"),
}

_UNIT_HEADING_RE = re.compile(
    r"(?im)^\s*(?:Read and Enjoy|Warm[- ]?Up|Glossary|"
    r"Comprehending Ability|Speaking Ability|Grammar|Vocabulary|"
    r"Pronunciation|Creative Ability|Listening Ability|Life Skills|"
    r"Self Assessment)\s*:?\s*$"
)


def _clip_foreign_unit_headings(text: str, *, keep_heading: str = "") -> str:
    """Stop when PDF ingest leaked the next textbook unit into this component."""
    lines = (text or "").splitlines()
    keep = (keep_heading or "").strip().lower().rstrip(":")
    out: list[str] = []
    seen_own = not keep
    for line in lines:
        if _UNIT_HEADING_RE.match(line.strip()):
            label = line.strip().rstrip(":").lower()
            if keep and label == keep:
                seen_own = True
                out.append(line)
                continue
            if seen_own and out:
                break
        out.append(line)
    return "\n".join(out).strip() or (text or "").strip()


def _source_text_for_section(
    section: dict[str, Any],
    textbook_lesson: dict[str, Any],
) -> str:
    """Textbook component text is the narration source — never the 240-char teaser."""
    comps = _component_map(textbook_lesson)
    summary = (section.get("content_summary") or "").strip()
    cids = list(section.get("source_components") or [])
    for cid in cids:
        for extra in _RELATED_COMPONENTS.get(cid, ()):
            if extra in comps and extra not in cids:
                cids.append(extra)

    title = (section.get("title") or "").lower()
    if "warm" in title:
        for extra in ("under_the_school", "warm_up"):
            if extra in comps and extra not in cids:
                cids.append(extra)

    raw_parts: list[str] = []
    for cid in cids:
        raw = (comps.get(cid) or {}).get("raw_text") or ""
        keep = str((comps.get(cid) or {}).get("label") or cid).replace("_", " ")
        raw = _clip_foreign_unit_headings(raw, keep_heading=keep)
        if raw and raw not in raw_parts:
            raw_parts.append(raw)
    raw_joined = "\n\n".join(raw_parts).strip()

    # Authoritative path: full textbook text. Summary is only a fallback.
    if raw_joined:
        text = raw_joined
    elif summary:
        text = summary
    else:
        text = ""

    text = text.strip()
    beat = (section.get("narrative_beat") or "").lower()
    title_s = section.get("title") or ""
    if "Part 1" in title_s or beat in {"opening", "the mysterious discovery"}:
        m = re.search(r"(?im)^\s*The Hidden Room\s*$", text)
        if m:
            text = text[: m.start()].strip()
    elif "Race Against Time" in title_s or "race against time" in beat:
        m = re.search(r"(?im)^\s*A Race Against Time\s*$", text)
        if m:
            text = text[m.start() :].strip()
    elif "Part 2" in title_s or "hidden room" in beat:
        m = re.search(r"(?im)^\s*The Hidden Room\s*$", text)
        if m:
            text = text[m.start() :].strip()
    return text


def _split_into_beats(text: str, *, max_chars: int = 90, story: bool = False) -> list[str]:
    """Split source into short Grade-4 beats (~2–5s speech) without inventing plot.

    Short beats keep I2V clips from freezing: each shot's audio should fit the
    ~5s Wan/LTX clip window instead of one 20s narration over a frozen last frame.
    """
    if story:
        max_chars = min(max_chars, 72)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    # Prefer sentence boundaries; also split on dialogue commas when long
    sentences = re.split(r"(?<=[.!?])\s+|(?<=[\"'])\s+(?=[A-Z\"'])", text)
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
    return beats or [text]


def _estimate_seconds(narration: str) -> float:
    words = max(1, len(narration.split()))
    # ~2.4 words/sec Grade-4 paced English narration; floor ~2.5s for short beats
    return max(2.5, round(words / 2.4, 1))


def _clean_narration(text: str) -> str:
    """Script text for TTS + captions — strip textbook section headers only."""
    t = re.sub(r"\s+", " ", (text or "")).strip()
    t = _TEXTBOOK_HEADERS.sub("", t).strip()
    return t


def _script_words(text: str) -> list[str]:
    """Normalize textbook vs package narration for 100% coverage checks."""
    t = _TEXTBOOK_HEADERS.sub("", (text or "").strip()).strip()
    t = t.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
    t = re.sub(r"[^\w']+", " ", t, flags=re.UNICODE)
    return [w.lower() for w in t.split() if w]


def narration_covers_source(source_text: str, full_narration: str) -> bool:
    """True when spoken/caption script keeps every source word in order."""
    src = _script_words(source_text)
    narr = _script_words(full_narration)
    return bool(src) and src == narr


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
    story_section = is_story_section(teaching_section)
    raw_beats = _split_into_beats(source_text, story=story_section)
    if story_section:
        raw_beats = decompose_story_beats(raw_beats)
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
    section_id = str(teaching_section.get("id") or "")
    try:
        section_index = int(section_id.rsplit("-", 1)[-1])
    except (ValueError, IndexError):
        section_index = 1
    title_card = build_title_card_policy(
        teaching_section=teaching_section,
        lesson=lesson,
        section_index=section_index,
        textbook_lesson=textbook_lesson,
    )
    display_title = clean_section_title(section_title)
    strategies = teaching_section.get("visual_strategies") or []
    sticky_location: str | None = None
    beats: list[dict[str, Any]] = []
    shots: list[dict[str, Any]] = []

    for i, raw_narr in enumerate(raw_beats, start=1):
        narr = _clean_narration(raw_narr) or raw_narr.strip()
        beat_id = f"{section_id}__beat_{i:02d}"
        # Deterministic + unique across the chapter (sections must not collide).
        shot_id = f"{section_id}__shot_{i:02d}"
        vtype = _visual_type(teaching_section, i - 1)
        char_ids = pick_characters_for_beat(
            cast,
            narration=narr,
            visual_type=vtype,
            section_title=section_title,
            beat_index=i - 1,
            section_strategies=strategies,
        )
        loc_id = pick_location_for_beat(
            cast,
            narration=narr,
            visual_type=vtype,
            section_title=section_title,
            sticky_location_id=sticky_location,
        )
        if loc_id:
            sticky_location = loc_id
        char_objs = [characters_map[c] for c in char_ids if c in characters_map]
        loc_obj = locations_map[loc_id]
        emotional = (
            "calm, wise, and warm"
            if story_section or vtype == "STORY_ANIMATION"
            else "encouraging and clear"
        )
        camera = camera_for_beat(
            visual_type=vtype,
            narration=narr,
            beat_index=i - 1,
            prior_camera=beats[-1]["camera"] if beats else None,
        )
        visual_intent = visual_intent_from_narration(
            narration=narr,
            visual_type=vtype,
            camera=camera,
            characters=char_objs,
        )
        overlay_spec = infer_overlay_spec(
            section_title=section_title,
            visual_type=vtype,
            narration=narr,
            beat_index=i - 1,
            subject=str(source_meta.get("subject") or lesson.get("subject") or ""),
        )
        intents = plan_beat_intents(
            narration=narr,
            visual_type=vtype,
            beat_index=i - 1,
            section_title=section_title,
            camera=camera,
            visual_intent=visual_intent,
            characters=char_objs,
            overlay_spec=overlay_spec,
        )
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
                "emotional_intent": intents.get("emotional_tone") or emotional,
                "visual_intent": visual_intent,
                "camera": camera,
                "overlay_spec": overlay_spec,
                "intents": intents,
                "narrative_intent": intents["narrative_intent"],
                "animation_intent": intents["animation_intent"],
                "camera_intent": intents["camera_intent"],
                "character_action": intents["character_action"],
                "emphasis_target": intents["emphasis_target"],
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
        } or (story_section and char_objs)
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
            emotional_intent=intents.get("emotional_tone") or emotional,
            characters=char_objs,
            character_actions=intents["character_action"],
            animation_intent=intents["animation_intent"],
        )
        # Adapt base prompts for the selected models. Keep both copies:
        # `_base` is what QA regressions and future re-routing use;
        # `image_prompt`/`video_prompt` are the ones passed to the API.
        # A per-shot ``shot_spec`` view is assembled first so adapters have
        # every field they need (camera, animation intent, characters).
        shot_spec_for_adapter = {
            "shot_id": shot_id,
            "narration_beat_id": beat_id,
            "duration": dur,
            "visual_type": vtype,
            "description": visual_intent,
            "characters": char_ids,
            "environment": loc_id,
            "camera": camera,
            "aspect_ratio": PROJECT_RESOLUTION.get("aspect_ratio") or "16:9",
            "shot_language": {
                "shot_size": (camera or {}).get("shot_size")
                if isinstance(camera, dict)
                else None,
                "camera_movement": (camera or {}).get("movement")
                if isinstance(camera, dict)
                else None,
                "lighting_key": intents.get("lighting_key"),
            },
            "animation_intent": intents["animation_intent"],
            "character_actions": intents["character_action"],
            "narrative_intent": intents["narrative_intent"],
            "mood": intents.get("emotional_tone") or emotional,
            "textbook_source": (narr or "")[:240],
        }
        image_model_name, image_adapter = adapter_for_capability(
            Capability.IMAGE_TEXT_TO_IMAGE
        )
        video_model_name, video_adapter = adapter_for_capability(
            Capability.VIDEO_IMAGE_TO_VIDEO
        )
        image_prompt_adapted = image_adapter.adapt_image_prompt(
            shot_spec_for_adapter,
            image_prompt,
            {"model": image_model_name},
        )
        video_prompt_adapted = video_adapter.adapt_video_prompt(
            shot_spec_for_adapter,
            video_prompt,
            {"model": video_model_name},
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
                # The primary prompts (what the API sees) are the ADAPTED
                # forms. The base forms are preserved for QA, regression
                # testing, and re-routing to a different model later
                # without regenerating from source.
                "image_prompt": image_prompt_adapted,
                "video_prompt": video_prompt_adapted,
                "image_prompt_base": image_prompt,
                "video_prompt_base": video_prompt,
                "prompt_adapters": {
                    "image": {
                        "model": image_model_name,
                        "adapter": type(image_adapter).__name__,
                    },
                    "video": {
                        "model": video_model_name,
                        "adapter": type(video_adapter).__name__,
                    },
                },
                "intents": intents,
                "narrative_intent": intents["narrative_intent"],
                "animation_intent": intents["animation_intent"],
                "continuity_notes": (
                    "Per-lesson cast: generate CHAR_* portrait sheets once, then "
                    "Qwen I2I from sheet/prior shot (not independent T2I). "
                    "Never bake captions into stills — burn script SRT later. "
                    "Audio-led: TTS duration drives shot length; one visual per short beat. "
                    f"Animation: {intents['animation_intent']} via {intents['render_backend']}. "
                    f"Overlay: {overlay_spec.get('kind', 'none')}."
                ),
                "overlay_spec": overlay_spec,
                "generation": {
                    "image_model": image_model_name,
                    "video_model": video_model_name,
                    "video_operation": "image_to_video" if use_i2v else "hold_still",
                    "animation_intent": intents["animation_intent"],
                    "render_backend": intents["render_backend"],
                    "prefer_i2i_continuity": True,
                    "i2i_strength": 0.45,  # Qwen: better character + scene transformation
                    "audio_led": True,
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
    # Compact source-grounding block for Prompt QA. QA compares generated
    # prompts against real lesson content, not just keyword heuristics.
    # Kept small (2 KB cap on lesson_text) so it doesn't bloat the package.
    lesson_text_full = " ".join(
        (c.get("raw_text") or "")
        for c in (textbook_lesson.get("components") or [])
    ).strip()
    char_names = [
        (characters_map[c].get("name") or "")
        for c in used_char_ids
        if c in characters_map
    ]
    loc_names = [
        (locations_map[loc].get("name") or "")
        for loc in used_loc_ids
        if loc in locations_map
    ]
    grounding_extra = " ".join(n for n in char_names + loc_names if n)
    source_grounding = {
        "lesson_title": lesson.get("title") or "",
        "lesson_id": lesson.get("id"),
        "lesson_text": (lesson_text_full + " " + grounding_extra).strip()[:2000],
        "section_source_text": source_text[:2000],
        "character_ids": used_char_ids,
        "location_ids": used_loc_ids,
        "character_names": [n for n in char_names if n],
        "location_names": [n for n in loc_names if n],
    }
    full_narration = " ".join(b["narration"] for b in beats)
    if story_section and source_text and not narration_covers_source(source_text, full_narration):
        raise ValueError(
            "Story / Read and Enjoy narration dropped or altered textbook words. "
            "Do not shorten the passage for runtime."
        )
    return {
        "version": "1.0",
        "source_grounding": source_grounding,
        "section": {
            "id": teaching_section.get("id"),
            "title": section_title,
            "display_title": display_title,
            "internal_only": True,
            "no_target_duration": True,
            "is_story_section": story_section,
            "title_card": title_card,
            "source_components": teaching_section.get("source_components") or [],
            "visual_strategies": strategies,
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
        "style": style_package_meta(),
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
            "full_narration": full_narration,
            "source_text_excerpt": source_text[:2000],
        },
        "narration_beats": beats,
        "shot_plan": shots,
        "estimated_section_duration": {
            "midpoint_seconds": sum(b["estimated_duration_seconds"] for b in beats),
            "note": "Estimate only; final length follows TTS audio.",
        },
    }
