"""Per-lesson character and location cast (not book-wide).

Each chapter builds CHAR_* / LOC_* from *this lesson's* textbook text.
Looks stay locked for continuity inside the chapter only.

CRITICAL for film-like production:
- Identity comes from portrait reference sheets + I2I continuity, not free T2I each shot.
- Flux must NEVER paint captions/letters — on-screen text is burned later from the script.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

IMAGE_STYLE = (
    "children's educational storybook illustration, warm natural lighting, "
    "Indian primary-school setting, soft cinematic color, detailed but age-appropriate, "
    "no watermark, no logo, absolutely no text, no letters, no words, no captions, "
    "no subtitles, no speech bubbles, no signs, no writing of any kind in the frame"
)

NEGATIVE = (
    "blurry, distorted faces, extra fingers, text, letters, words, typography, "
    "caption, subtitle, speech bubble, signboard, watermark, logo, handwriting, "
    "readable writing, OCR text, lower-third banner, white caption box, "
    "horror, gore, adult content, inconsistent clothing, morphing identity, "
    "age change, different face, different hairstyle"
)

NO_TEXT_CLAUSE = (
    "Silent picture only: zero text, zero letters, zero numbers, zero captions "
    "painted into the image — captions are added later in editing."
)

# Shared educational presenter — only used when the lesson has no story cast.
HOST_CHARACTER = {
    "id": "CHAR_HOST",
    "name": "Friendly teacher host",
    "canonical_description": (
        "friendly Indian primary-school teacher in her 30s, neat shoulder-length black hair "
        "with a side part, warm smile, medium brown skin, simple teal kurta with thin gold "
        "border, classroom-friendly educational presenter look, always the same face"
    ),
}

CLASSROOM_LOCATION = {
    "id": "LOC_CLASSROOM",
    "name": "Classroom",
    "canonical_description": (
        "bright Grade-4 classroom with chalkboard, desks, and educational posters, "
        "warm daylight from windows"
    ),
}


def _slug(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", name.strip().upper()).strip("_")
    return s[:40] or "UNKNOWN"


def character_seed(character_id: str) -> int:
    """Stable seed so portrait sheets regenerate consistently."""
    digest = hashlib.sha256(character_id.encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % 2_147_483_647


def _story_blob(textbook_lesson: dict[str, Any]) -> str:
    comps = textbook_lesson.get("components") or []
    parts: list[str] = []
    for c in comps:
        cid = str(c.get("id") or "")
        if cid in {"read_and_enjoy", "warm_up", "speaking"} or "story" in cid:
            parts.append(str(c.get("raw_text") or ""))
    if not parts:
        parts = [str(c.get("raw_text") or "") for c in comps[:3]]
    return "\n".join(parts)


def _detect_roles(text: str) -> list[dict[str, str]]:
    """Heuristic role detection from Grade 1–5 English story text."""
    t = text.lower()
    roles: list[dict[str, str]] = []

    def add(role_key: str, name: str, description: str) -> None:
        if any(r["role_key"] == role_key for r in roles):
            return
        roles.append({"role_key": role_key, "name": name, "description": description})

    if re.search(r"\b(monk|swami|swamiji)\b", t):
        add(
            "swami",
            "Swami",
            # Locked identity — must not drift shot-to-shot
            "LOCKED CAST — Swami: elderly Indian monk about 70 years old, bald crown with a thin "
            "ring of short white hair on the sides, full neatly trimmed white beard and mustache "
            "(same beard shape every shot), warm crinkled eyes, small red tilak on forehead, "
            "one small gold hoop earring in left ear, bright saffron-orange robe draped over left "
            "shoulder, calm gentle smile, medium-dark brown skin — never younger, never clean-shaven, "
            "never different robe color",
        )
    if re.search(r"\bdevotee\b", t):
        add(
            "devotee",
            "Devotee",
            # Locked as young adult WITH thin mustache (not a child, not older man)
            "LOCKED CAST — Devotee: young adult Indian man about 24 years old, short neat black hair "
            "with a straight hairline, thin black mustache only (no beard), earnest dark brown eyes, "
            "small red tilak on forehead, simple plain white short-sleeve kurta, lean build, "
            "medium brown skin — never a child, never middle-aged, never clean-shaven, never different shirt",
        )
    # Named children common in other stories
    for name in ("Ravi", "Meera", "Arjun", "Riya", "Amar", "Ananya", "Kabir"):
        if re.search(rf"\b{name}\b", text):
            gender = (
                "girl"
                if name.lower() in {"meera", "riya", "ananya"}
                else "boy"
            )
            hair = (
                "black hair in two braids"
                if gender == "girl"
                else "short neat black hair"
            )
            outfit = (
                "school uniform light-blue shirt and grey skirt"
                if gender == "girl"
                else "school uniform light-blue shirt and grey shorts"
            )
            add(
                name.lower(),
                name,
                f"LOCKED CAST — {name}: Indian Grade-4 {gender} named {name}, about 9 years old, {hair}, "
                f"warm brown eyes, {outfit}, white socks and black shoes, medium brown skin — "
                "same face and clothes every shot",
            )

    if re.search(r"\b(goldilocks)\b", t):
        add(
            "goldilocks",
            "Goldilocks",
            "LOCKED CAST — Goldilocks: young girl with golden curly hair, simple pale dress, "
            "curious expression, storybook fairytale look for Grade 4 — same face every shot",
        )

    return roles


def _detect_locations(text: str) -> list[dict[str, str]]:
    t = text.lower()
    locs: list[dict[str, str]] = []

    def add(key: str, name: str, description: str) -> None:
        if any(x["key"] == key for x in locs):
            return
        locs.append({"key": key, "name": name, "description": description})

    if re.search(r"\b(ganges|ganga|hermitage|banks of)\b", t):
        add(
            "hermitage",
            "Hermitage by the Ganges",
            "peaceful hermitage on the banks of the Ganges, simple thatched cottage, "
            "river glow in soft daylight, trees framing the scene, calm spiritual atmosphere, "
            "no readable signs",
        )
    if re.search(r"\b(tunnel|storeroom|hidden room)\b", t):
        add(
            "tunnel",
            "Secret underground tunnel",
            "narrow dark underground tunnel with damp earth walls and flashlight beams",
        )
        add(
            "hidden_room",
            "Hidden room under the school",
            "hidden underground room under the school with old maps and dusty shelves",
        )
    if re.search(r"\b(school|classroom|playground)\b", t):
        add(
            "school",
            "School building",
            "Indian primary-school building with brick walls and a small courtyard",
        )
        add(
            "playground",
            "School playground",
            "sunny dusty school playground with green trees and a low brick school behind",
        )
    if re.search(r"\b(forest|woods)\b", t):
        add(
            "forest",
            "Forest path",
            "sunlit forest path with tall trees and soft leaf shadows, storybook look",
        )
    return locs


def build_lesson_cast(textbook_lesson: dict[str, Any]) -> dict[str, Any]:
    """Build CHAR_* / LOC_* dictionaries for this lesson only."""
    blob = _story_blob(textbook_lesson)
    roles = _detect_roles(blob)
    locs = _detect_locations(blob)

    characters: dict[str, dict[str, Any]] = {}
    for role in roles:
        cid = f"CHAR_{_slug(role['name'])}"
        characters[cid] = {
            "id": cid,
            "name": role["name"],
            "role_key": role["role_key"],
            "canonical_description": role["description"],
            "scope": "lesson",
            "seed": character_seed(cid),
        }

    # Always keep a host for educational / quiz / grammar cards
    characters[HOST_CHARACTER["id"]] = {
        **HOST_CHARACTER,
        "role_key": "host",
        "scope": "lesson",
        "seed": character_seed(HOST_CHARACTER["id"]),
    }

    locations: dict[str, dict[str, Any]] = {}
    for loc in locs:
        lid = f"LOC_{_slug(loc['name'])}"
        locations[lid] = {
            "id": lid,
            "name": loc["name"],
            "key": loc["key"],
            "canonical_description": loc["description"],
            "scope": "lesson",
        }
    locations[CLASSROOM_LOCATION["id"]] = {
        **CLASSROOM_LOCATION,
        "key": "classroom",
        "scope": "lesson",
    }

    story_chars = [c for c in characters if c != HOST_CHARACTER["id"]]
    return {
        "characters": characters,
        "locations": locations,
        "story_character_ids": story_chars,
        "default_story_location_id": next(
            (
                lid
                for lid, loc in locations.items()
                if loc.get("key") in {"hermitage", "tunnel", "forest", "playground"}
            ),
            CLASSROOM_LOCATION["id"],
        ),
        "host_id": HOST_CHARACTER["id"],
        "classroom_id": CLASSROOM_LOCATION["id"],
    }


def pick_characters_for_beat(
    cast: dict[str, Any],
    *,
    narration: str,
    visual_type: str,
    section_title: str,
) -> list[str]:
    chars = cast["characters"]
    story_ids: list[str] = list(cast.get("story_character_ids") or [])
    host = cast["host_id"]
    title = section_title.lower()
    narr_l = narration.lower()

    if visual_type in {"EDUCATIONAL_TEXT", "QUIZ", "TABLE", "MOTION_GRAPHIC"}:
        return [host]

    if "story" in title or visual_type in {"STORY_ANIMATION", "CHARACTER_SCENE"}:
        chosen: list[str] = []
        for cid in story_ids:
            name = str(chars[cid].get("name") or "").lower()
            role = str(chars[cid].get("role_key") or "").lower()
            if name and name in narr_l:
                chosen.append(cid)
            elif role and role in narr_l:
                chosen.append(cid)
            elif role in {"swami", "monk"} and re.search(r"\b(swami|swamiji|monk)\b", narr_l):
                chosen.append(cid)
            elif role == "devotee" and "devotee" in narr_l:
                chosen.append(cid)
        if not chosen and story_ids:
            # Opening / wide beats: show primary story cast (max 2)
            chosen = story_ids[:2]
        return chosen or [host]

    if visual_type == "ROLEPLAY":
        chosen = [host]
        for cid in story_ids:
            name = str(chars[cid].get("name") or "")
            if name and name.lower() in narr_l:
                chosen.append(cid)
        if len(chosen) == 1 and story_ids:
            chosen.extend(story_ids[:2])
        return list(dict.fromkeys(chosen))[:3]

    return [host]


def pick_location_for_beat(
    cast: dict[str, Any],
    *,
    narration: str,
    visual_type: str,
    section_title: str,
) -> str:
    locs = cast["locations"]
    narr_l = narration.lower()
    title = section_title.lower()

    if visual_type in {"EDUCATIONAL_TEXT", "QUIZ", "TABLE", "MOTION_GRAPHIC"}:
        return cast["classroom_id"]

    for lid, loc in locs.items():
        key = str(loc.get("key") or "")
        name = str(loc.get("name") or "").lower()
        if key == "hermitage" and re.search(r"\b(ganges|hermitage|swami|devotee|monk)\b", narr_l):
            return lid
        if key == "tunnel" and "tunnel" in narr_l:
            return lid
        if key == "hidden_room" and "hidden" in narr_l:
            return lid
        if key == "forest" and re.search(r"\b(forest|woods|goldilocks)\b", narr_l):
            return lid
        if key == "playground" and "playground" in narr_l:
            return lid
        if name and any(w in narr_l for w in name.split() if len(w) > 4):
            return lid

    if "story" in title:
        return cast["default_story_location_id"]
    return cast["classroom_id"]


def camera_for_beat(
    *,
    visual_type: str,
    narration: str,
    beat_index: int,
) -> dict[str, str]:
    """Explicit shot language for Flux framing + LTX motion."""
    n = narration.lower()
    if visual_type in {"EDUCATIONAL_TEXT", "QUIZ", "TABLE", "MOTION_GRAPHIC"}:
        return {
            "shot_size": "medium",
            "movement": "static",
            "angle": "eye_level",
            "intent": "clear educational card hold",
        }
    if re.search(r"\b(asked|said|replied|smilingly)\b", n):
        return {
            "shot_size": "medium_close",
            "movement": "slow_push",
            "angle": "eye_level",
            "intent": "dialogue beat — hold faces, small gesture",
        }
    if re.search(r"\b(everywhere|oxygen|meditation|generosity|glory)\b", n):
        return {
            "shot_size": "medium",
            "movement": "slow_orbit",
            "angle": "slight_high",
            "intent": "idea reveal — calm thoughtful motion",
        }
    if beat_index == 0:
        return {
            "shot_size": "wide",
            "movement": "slow_dolly_in",
            "angle": "eye_level",
            "intent": "establish place and characters",
        }
    return {
        "shot_size": "medium",
        "movement": "slow_push",
        "angle": "eye_level",
        "intent": "story continuity",
    }


def build_character_sheet_prompt(character: dict[str, Any]) -> str:
    """Portrait reference for I2I continuity — generated once per CHAR_*."""
    desc = character["canonical_description"]
    name = character.get("name") or character["id"]
    return (
        f"{IMAGE_STYLE}. Character reference sheet portrait of {name}. "
        f"{desc}. "
        "Front three-quarter view, clear face filling much of the frame, neutral soft background, "
        "consistent lighting, single character only. "
        f"{NO_TEXT_CLAUSE}"
    )


def build_image_prompt(
    *,
    visual_type: str,
    narration: str,
    characters: list[dict[str, Any]],
    location: dict[str, Any],
    visual_intent: str,
    camera: dict[str, str],
) -> str:
    # Narration must NOT appear in the prompt — Flux will paint gibberish captions.
    _ = narration  # reserved for future non-text keyword cues only
    char_ids = ", ".join(c.get("id") or "" for c in characters if c.get("id"))
    char_desc = "; ".join(c["canonical_description"] for c in characters)
    loc_desc = location["canonical_description"]
    framing = (
        f"{camera.get('shot_size', 'medium')} shot, {camera.get('angle', 'eye_level')} angle, "
        f"camera intent: {camera.get('intent', 'clear staging')}"
    )
    identity_lock = (
        f"Character lock [{char_ids}]: exact same faces, ages, hairstyles, skin tone, "
        "and clothing as the lesson character bible and reference sheet — "
        "no redesign, no outfit change, no age shift."
    )
    if visual_type in {"EDUCATIONAL_TEXT", "QUIZ", "TABLE", "MOTION_GRAPHIC"}:
        return (
            f"{IMAGE_STYLE}. Location: {loc_desc}. "
            f"Presenter: {char_desc}. Framing: {framing}. "
            f"{identity_lock} "
            f"Educational staging: {visual_intent}. "
            f"{NO_TEXT_CLAUSE}"
        )
    return (
        f"{IMAGE_STYLE}. Location: {loc_desc}. "
        f"Characters: {char_desc}. Framing: {framing}. "
        f"{identity_lock} "
        f"Action staging (visual only, no dialogue text): {visual_intent}. "
        f"{NO_TEXT_CLAUSE}"
    )


def build_video_prompt(
    *,
    visual_type: str,
    narration: str,
    camera: dict[str, str],
    emotional_intent: str,
    characters: list[dict[str, Any]],
) -> str:
    """Motion-only I2V prompt — identity must come from the reference still."""
    if visual_type in {"EDUCATIONAL_TEXT", "QUIZ", "TABLE", "MOTION_GRAPHIC"}:
        return (
            "Almost still educational hold, tiny ambient motion only, "
            "locked-off or micro push, no new objects, no readable text appearing, no face morph"
        )
    names = ", ".join(c.get("name") or c["id"] for c in characters)
    move = camera.get("movement") or "slow_push"
    move_phrase = {
        "static": "locked-off camera, minimal ambient motion only",
        "slow_push": "very slow cinematic push-in toward the subject",
        "slow_dolly_in": "slow dolly-in establishing the scene, then settle",
        "slow_orbit": "gentle subtle arc/orbit around subjects, keep faces readable",
    }.get(move, "slow gentle camera move")
    shot = camera.get("shot_size") or "medium"
    # Do not paste narration — LTX may invent on-screen text from dialogue quotes
    action_hint = camera.get("intent") or "natural small gestures"
    return (
        f"Camera: {move_phrase} ({shot} framing). Mood: {emotional_intent}. "
        f"Subjects {names}: {action_hint}. "
        "Preserve exact faces, clothing, and identity from the reference still frame, "
        "no new characters, no wardrobe change, no text, no morphing, no jump cuts, "
        "smooth continuous film-like motion"
    )


# Backward-compatible empty defaults (tests / imports that expect module maps)
CHARACTERS: dict[str, dict[str, Any]] = {HOST_CHARACTER["id"]: dict(HOST_CHARACTER)}
LOCATIONS: dict[str, dict[str, Any]] = {CLASSROOM_LOCATION["id"]: dict(CLASSROOM_LOCATION)}
