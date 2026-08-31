"""Structured educational overlay specs and deterministic Pillow renderers."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from lib.educational_chapter.overlays import (
    _font,
    _wrap,
    render_educational_overlay,
    render_title_card,
)
from lib.educational_slice.resolution import PROJECT_RESOLUTION
from PIL import Image, ImageDraw


def infer_overlay_spec(
    *,
    section_title: str,
    visual_type: str,
    narration: str,
    beat_index: int,
    subject: str = "",
) -> dict[str, Any]:
    """Build overlay layout spec from section type + narration (not raw CC text)."""
    title_l = section_title.lower()
    narr = (narration or "").strip()
    subj = (subject or "").lower()

    if "vocabulary" in title_l or "glossary" in title_l or "pronunciation" in title_l:
        return _vocab_spec(narr, beat_index)
    if "grammar" in title_l or visual_type == "TABLE":
        return _grammar_spec(narr, beat_index)
    if any(k in title_l for k in ("math", "fraction", "geometry", "number line")) or "math" in subj:
        return _math_spec(narr, beat_index, section_title)
    if any(k in title_l for k in ("evs", "science", "experiment", "process")) or "science" in subj or "evs" in subj:
        return _science_spec(narr, section_title)
    if any(k in title_l for k in ("history", "geography", "civics", "map", "timeline")) or "social" in subj:
        return _social_spec(narr, section_title)
    if any(k in title_l for k in ("gk", "general knowledge", "mcq", "rapid fire", "true/false", "match the")) or "gk" in subj:
        return _gk_spec(narr, section_title)
    if "comprehend" in title_l or visual_type == "QUIZ":
        return _comprehension_spec(narr, beat_index)
    if "creative" in title_l or "activity" in title_l:
        return _activity_spec(narr, beat_index)
    if "life skill" in title_l:
        return _life_skills_spec(narr, beat_index)
    if "self assessment" in title_l:
        return _self_assessment_spec(narr, beat_index)
    if visual_type == "MOTION_GRAPHIC":
        return {"kind": "concept_card", "heading": "Key Idea", "body": narr[:120], "lines": []}
    return {"kind": "lesson_card", "heading": clean_heading(section_title), "body": narr[:100], "lines": []}


def clean_heading(section_title: str) -> str:
    t = re.sub(r"\s+", " ", section_title or "").strip()
    if ":" in t:
        return t.split(":", 1)[0].strip()
    return t[:48] or "Lesson"


def _vocab_spec(narr: str, beat_index: int) -> dict[str, Any]:
    # "monk : person who gives up..." or "monk: definition"
    m = re.match(r"^([A-Za-z][A-Za-z\s\-]{0,24})\s*:\s*(.+)$", narr)
    if m:
        word = m.group(1).strip().upper()
        definition = m.group(2).strip().rstrip(".")
        return {
            "kind": "vocabulary",
            "word": word,
            "pronunciation": "",
            "definition": definition[:160],
            "example": "",
        }
    # numbered glossary lines
    m2 = re.match(r"^(\d+)[.)]\s*(.+)$", narr)
    if m2:
        return {"kind": "vocabulary", "word": f"WORD {m2.group(1)}", "definition": m2.group(2)[:160], "pronunciation": "", "example": ""}
    return {"kind": "vocabulary", "word": f"VOCABULARY {beat_index}", "definition": narr[:160], "pronunciation": "", "example": ""}


def _comprehension_spec(narr: str, beat_index: int) -> dict[str, Any]:
    if "?" in narr:
        return {"kind": "comprehension", "phase": "question", "question": narr, "answer": "", "highlight": ""}
    if narr.lower().startswith(("answer", "because", "we can", "therefore", "in this story", "the lesson")):
        return {
            "kind": "comprehension",
            "phase": "answer",
            "question": "",
            "answer": narr,
            "highlight": _highlight_phrase(narr),
        }
    return {"kind": "comprehension", "phase": "think", "question": narr, "answer": "", "highlight": ""}


def _grammar_spec(narr: str, beat_index: int) -> dict[str, Any]:
    examples: list[str] = []
    for part in re.split(r"[•\n]", narr):
        p = part.strip()
        if p and ("+" in p or "er" in p.lower() or "est" in p.lower() or "than" in p.lower()):
            examples.append(p[:80])
    if not examples and "=" in narr:
        examples = [narr[:80]]
    return {
        "kind": "grammar",
        "rule": "Comparative & superlative adjectives" if beat_index == 0 else "Examples",
        "examples": examples[:4] or [narr[:80]],
        "highlight": examples[0] if examples else narr[:60],
    }


def _activity_spec(narr: str, beat_index: int) -> dict[str, Any]:
    return {
        "kind": "activity",
        "phase": "question" if "?" in narr or "_" in narr else "prompt",
        "prompt": narr[:180],
        "beat_index": beat_index,
    }


def _life_skills_spec(narr: str, beat_index: int) -> dict[str, Any]:
    return {"kind": "life_skills", "statement": narr[:160], "visual_hint": "helping others generously"}


def _self_assessment_spec(narr: str, beat_index: int) -> dict[str, Any]:
    stmt = narr.strip()
    if stmt.lower() in {"yes", "no", "a little"}:
        stmt = "I understand this lesson."
    return {"kind": "self_assessment", "statement": stmt[:140]}


def _math_spec(narr: str, beat_index: int, section_title: str) -> dict[str, Any]:
    eqs = [e.strip() for e in re.findall(r"[0-9½⅓⅔¼¾/\.\s\+\-\×x÷=]+", narr) if any(c.isdigit() for c in e)]
    steps = [{"label": f"Step {i+1}", "expression": e[:40]} for i, e in enumerate(eqs[:5])]
    if not steps:
        parts = [p.strip() for p in re.split(r"[.;]", narr) if p.strip()]
        steps = [{"label": f"Step {i+1}", "expression": p[:48]} for i, p in enumerate(parts[:4])]
    visual = "equation"
    low = narr.lower()
    if "fraction" in low or "/" in narr:
        visual = "fraction"
    elif "number line" in low or "line" in section_title.lower():
        visual = "number_line"
    return {
        "kind": "math_steps",
        "title": clean_heading(section_title) or "Mathematics",
        "steps": steps or [{"label": "Step 1", "expression": narr[:48]}],
        "visual": visual,
        "beat_index": beat_index,
    }


def _science_spec(narr: str, section_title: str) -> dict[str, Any]:
    parts = [p.strip() for p in re.split(r"(?:→|->|\bthen\b|[;•])", narr, flags=re.I) if p.strip()]
    if len(parts) < 2:
        parts = [p.strip() for p in re.split(r"[.]", narr) if p.strip()][:4]
    return {
        "kind": "process_diagram",
        "title": clean_heading(section_title) or "Process",
        "steps": [{"id": f"s{i+1}", "label": p[:60]} for i, p in enumerate(parts[:6])]
        or [{"id": "s1", "label": narr[:60]}],
    }


def _social_spec(narr: str, section_title: str) -> dict[str, Any]:
    title_l = section_title.lower()
    if "timeline" in title_l or "history" in title_l:
        years = re.findall(r"\b(?:1\d{3}|20\d{2}|BCE|CE|AD)\b", narr)
        events = [p.strip() for p in re.split(r"[.;]", narr) if p.strip()][:5]
        return {
            "kind": "timeline",
            "items": [
                {
                    "label": years[i] if i < len(years) else f"Event {i+1}",
                    "text": events[i][:70],
                }
                for i in range(len(events) or 1)
            ]
            or [{"label": "Then", "text": narr[:70]}],
        }
    m = re.search(r"\b([A-Z][a-z]+(?:\s[A-Z][a-z]+)?)\b", narr)
    return {
        "kind": "map_highlight",
        "place": m.group(1) if m else clean_heading(section_title),
        "route": [],
        "fact": narr[:140],
    }


def _gk_spec(narr: str, section_title: str) -> dict[str, Any]:
    from lib.educational_chapter.subject_animation import enrich_overlay_for_domain, DOMAIN_GK

    return enrich_overlay_for_domain(
        {},
        domain=DOMAIN_GK,
        narration=narr,
        section_title=section_title,
        beat_index=0,
    )


def _highlight_phrase(text: str) -> str:
    words = text.split()
    if len(words) <= 6:
        return text
    return " ".join(words[:8])


def render_structured_overlay(path: Path, spec: dict[str, Any]) -> Path:
    kind = spec.get("kind") or "lesson_card"
    if kind in {"vocabulary", "vocab_reveal"}:
        return _render_vocab_card(path, spec)
    if kind == "comprehension":
        return _render_comprehension_card(path, spec)
    if kind in {"grammar", "grammar_build"}:
        return _render_grammar_card(path, spec)
    if kind == "activity":
        return _render_activity_card(path, spec)
    if kind == "life_skills":
        return _render_life_skills_card(path, spec)
    if kind == "self_assessment":
        return _render_self_assessment_card(path, spec)
    if kind in {"math_steps", "process_diagram", "timeline", "map_highlight"} or str(kind).startswith("gk_"):
        # Remotion owns rich animation; Pillow fallback stays a readable card.
        return render_educational_overlay(
            path,
            heading=str(spec.get("title") or spec.get("heading") or kind.replace("_", " ").title()),
            body=str(
                spec.get("fact")
                or spec.get("question")
                or spec.get("statement")
                or spec.get("prompt")
                or spec.get("body")
                or ""
            )[:200],
        )
    return render_educational_overlay(
        path,
        heading=spec.get("heading") or "Lesson",
        body=spec.get("body") or "",
    )


def _render_vocab_card(path: Path, spec: dict[str, Any]) -> Path:
    w = PROJECT_RESOLUTION["target_width"]
    h = PROJECT_RESOLUTION["target_height"]
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([80, 120, w - 80, h - 120], radius=32, fill=(14, 28, 48, 235))
    word_font = _font(72)
    def_font = _font(36)
    word = str(spec.get("word") or "WORD")
    bbox = draw.textbbox((0, 0), word, font=word_font)
    draw.text(((w - (bbox[2] - bbox[0])) // 2, 180), word, font=word_font, fill=(255, 180, 80, 255))
    y = 280
    definition = str(spec.get("definition") or "")
    for line in _wrap(draw, definition, def_font, w - 240)[:4]:
        draw.text((120, y), line, font=def_font, fill=(240, 245, 250, 255))
        y += 44
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "PNG")
    return path


def _render_comprehension_card(path: Path, spec: dict[str, Any]) -> Path:
    w = PROJECT_RESOLUTION["target_width"]
    h = PROJECT_RESOLUTION["target_height"]
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    phase = spec.get("phase") or "question"
    panel_top = 140 if phase == "question" else 200
    draw.rounded_rectangle([100, panel_top, w - 100, h - 140], radius=28, fill=(18, 36, 58, 230))
    head_font = _font(40)
    body_font = _font(34)
    if phase == "question":
        draw.text((140, panel_top + 24), "Question", font=head_font, fill=(100, 210, 170, 255))
        text = str(spec.get("question") or "")
    elif phase == "answer":
        draw.text((140, panel_top + 24), "Answer", font=head_font, fill=(100, 210, 170, 255))
        text = str(spec.get("answer") or "")
    else:
        draw.text((140, panel_top + 24), "Think", font=head_font, fill=(100, 210, 170, 255))
        text = str(spec.get("question") or "")
    y = panel_top + 80
    for line in _wrap(draw, text, body_font, w - 280)[:5]:
        draw.text((140, y), line, font=body_font, fill=(245, 248, 252, 255))
        y += 42
    highlight = str(spec.get("highlight") or "")
    if highlight and phase == "answer":
        draw.rectangle([130, y + 8, w - 130, y + 52], fill=(70, 140, 100, 180))
        draw.text((140, y + 14), highlight[:70], font=body_font, fill=(255, 255, 255, 255))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "PNG")
    return path


def _render_grammar_card(path: Path, spec: dict[str, Any]) -> Path:
    w = PROJECT_RESOLUTION["target_width"]
    h = PROJECT_RESOLUTION["target_height"]
    img = Image.new("RGB", (w, h), (245, 248, 252))
    draw = ImageDraw.Draw(img)
    head_font = _font(44)
    ex_font = _font(40)
    draw.text((100, 80), str(spec.get("rule") or "Grammar"), font=head_font, fill=(20, 50, 90))
    y = 160
    for ex in spec.get("examples") or []:
        draw.rounded_rectangle([90, y, w - 90, y + 70], radius=16, fill=(230, 240, 255))
        draw.text((110, y + 14), str(ex), font=ex_font, fill=(30, 60, 110))
        y += 86
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "PNG")
    return path


def _render_activity_card(path: Path, spec: dict[str, Any]) -> Path:
    return render_educational_overlay(
        path,
        heading="Activity",
        body=str(spec.get("prompt") or "")[:200],
    )


def _render_life_skills_card(path: Path, spec: dict[str, Any]) -> Path:
    return render_educational_overlay(
        path,
        heading="Life Skills",
        body=str(spec.get("statement") or "")[:180],
    )


def _render_self_assessment_card(path: Path, spec: dict[str, Any]) -> Path:
    w = PROJECT_RESOLUTION["target_width"]
    h = PROJECT_RESOLUTION["target_height"]
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([120, 160, w - 120, h - 160], radius=28, fill=(16, 32, 52, 235))
    stmt_font = _font(38)
    btn_font = _font(32)
    stmt = str(spec.get("statement") or "I understand this lesson.")
    y = 200
    for line in _wrap(draw, stmt, stmt_font, w - 320)[:3]:
        draw.text((160, y), line, font=stmt_font, fill=(240, 245, 250, 255))
        y += 48
    bx = (w - 720) // 2
    by = h - 280
    for i, label in enumerate(["YES", "A LITTLE", "NO"]):
        x = bx + i * 250
        draw.rounded_rectangle([x, by, x + 220, by + 56], radius=14, fill=(50, 100, 140, 220))
        bbox = draw.textbbox((0, 0), label, font=btn_font)
        tw = bbox[2] - bbox[0]
        draw.text((x + (220 - tw) // 2, by + 10), label, font=btn_font, fill=(255, 255, 255, 255))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "PNG")
    return path


def render_chapter_opener(path: Path, *, title: str, subtitle: str) -> Path:
    return render_title_card(path, title=title, subtitle=subtitle)
