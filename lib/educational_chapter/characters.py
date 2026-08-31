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
from collections import Counter
from typing import Any

IMAGE_STYLE = (
    "polished 2D cinematic character animation for an educational storybook film, "
    "large expressive eyes, smooth rounded faces, clean linework, painted environments, "
    "warm directional window light with soft haze, "
    "only the people named in this lesson's story — never add extra people, "
    "consistent proportions, faces, hairstyles, clothing, age and identity, "
    "natural poses and meaningful actions, clear emotions, "
    "no watermark, no logo, absolutely no text, no letters, no words, no captions, "
    "no subtitles, no speech bubbles, no signs, no writing of any kind in the frame"
)

# Appended when a style-reference path is configured (prompt text only — never used as init).
# The reference is STYLE / character-design / animation-direction only — never copy its scene.
STYLE_REFERENCE_CLAUSE = (
    "Match the visual style, character-design language, lighting, and painted storybook "
    "finish of the educational style bible — do not copy that reference's scene, "
    "location, props, wardrobe pose, or story moment; adapt characters, place, action, "
    "and emotion to this textbook shot only."
)

# Explicit anti-copy for classroom presentation style-bible stills.
# Never name internal ids in prompts — models paint them as gibberish signs.
STYLE_SCENE_ANTI_COPY = (
    "Do not copy the style still's scene: no cave or tunnel classroom, "
    "no chalkboard with writing, no forced boy-and-girl pair unless "
    "this lesson's story names both, no worksheet or labeled cards, "
    "no duplicate side-by-side portrait pose — "
    "stage only this lesson's location, story characters, and action."
)

NEGATIVE = (
    "blurry, distorted faces, extra fingers, text, letters, words, typography, "
    "caption, subtitle, speech bubble, signboard, watermark, logo, handwriting, "
    "readable writing, OCR text, lower-third banner, white caption box, "
    "worksheet held to camera, name card, labeled diagram prop, "
    "chalkboard with writing, "
    "horror, gore, adult content, inconsistent clothing, morphing identity, "
    "age change, different face, different hairstyle, photoreal live-action, "
    "stiff mannequin pose, dead eyes, empty expression, frozen statue characters, "
    "reused character from another chapter"
)

NO_TEXT_CLAUSE = (
    "Silent picture only: zero text, zero letters, zero numbers, zero captions "
    "painted into the image — titles, questions, answers, vocabulary, grammar, "
    "labels, subtitles and CC are added later by Remotion, never by the image model."
)

VIDEO_STYLE_CLAUSE = (
    "2D animated characters acting the beat: talking mouths, gestures, "
    "body motion — never a still photograph with only a camera move"
)

# Style still is prompt-only. Never init_image (that copies the still's scene).
STYLE_REFERENCE_ENV = "EDUCATIONAL_STYLE_REFERENCE_IMAGE"
_DEFAULT_STYLE_REF_REL = ("assets", "styles", "grade4_2d_character_style.png")
_BANNED_STYLE_FILENAMES = (
    "educational_storybook_primary.png",
    "educational_storybook_alt_classroom.png",
    "educational_storybook_host.png",
)

# Shared educational presenter — only used when the lesson has no story cast.
HOST_CHARACTER = {
    "id": "CHAR_HOST",
    "name": "Teacher host",
    "canonical_description": (
        "Teacher: friendly primary-school teacher, "
        "same 2D cinematic animation language as this lesson's characters, neat hair, "
        "warm expressive eyes, neat teaching attire, calm friendly face, "
        "created only for this lesson"
    ),
}

CLASSROOM_LOCATION = {
    "id": "LOC_CLASSROOM",
    "name": "Classroom",
    "canonical_description": (
        "bright educational classroom with wooden desks, educational posters, "
        "warm daylight from a window, painted 2D environment, no readable signs or letters"
    ),
}


def _slug(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", name.strip().upper()).strip("_")
    return s[:40] or "UNKNOWN"


_LOCKED_CAST_PREFIX = re.compile(r"(?i)^LOCKED CAST\s*[—\-:]*\s*")


def prompt_facing_description(text: str) -> str:
    """Descriptions sent to image/video models must never include internal labels."""
    return _LOCKED_CAST_PREFIX.sub("", (text or "").strip())


def character_seed(character_id: str, lesson_id: str = "") -> int:
    """Stable per-lesson seed — same id in another chapter must not reuse a face."""
    digest = hashlib.sha256(f"{lesson_id}::{character_id}".encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % 2_147_483_647


def _story_blob(textbook_lesson: dict[str, Any]) -> str:
    """Story/passage text from THIS textbook_lesson only — never a previous PDF."""
    comps = textbook_lesson.get("components") or []
    prefer = {
        "read_and_enjoy",
        "poem",
        "warm_up",
        "story",
        "passage",
    }
    parts: list[str] = []
    for c in comps:
        cid = str(c.get("id") or "")
        ctype = str(c.get("type") or "")
        if cid in prefer or ctype in prefer or "story" in cid or "poem" in cid:
            parts.append(str(c.get("raw_text") or ""))
    if not parts:
        parts = [str(c.get("raw_text") or "") for c in comps[:4]]
    return "\n".join(parts)


_NAME_STOP = {
    "the", "and", "for", "with", "from", "this", "that", "they", "then", "when",
    "what", "where", "which", "there", "their", "lesson", "read", "enjoy",
    "warm", "glossary", "english", "rockland", "class", "volume", "ability",
    "grammar", "vocabulary", "pronunciation", "creative", "listening", "life",
    "self", "assessment", "chapter", "unit", "grade", "school", "monday",
    "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "today", "tomorrow", "should", "could", "would", "after", "before",
    "under", "hidden", "room", "tunnel", "story", "once", "upon",
    "dream", "dreams", "unless", "first", "during", "try", "mere",
    "everyone", "creams", "indicates", "here", "then", "so", "sir",
    "proverb", "planning", "hard", "work", "patience", "bravery",
}

_PLACE_NOUNS = (
    "tunnel", "storeroom", "library", "playground", "classroom", "hermitage",
    "cottage", "village", "market", "river", "ganges", "ganga", "garden",
    "cave", "forest", "woods", "kitchen", "courtyard", "temple", "bridge",
    "harbour", "harbor", "island", "mountain", "farm", "field", "palace",
    "castle", "workshop", "factory", "station", "hospital", "bakery",
)

_SPEECH_VERBS = (
    "said", "asked", "replied", "whispered", "exclaimed", "mouthed",
    "called", "shouted", "answered", "cried", "told",
)


def _story_child_description(name: str, gender: str) -> str:
    hair = "neat dark hair in two braids" if gender == "girl" else "short neat dark hair"
    outfit = (
        "school outfit light-colored shirt and skirt"
        if gender == "girl"
        else "school outfit light-colored shirt and shorts"
    )
    return (
        f"{name}: student {gender} named {name}, about 9 to 10 years old, {hair}, "
        f"warm expressive eyes, {outfit}, shoes, natural skin tone — "
        "same 2D animation face and clothes every shot, created only for this lesson"
    )


def _guess_gender(name: str, text: str) -> str:
    n = name.lower()
    window = re.findall(rf".{{0,40}}\b{re.escape(name)}\b.{{0,80}}", text, flags=re.I)
    blob = " ".join(window).lower()
    if re.search(r"\b(she|her|hers|girl|mother|woman|queen|princess)\b", blob):
        return "girl"
    if re.search(r"\b(he|him|his|boy|father|man|king|prince)\b", blob):
        return "boy"
    if n.endswith("a") and n not in {"ravi", "arjun", "ram", "krishna"}:
        return "girl"
    return "boy"


def _detect_roles(text: str) -> list[dict[str, str]]:
    """Cast for THIS lesson's story text — dynamically extracted from entities and roles."""
    t = text.lower()
    roles: list[dict[str, str]] = []

    def add(role_key: str, name: str, description: str) -> None:
        if any(r["role_key"] == role_key or r["name"].lower() == name.lower() for r in roles):
            return
        roles.append({"role_key": role_key, "name": name, "description": description})

    # Contextual role detection if explicitly mentioned
    if re.search(r"\bteacher\b", t):
        add(
            "teacher",
            "Teacher",
            "Teacher: friendly primary-school teacher, "
            "same 2D cinematic animation language as this lesson's characters, neat dark hair, "
            "large warm eyes, neat teaching attire, calm friendly face, "
            "created only for this lesson, same person every shot",
        )
    if re.search(r"\b(student|pupil)\b", t):
        add(
            "student",
            "Student",
            "Student: young curious student, about 9 to 10 years old, "
            "short neat dark hair, large expressive eyes, "
            "school outfit, same 2D animation face and clothes every shot, created only for this lesson",
        )

    counts: Counter[str] = Counter()
    for m in re.finditer(r"\b([A-Z][a-z]{2,14})\b", text):
        token = m.group(1)
        if token.lower() in _NAME_STOP:
            continue
        if token.lower() in _PLACE_NOUNS:
            continue
        counts[token] += 1

    spoken: set[str] = set()
    verbs = "|".join(_SPEECH_VERBS)
    for m in re.finditer(rf"\b([A-Z][a-z]{{2,14}})\s+(?:{verbs})\b", text):
        spoken.add(m.group(1))
    for m in re.finditer(rf"\b(?:{verbs})\s+([A-Z][a-z]{{2,14}})\b", text):
        spoken.add(m.group(1))

    for name, n in counts.most_common(12):
        if name.lower() in _NAME_STOP:
            continue
        if n < 2 and name not in spoken:
            continue
        gender = _guess_gender(name, text)
        add(name.lower(), name, _story_child_description(name, gender))

    return roles


def _detect_locations(text: str) -> list[dict[str, str]]:
    """Places named in THIS lesson — generic storybook look, not a prior chapter's set."""
    t = text.lower()
    locs: list[dict[str, str]] = []

    def add(key: str, name: str, description: str) -> None:
        if any(x["key"] == key for x in locs):
            return
        locs.append({"key": key, "name": name, "description": description})

    for noun in _PLACE_NOUNS:
        if re.search(rf"\b{re.escape(noun)}\b", t):
            label = noun.replace("_", " ").strip().title()
            add(
                noun.replace(" ", "_"),
                label,
                f"the {noun} from this lesson, painted 2D cinematic environment, "
                "Indian primary-school world, no readable signs or letters",
            )

    # Multi-word headings in the story ("The Hidden Room")
    for m in re.finditer(r"(?m)^\s*The\s+([A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+){0,4})\s*$", text):
        phrase = m.group(1).strip()
        key = _slug(phrase).lower()
        add(
            key,
            phrase,
            f"{phrase} as described in this lesson, painted 2D cinematic setting, "
            "no readable signs or letters",
        )
    return locs


def build_lesson_cast(textbook_lesson: dict[str, Any]) -> dict[str, Any]:
    """Build CHAR_* / LOC_* for this lesson only — never reuse another chapter's faces."""
    blob = _story_blob(textbook_lesson)
    roles = _detect_roles(blob)
    locs = _detect_locations(blob)
    lesson_id = str((textbook_lesson.get("lesson") or {}).get("id") or "lesson")

    characters: dict[str, dict[str, Any]] = {}
    for role in roles:
        cid = f"CHAR_{_slug(role['name'])}"
        seed = character_seed(cid, lesson_id)
        characters[cid] = {
            "id": cid,
            "name": role["name"],
            "role_key": role["role_key"],
            "canonical_description": role["description"],
            "scope": "lesson",
            "lesson_id": lesson_id,
            "seed": seed,
        }

    teacher_id = next(
        (cid for cid, c in characters.items() if c.get("role_key") == "teacher"),
        None,
    )
    if teacher_id:
        host_id = teacher_id
    else:
        characters[HOST_CHARACTER["id"]] = {
            **HOST_CHARACTER,
            "role_key": "host",
            "scope": "lesson",
            "lesson_id": lesson_id,
            "seed": character_seed(HOST_CHARACTER["id"], lesson_id),
        }
        host_id = HOST_CHARACTER["id"]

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
                if lid != CLASSROOM_LOCATION["id"]
            ),
            CLASSROOM_LOCATION["id"],
        ),
        "host_id": host_id,
        "classroom_id": CLASSROOM_LOCATION["id"],
    }


def pick_characters_for_beat(
    cast: dict[str, Any],
    *,
    narration: str,
    visual_type: str,
    section_title: str,
    beat_index: int = 0,
    section_strategies: list[str] | None = None,
) -> list[str]:
    chars = cast["characters"]
    story_ids: list[str] = list(cast.get("story_character_ids") or [])
    host = cast["host_id"]
    title = section_title.lower()
    narr_l = narration.lower()
    strategies = [str(s).upper() for s in (section_strategies or [])]

    if visual_type in {"EDUCATIONAL_TEXT", "QUIZ", "TABLE", "MOTION_GRAPHIC"}:
        # Teacher anchors instruction but not every beat — alternate with visuals
        if beat_index % 3 == 0:
            return [host]
        matched = [cid for cid in story_ids if cid in chars and (str(chars[cid].get("name", "")).lower() in narr_l or str(chars[cid].get("role_key", "")).lower() in narr_l)]
        if matched:
            return matched[:2]
        if "ROLEPLAY" in strategies or "STORY_ANIMATION" in strategies:
            return story_ids[:2] if story_ids else []
        return []  # pure diagram / card — no teacher in frame

    if "story" in title or visual_type in {"STORY_ANIMATION", "CHARACTER_SCENE"}:
        chosen: list[str] = []
        for cid in story_ids:
            name = str(chars[cid].get("name") or "").lower()
            role = str(chars[cid].get("role_key") or "").lower()
            if (name and name in narr_l) or (role and role in narr_l):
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
    sticky_location_id: str | None = None,
) -> str:
    locs = cast["locations"]
    narr_l = narration.lower()
    title = section_title.lower()

    if visual_type in {"EDUCATIONAL_TEXT", "QUIZ", "TABLE", "MOTION_GRAPHIC"}:
        if sticky_location_id and sticky_location_id in locs:
            return sticky_location_id
        return cast["classroom_id"]

    for lid, loc in locs.items():
        key = str(loc.get("key") or "").lower()
        name = str(loc.get("name") or "").lower()
        if (key and key in narr_l) or (name and name in narr_l):
            return lid

    if "story" in title:
        return sticky_location_id or cast["default_story_location_id"]
    return cast["classroom_id"]


def _scene_action(*, camera: dict[str, str], visual_type: str) -> str:
    intent = camera.get("intent") or "clear staging"
    size = camera.get("shot_size") or "medium"
    if visual_type in {"EDUCATIONAL_TEXT", "QUIZ", "TABLE", "MOTION_GRAPHIC"}:
        return (
            f"{size} educational classroom staging, {intent}, "
            "simple props only, blank surfaces with no writing"
        )
    return (
        f"{size} story staging, {intent}, "
        "natural poses and small gestures, blank of any writing or signs"
    )


def visual_intent_from_narration(
    *,
    narration: str,
    visual_type: str,
    camera: dict[str, str],
    characters: list[dict[str, Any]],
) -> str:
    """Narration-linked staging intent (never paste narration text into prompts)."""
    n = narration.lower()
    size = camera.get("shot_size") or "medium"
    if visual_type in {"EDUCATIONAL_TEXT", "QUIZ", "TABLE", "MOTION_GRAPHIC"}:
        return _scene_action(camera=camera, visual_type=visual_type)
    names = ", ".join(c.get("name") or c["id"] for c in characters) or "story characters"
    intent = camera.get("intent") or "story moment"
    return (
        f"{size} {names} performing this lesson moment ({intent}), "
        "natural body language and clear emotion, blank of any writing or signs"
    )


def camera_for_beat(
    *,
    visual_type: str,
    narration: str,
    beat_index: int,
    prior_camera: dict[str, str] | None = None,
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
    if re.search(r"\b(asked|said|replied|whispered|mouthed|smilingly)\b", n) or re.search(
        r"[\"“].+[\"”]", narration
    ):
        return {
            "shot_size": "medium_close",
            "movement": "static",
            "angle": "eye_level",
            "intent": "dialogue — speaker talks, listener reacts, locked camera",
        }
    if re.search(
        r"\b(crawled|pushed|opened|grabbed|walked|hid|ducked|running|jumping)\b",
        n,
    ):
        return {
            "shot_size": "medium",
            "movement": "static",
            "angle": "eye_level",
            "intent": "script action with body motion, locked camera",
        }
    if beat_index == 0:
        cam = {
            "shot_size": "wide",
            "movement": "static",
            "angle": "eye_level",
            "intent": "establish place; characters settle into the scene",
        }
    else:
        cam = {
            "shot_size": "medium",
            "movement": "static",
            "angle": "eye_level",
            "intent": "story continuity with body motion, locked camera",
        }
    # Visual rhythm: vary framing, not camera-only motion
    if prior_camera and cam["shot_size"] == prior_camera.get("shot_size"):
        rotate = ["wide", "medium", "medium_close", "close"]
        try:
            idx = rotate.index(cam["shot_size"])
            cam["shot_size"] = rotate[(idx + 1) % len(rotate)]
        except ValueError:
            pass
    return cam


def style_reference_path() -> str:
    """Style still for prompt clauses only — never use as init_image.

    Default: assets/styles/grade4_2d_character_style.png (user 2D look).
    Banned old classroom/host stills are ignored even if env points at them.
    """
    import os
    from pathlib import Path

    env = (os.environ.get(STYLE_REFERENCE_ENV) or "").strip()
    candidate = env
    if not candidate:
        default = Path(__file__).resolve().parents[2].joinpath(*_DEFAULT_STYLE_REF_REL)
        candidate = str(default) if default.is_file() else ""
    if not candidate:
        return ""
    low = candidate.replace("\\", "/").lower()
    if any(name in low for name in _BANNED_STYLE_FILENAMES):
        return ""
    return candidate


def style_package_meta() -> dict[str, Any]:
    """Metadata embedded in section packages for QA / operators."""
    ref = style_reference_path()
    return {
        "image_style": IMAGE_STYLE,
        "negative_prompt": NEGATIVE,
        "video_style": VIDEO_STYLE_CLAUSE,
        "learner_text_renderer": "remotion_deterministic",
        "style_reference_image": ref or None,
        "style_reference_usage": "prompt_clause_only_never_init_image",
        "style_scene_anti_copy": STYLE_SCENE_ANTI_COPY,
    }


def _style_prefix() -> str:
    """Image prompt style head — always includes anti-copy of the style bible stills."""
    parts = [IMAGE_STYLE, STYLE_SCENE_ANTI_COPY]
    if style_reference_path():
        parts.append(STYLE_REFERENCE_CLAUSE)
    return ". ".join(parts)


def build_character_sheet_prompt(character: dict[str, Any]) -> str:
    """Portrait reference for I2I continuity — generated once per CHAR_*."""
    desc = prompt_facing_description(character.get("canonical_description") or "")
    name = character.get("name") or character["id"]
    return (
        "Single-character 2D cinematic portrait for an educational lesson, "
        "one person only, no group, no classroom, no chalkboard, no extra children. "
        f"Character reference portrait of {name}. {desc}. "
        "Front three-quarter view, clear face filling much of the frame, "
        "neutral soft background, consistent lighting, expressive eyes. "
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
    # Narration must NOT appear in the prompt — generative models paint gibberish captions.
    _ = narration  # reserved for future non-text keyword cues only
    style = _style_prefix()
    char_desc = (
        "; ".join(prompt_facing_description(c["canonical_description"]) for c in characters)
        if characters
        else ""
    )
    loc_desc = location["canonical_description"]
    framing = (
        f"{camera.get('shot_size', 'medium')} shot, {camera.get('angle', 'eye_level')} angle, "
        f"camera intent: {camera.get('intent', 'clear staging')}"
    )
    identity_lock = ""
    if characters:
        char_ids = ", ".join(c.get("id") or "" for c in characters if c.get("id"))
        identity_lock = (
            f"Character lock [{char_ids}]: exact same faces, ages, hairstyles, skin tone, "
            "and clothing as this lesson's portraits — no redesign, no extra people."
        )
    if visual_type in {"EDUCATIONAL_TEXT", "QUIZ", "TABLE", "MOTION_GRAPHIC"}:
        if characters:
            return (
                f"{style}. Location: {loc_desc}. "
                f"Presenter: {char_desc}. Framing: {framing}. "
                f"{identity_lock} "
                f"Educational staging: {visual_intent}. "
                f"{NO_TEXT_CLAUSE}"
            )
        return (
            f"{style}. Location: {loc_desc}. Framing: {framing}. "
            f"Educational diagram staging: {visual_intent}. "
            f"Simple props, clean background, no people required. {NO_TEXT_CLAUSE}"
        )
    return (
        f"{style}. Location: {loc_desc}. "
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
    character_actions: list[dict[str, str]] | None = None,
    animation_intent: str = "",
) -> str:
    """Motion-only I2V prompt — identity must come from the reference still."""
    if visual_type in {"EDUCATIONAL_TEXT", "QUIZ", "TABLE", "MOTION_GRAPHIC"}:
        return (
            "Almost still educational hold, tiny ambient motion only, "
            "locked-off or micro push, no new objects, no readable text appearing, no face morph"
        )
    names = ", ".join(c.get("name") or c["id"] for c in characters)
    shot = camera.get("shot_size") or "medium"
    action_hint = camera.get("intent") or "natural expressive gestures and clear emotion"

    action_lines: list[str] = []
    for ca in character_actions or []:
        parts = [ca.get("action") or ""]
        if ca.get("gesture"):
            parts.append(ca["gesture"])
        if ca.get("expression"):
            parts.append(f"expression: {ca['expression']}")
        line = " ".join(p for p in parts if p).strip()
        if line:
            action_lines.append(f"{ca.get('name', 'character')}: {line}")
    char_motion = "; ".join(action_lines) if action_lines else action_hint

    # Wan 2.2: first tokens win. Keep this short so motion cues are not truncated.
    return (
        f"{char_motion}. "
        f"{VIDEO_STYLE_CLAUSE}. "
        "If a character speaks, mouth and jaw move while talking; listeners nod or glance. "
        "Do not replace character motion with a camera move on a frozen body. "
        f"Preserve exact faces and clothing from the reference still. "
        f"Subjects {names} ({shot} framing). Mood: {emotional_intent}."
    )


# Backward-compatible empty defaults (tests / imports that expect module maps)
CHARACTERS: dict[str, dict[str, Any]] = {HOST_CHARACTER["id"]: dict(HOST_CHARACTER)}
LOCATIONS: dict[str, dict[str, Any]] = {CLASSROOM_LOCATION["id"]: dict(CLASSROOM_LOCATION)}
