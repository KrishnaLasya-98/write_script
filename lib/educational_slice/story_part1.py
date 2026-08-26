"""Story Part 1 vertical-slice planning (Phase 3 test unit).

Builds section script, narration beats, characters, locations, and shot plan
from textbook_lesson Story Part 1 only. No target_duration.
"""

from __future__ import annotations

import re
from typing import Any


STYLE = (
    "children's educational storybook illustration, warm natural lighting, "
    "Indian primary-school setting, soft cinematic color, detailed but age-appropriate, "
    "no text, no watermark, no logo"
)

NEGATIVE = (
    "blurry, distorted faces, extra fingers, text, watermark, logo, "
    "horror, gore, adult, inconsistent uniforms, different face each shot"
)

CHARACTERS: dict[str, dict[str, str]] = {
    "CHAR_RAVI": {
        "id": "CHAR_RAVI",
        "name": "Ravi",
        "canonical_description": (
            "Indian Grade-4 boy named Ravi, about 9 years old, short neat black hair, "
            "warm brown eyes, curious expression, school uniform light-blue shirt and "
            "grey shorts, white socks and black shoes, medium brown skin"
        ),
    },
    "CHAR_MEERA": {
        "id": "CHAR_MEERA",
        "name": "Meera",
        "canonical_description": (
            "Indian Grade-4 girl named Meera, about 9 years old, black hair in two braids, "
            "thoughtful cautious eyes, school uniform light-blue shirt and grey skirt, "
            "white socks and black shoes, medium brown skin"
        ),
    },
    "CHAR_ARJUN": {
        "id": "CHAR_ARJUN",
        "name": "Arjun",
        "canonical_description": (
            "Indian Grade-4 boy named Arjun, about 9 years old, slightly wavy black hair, "
            "observant expression, school uniform light-blue shirt and grey shorts, "
            "white socks and black shoes, medium brown skin"
        ),
    },
}

LOCATIONS: dict[str, dict[str, str]] = {
    "LOC_SCHOOL_PLAYGROUND": {
        "id": "LOC_SCHOOL_PLAYGROUND",
        "name": "School playground",
        "canonical_description": (
            "sunny Indian primary-school playground with dusty ground, "
            "a low brick school building and green trees in the background"
        ),
    },
    "LOC_SCHOOL_STOREROOM": {
        "id": "LOC_SCHOOL_STOREROOM",
        "name": "Old storeroom behind the library",
        "canonical_description": (
            "dusty old school storeroom behind the library, wooden shelves, "
            "dim window light, stone tile floor, slightly mysterious atmosphere"
        ),
    },
    "LOC_SECRET_TUNNEL": {
        "id": "LOC_SECRET_TUNNEL",
        "name": "Secret underground tunnel",
        "canonical_description": (
            "narrow dark underground tunnel with damp earth walls, "
            "phone flashlight beams, ancient carved symbols faintly visible"
        ),
    },
}


def extract_story_part1_text(textbook_lesson: dict[str, Any]) -> dict[str, Any]:
    """Take Read and Enjoy text up to (but not including) The Hidden Room."""
    comps = textbook_lesson.get("components") or []
    read = next((c for c in comps if c.get("id") == "read_and_enjoy"), None)
    if not read:
        raise ValueError("textbook_lesson missing read_and_enjoy component")
    full = read.get("raw_text") or ""
    # Split at Hidden Room beat
    m = re.search(r"(?im)^\s*The Hidden Room\s*$", full)
    if m:
        part1 = full[: m.start()].strip()
        part1_end_marker = "The Hidden Room"
    else:
        # Fallback: first half
        part1 = full[: max(400, len(full) // 2)].strip()
        part1_end_marker = None
    return {
        "component_id": "read_and_enjoy",
        "source_pages": list(read.get("pages") or []),
        "part1_text": part1,
        "part1_end_before": part1_end_marker,
        "pdf_path": (read.get("source") or {}).get("pdf_path")
        or (textbook_lesson.get("source") or {}).get("pdf_path"),
    }


def build_story_part1_package(
    textbook_lesson: dict[str, Any],
    *,
    teaching_section_id: str = "section-02",
) -> dict[str, Any]:
    """Create script + beats + shot plan for Story Part 1 only."""
    lesson = textbook_lesson.get("lesson") or {}
    source_meta = textbook_lesson.get("source") or {}
    src = extract_story_part1_text(textbook_lesson)
    part1 = src["part1_text"]

    # Grounded narration beats (Grade 4; preserve events/dialogue; no invented plot)
    beats = [
        {
            "beat_id": "beat_01",
            "source_reference": {
                "component_id": "read_and_enjoy",
                "pages": src["source_pages"],
                "excerpt": "ordinary school day... football rolled into the old storeroom behind the library",
            },
            "narration": (
                "Ravi and his friends never expected that an ordinary school day "
                "would turn into the most exciting adventure of their lives. "
                "It all started when their football rolled into the old storeroom behind the library."
            ),
            "estimated_duration_seconds": 14,
            "characters": ["CHAR_RAVI", "CHAR_MEERA", "CHAR_ARJUN"],
            "location": "LOC_SCHOOL_PLAYGROUND",
            "emotional_intent": "curious excitement",
            "visual_intent": "Establish school playground and the friends chasing a football toward the storeroom.",
        },
        {
            "beat_id": "beat_02",
            "source_reference": {
                "component_id": "read_and_enjoy",
                "pages": src["source_pages"],
                "excerpt": "The Mysterious Discovery... loose tile... dark, narrow tunnel",
            },
            "narration": (
                "As Ravi bent down to pick up the ball, he noticed a loose tile on the floor. "
                "Curious, he pushed it aside and gasped. Beneath it was a dark, narrow tunnel "
                "leading underground."
            ),
            "estimated_duration_seconds": 14,
            "characters": ["CHAR_RAVI"],
            "location": "LOC_SCHOOL_STOREROOM",
            "emotional_intent": "surprise and wonder",
            "visual_intent": "Close discovery of the loose tile and the tunnel opening.",
        },
        {
            "beat_id": "beat_03",
            "source_reference": {
                "component_id": "read_and_enjoy",
                "pages": src["source_pages"],
                "excerpt": "Should we go inside? Meera whispered... phone flashlights... crawled into the tunnel",
            },
            "narration": (
                "Excited and a little nervous, Ravi called his best friends, Meera and Arjun. "
                "“Should we go inside?” Meera whispered. "
                "With their phone flashlights on, the three friends crawled into the tunnel."
            ),
            "estimated_duration_seconds": 16,
            "characters": ["CHAR_RAVI", "CHAR_MEERA", "CHAR_ARJUN"],
            "location": "LOC_SCHOOL_STOREROOM",
            "emotional_intent": "nervous bravery",
            "visual_intent": "Friends decide together, then enter the tunnel with flashlight beams.",
        },
        {
            "beat_id": "beat_04",
            "source_reference": {
                "component_id": "read_and_enjoy",
                "pages": src["source_pages"],
                "excerpt": "walls were damp... ancient symbols... Arjun said... Suddenly, they heard a noise",
            },
            "narration": (
                "The walls were damp, and the air smelled of old books and earth. "
                "Further ahead they found strange markings—ancient symbols and drawings of their school. "
                "“This tunnel must have been built a long time ago,” Arjun said, tracing the markings. "
                "Suddenly, they heard a noise. Was someone else down here?"
            ),
            "estimated_duration_seconds": 18,
            "characters": ["CHAR_RAVI", "CHAR_MEERA", "CHAR_ARJUN"],
            "location": "LOC_SECRET_TUNNEL",
            "emotional_intent": "awe turning to suspense",
            "visual_intent": "Tunnel interior with wall markings; Arjun touches symbols; suspenseful pause on the noise.",
        },
    ]

    def _char_prompt(ids: list[str]) -> str:
        return "; ".join(CHARACTERS[i]["canonical_description"] for i in ids)

    def _loc_prompt(loc_id: str) -> str:
        return LOCATIONS[loc_id]["canonical_description"]

    shots = []
    for i, beat in enumerate(beats, start=1):
        chars = beat["characters"]
        loc = beat["location"]
        shot_id = f"shot_{i:02d}"
        image_prompt = (
            f"{STYLE}. {_loc_prompt(loc)}. "
            f"Characters: {_char_prompt(chars)}. "
            f"Scene: {beat['visual_intent']} "
            f"Mood: {beat['emotional_intent']}. "
            "Keep the same character faces and school uniforms across the series."
        )
        video_prompt = (
            f"Gentle cinematic motion, {beat['emotional_intent']}, "
            f"{beat['visual_intent']}, "
            "subtle camera move, natural lighting, keep faces consistent, no text"
        )
        from lib.educational_slice.resolution import (
            GENERATION_NATIVE,
            PROJECT_RESOLUTION,
            build_asset_transform,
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
        shots.append(
            {
                "shot_id": shot_id,
                "narration_beat_id": beat["beat_id"],
                "duration": beat["estimated_duration_seconds"],
                "duration_hint_seconds": beat["estimated_duration_seconds"],
                "visual_type": "STORY_ANIMATION",
                "description": beat["visual_intent"],
                "characters": chars,
                "environment": loc,
                "camera": {
                    "shot_size": "medium" if i > 1 else "wide",
                    "movement": "dolly_in" if i in {2, 4} else "static",
                },
                "image_prompt": image_prompt,
                "video_prompt": video_prompt,
                "continuity_notes": (
                    "Reuse CHAR_* and LOC_* canonical descriptions; "
                    "same uniforms, hair, and ages as prior shots."
                ),
                "generation": {
                    "image_model": "flux-2-dev",
                    "video_model": "ltx-2.3",
                    "video_operation": "image_to_video",
                },
                "resolution": {
                    "project": dict(PROJECT_RESOLUTION),
                    "image": img_t,
                    "video": vid_t,
                    "scheduled_resize_passes": 1,
                },
            }
        )

    package = {
        "version": "1.0",
        "slice": {
            "grade": source_meta.get("grade") or "4",
            "subject": source_meta.get("subject") or "English",
            "lesson_id": lesson.get("id"),
            "lesson_title": lesson.get("title"),
            "section_id": teaching_section_id,
            "section_title": "Story — Part 1: Opening",
            "no_target_duration": True,
        },
        "source": {
            "component_id": src["component_id"],
            "pages": src["source_pages"],
            "pdf_path": src["pdf_path"],
            "part1_end_before": src["part1_end_before"],
            "raw_text": part1,
        },
        "characters": list(CHARACTERS.values()),
        "locations": list(LOCATIONS.values()),
        "style": {"image_style": STYLE, "negative_prompt": NEGATIVE},
        "voice": {
            "provider": "dashscope_tts",
            "model": "qwen3-tts-flash",
            "voice": "Cherry",
            "language_type": "English",
            "locked": True,
        },
        "project_resolution": {
            "target_width": 1920,
            "target_height": 1080,
            "aspect_ratio": "16:9",
            "fps": 24,
        },
        "section_script": {
            "title": "Story — Part 1: The Mysterious Discovery",
            "audience": "Grade 4",
            "summary": (
                "Ravi’s football leads the friends into an old storeroom, "
                "where a loose tile reveals a secret tunnel under the school."
            ),
            "full_narration": " ".join(b["narration"] for b in beats),
        },
        "narration_beats": beats,
        "shot_plan": shots,
        "estimated_section_duration": {
            "min_seconds": sum(max(8, b["estimated_duration_seconds"] - 3) for b in beats),
            "max_seconds": sum(b["estimated_duration_seconds"] + 4 for b in beats),
            "midpoint_seconds": sum(b["estimated_duration_seconds"] for b in beats),
            "note": "Planning estimate only; final length follows TTS audio.",
        },
    }
    return package
