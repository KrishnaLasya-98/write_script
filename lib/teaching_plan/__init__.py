"""Dynamic educational teaching planner (Phase 2).

textbook_lesson → component analysis → objectives → sections → duration range

No target_duration_minutes. Duration is an OUTPUT estimate (min/max/midpoint).
No script, scenes, assets, TTS, or render.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional


VISUAL_STRATEGIES = (
    "CHARACTER_SCENE",
    "STORY_ANIMATION",
    "AI_VIDEO",
    "AI_IMAGE",
    "IMAGE_TO_VIDEO",
    "DIAGRAM",
    "MOTION_GRAPHIC",
    "MANIM",
    "EDUCATIONAL_TEXT",
    "TABLE",
    "MAP",
    "TIMELINE",
    "STOCK_BROLL",
    "OBJECT_DEMONSTRATION",
    "ROLEPLAY",
    "QUIZ",
    "REUSABLE_ASSET",
)

OBJECTIVE_CATEGORIES = (
    "knowledge",
    "comprehension",
    "application",
    "communication",
    "vocabulary",
    "grammar",
    "pronunciation",
    "critical_thinking",
    "life_skills",
)

# Weak pedagogical priors only — NEVER hard duration limits.
_WEAK_BASE_SECONDS: dict[str, tuple[int, int]] = {
    "warm_up": (60, 180),
    "read_and_enjoy": (180, 420),
    "glossary": (45, 150),
    "comprehension": (120, 300),
    "speaking": (90, 240),
    "grammar": (120, 360),
    "vocabulary": (90, 240),
    "pronunciation": (60, 180),
    "creative": (90, 240),
    "listening": (60, 180),
    "life_skills": (45, 150),
    "self_assessment": (60, 180),
    "poem": (120, 300),
    "activity": (60, 180),
    "exercise": (90, 240),
    "default": (60, 180),
}

_TYPE_ALIASES = {
    "warm_up": "warm_up",
    "read_and_enjoy": "read_and_enjoy",
    "glossary": "glossary",
    "comprehension": "comprehension",
    "comprehending_ability": "comprehension",
    "speaking": "speaking",
    "speaking_ability": "speaking",
    "grammar": "grammar",
    "vocabulary": "vocabulary",
    "pronunciation": "pronunciation",
    "creative": "creative",
    "creative_ability": "creative",
    "listening": "listening",
    "listening_ability": "listening",
    "life_skills": "life_skills",
    "self_assessment": "self_assessment",
    "poem": "poem",
    "poem_drive": "poem",
    "poem_gist": "poem",
    "poetic_ability": "poem",
}

_STORY_BEAT_RE = re.compile(
    r"^[\"“]?([A-Z][A-Za-z0-9'’,-]+(?:\s+[A-Z][A-Za-z0-9'’,-]+){1,6})[\"”]?\s*$"
)
_GLOSSARY_ENTRY_RE = re.compile(r"^[A-Za-z][A-Za-z\-']+\s*[:：]")
_QUESTION_RE = re.compile(r"^\s*\d+[\.\)]\s+")


def _norm_type(component: dict[str, Any]) -> str:
    raw = (component.get("type") or component.get("id") or "").strip().lower()
    raw = re.sub(r"_\d+$", "", raw)
    return _TYPE_ALIASES.get(raw, raw or "default")


def _words(text: str) -> list[str]:
    return re.findall(r"[A-Za-z']+", text or "")


def _count_questions(text: str) -> int:
    return sum(1 for ln in (text or "").splitlines() if _QUESTION_RE.match(ln.strip()))


def _count_glossary_entries(text: str) -> int:
    return sum(1 for ln in (text or "").splitlines() if _GLOSSARY_ENTRY_RE.match(ln.strip()))


def _density(char_count: int) -> str:
    if char_count < 200:
        return "low"
    if char_count < 900:
        return "medium"
    return "high"


def _complexity_from_text(text: str, ctype: str) -> tuple[str, str]:
    """Return (conceptual_complexity, activity_complexity)."""
    words = _words(text)
    n = len(words)
    questions = _count_questions(text)
    avg_len = (sum(len(w) for w in words) / n) if n else 0

    conceptual = "low"
    if n > 250 or avg_len > 5.5:
        conceptual = "medium"
    if n > 500 or avg_len > 6.2 or ctype in {"grammar", "pronunciation"}:
        conceptual = "high" if n > 400 or ctype == "grammar" else conceptual

    activity = "low"
    if questions >= 2 or ctype in {"speaking", "creative", "listening"}:
        activity = "medium"
    if questions >= 5 or ctype in {"self_assessment", "comprehension"}:
        activity = "high" if questions >= 4 else "medium"
    return conceptual, activity


def _participation(ctype: str, questions: int) -> str:
    if ctype in {"speaking", "creative", "listening", "roleplay"}:
        return "high"
    if ctype in {"comprehension", "self_assessment", "grammar", "vocabulary"}:
        return "moderate" if questions or ctype != "vocabulary" else "light"
    if ctype in {"warm_up", "life_skills"}:
        return "moderate"
    if ctype in {"read_and_enjoy", "poem", "glossary"}:
        return "light"
    return "none"


def _priority(ctype: str, char_count: int) -> str:
    if ctype in {
        "read_and_enjoy",
        "comprehension",
        "grammar",
        "vocabulary",
        "glossary",
        "warm_up",
    }:
        return "REQUIRED"
    if ctype == "self_assessment":
        return "ASSESSMENT"
    if ctype in {"speaking", "pronunciation", "creative", "listening", "life_skills", "poem"}:
        return "REQUIRED" if char_count >= 40 else "OPTIONAL"
    if char_count < 30:
        return "SUPPORTING"
    return "MERGEABLE"


def _visual_for(ctype: str, subject: str, text: str) -> list[str]:
    subj = (subject or "").lower()
    if "math" in subj:
        if ctype in {"grammar", "exercise", "default"}:
            return ["MANIM", "EDUCATIONAL_TEXT", "DIAGRAM"]
        return ["MANIM", "DIAGRAM", "EDUCATIONAL_TEXT"]
    if "evs" in subj or "science" in subj:
        return ["DIAGRAM", "OBJECT_DEMONSTRATION", "AI_IMAGE", "STOCK_BROLL"]
    if "social" in subj or "history" in subj or "geo" in subj:
        return ["MAP", "TIMELINE", "AI_IMAGE", "EDUCATIONAL_TEXT"]
    if subj in {"gk", "general knowledge"}:
        return ["EDUCATIONAL_TEXT", "AI_IMAGE", "MAP", "OBJECT_DEMONSTRATION"]

    # English / language defaults
    mapping = {
        "warm_up": ["AI_IMAGE", "CHARACTER_SCENE", "EDUCATIONAL_TEXT"],
        "read_and_enjoy": ["STORY_ANIMATION", "CHARACTER_SCENE", "AI_IMAGE"],
        "glossary": ["EDUCATIONAL_TEXT", "AI_IMAGE"],
        "vocabulary": ["EDUCATIONAL_TEXT", "MOTION_GRAPHIC", "AI_IMAGE"],
        "comprehension": ["EDUCATIONAL_TEXT", "QUIZ", "CHARACTER_SCENE"],
        "speaking": ["ROLEPLAY", "CHARACTER_SCENE", "EDUCATIONAL_TEXT"],
        "grammar": ["EDUCATIONAL_TEXT", "TABLE", "MOTION_GRAPHIC"],
        "pronunciation": ["EDUCATIONAL_TEXT", "MOTION_GRAPHIC"],
        "creative": ["AI_IMAGE", "EDUCATIONAL_TEXT", "CHARACTER_SCENE"],
        "listening": ["EDUCATIONAL_TEXT", "AI_IMAGE"],
        "life_skills": ["CHARACTER_SCENE", "EDUCATIONAL_TEXT", "STOCK_BROLL"],
        "self_assessment": ["QUIZ", "EDUCATIONAL_TEXT"],
        "poem": ["STORY_ANIMATION", "EDUCATIONAL_TEXT", "AI_IMAGE"],
    }
    return mapping.get(ctype, ["EDUCATIONAL_TEXT", "AI_IMAGE"])


def _approach(ctype: str) -> str:
    return {
        "warm_up": "Activate prior knowledge with prediction and discussion prompts before the passage.",
        "read_and_enjoy": "Guided reading with narrative beats; pause for vocabulary and prediction.",
        "glossary": "Introduce word meanings with short contextual examples from the lesson.",
        "vocabulary": "Practice target words/phrases in sentences; contrast confusing pairs when present.",
        "comprehension": "Ask literal then inferential questions; require evidence from the text.",
        "speaking": "Model dialogue, then paired role-play with sentence frames.",
        "grammar": "State the rule briefly, show examples, then guided practice items.",
        "pronunciation": "Model sounds/patterns, choral practice, then individual turns.",
        "creative": "Open-ended production task with a clear success criterion.",
        "listening": "Set a listening purpose, play/read once, then check understanding.",
        "life_skills": "Connect the lesson theme to a real-life behavior or choice.",
        "self_assessment": "Students self-rate skills; teacher spot-checks weak items.",
        "poem": "Read aloud for rhythm, paraphrase gist, then notice devices.",
    }.get(ctype, "Explain key ideas with examples and a short check for understanding.")


def _purpose(ctype: str, label: str) -> str:
    return {
        "warm_up": "Prepare learners for the lesson theme and activate curiosity.",
        "read_and_enjoy": "Present the core reading/story content of the lesson.",
        "glossary": "Define key words needed to understand the passage.",
        "vocabulary": "Extend word knowledge and usage beyond the glossary.",
        "comprehension": "Check understanding of events, motives, and details.",
        "speaking": "Build oral fluency through structured conversation practice.",
        "grammar": "Teach and practice a language structure from the lesson.",
        "pronunciation": "Improve accuracy of sounds, stress, or confusing words.",
        "creative": "Apply language creatively in a productive task.",
        "listening": "Develop listening comprehension related to the lesson.",
        "life_skills": "Transfer lesson themes into personal/social skills.",
        "self_assessment": "Reflect on what was learned and remaining gaps.",
        "poem": "Experience and interpret poetic language.",
    }.get(ctype, f"Teach content from '{label}'.")


def estimate_component_duration(
    *,
    ctype: str,
    text: str,
    conceptual: str,
    activity: str,
    participation: str,
) -> dict[str, float]:
    """Content-density duration RANGE. Weak priors only — never hard caps."""
    base_min, base_max = _WEAK_BASE_SECONDS.get(ctype, _WEAK_BASE_SECONDS["default"])
    words = len(_words(text))
    questions = _count_questions(text)
    glossary_n = _count_glossary_entries(text)

    # Scale from content, not fixed tables
    word_factor = 1.0 + min(2.5, words / 180.0)
    question_factor = 1.0 + min(1.8, questions * 0.22)
    glossary_factor = 1.0 + min(1.5, glossary_n * 0.12)

    complexity_mult = {"low": 0.85, "medium": 1.0, "high": 1.35}[conceptual]
    activity_mult = {"low": 0.9, "medium": 1.1, "high": 1.35}[activity]
    part_mult = {"none": 0.9, "light": 1.0, "moderate": 1.15, "high": 1.3}[participation]

    scale = word_factor * 0.45 + question_factor * 0.25 + glossary_factor * 0.15
    scale += 0.15
    scale *= complexity_mult * activity_mult * part_mult

    min_s = max(20.0, base_min * scale * 0.75)
    max_s = max(min_s + 15.0, base_max * scale * 1.15)

    # Long narrative: add reading/discussion headroom without a hard ceiling
    if ctype in {"read_and_enjoy", "poem"} and words > 200:
        extra = (words - 200) * 0.55  # ~0.55s/word teaching overhead signal
        min_s += extra * 0.6
        max_s += extra * 1.1

    conf = 0.55
    if words >= 40:
        conf += 0.15
    if questions or glossary_n:
        conf += 0.1
    conf = min(0.9, conf)

    return {
        "min_seconds": round(min_s),
        "max_seconds": round(max_s),
        "confidence": round(conf, 2),
    }


def split_long_passage(text: str, *, min_part_chars: int = 280) -> list[dict[str, str]]:
    """Split long story/passage into narrative beats when subheads exist."""
    lines = (text or "").splitlines()
    if len(text or "") < 700:
        return [{"beat": "Full passage", "text": text or ""}]

    beats: list[dict[str, str]] = []
    current_title = "Opening"
    buf: list[str] = []

    def flush() -> None:
        nonlocal buf, current_title
        body = "\n".join(buf).strip()
        if body:
            beats.append({"beat": current_title, "text": body})
        buf = []

    for line in lines:
        s = line.strip()
        # Quoted or Title-Case short headings as narrative beats
        if s and len(s) <= 60 and not s.endswith("?") and _STORY_BEAT_RE.match(s):
            # Avoid treating component labels as beats if somehow present
            low = s.lower().rstrip(":")
            if low in {
                "read and enjoy",
                "glossary",
                "warm up",
                "comprehending ability",
                "speaking ability",
            }:
                buf.append(line)
                continue
            # Require some content already, or title-like beat
            words = s.split()
            if 2 <= len(words) <= 7 and s[:1].isupper():
                if buf and len("\n".join(buf)) >= min_part_chars // 2:
                    flush()
                    current_title = s.strip("\"“”")
                    buf = [line]
                    continue
                if not buf:
                    current_title = s.strip("\"“”")
        buf.append(line)
    flush()

    # If no useful beat split, chunk by paragraphs
    if len(beats) <= 1:
        paras = [p.strip() for p in re.split(r"\n\s*\n+", text) if p.strip()]
        if len(paras) >= 3 and len(text) >= 900:
            chunks: list[dict[str, str]] = []
            buf_p: list[str] = []
            part = 1
            for p in paras:
                buf_p.append(p)
                if sum(len(x) for x in buf_p) >= min_part_chars:
                    chunks.append(
                        {"beat": f"Story — Part {part}", "text": "\n\n".join(buf_p)}
                    )
                    part += 1
                    buf_p = []
            if buf_p:
                chunks.append(
                    {"beat": f"Story — Part {part}", "text": "\n\n".join(buf_p)}
                )
            return chunks or [{"beat": "Full passage", "text": text}]
        return [{"beat": "Full passage", "text": text or ""}]

    # Merge tiny trailing beats
    merged: list[dict[str, str]] = []
    for beat in beats:
        if merged and len(beat["text"]) < min_part_chars // 2:
            merged[-1]["text"] = (merged[-1]["text"] + "\n" + beat["text"]).strip()
            if beat["beat"] != "Opening":
                merged[-1]["beat"] = f"{merged[-1]['beat']} / {beat['beat']}"
        else:
            merged.append(beat)
    return merged


def analyze_component(component: dict[str, Any], subject: str) -> dict[str, Any]:
    text = component.get("raw_text") or ""
    ctype = _norm_type(component)
    char_count = len(text.strip())
    conceptual, activity = _complexity_from_text(text, ctype)
    questions = _count_questions(text)
    participation = _participation(ctype, questions)
    priority = _priority(ctype, char_count)
    duration = estimate_component_duration(
        ctype=ctype,
        text=text,
        conceptual=conceptual,
        activity=activity,
        participation=participation,
    )
    conf = float(component.get("extraction_confidence") or 0.5)
    if char_count < 20:
        conf = min(conf, 0.35)
        if priority == "REQUIRED":
            priority = "OPTIONAL"

    return {
        "component_id": component.get("id") or ctype,
        "label": component.get("label") or ctype,
        "source_pages": list(component.get("pages") or []),
        "instructional_purpose": _purpose(ctype, component.get("label") or ctype),
        "learning_objectives": [],  # filled later with ids
        "content_density": _density(char_count),
        "conceptual_complexity": conceptual,
        "activity_complexity": activity,
        "student_participation": participation,
        "prerequisite_knowledge": [],
        "recommended_teaching_approach": _approach(ctype),
        "recommended_visual_strategies": _visual_for(ctype, subject, text),
        "content_priority": priority,
        "omit_reason": None,
        "estimated_duration": duration,
        "confidence": round(min(1.0, (conf + duration["confidence"]) / 2), 2),
        "char_count": char_count,
        "_ctype": ctype,
        "_text": text,
    }


def build_learning_objectives(
    analyses: list[dict[str, Any]],
    lesson_title: str,
) -> list[dict[str, Any]]:
    objectives: list[dict[str, Any]] = []
    idx = 1

    def add(category: str, statement: str, sources: list[str]) -> None:
        nonlocal idx
        if not sources:
            return
        oid = f"lo_{idx:02d}"
        idx += 1
        objectives.append(
            {
                "id": oid,
                "category": category,
                "statement": statement,
                "source_components": sources,
            }
        )

    by_type: dict[str, list[dict[str, Any]]] = {}
    for a in analyses:
        if a["content_priority"] in {"SUPPORTING"} and a["char_count"] < 20:
            continue
        by_type.setdefault(a["_ctype"], []).append(a)

    if "read_and_enjoy" in by_type or "poem" in by_type:
        src = [a["component_id"] for a in by_type.get("read_and_enjoy", [])] + [
            a["component_id"] for a in by_type.get("poem", [])
        ]
        add(
            "knowledge",
            f"Identify the main events and characters in “{lesson_title}”.",
            src,
        )
        add(
            "comprehension",
            "Explain why characters act as they do and predict what may happen next.",
            src,
        )

    if "glossary" in by_type or "vocabulary" in by_type:
        src = [a["component_id"] for a in by_type.get("glossary", [])] + [
            a["component_id"] for a in by_type.get("vocabulary", [])
        ]
        add(
            "vocabulary",
            "Understand and use key lesson words and phrases in context.",
            src,
        )

    if "comprehension" in by_type:
        src = [a["component_id"] for a in by_type["comprehension"]]
        add(
            "comprehension",
            "Answer literal and inferential questions using evidence from the text.",
            src,
        )
        if any(_count_questions(a["_text"]) for a in by_type["comprehension"]):
            add(
                "critical_thinking",
                "Discuss open-ended ideas connected to the story or passage.",
                src,
            )

    if "speaking" in by_type:
        src = [a["component_id"] for a in by_type["speaking"]]
        add(
            "communication",
            "Use target phrases to ask for and offer help in short role-plays.",
            src,
        )

    if "grammar" in by_type:
        src = [a["component_id"] for a in by_type["grammar"]]
        add(
            "grammar",
            "Apply the lesson grammar pattern in positive, negative, and question forms.",
            src,
        )
        add(
            "application",
            "Complete guided practice items using the target structure correctly.",
            src,
        )

    if "pronunciation" in by_type:
        src = [a["component_id"] for a in by_type["pronunciation"]]
        add(
            "pronunciation",
            "Pronounce target words/sounds accurately after modeling and practice.",
            src,
        )

    if "creative" in by_type:
        src = [a["component_id"] for a in by_type["creative"]]
        add(
            "application",
            "Create a short spoken or written response that uses lesson language.",
            src,
        )

    if "listening" in by_type and any(a["char_count"] >= 20 for a in by_type["listening"]):
        src = [a["component_id"] for a in by_type["listening"]]
        add(
            "comprehension",
            "Listen for key details and check understanding of a short passage.",
            src,
        )

    if "life_skills" in by_type:
        src = [a["component_id"] for a in by_type["life_skills"]]
        add(
            "life_skills",
            "Connect the lesson theme to a practical personal or social skill.",
            src,
        )

    if "self_assessment" in by_type:
        src = [a["component_id"] for a in by_type["self_assessment"]]
        add(
            "critical_thinking",
            "Self-assess learning against the lesson’s “Now I can” statements.",
            src,
        )

    if "warm_up" in by_type:
        src = [a["component_id"] for a in by_type["warm_up"]]
        add(
            "knowledge",
            "Activate prior ideas about the lesson theme through prediction prompts.",
            src,
        )

    # Attach objective ids back onto analyses
    for obj in objectives:
        for cid in obj["source_components"]:
            for a in analyses:
                if a["component_id"] == cid and obj["id"] not in a["learning_objectives"]:
                    a["learning_objectives"].append(obj["id"])

    return objectives


_KNOWN_TYPES = frozenset(_TYPE_ALIASES.values()) | {
    "warm_up",
    "read_and_enjoy",
    "glossary",
    "comprehension",
    "speaking",
    "grammar",
    "vocabulary",
    "pronunciation",
    "creative",
    "listening",
    "life_skills",
    "self_assessment",
    "poem",
    "activity",
    "exercise",
}


def _is_noise_component(analysis: dict[str, Any]) -> bool:
    """Title fragments / exercise sublabels that are not true textbook components."""
    ctype = analysis["_ctype"]
    label = (analysis.get("label") or "").strip().lower()
    if ctype in _KNOWN_TYPES:
        # Sub-exercise labels wrongly promoted
        if label.startswith(("a.", "b.", "c.", "i.", "ii.", "iii.")):
            return True
        if label.startswith("let") and "discuss" in label:
            return False  # keep discuss as mergeable into comprehension
        return False
    # Unknown type: usually TOC title fragments or UI chrome
    return True


def group_into_sections(
    analyses: list[dict[str, Any]],
    objectives: list[dict[str, Any]],
    subject: str,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Build teaching sections with logical merges and story splits."""
    omissions: list[dict[str, str]] = []

    # Fold noise / sub-labels into the nearest pedagogical host
    host_comprehension = next(
        (a for a in analyses if a["_ctype"] == "comprehension"), None
    )
    cleaned: list[dict[str, Any]] = []
    for a in analyses:
        label_l = (a.get("label") or "").lower()
        if (
            a["_ctype"] not in _KNOWN_TYPES
            or label_l.startswith(("a.", "b.", "c."))
            or "think and answer" in label_l
            or "let" in label_l and "discuss" in label_l
        ):
            if host_comprehension and (
                "think" in label_l
                or "discuss" in label_l
                or a["source_pages"] == host_comprehension["source_pages"]
            ):
                # Merge text into comprehension for teaching, omit standalone section
                host_comprehension["_text"] = (
                    host_comprehension["_text"] + "\n\n" + a["_text"]
                ).strip()
                host_comprehension["char_count"] = len(host_comprehension["_text"])
                a["content_priority"] = "MERGEABLE"
                a["omit_reason"] = (
                    f"Merged into {host_comprehension['component_id']} "
                    "(sub-activity / discussion under comprehension)."
                )
                omissions.append(
                    {"component_id": a["component_id"], "reason": a["omit_reason"]}
                )
                continue
            if a["_ctype"] not in _KNOWN_TYPES:
                a["content_priority"] = "SUPPORTING"
                a["omit_reason"] = (
                    "Not a primary textbook component (likely title fragment or chrome); "
                    "omitted from standalone teaching sections."
                )
                omissions.append(
                    {"component_id": a["component_id"], "reason": a["omit_reason"]}
                )
                continue
        cleaned.append(a)

    usable = []
    for a in cleaned:
        if a["char_count"] < 15 and a["content_priority"] != "ASSESSMENT":
            a["content_priority"] = "SUPPORTING"
            a["omit_reason"] = (
                "Too little extractable instructional text to teach as a standalone section; "
                "kept for traceability only."
            )
            omissions.append(
                {"component_id": a["component_id"], "reason": a["omit_reason"]}
            )
            continue
        usable.append(a)

    by_id = {a["component_id"]: a for a in usable}
    consumed: set[str] = set()
    sections: list[dict[str, Any]] = []
    sec_i = 1

    def obj_ids_for(cids: list[str]) -> list[str]:
        out = []
        for o in objectives:
            if any(c in o["source_components"] for c in cids):
                out.append(o["id"])
        return out

    def duration_for_texts(
        parts: list[dict[str, Any]], texts: list[str]
    ) -> dict[str, float]:
        mins = maxs = confs = 0.0
        for a, text in zip(parts, texts):
            d = estimate_component_duration(
                ctype=a["_ctype"],
                text=text,
                conceptual=a["conceptual_complexity"],
                activity=a["activity_complexity"],
                participation=a["student_participation"],
            )
            mins += d["min_seconds"]
            maxs += d["max_seconds"]
            confs += d["confidence"]
        n = max(len(parts), 1)
        mid = (mins + maxs) / 2
        return {
            "min_seconds": round(mins),
            "max_seconds": round(maxs),
            "midpoint_seconds": round(mid),
            "confidence": round(confs / n, 2),
        }

    def add_section(
        *,
        title: str,
        cids: list[str],
        approach: str,
        visuals: list[str],
        priority: str,
        texts: list[str],
        parts: list[dict[str, Any]],
        rationale: str,
        narrative_beat: Optional[str] = None,
        summary: str = "",
    ) -> None:
        nonlocal sec_i
        pages: list[int] = []
        for a in parts:
            pages.extend(a["source_pages"])
        pages = sorted(set(pages))
        dur = duration_for_texts(parts, texts)
        sections.append(
            {
                "id": f"section-{sec_i:02d}",
                "title": title,
                "source_components": cids,
                "source_pages": pages,
                "learning_objectives": obj_ids_for(cids),
                "teaching_approach": approach,
                "visual_strategies": visuals[:4] or ["EDUCATIONAL_TEXT"],
                "estimated_duration": dur,
                "content_priority": priority,
                "status": "pending",
                "narrative_beat": narrative_beat,
                "content_summary": summary or texts[0].replace("\n", " "),
                "rationale": rationale,
            }
        )
        sec_i += 1
        consumed.update(cids)

    order = list(usable)

    # Warm up (+ optional tiny supporting)
    warm = [a for a in order if a["_ctype"] == "warm_up" and a["component_id"] not in consumed]
    if warm:
        add_section(
            title="Warm Up and Story Setup",
            cids=[a["component_id"] for a in warm],
            approach=warm[0]["recommended_teaching_approach"],
            visuals=warm[0]["recommended_visual_strategies"],
            priority="REQUIRED",
            texts=[a["_text"] for a in warm],
            parts=warm,
            rationale="Opening activation before guided reading.",
            summary=warm[0]["_text"],
        )

    # Story / reading — split long content
    for a in [x for x in order if x["_ctype"] in {"read_and_enjoy", "poem"}]:
        if a["component_id"] in consumed:
            continue
        beats = split_long_passage(a["_text"])
        if len(beats) == 1:
            title = "Read and Enjoy" if a["_ctype"] == "read_and_enjoy" else a["label"]
            add_section(
                title=title,
                cids=[a["component_id"]],
                approach=a["recommended_teaching_approach"],
                visuals=a["recommended_visual_strategies"],
                priority="REQUIRED",
                texts=[a["_text"]],
                parts=[a],
                rationale="Core reading content taught as one passage.",
                narrative_beat=beats[0]["beat"],
                summary=beats[0]["text"],
            )
        else:
            for bi, beat in enumerate(beats, start=1):
                add_section(
                    # Internal metadata only — viewer titles come from display_titles policy
                    title=f"Story — Part {bi}",
                    cids=[a["component_id"]],
                    approach=a["recommended_teaching_approach"],
                    visuals=a["recommended_visual_strategies"],
                    priority="REQUIRED",
                    texts=[beat["text"]],
                    parts=[a],
                    rationale="Long passage split into narrative teaching beats.",
                    narrative_beat=beat["beat"],
                    summary=beat["text"],
                )

    # Glossary + vocabulary merge when both present
    gloss = [a for a in order if a["_ctype"] == "glossary" and a["component_id"] not in consumed]
    vocab = [a for a in order if a["_ctype"] == "vocabulary" and a["component_id"] not in consumed]
    if gloss and vocab:
        parts = gloss + vocab
        for g in gloss:
            g["content_priority"] = "MERGEABLE"
            g["omit_reason"] = "Merged with Vocabulary into one teaching section."
        add_section(
            title="Vocabulary in Context",
            cids=[a["component_id"] for a in parts],
            approach="Teach glossary meanings, then practice vocabulary exercises in context.",
            visuals=["EDUCATIONAL_TEXT", "MOTION_GRAPHIC", "AI_IMAGE"],
            priority="REQUIRED",
            texts=[a["_text"] for a in parts],
            parts=parts,
            rationale="Glossary definitions and vocabulary practice reinforce the same word set.",
        )
    else:
        for a in gloss + vocab:
            add_section(
                title=a["label"],
                cids=[a["component_id"]],
                approach=a["recommended_teaching_approach"],
                visuals=a["recommended_visual_strategies"],
                priority=a["content_priority"],
                texts=[a["_text"]],
                parts=[a],
                rationale="Standalone vocabulary teaching.",
            )

    # Remaining pedagogical types in a sensible English/general order
    sequence = [
        "comprehension",
        "speaking",
        "grammar",
        "pronunciation",
        "creative",
        "listening",
        "life_skills",
        "self_assessment",
        "activity",
        "exercise",
    ]
    for ctype in sequence:
        for a in order:
            if a["component_id"] in consumed or a["_ctype"] != ctype:
                continue
            # Merge empty listening into life skills / creative if adjacent intent
            if a["_ctype"] == "listening" and a["char_count"] < 40:
                a["content_priority"] = "OPTIONAL"
                a["omit_reason"] = (
                    "Listening heading present but little extractable prompt text; "
                    "kept optional / may rely on teacher keybook."
                )
                omissions.append(
                    {"component_id": a["component_id"], "reason": a["omit_reason"]}
                )
            add_section(
                title=a["label"],
                cids=[a["component_id"]],
                approach=a["recommended_teaching_approach"],
                visuals=a["recommended_visual_strategies"],
                priority=a["content_priority"],
                texts=[a["_text"]],
                parts=[a],
                rationale=f"Dedicated section for {a['label']}.",
            )

    # Any leftover usable components
    for a in order:
        if a["component_id"] in consumed:
            continue
        add_section(
            title=a["label"],
            cids=[a["component_id"]],
            approach=a["recommended_teaching_approach"],
            visuals=a["recommended_visual_strategies"],
            priority=a["content_priority"],
            texts=[a["_text"]],
            parts=[a],
            rationale="Additional instructional component preserved for completeness.",
        )

    return sections, omissions


def build_teaching_plan(
    textbook_lesson: dict[str, Any],
    *,
    textbook_lesson_path: str = "",
) -> dict[str, Any]:
    """Build a schema-valid teaching_plan from a textbook_lesson artifact."""
    lesson = textbook_lesson.get("lesson") or {}
    source = textbook_lesson.get("source") or {}
    components = list(textbook_lesson.get("components") or [])
    subject = source.get("subject") or "English"
    grade = source.get("grade")
    title = lesson.get("title") or "Untitled lesson"
    lesson_id = lesson.get("id") or "lesson"

    warnings: list[str] = []
    if not components:
        warnings.append("No components in textbook_lesson; teaching plan will be empty-limited")

    analyses = [analyze_component(c, subject) for c in components]
    # Drop internal keys later
    objectives = build_learning_objectives(analyses, title)
    sections, omissions = group_into_sections(analyses, objectives, subject)

    if not sections:
        raise ValueError("Teaching planner produced no sections from textbook_lesson")

    # Ensure every REQUIRED/ASSESSMENT component is represented in some section
    represented = {cid for s in sections for cid in s["source_components"]}
    for a in analyses:
        if a["content_priority"] in {"REQUIRED", "ASSESSMENT"} and a["component_id"] not in represented:
            if a["char_count"] < 15:
                continue
            warnings.append(
                f"Required component {a['component_id']} was not sectioned; appending"
            )
            sections.append(
                {
                    "id": f"section-{len(sections)+1:02d}",
                    "title": a["label"],
                    "source_components": [a["component_id"]],
                    "source_pages": a["source_pages"],
                    "learning_objectives": a["learning_objectives"],
                    "teaching_approach": a["recommended_teaching_approach"],
                    "visual_strategies": a["recommended_visual_strategies"][:4],
                    "estimated_duration": {
                        **a["estimated_duration"],
                        "midpoint_seconds": round(
                            (
                                a["estimated_duration"]["min_seconds"]
                                + a["estimated_duration"]["max_seconds"]
                            )
                            / 2
                        ),
                    },
                    "content_priority": a["content_priority"],
                    "status": "pending",
                    "narrative_beat": None,
                    "content_summary": (a.get("_text") or ""),
                    "rationale": "Completeness pass — required source component.",
                }
            )

    min_total = sum(s["estimated_duration"]["min_seconds"] for s in sections)
    max_total = sum(s["estimated_duration"]["max_seconds"] for s in sections)
    mid_total = sum(s["estimated_duration"]["midpoint_seconds"] for s in sections)
    confs = [s["estimated_duration"]["confidence"] for s in sections]
    overall_conf = round(sum(confs) / len(confs), 2) if confs else 0.5

    # Clean analyses for output
    public_analyses = []
    for a in analyses:
        public_analyses.append(
            {k: v for k, v in a.items() if not k.startswith("_")}
        )

    return {
        "version": "1.0",
        "lesson_id": lesson_id,
        "grade": str(grade) if grade is not None else None,
        "subject": subject,
        "lesson_title": title,
        "source": {
            "textbook_lesson_path": textbook_lesson_path or "",
            "pdf_path": source.get("pdf_path"),
            "file_hash": source.get("file_hash"),
            "lesson_page_start": lesson.get("page_start"),
            "lesson_page_end": lesson.get("page_end"),
        },
        "learning_objectives": objectives,
        "component_analyses": public_analyses,
        "sections": sections,
        "estimated_duration": {
            "min_seconds": round(min_total),
            "max_seconds": round(max_total),
            "midpoint_seconds": round(mid_total),
            "confidence": overall_conf,
            "method": (
                "Sum of section ranges from content density, conceptual/activity "
                "complexity, participation, and weak pedagogical priors — "
                "not a fixed target runtime."
            ),
        },
        "omissions": omissions,
        "warnings": warnings,
        "metadata": {
            "planner": "lib.teaching_plan",
            "planner_version": "0.1.0",
            "no_target_duration": True,
            "section_count": len(sections),
            "objective_count": len(objectives),
        },
    }
