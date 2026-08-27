"""Subject-aware, narration-timed educational animation plans (Step 6).

Builds deterministic Remotion overlay/event plans from section subject,
visual type, overlay specs, and Step 4 word timings. Does not call providers,
change TTS, Prompt QA, or Asset QA.

HARD RULE — learner-facing text:
  All learner-facing text (titles, subtitles, educational overlays, equations,
  questions, answers, labels, captions/CC) MUST be rendered by Remotion,
  HyperFrames, or another deterministic compositor. Generative image/video
  models must NEVER be trusted to paint educational text into pixels.
"""

from __future__ import annotations

import re
from typing import Any

# Binding contract for Step 6+ educational compositors.
LEARNER_TEXT_RENDERER = "remotion_deterministic"
LEARNER_TEXT_POLICY = (
    "All learner-facing text must be rendered by Remotion/Hyperframes or another "
    "deterministic renderer; generative image/video models must never be trusted "
    "to render educational text, titles, subtitles, equations, questions, answers, "
    "labels, or captions."
)

# Domains — dynamic classification, not fixed shot counts
DOMAIN_STORY = "story_english"
DOMAIN_GRAMMAR = "grammar"
DOMAIN_VOCAB = "vocabulary"
DOMAIN_MATH = "mathematics"
DOMAIN_SCIENCE = "science_evs"
DOMAIN_SOCIAL = "social_science"
DOMAIN_GK = "gk"
DOMAIN_GENERAL = "general"

# Map animation modes → existing Remotion cut/overlay types in SCENE_TYPES.md.
# SubjectEduLayer only sequences these; it does not invent parallel text systems.
MODE_TO_SCENE_TYPES: dict[str, dict[str, str]] = {
    "story_motion": {"cut": "anime_scene", "overlay": "section_title"},
    "vocab_reveal": {"cut": "stat_card", "overlay": "callout"},
    "grammar_build": {"cut": "callout", "overlay": "section_title"},
    "math_steps": {"cut": "progress_bar", "overlay": "callout"},
    "process_diagram": {"cut": "progress_bar", "overlay": "callout"},
    "map_timeline": {"cut": "callout", "overlay": "stat_reveal"},
    "gk_flow": {"cut": "callout", "overlay": "section_title"},
    "edu_card": {"cut": "text_card", "overlay": "section_title"},
}

EVENT_TYPES = frozenset(
    {
        "reveal_overlay",
        "emphasize",
        "pulse",
        "keyword_pop",
        "highlight_word",
        "arrow_show",
        "diagram_step",
        "answer_reveal",
        "sentence_transform",
        "thinking_pause",
        "choice_reveal",
        "fraction_split",
        "number_line_tick",
        "map_pin",
        "timeline_tick",
        "dialogue_cut",
        "reaction",
        "object_interact",
    }
)


def classify_domain(
    *,
    subject: str = "",
    section_title: str = "",
    visual_type: str = "",
    overlay_kind: str = "",
) -> str:
    """Infer instructional domain from subject + section + overlay — not hard-coded lessons."""
    subj = (subject or "").lower()
    title = (section_title or "").lower()
    vt = (visual_type or "").upper()
    kind = (overlay_kind or "").lower()

    if kind in {"vocabulary", "vocab_reveal"} or "vocabular" in title or "glossary" in title or "pronunciation" in title:
        return DOMAIN_VOCAB
    if kind in {"grammar", "grammar_build"} or "grammar" in title:
        return DOMAIN_GRAMMAR

    # GK by subject / quiz shape (before science — subject "GK" is short).
    gk_subject = (
        subj in {"gk", "g.k.", "g.k"}
        or subj.startswith("gk ")
        or "general knowledge" in subj
    )
    gk_title = any(k in title for k in ("mcq", "quiz", "true/false", "true or false", "rapid fire", "general knowledge"))
    if kind.startswith("gk_") or kind in {"comprehension", "quiz"} or "gk" in title or gk_subject or (vt == "QUIZ" and (gk_subject or gk_title)):
        if "math" in title or "mathematics" in subj:
            return DOMAIN_MATH
        if any(k in title for k in ("map", "history", "civics", "geography", "timeline")):
            return DOMAIN_SOCIAL
        if any(k in title for k in ("science", "evs", "experiment", "plant", "animal")) and "social" not in subj:
            return DOMAIN_SCIENCE
        if "comprehend" in title or kind == "comprehension":
            # Story comprehension stays English, not GK
            if "story" in title or "read" in title or "english" in subj:
                return DOMAIN_STORY
            return DOMAIN_GK
        return DOMAIN_GK

    if kind in {"math", "math_steps", "equation"} or "math" in subj or "mathematics" in subj or "fraction" in title or "geometry" in title or "number line" in title:
        return DOMAIN_MATH
    # Social Science before EVS/science — "social science" contains "science".
    if (
        kind in {"map", "timeline", "social", "map_highlight"}
        or "social" in subj
        or "history" in subj
        or "geography" in subj
        or "civics" in subj
        or "history" in title
        or "geography" in title
        or "civics" in title
        or "timeline" in title
        or "map" in title
    ):
        return DOMAIN_SOCIAL
    if (
        kind in {"process", "science", "diagram", "process_diagram"}
        or "evs" in subj
        or ("science" in subj and "social" not in subj)
        or "experiment" in title
        or "process" in title
    ):
        return DOMAIN_SCIENCE
    if vt in {"STORY_ANIMATION", "CHARACTER_SCENE", "ROLEPLAY"} or "story" in title or "english" in subj:
        return DOMAIN_STORY
    if vt in {"QUIZ", "TABLE", "EDUCATIONAL_TEXT", "MOTION_GRAPHIC", "DIAGRAM"}:
        if "grammar" in title:
            return DOMAIN_GRAMMAR
        if "vocab" in title:
            return DOMAIN_VOCAB
        if vt == "QUIZ":
            return DOMAIN_GK
    return DOMAIN_GENERAL


def _words_for_shot(
    words: list[dict[str, Any]],
    shot_id: str,
    shot_start: float,
) -> list[dict[str, Any]]:
    local = [w for w in words if str(w.get("shot_id") or "") == shot_id]
    if local:
        return local
    # Section-absolute words overlapping this shot window
    end = shot_start + 600
    return [
        w
        for w in words
        if float(w.get("start") or 0) >= shot_start - 0.02
        and float(w.get("start") or 0) < end
    ]


def _local_at(word: dict[str, Any], shot_start: float) -> float:
    return max(0.0, float(word.get("start") or 0) - shot_start)


def _keyword_candidates(narration: str, max_n: int = 4) -> list[str]:
    stop = {
        "the", "a", "an", "and", "or", "to", "of", "in", "on", "for", "is", "are",
        "was", "were", "be", "with", "that", "this", "it", "as", "at", "by", "from",
        "they", "he", "she", "we", "you", "i", "his", "her", "their", "into", "under",
    }
    out: list[str] = []
    for tok in re.findall(r"[A-Za-z][A-Za-z\-']{2,}", narration or ""):
        low = tok.lower()
        if low in stop:
            continue
        if tok[0].isupper() or len(tok) >= 5:
            if tok not in out:
                out.append(tok)
        if len(out) >= max_n:
            break
    return out


def _infer_story_beat(
    *,
    narration: str,
    visual_type: str,
    beat_index: int,
    narrative_intent: str = "",
) -> str:
    n = (narration or "").lower()
    intent = (narrative_intent or "").lower()
    if intent in {"establish", "dialogue", "action", "reaction", "reveal", "moral"}:
        if intent == "dialogue":
            # Alternate A/B for continuity without forcing shot count
            return "dialogue_a" if beat_index % 2 == 0 else "dialogue_b"
        return intent
    if beat_index == 0 or "found" in n or "looked" in n:
        return "establish"
    if re.search(r"\b(said|asked|replied|whispered|exclaimed)\b", n):
        return "dialogue_a" if beat_index % 2 == 0 else "dialogue_b"
    if re.search(r"\b(crawled|opened|ran|walked|picked|turned|hid|entered)\b", n):
        return "action"
    if re.search(r"\b(surprised|afraid|curious|smiled|gasped|understood)\b", n):
        return "reaction"
    if visual_type in {"STORY_ANIMATION", "CHARACTER_SCENE", "ROLEPLAY"}:
        return "action" if beat_index > 0 else "establish"
    return "teaching"


def _camera_for_story(beat: str, animation_intent: str = "") -> str:
    intent = (animation_intent or "").lower()
    if "orbit" in intent:
        return "pan-right"
    if "push" in intent or "dolly" in intent:
        return "zoom-in"
    if "drift" in intent or "parallax" in intent:
        return "parallax"
    mapping = {
        "establish": "ken-burns",
        "dialogue_a": "zoom-in",
        "dialogue_b": "pan-left",
        "action": "parallax",
        "reaction": "zoom-in",
        "reveal": "zoom-out",
        "moral": "ken-burns",
        "teaching": "static",
    }
    return mapping.get(beat, "parallax")


def _timed_keyword_events(
    words: list[dict[str, Any]],
    shot_start: float,
    keywords: list[str],
) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    lower_kw = {k.lower(): k for k in keywords}
    used: set[str] = set()
    for w in words:
        token = str(w.get("word") or "").strip(".,!?;:\"'")
        key = token.lower()
        if key not in lower_kw or key in used:
            continue
        used.add(key)
        events.append(
            {
                "atSeconds": round(_local_at(w, shot_start), 3),
                "type": "keyword_pop",
                "payload": {"word": lower_kw[key]},
            }
        )
        events.append(
            {
                "atSeconds": round(_local_at(w, shot_start), 3),
                "type": "highlight_word",
                "payload": {"word": lower_kw[key]},
            }
        )
    return events


def enrich_overlay_for_domain(
    overlay: dict[str, Any] | None,
    *,
    domain: str,
    narration: str,
    section_title: str,
    beat_index: int,
) -> dict[str, Any]:
    """Deterministic educational text enrichment (not CC)."""
    spec = dict(overlay or {})
    narr = (narration or "").strip()

    if domain == DOMAIN_VOCAB:
        word = str(spec.get("word") or "").strip()
        if not word:
            m = re.match(r"^([A-Za-z][A-Za-z\s\-]{0,24})\s*[:\-]\s*(.+)$", narr)
            if m:
                word, definition = m.group(1).strip().upper(), m.group(2).strip()
                spec["definition"] = spec.get("definition") or definition[:160]
            else:
                word = (narr.split()[0] if narr.split() else f"WORD{beat_index}").upper()
        spec["kind"] = "vocab_reveal"
        spec["word"] = word
        if not spec.get("pronunciation"):
            # Simple syllable hint — deterministic, not TTS
            bare = re.sub(r"[^A-Za-z]", "", word)
            chunks = re.findall(r"[^aeiouy]*[aeiouy]+[^aeiouy]*", bare.lower()) or [bare.lower()]
            spec["pronunciation"] = "-".join(chunks[:4])
        if not spec.get("example") and "example" in narr.lower():
            spec["example"] = narr.split("example", 1)[-1].strip(" :.-")[:120]
        if not spec.get("definition"):
            spec["definition"] = narr[:160]
        spec["phases"] = ["word", "pronunciation", "meaning", "context", "example"]
        return spec

    if domain == DOMAIN_GRAMMAR:
        spec["kind"] = "grammar_build"
        tokens = [t for t in re.findall(r"[A-Za-z']+|[=+\-→>]|\d+", narr) if t]
        if not tokens:
            tokens = narr.split()[:8]
        spec["tokens"] = tokens[:12]
        spec["rule"] = spec.get("rule") or clean_heading(section_title) or "Grammar"
        examples = list(spec.get("examples") or [])
        if not examples:
            examples = [narr[:90]]
        spec["examples"] = examples[:4]
        spec["transform"] = {
            "from": examples[0] if examples else "",
            "to": examples[1] if len(examples) > 1 else "",
        }
        return spec

    if domain == DOMAIN_MATH:
        spec["kind"] = "math_steps"
        # Extract simple equation-like chunks
        eqs = re.findall(r"[0-9½⅓⅔¼¾/\.\s\+\-\×x÷=]+", narr)
        eqs = [e.strip() for e in eqs if any(c.isdigit() for c in e)]
        steps = list(spec.get("steps") or [])
        if not steps:
            if eqs:
                steps = [{"label": f"Step {i+1}", "expression": e[:40]} for i, e in enumerate(eqs[:5])]
            else:
                parts = [p.strip() for p in re.split(r"[.;]", narr) if p.strip()]
                steps = [{"label": f"Step {i+1}", "expression": p[:48]} for i, p in enumerate(parts[:5])]
        spec["steps"] = steps
        spec["title"] = spec.get("title") or clean_heading(section_title) or "Solve"
        if "/" in narr or "fraction" in narr.lower():
            spec["visual"] = "fraction"
        elif "line" in narr.lower() or "number line" in narr.lower():
            spec["visual"] = "number_line"
        else:
            spec["visual"] = "equation"
        return spec

    if domain == DOMAIN_SCIENCE:
        spec["kind"] = "process_diagram"
        parts = [p.strip() for p in re.split(r"(?:→|->|\band then\b|\bthen\b|[;•])", narr, flags=re.I) if p.strip()]
        if len(parts) < 2:
            parts = [p.strip() for p in re.split(r"[.]", narr) if p.strip()][:4]
        spec["steps"] = [
            {"id": f"s{i+1}", "label": p[:60]} for i, p in enumerate(parts[:6])
        ] or [{"id": "s1", "label": narr[:60] or "Observe"}]
        spec["title"] = spec.get("title") or clean_heading(section_title) or "Process"
        return spec

    if domain == DOMAIN_SOCIAL:
        if "timeline" in section_title.lower() or "history" in section_title.lower():
            spec["kind"] = "timeline"
            years = re.findall(r"\b(?:1\d{3}|20\d{2}|BCE|CE|AD)\b", narr)
            events = [p.strip() for p in re.split(r"[.;]", narr) if p.strip()][:5]
            spec["items"] = [
                {"label": years[i] if i < len(years) else f"Event {i+1}", "text": events[i][:70]}
                for i in range(len(events))
            ] or [{"label": "Then", "text": narr[:70]}]
        else:
            spec["kind"] = "map_highlight"
            spec["place"] = spec.get("place") or (
                re.search(r"\b([A-Z][a-z]+(?:\s[A-Z][a-z]+)?)\b", narr).group(1)
                if re.search(r"\b([A-Z][a-z]+(?:\s[A-Z][a-z]+)?)\b", narr)
                else clean_heading(section_title)
            )
            spec["route"] = list(spec.get("route") or [])[:4]
            spec["fact"] = narr[:140]
        return spec

    if domain == DOMAIN_GK:
        return _gk_overlay(spec, narr, section_title)

    if domain == DOMAIN_STORY and (spec.get("kind") in {"comprehension", "quiz"} or "?" in narr):
        # Story Q&A still uses comprehension flow, not GK card spam
        if "?" in narr:
            spec["kind"] = "comprehension"
            spec["phase"] = "question"
            spec["question"] = narr
        return spec

    if not spec.get("kind"):
        spec["kind"] = "lesson_card"
        spec["heading"] = spec.get("heading") or clean_heading(section_title)
        spec["body"] = spec.get("body") or narr[:120]
    return spec


def _gk_overlay(spec: dict[str, Any], narr: str, section_title: str) -> dict[str, Any]:
    low = narr.lower()
    title = section_title.lower()
    if "match" in title or "match the following" in low:
        spec["kind"] = "gk_match"
        left = re.findall(r"(?:^|\n)\s*[A-D1-4][).]\s*([^\n]+)", narr)
        right = re.findall(r"(?:^|\n)\s*[iIvVxX1-4]+[).]\s*([^\n]+)", narr)
        spec["left"] = left[:4] or [narr[:40]]
        spec["right"] = right[:4] or ["…"]
    elif "fill" in title or "____" in narr or "blank" in title:
        spec["kind"] = "gk_fill"
        spec["prompt"] = narr.replace("____", "______")[:160]
        m = re.search(r"answer[:\s]+(.+)$", narr, re.I)
        spec["answer"] = (m.group(1).strip() if m else "")[:80]
    elif "true" in title and "false" in title or low.startswith(("true or false", "t/f")):
        spec["kind"] = "gk_true_false"
        spec["statement"] = re.sub(r"^(true or false[:\s]*)", "", narr, flags=re.I)[:160]
        spec["answer"] = "True" if " true" in f" {low}" and "false" not in low.split("true", 1)[-1][:20] else ""
    elif re.search(r"\b[A-D][).]", narr) or "mcq" in title or "choose" in title:
        spec["kind"] = "gk_mcq"
        spec["question"] = narr.split("\n")[0][:160]
        opts = re.findall(r"[A-D][).]\s*([^\n]+)", narr)
        spec["choices"] = opts[:4] or ["A", "B", "C", "D"]
        am = re.search(r"answer[:\s]+([A-D])", narr, re.I)
        spec["answer"] = (am.group(1).upper() if am else "")
        spec["explanation"] = ""
    elif "identify" in title or "picture" in title:
        spec["kind"] = "gk_identify"
        spec["clue"] = narr[:120]
        spec["answer"] = ""
    else:
        spec["kind"] = "gk_rapid"
        spec["question"] = narr[:140]
        spec["answer"] = ""
        spec["explanation"] = ""
    spec["flow"] = ["question", "clue", "think", "answer", "explain"]
    return spec


def clean_heading(section_title: str) -> str:
    t = re.sub(r"\s+", " ", section_title or "").strip()
    if ":" in t:
        return t.split(":", 1)[0].strip()
    return t[:48] or "Lesson"


def build_shot_animation_plan(
    *,
    subject: str,
    section_title: str,
    shot: dict[str, Any],
    overlay: dict[str, Any] | None,
    narration: str,
    words: list[dict[str, Any]],
    shot_start: float,
    duration: float,
    beat_index: int = 0,
) -> dict[str, Any]:
    """Build one shot's Remotion animation plan from audio-led timings."""
    visual_type = str(shot.get("visual_type") or "")
    overlay = overlay or {}
    domain = classify_domain(
        subject=subject,
        section_title=section_title,
        visual_type=visual_type,
        overlay_kind=str(overlay.get("kind") or ""),
    )
    gen = shot.get("generation") if isinstance(shot.get("generation"), dict) else {}
    narrative_intent = str(
        shot.get("narrative_intent")
        or gen.get("narrative_intent")
        or ""
    )
    story_beat = _infer_story_beat(
        narration=narration,
        visual_type=visual_type,
        beat_index=beat_index,
        narrative_intent=narrative_intent,
    )
    enriched = enrich_overlay_for_domain(
        overlay,
        domain=domain,
        narration=narration,
        section_title=section_title,
        beat_index=beat_index,
    )
    mode = {
        DOMAIN_STORY: "story_motion",
        DOMAIN_GRAMMAR: "grammar_build",
        DOMAIN_VOCAB: "vocab_reveal",
        DOMAIN_MATH: "math_steps",
        DOMAIN_SCIENCE: "process_diagram",
        DOMAIN_SOCIAL: "map_timeline",
        DOMAIN_GK: "gk_flow",
        DOMAIN_GENERAL: "edu_card",
    }.get(domain, "edu_card")

    local_words = _words_for_shot(words, str(shot.get("shot_id") or ""), shot_start)
    keywords = _keyword_candidates(narration)
    events: list[dict[str, Any]] = [
        {"atSeconds": 0.08, "type": "reveal_overlay", "payload": {}}
    ]

    # Domain-specific timed cues from word timings (dynamic; scales with duration)
    dur = max(0.2, float(duration))
    if mode == "vocab_reveal":
        phases = ["word", "pronunciation", "meaning", "context", "example"]
        for i, phase in enumerate(phases):
            at = min(dur * 0.92, 0.15 + i * (dur * 0.18))
            if local_words and i < len(local_words):
                at = _local_at(local_words[min(i * max(1, len(local_words) // 5), len(local_words) - 1)], shot_start)
            events.append({"atSeconds": round(at, 3), "type": "diagram_step", "payload": {"phase": phase}})
    elif mode == "grammar_build":
        tokens = list(enriched.get("tokens") or [])[:8]
        for i, tok in enumerate(tokens):
            at = 0.2 + i * min(0.35, dur / max(2, len(tokens) + 1))
            if i < len(local_words):
                at = _local_at(local_words[i], shot_start)
            events.append(
                {
                    "atSeconds": round(min(at, dur * 0.9), 3),
                    "type": "sentence_transform",
                    "payload": {"token": tok, "index": i},
                }
            )
    elif mode == "math_steps":
        steps = list(enriched.get("steps") or [])
        for i, step in enumerate(steps):
            at = 0.25 + i * (dur / max(2, len(steps) + 1))
            events.append(
                {
                    "atSeconds": round(min(at, dur * 0.92), 3),
                    "type": "diagram_step",
                    "payload": {"step": i, "expression": step.get("expression")},
                }
            )
            if enriched.get("visual") == "fraction":
                events.append(
                    {
                        "atSeconds": round(min(at + 0.15, dur * 0.95), 3),
                        "type": "fraction_split",
                        "payload": {"step": i},
                    }
                )
            if enriched.get("visual") == "number_line":
                events.append(
                    {
                        "atSeconds": round(min(at + 0.1, dur * 0.95), 3),
                        "type": "number_line_tick",
                        "payload": {"step": i},
                    }
                )
    elif mode == "process_diagram":
        steps = list(enriched.get("steps") or [])
        for i, step in enumerate(steps):
            at = 0.2 + i * (dur / max(2, len(steps) + 1))
            events.append(
                {
                    "atSeconds": round(min(at, dur * 0.9), 3),
                    "type": "diagram_step",
                    "payload": {"step": i, "label": step.get("label")},
                }
            )
            if i > 0:
                events.append(
                    {
                        "atSeconds": round(min(at - 0.05, dur * 0.9), 3),
                        "type": "arrow_show",
                        "payload": {"from": i - 1, "to": i},
                    }
                )
    elif mode == "map_timeline":
        items = list(enriched.get("items") or [{"label": enriched.get("place") or "Place"}])
        for i, item in enumerate(items):
            at = 0.25 + i * (dur / max(2, len(items) + 1))
            et = "timeline_tick" if enriched.get("kind") == "timeline" else "map_pin"
            events.append(
                {
                    "atSeconds": round(min(at, dur * 0.9), 3),
                    "type": et,
                    "payload": {"index": i, "label": item.get("label")},
                }
            )
    elif mode == "gk_flow":
        # question → clue → think → answer → explain (fractions of audio duration)
        flow = [
            (0.05, "reveal_overlay", {}),
            (0.18, "choice_reveal", {"phase": "clue"}),
            (0.40, "thinking_pause", {}),
            (0.62, "answer_reveal", {}),
            (0.78, "emphasize", {"phase": "explain"}),
        ]
        for frac, etype, payload in flow:
            events.append(
                {
                    "atSeconds": round(min(dur * frac, dur * 0.95), 3),
                    "type": etype,
                    "payload": payload,
                }
            )
    elif mode == "story_motion":
        events.append(
            {
                "atSeconds": 0.12,
                "type": "dialogue_cut" if story_beat.startswith("dialogue") else "object_interact",
                "payload": {"beat": story_beat},
            }
        )
        if story_beat == "reaction":
            mid = local_words[len(local_words) // 2] if local_words else None
            at = _local_at(mid, shot_start) if mid else min(0.45 * dur, dur * 0.6)
            events.append({"atSeconds": round(at, 3), "type": "reaction", "payload": {}})
        events.extend(_timed_keyword_events(local_words, shot_start, keywords[:3]))
    else:
        events.extend(_timed_keyword_events(local_words, shot_start, keywords[:3]))
        if local_words:
            mid = local_words[len(local_words) // 2]
            events.append(
                {
                    "atSeconds": round(_local_at(mid, shot_start), 3),
                    "type": "emphasize",
                    "payload": {},
                }
            )

    # Deduplicate by (type, rounded time)
    seen: set[tuple[str, float]] = set()
    uniq: list[dict[str, Any]] = []
    for ev in sorted(events, key=lambda e: float(e.get("atSeconds") or 0)):
        key = (str(ev.get("type")), round(float(ev.get("atSeconds") or 0), 2))
        if key in seen:
            continue
        seen.add(key)
        if str(ev.get("type")) not in EVENT_TYPES:
            continue
        uniq.append(ev)

    chars = list(shot.get("characters") or [])
    location = shot.get("location") or ""
    camera = _camera_for_story(story_beat, str(gen.get("animation_intent") or ""))
    if mode != "story_motion" and visual_type not in {
        "STORY_ANIMATION",
        "CHARACTER_SCENE",
        "ROLEPLAY",
    }:
        camera = "static" if mode in {"math_steps", "grammar_build", "gk_flow"} else "ken-burns"

    scene = MODE_TO_SCENE_TYPES.get(mode, MODE_TO_SCENE_TYPES["edu_card"])
    return {
        "domain": domain,
        "mode": mode,
        # Authoritative Remotion types from SCENE_TYPES.md (reuse, don't fork).
        "remotionCutType": scene["cut"],
        "remotionOverlayType": scene["overlay"],
        "storyBeat": story_beat,
        "cameraMotion": camera,
        "events": uniq,
        "overlay": enriched,
        "keywords": keywords,
        # Deterministic compositor owns all learner-facing glyphs.
        "learnerTextRenderer": LEARNER_TEXT_RENDERER,
        "learnerTextPolicy": LEARNER_TEXT_POLICY,
        "generativeMediaRendersText": False,
        "continuity": {
            "characters": chars,
            "location": location,
            "styleKey": f"{subject}|{location}|{'-'.join(chars[:3])}",
        },
    }


def assert_no_generative_learner_text(plan: dict[str, Any]) -> None:
    """Raise if a plan would rely on generative pixels for learner text."""
    if plan.get("generativeMediaRendersText"):
        raise ValueError(LEARNER_TEXT_POLICY)
    renderer = str(plan.get("learnerTextRenderer") or "")
    if renderer and renderer not in {
        LEARNER_TEXT_RENDERER,
        "hyperframes_deterministic",
        "pillow_deterministic",
        "ffmpeg_drawtext",
    }:
        raise ValueError(
            f"Unsupported learner-text renderer {renderer!r}. {LEARNER_TEXT_POLICY}"
        )
