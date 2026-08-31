"""Narration-driven animation intent planning for educational chapters.

Every beat gets explicit narrative, visual, animation, camera, and character
action intents so the render router can choose motion that communicates meaning.
"""

from __future__ import annotations

import re
from typing import Any

# Narrative roles — what the beat does in the story arc
NARRATIVE_INTENTS = frozenset(
    {
        "establish",
        "dialogue",
        "question",
        "reveal",
        "action",
        "reaction",
        "teaching",
        "comprehension",
        "vocabulary",
        "grammar",
        "transition",
        "moral",
        "atmosphere",
    }
)

# Animation backends the render router understands
ANIMATION_BACKENDS = frozenset(
    {
        "modelslab_i2v",
        "modelslab_t2v",
        "ffmpeg_parallax",
        "ffmpeg_hold",
        "pillow_overlay",
    }
)


def _narr_l(narration: str) -> str:
    return re.sub(r"\s+", " ", (narration or "")).strip().lower()


def infer_narrative_intent(
    *,
    narration: str,
    visual_type: str,
    beat_index: int,
    section_title: str,
) -> str:
    n = _narr_l(narration)
    title = section_title.lower()

    if visual_type == "QUIZ" or "?" in narration:
        if n.startswith(("answer", "because", "we can", "therefore", "this means")):
            return "comprehension"
        return "question" if "?" in narration else "comprehension"
    if "vocabulary" in title or "glossary" in title:
        return "vocabulary"
    if "grammar" in title or visual_type == "TABLE":
        return "grammar"
    if visual_type in {"EDUCATIONAL_TEXT", "MOTION_GRAPHIC", "TABLE"}:
        return "teaching"
    if beat_index == 0 and visual_type in {"STORY_ANIMATION", "CHARACTER_SCENE", "ROLEPLAY"}:
        return "establish"
    if re.search(
        r"[\"“].+[\"”]|\b(asked|said|replied|whispered|exclaimed|mouthed|read aloud|smilingly)\b",
        n,
    ):
        return "dialogue"
    if re.search(
        r"\b(opened|walked|ran|entered|left|picked|reached|turned|looked|"
        r"hide|hid|crawled|pushed|grabbed|sneaked|ducked|lifted|emerged)\b",
        n,
    ):
        return "action"
    if re.search(r"\b(surprised|afraid|curious|understood|realized|smiled|gasped|shocked)\b", n):
        return "reaction"
    if re.search(r"\b(everywhere|visible|see|show|means|therefore|discovered|found|revealed)\b", n):
        return "reveal"
    if re.search(r"\b(moral|lesson|remember|always|never forget)\b", n):
        return "moral"
    if re.search(r"\b(river|cloud|wind|sunrise|forest|mist|light|shadow|reeds|moon)\b", n) and not re.search(
        r"\b(student|child|teacher|narrator|boy|girl)\b", n
    ):
        return "atmosphere"
    return "transition"


def infer_character_actions(
    *,
    narration: str,
    characters: list[dict[str, Any]],
    narrative_intent: str,
) -> list[dict[str, str]]:
    """Per-character staging for I2V and still composition."""
    n = _narr_l(narration)
    actions: list[dict[str, str]] = []

    def add(cid: str, name: str, action: str, gesture: str = "", expression: str = "", eyes: str = "") -> None:
        actions.append(
            {
                "character_id": cid,
                "name": name,
                "action": action,
                "gesture": gesture,
                "expression": expression,
                "eye_direction": eyes,
            }
        )

    for char in characters:
        cid = str(char.get("id") or "")
        name = str(char.get("name") or cid)
        role = str(char.get("role_key") or "").lower()
        if not cid:
            continue

        if narrative_intent == "dialogue" or re.search(
            r"[\"“].+[\"”]|whispered|said|asked|mouthed|read aloud", n
        ):
            named = bool(re.search(rf"\b{re.escape(name.lower())}\b", n))
            if named or (role and role in n):
                add(
                    cid,
                    name,
                    "talking",
                    "mouth moving while speaking, natural lip motion, small talking hand gesture",
                    "expressive",
                    "toward listener",
                )
            else:
                add(cid, name, "listening", "reacts with a nod or glance", "attentive", "toward speaker")
        elif narrative_intent == "question":
            add(cid, name, "asking", "hands slightly raised, mouth moving on the question", "earnest", "toward mentor")
        elif narrative_intent == "action":
            if re.search(r"\b(crawl|crawled)\b", n):
                add(cid, name, "crawling forward", "hands and knees moving", "nervous excited", "down the tunnel")
            elif re.search(r"\b(open|door|handle|key|lock)\b", n):
                add(cid, name, "opening the door", "hand turning a key or handle", "focused", "on door")
            elif re.search(r"\b(push|tile|bent)\b", n):
                add(cid, name, "pushing the loose tile aside", "kneeling, hands on the floor", "curious", "on the tile")
            elif re.search(r"\b(walk|enter|approach|emerged)\b", n):
                add(cid, name, "walking", "mid-step body motion", "determined", "forward")
            elif re.search(r"\b(look|watch|stare|gaze|noticed)\b", n):
                add(cid, name, "looking", "head turning, eyes shifting", "curious", "off-screen target")
            elif re.search(r"\b(hide|duck|crouch|ducked)\b", n):
                add(cid, name, "hiding", "ducking behind a bookshelf", "worried", "toward the threat")
            elif re.search(r"\b(grab|picked|lifted|sneaked)\b", n):
                add(cid, name, "grabbing", "hands reaching then clutching an object", "urgent", "on object")
            else:
                add(cid, name, "performing the beat action", "full-body motion matching the story moment", "engaged", "scene focal point")
        elif narrative_intent == "reaction":
            expr = "surprised" if re.search(r"\b(surpris|shock|gasp)\b", n) else "thoughtful"
            add(cid, name, "reacting", "subtle body shift", expr, "toward event")
        elif narrative_intent == "reveal" or narrative_intent == "teaching":
            if "teacher" in role or "teacher" in name.lower() or "mentor" in role:
                add(cid, name, "teaching", "open palm gesture", "calm wise", "toward student")
            else:
                add(cid, name, "learning", "attentive posture", "curious", "toward teacher")
        elif narrative_intent == "establish":
            add(
                cid,
                name,
                "settling into the scene",
                "small body moving, blink, weight transfer",
                "calm",
                "environment",
            )
        else:
            add(cid, name, "in scene", "natural pose", "neutral warm", "camera")

    return actions


def infer_animation_intent(
    *,
    narrative_intent: str,
    visual_type: str,
    camera: dict[str, str],
    character_actions: list[dict[str, str]],
    beat_index: int,
) -> str:
    """Select motion profile — not every shot gets the same Ken Burns."""
    movement = camera.get("movement") or "slow_push"
    has_chars = bool(character_actions)

    if visual_type in {"EDUCATIONAL_TEXT", "QUIZ", "TABLE", "MOTION_GRAPHIC", "DIAGRAM"}:
        if narrative_intent == "vocabulary":
            return "edu_vocab_reveal"
        if narrative_intent in {"comprehension", "question"}:
            return "edu_comprehension"
        if narrative_intent == "grammar":
            return "edu_grammar_build"
        return "edu_card_hold"

    if narrative_intent == "atmosphere" and not has_chars:
        return "t2v_environment"

    # Story shots with a cast: Wan must animate the script action, not Ken Burns.
    if has_chars and visual_type in {
        "STORY_ANIMATION",
        "CHARACTER_SCENE",
        "ROLEPLAY",
        "AI_VIDEO",
        "IMAGE_TO_VIDEO",
    }:
        return "i2v_character_action"

    if narrative_intent in {"action", "dialogue"} and has_chars:
        return "i2v_character_action"

    if narrative_intent in {"reveal", "teaching", "moral"}:
        if movement in {"slow_orbit", "slow_dolly_in"}:
            return "i2v_idea_reveal"
        return "i2v_character_action" if has_chars else "parallax_push_in"

    if narrative_intent == "reaction":
        return "i2v_character_action" if has_chars else "parallax_close_push"

    if narrative_intent == "establish":
        if has_chars:
            return "i2v_character_action"
        return "parallax_establish" if beat_index == 0 else "i2v_environment"

    # Map camera movement to parallax variant for fallback path
    parallax_map = {
        "slow_push": "parallax_push_in",
        "slow_dolly_in": "parallax_establish",
        "slow_orbit": "parallax_orbit",
        "static": "parallax_hold",
    }
    if not has_chars:
        return parallax_map.get(movement, "parallax_pan_right")

    return "i2v_character_action"


def infer_render_backend(
    *,
    animation_intent: str,
    visual_type: str,
    has_characters: bool,
) -> str:
    if animation_intent == "t2v_environment":
        return "modelslab_t2v"
    if animation_intent.startswith("i2v_"):
        return "modelslab_i2v"
    if animation_intent.startswith("edu_"):
        return "pillow_overlay"
    if animation_intent.startswith("parallax_"):
        return "ffmpeg_parallax"
    if visual_type in {"EDUCATIONAL_TEXT", "QUIZ", "TABLE", "MOTION_GRAPHIC"}:
        return "pillow_overlay"
    return "modelslab_i2v" if has_characters else "ffmpeg_parallax"


def infer_emphasis_target(
    *,
    narration: str,
    narrative_intent: str,
    overlay_spec: dict[str, Any] | None,
) -> str:
    if overlay_spec:
        kind = overlay_spec.get("kind") or ""
        if kind == "vocabulary":
            return str(overlay_spec.get("word") or "keyword")
        if kind == "comprehension":
            return str(overlay_spec.get("question") or overlay_spec.get("answer") or "question")[:60]
        if kind == "grammar":
            return str(overlay_spec.get("highlight") or "grammar rule")[:60]
    n = _narr_l(narration)
    if narrative_intent == "reveal":
        for kw in ("oxygen", "god", "generosity", "glory", "meditation", "help"):
            if kw in n:
                return kw
    if narrative_intent == "dialogue":
        m = re.search(r"\b(said|asked|replied)\b", n)
        return "speaker" if m else "dialogue"
    return "scene"


def build_animation_layers(
    *,
    narrative_intent: str,
    visual_type: str,
    camera: dict[str, str],
) -> dict[str, str]:
    """Multi-layer animation hierarchy for prompt + fallback motion."""
    layers: dict[str, str] = {
        "background": "subtle ambient movement only",
        "midground": "environmental detail stable",
        "character": "natural gesture matching narration",
        "foreground": "minimal particles or light shimmer",
        "camera": camera.get("movement") or "slow_push",
        "text": "none in generative frame",
    }
    if visual_type in {"EDUCATIONAL_TEXT", "QUIZ", "TABLE", "MOTION_GRAPHIC"}:
        layers["character"] = "presenter micro-gesture or absent"
        layers["text"] = "deterministic overlay — not in AI frame"
        layers["foreground"] = "clean card surface"
    elif narrative_intent == "atmosphere":
        layers["background"] = "primary motion — clouds, water, leaves"
        layers["character"] = "none"
        layers["midground"] = "depth parallax drift"
    elif narrative_intent == "action":
        layers["character"] = "primary motion — body action"
        layers["camera"] = "tracking or push-in on action"
    elif narrative_intent == "reaction":
        layers["character"] = "facial expression shift"
        layers["camera"] = "slow push toward face"
    return layers


def infer_emotional_tone(*, narrative_intent: str, narration: str) -> str:
    n = _narr_l(narration)
    if narrative_intent == "reaction" and re.search(r"\b(fear|afraid|worried|hide)\b", n):
        return "tense, cautious"
    if narrative_intent in {"reveal", "moral", "teaching"}:
        return "calm, wise, warm"
    if narrative_intent == "question":
        return "curious, earnest"
    if narrative_intent == "dialogue":
        return "conversational, engaged"
    if narrative_intent == "establish":
        return "peaceful, inviting"
    return "encouraging, clear"


def _wrap_to_max(text: str, max_chars: int) -> list[str]:
    """Hard-wrap on words. Never slice-drop the tail of a clause."""
    words = (text or "").split()
    if not words:
        return []
    out: list[str] = []
    cur: list[str] = []
    for w in words:
        trial = " ".join(cur + [w])
        if cur and len(trial) > max_chars:
            out.append(" ".join(cur))
            cur = [w]
        else:
            cur.append(w)
    if cur:
        out.append(" ".join(cur))
    return out


def decompose_story_beats(raw_beats: list[str], *, max_chars: int = 72) -> list[str]:
    """Split long story narration into visual beats. Never drop words."""
    out: list[str] = []
    for beat in raw_beats:
        beat = beat.strip()
        if not beat:
            continue
        if len(beat) <= max_chars:
            out.append(beat)
            continue
        # Sentence splits first
        parts: list[str] = []
        for chunk in re.split(r"(?<=[.!?])\s+", beat):
            if chunk.strip():
                parts.append(chunk.strip())
        if len(parts) <= 1:
            parts = [
                p.strip()
                for p in re.split(
                    r",\s+(?=(?:and\s+)?(?:he|she|they|the|then|suddenly)\b)",
                    beat,
                    flags=re.I,
                )
                if p.strip()
            ] or [beat]
        buf = ""
        for part in parts:
            trial = f"{buf} {part}".strip() if buf else part
            if len(trial) <= max_chars:
                buf = trial
            else:
                if buf:
                    out.append(buf)
                if len(part) <= max_chars:
                    buf = part
                else:
                    wrapped = _wrap_to_max(part, max_chars)
                    out.extend(wrapped[:-1])
                    buf = wrapped[-1] if wrapped else ""
        if buf:
            out.append(buf)
    return out or raw_beats


def plan_beat_intents(
    *,
    narration: str,
    visual_type: str,
    beat_index: int,
    section_title: str,
    camera: dict[str, str],
    visual_intent: str,
    characters: list[dict[str, Any]],
    overlay_spec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Full intent bundle for one narration beat."""
    narrative_intent = infer_narrative_intent(
        narration=narration,
        visual_type=visual_type,
        beat_index=beat_index,
        section_title=section_title,
    )
    character_action = infer_character_actions(
        narration=narration,
        characters=characters,
        narrative_intent=narrative_intent,
    )
    animation_intent = infer_animation_intent(
        narrative_intent=narrative_intent,
        visual_type=visual_type,
        camera=camera,
        character_actions=character_action,
        beat_index=beat_index,
    )
    render_backend = infer_render_backend(
        animation_intent=animation_intent,
        visual_type=visual_type,
        has_characters=bool(character_action),
    )
    return {
        "narrative_intent": narrative_intent,
        "visual_intent": visual_intent,
        "animation_intent": animation_intent,
        "camera_intent": camera.get("intent") or "clear staging",
        "character_action": character_action,
        "emphasis_target": infer_emphasis_target(
            narration=narration,
            narrative_intent=narrative_intent,
            overlay_spec=overlay_spec,
        ),
        "emotional_tone": infer_emotional_tone(
            narrative_intent=narrative_intent, narration=narration
        ),
        "animation_layers": build_animation_layers(
            narrative_intent=narrative_intent,
            visual_type=visual_type,
            camera=camera,
        ),
        "render_backend": render_backend,
    }


def score_visual_quality(
    *,
    shot: dict[str, Any],
    rendered_op: str | None = None,
) -> dict[str, Any]:
    """Heuristic visual-quality score for QA regeneration flags."""
    gen = shot.get("generation") or {}
    intents = shot.get("intents") or {}
    animation_intent = intents.get("animation_intent") or gen.get("animation_intent") or ""
    narrative = intents.get("narrative_intent") or ""
    op = rendered_op or gen.get("video_operation") or ""

    scores = {
        "narrative_relevance": 0.85 if narrative else 0.5,
        "motion_quality": 0.9 if op == "image_to_video" else 0.55 if "parallax" in str(op) else 0.4,
        "composition": 0.8 if shot.get("camera") else 0.6,
        "character_consistency": 0.85 if shot.get("characters") else 0.7,
        "originality": 0.75 if animation_intent and "parallax_push" not in animation_intent else 0.5,
    }
    if op in {"ken_burns", "hold_still"} and animation_intent.startswith("i2v"):
        scores["motion_quality"] = 0.35
    total = round(sum(scores.values()) / len(scores), 3)
    weak = total < 0.65 or scores["motion_quality"] < 0.45
    return {
        "score": total,
        "dimensions": scores,
        "weak_shot": weak,
        "regenerate_recommended": weak and animation_intent.startswith("i2v"),
    }
