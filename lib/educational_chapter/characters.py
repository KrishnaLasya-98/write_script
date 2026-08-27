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
    "polished 2D cinematic character animation for a Grade-4 educational film, "
    "same design language as the lesson style still: large expressive eyes, "
    "smooth rounded faces, clean linework, painted environments, "
    "warm directional window light with soft haze, Indian school children, "
    "consistent proportions, faces, hairstyles, clothing, age and identity, "
    "light-blue school shirt, grey shorts or pleated skirt, white socks, black shoes, "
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
    "no chalkboard reading LOCKED CAST, no forced boy-and-girl pair unless "
    "this lesson's story names both, no worksheet or labeled cards, "
    "no duplicate side-by-side portrait pose — "
    "stage only this lesson's location, story cast, and action."
)

NEGATIVE = (
    "blurry, distorted faces, extra fingers, text, letters, words, typography, "
    "caption, subtitle, speech bubble, signboard, watermark, logo, handwriting, "
    "readable writing, OCR text, lower-third banner, white caption box, "
    "worksheet held to camera, name card, labeled diagram prop, "
    "LOCKED CAST chalkboard, cave classroom copied from style still, "
    "horror, gore, adult content, inconsistent clothing, morphing identity, "
    "age change, different face, different hairstyle, photoreal live-action, "
    "stiff mannequin pose, dead eyes, empty expression, frozen statue characters, "
    "reused character from another chapter, "
    "devotee with mustache, devotee with beard, child with facial hair, "
    "teen with mustache, adult devotee, 20-year-old devotee"
)

NO_TEXT_CLAUSE = (
    "Silent picture only: zero text, zero letters, zero numbers, zero captions "
    "painted into the image — titles, questions, answers, vocabulary, grammar, "
    "labels, subtitles and CC are added later by Remotion, never by the image model."
)

VIDEO_STYLE_CLAUSE = (
    "polished 2D cinematic animation like a children's lesson clip: "
    "characters acting the story beat with body motion, facial acting, and "
    "object interaction first, then light/dust/cloth atmosphere, camera almost "
    "locked — never a still photograph with only a camera move"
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
    "name": "Friendly teacher host",
    "canonical_description": (
        "LOCKED CAST — Teacher: Indian woman primary-school teacher about 30 years old, "
        "same 2D cinematic animation language as this lesson's children, neat black hair, "
        "large warm brown eyes, medium brown skin, simple teal kurta, calm friendly face, "
        "always the same person — created only for this lesson, never reused from another chapter"
    ),
}

CLASSROOM_LOCATION = {
    "id": "LOC_CLASSROOM",
    "name": "Classroom",
    "canonical_description": (
        "bright Grade-4 classroom with chalkboard, wooden desks, and educational posters, "
        "warm daylight from a window, painted 2D environment, no readable signs or letters"
    ),
}


def _slug(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", name.strip().upper()).strip("_")
    return s[:40] or "UNKNOWN"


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


def _child_lock_description(name: str, gender: str) -> str:
    hair = "black hair in two braids" if gender == "girl" else "short neat black hair"
    outfit = (
        "school uniform light-blue shirt and grey skirt"
        if gender == "girl"
        else "school uniform light-blue shirt and grey shorts"
    )
    return (
        f"LOCKED CAST — {name}: Indian Grade-4 {gender} named {name}, about 9 years old, {hair}, "
        f"warm brown eyes, {outfit}, white socks and black shoes, medium brown skin — "
        "same 2D animation face and clothes every shot, created only for this lesson"
    )


def _guess_gender(name: str, text: str) -> str:
    n = name.lower()
    window = re.findall(rf".{{0,40}}\b{re.escape(name)}\b.{{0,80}}", text, flags=re.I)
    blob = " ".join(window).lower()
    if re.search(r"\b(she|her|hers|girl)\b", blob):
        return "girl"
    if re.search(r"\b(he|him|his|boy)\b", blob):
        return "boy"
    if n.endswith("a") and n not in {"ravi", "arjun", "ram", "krishna"}:
        return "girl"
    return "boy"


def _detect_roles(text: str) -> list[dict[str, str]]:
    """Cast for THIS lesson's story text — no hardcoded previous-chapter names."""
    t = text.lower()
    roles: list[dict[str, str]] = []

    def add(role_key: str, name: str, description: str) -> None:
        if any(r["role_key"] == role_key or r["name"].lower() == name.lower() for r in roles):
            return
        roles.append({"role_key": role_key, "name": name, "description": description})

    # Role *types* only when this PDF uses those words
    if re.search(r"\b(monk|swami|swamiji)\b", t):
        add(
            "swami",
            "Swami",
            "LOCKED CAST — Swami: wise Indian monk about 50 to 55 years old, bald crown with a thin "
            "ring of short grey-white hair on the sides, full neatly trimmed white beard on the chin "
            "and cheeks with a smooth clean-shaven upper lip, warm kind eyes, small red tilak on "
            "forehead, one small gold hoop earring in left ear, bright saffron-orange robe draped "
            "over left shoulder, calm gentle smile, medium-dark brown skin — never a child, never "
            "teen, never different robe color",
        )
    if re.search(r"\bdevotee\b", t):
        add(
            "devotee",
            "Devotee",
            "LOCKED CAST — Devotee: Indian schoolboy about 12 to 13 years old, short neat black hair "
            "with a straight hairline, smooth youthful bare face, clean-shaven child cheeks and upper "
            "lip, earnest dark brown eyes, small red tilak on forehead, simple plain white short-sleeve "
            "kurta, lean child build, medium brown skin — child character only, same young face every shot",
        )

    # Unnamed story roles (this lesson only — e.g. "a teacher asked a boy")
    if re.search(r"\bteacher\b", t):
        add(
            "teacher",
            "Teacher",
            "LOCKED CAST — Teacher: Indian woman primary-school teacher about 30 years old, "
            "same 2D cinematic animation language as this lesson's children, neat black hair, "
            "large warm brown eyes, medium brown skin, simple teal kurta, calm friendly face, "
            "created only for this lesson, same person every shot",
        )
    if re.search(r"\bboy\b", t) and not any(r["role_key"] == "devotee" for r in roles):
        add(
            "boy",
            "Boy",
            "LOCKED CAST — Boy: Indian Grade-4 boy from this story, about 9 years old, "
            "short neat black hair, large warm brown eyes, medium brown skin, "
            "school uniform light-blue shirt and grey shorts, white socks and black shoes, "
            "same 2D animation face and clothes every shot, created only for this lesson",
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
        add(name.lower(), name, _child_lock_description(name, gender))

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
        if any(kw in narr_l for kw in ("swami", "devotee", "monk", "generosity", "help")):
            chosen = [c for c in story_ids if c in chars][:2]
            if chosen:
                return chosen
        if "ROLEPLAY" in strategies or "STORY_ANIMATION" in strategies:
            return story_ids[:2] if story_ids else []
        return []  # pure diagram / card — no teacher in frame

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
    sticky_location_id: str | None = None,
) -> str:
    locs = cast["locations"]
    narr_l = narration.lower()
    title = section_title.lower()

    if visual_type in {"EDUCATIONAL_TEXT", "QUIZ", "TABLE", "MOTION_GRAPHIC"}:
        if sticky_location_id and sticky_location_id in locs:
            # Stay in classroom for edu sections unless narration names a story place
            if not re.search(r"\b(ganges|hermitage|forest|playground)\b", narr_l):
                return sticky_location_id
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
        return sticky_location_id or cast["default_story_location_id"]
    return cast["classroom_id"]


def _scene_action(*, camera: dict[str, str], visual_type: str) -> str:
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
    if re.search(r"\b(where is god|where is the god)\b", n):
        return f"{size} devotee respectfully asking the monk a sincere question, attentive posture"
    if re.search(r"\b(oxygen|breath|breathe)\b", n):
        if "show" in n or "visible" in n or "see" in n:
            return (
                f"{size} educational visualization of invisible oxygen in the air around people, "
                "soft glowing particles, no text labels"
            )
        return f"{size} monk gesturing toward devotee as if explaining breath and life, calm teaching moment"
    if re.search(r"\b(meditation|radiance|god)\b", n):
        return f"{size} peaceful spiritual atmosphere, gentle light suggesting divine radiance, serene mood"
    if re.search(r"\b(generosity|help|extend our hand|food|water)\b", n):
        return f"{size} act of kindness — offering food or water, helping someone in need, warm compassionate gesture"
    if re.search(r"\b(hermitage|ganges|banks|monk|swami|devotee)\b", n):
        names = ", ".join(c.get("name") or c["id"] for c in characters) or "story characters"
        return f"{size} {names} at the riverside hermitage, {camera.get('intent', 'story moment')}"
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
        r"\b(crawled|pushed|opened|grabbed|walked|hid|ducked|planning|hard work)\b",
        n,
    ):
        return {
            "shot_size": "medium",
            "movement": "static",
            "angle": "eye_level",
            "intent": "script action with body motion, locked camera",
        }
    if re.search(r"\b(everywhere|oxygen|meditation|generosity|glory)\b", n):
        return {
            "shot_size": "medium",
            "movement": "slow_orbit",
            "angle": "slight_high",
            "intent": "idea reveal — calm thoughtful motion",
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
    desc = character["canonical_description"]
    name = character.get("name") or character["id"]
    role = str(character.get("role_key") or "").lower()
    age_lock = ""
    if role == "devotee":
        age_lock = (
            "Preteen schoolboy portrait only: smooth bare youthful face, "
            "no facial hair of any kind on lips or chin, child proportions. "
        )
    elif role == "swami":
        age_lock = (
            "Middle-aged monk portrait: white chin-and-cheek beard with smooth upper lip, "
            "about fifty years old. "
        )
    return (
        f"{_style_prefix()}. Character reference sheet portrait of {name}. "
        f"{age_lock}{desc}. "
        "Front three-quarter view, clear face filling much of the frame, neutral soft background, "
        "consistent lighting, single character only, expressive eyes, warm storybook finish. "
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
    char_desc = "; ".join(c["canonical_description"] for c in characters) if characters else ""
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
            "and clothing as the lesson character bible and reference sheet — "
            "no redesign, no outfit change, no age shift; preserve identity across the chapter."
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

    anti = f" {STYLE_SCENE_ANTI_COPY}"
    style_ref = f" {STYLE_REFERENCE_CLAUSE}" if style_reference_path() else ""

    # Wan 2.2: first tokens win. Character script-action first; camera last.
    return (
        f"{char_motion}. "
        f"{VIDEO_STYLE_CLAUSE} "
        "Priority: script action, then face and body motion, then object interaction, "
        "then light/cloth/dust, then camera. Locked camera unless the action needs a follow. "
        "If a character speaks, mouth and jaw move while talking; listeners nod or glance. "
        f"Subjects {names} ({shot} framing). Mood: {emotional_intent}. "
        "Do not replace character motion with a camera move on a frozen body. "
        "Preserve exact faces, clothing, and identity from the reference still frame, "
        "no new characters, no wardrobe change, no text, no morphing, no jump cuts, "
        "visible purposeful action every second."
        f"{anti}{style_ref}"
    )


# Backward-compatible empty defaults (tests / imports that expect module maps)
CHARACTERS: dict[str, dict[str, Any]] = {HOST_CHARACTER["id"]: dict(HOST_CHARACTER)}
LOCATIONS: dict[str, dict[str, Any]] = {CLASSROOM_LOCATION["id"]: dict(CLASSROOM_LOCATION)}
