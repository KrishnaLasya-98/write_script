"""Rewrite textbook lines into speakable TTS without changing on-screen captions.

Captions keep the source wording. Audio gets a pronunciation-safe spoken form
when formulas, symbols, or hard names would make Piper sound robotic or wrong.
"""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any

_DEBUG_LOG = r"d:\video_pipeline\write_script\debug-23190e.log"

# Spoken respellings Piper mishandles as textbook tokens.
_PRONUNCIATION = (
    (re.compile(r"\bSwamiji\b", re.I), "Swami-jee"),
    (re.compile(r"\bDarshan\b", re.I), "Dar-shun"),
    (re.compile(r"\bGanges\b", re.I), "Gan-jeez"),
    (re.compile(r"\bdevotees\b", re.I), "dev-oh-tees"),
    (re.compile(r"\bdevotee\b", re.I), "dev-oh-tee"),
    (re.compile(r"\bsyllabic\b", re.I), "sih-lab-ik"),
)

_EG = re.compile(r"\b(e\.g\.|eg)\s*:?", re.I)
_ER_PLUS_THAN = re.compile(r"\+\s*er\s*\+\s*(?=than\b)", re.I)
_PLUS_ER = re.compile(r"\+\s*er\b", re.I)
_PLUS_EST = re.compile(r"\+\s*est\b", re.I)
_EQUALS = re.compile(r"\s*=\s*")
_BLANK = re.compile(r"_{3,}")
_UM = re.compile(r"Um\s*[.…]+", re.I)
_THE_GOD = re.compile(r"\bthe God\b")
_DUP_STORY = re.compile(
    r"(?i)^(Story\s*[—\-–]\s*Part\s+(\d+))\s*:\s*\1$"
)


def _agent_log(
    hypothesis_id: str,
    location: str,
    message: str,
    data: dict[str, Any],
    *,
    run_id: str = "pre-fix",
) -> None:
    # #region agent log
    payload = {
        "sessionId": "23190e",
        "runId": run_id,
        "hypothesisId": hypothesis_id,
        "location": location,
        "message": message,
        "data": data,
        "timestamp": int(time.time() * 1000),
    }
    try:
        with open(_DEBUG_LOG, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except OSError:
        pass
    # #endregion


def _is_story_section(section_title: str) -> bool:
    t = (section_title or "").lower()
    return "story" in t or "read and enjoy" in t


def _is_grammar_section(section_title: str, text: str) -> bool:
    t = (section_title or "").lower()
    if "grammar" in t:
        return True
    return bool(re.search(r"\+\s*e(r|st)\b", text, re.I) or re.search(r"\ber\s*\+", text, re.I))


def _expand_grammar_formulas(text: str) -> tuple[str, list[str]]:
    reasons: list[str] = []
    out = text
    if _ER_PLUS_THAN.search(out):
        out = _ER_PLUS_THAN.sub(" plus E R ", out)
        reasons.append("er_plus_than")
    if _PLUS_ER.search(out):
        out = _PLUS_ER.sub(" plus E R ", out)
        reasons.append("plus_er")
    if _PLUS_EST.search(out):
        out = _PLUS_EST.sub(" plus E S T ", out)
        reasons.append("plus_est")
    if _EQUALS.search(out) and re.search(r"[A-Za-z]\s*=\s*[A-Za-z]", out):
        out = _EQUALS.sub(" equals ", out)
        reasons.append("equals")
    if _EG.search(out):
        out = _EG.sub(" for example, ", out)
        reasons.append("eg")
    if _BLANK.search(out):
        out = _BLANK.sub(" blank ", out)
        reasons.append("blank")
    return out, reasons


def _pronounce_hard_words(text: str) -> tuple[str, list[str]]:
    reasons: list[str] = []
    out = text
    for pat, spoken in _PRONUNCIATION:
        if pat.search(out):
            out = pat.sub(spoken, out)
            reasons.append(f"pronounce:{spoken}")
    return out, reasons


def _oralize_story(text: str) -> tuple[str, list[str]]:
    """Light spoken storytelling — same meaning, easier to hear."""
    reasons: list[str] = []
    out = text
    if _UM.search(out):
        out = _UM.sub("Um... ", out)
        reasons.append("um_pause")
    if _THE_GOD.search(out):
        out = _THE_GOD.sub("God", out)
        reasons.append("the_god")
    out = out.replace("…", "... ")
    out = re.sub(r'["“”]+', "", out)
    # Piper reads nested quotes as noise; keep the spoken line.
    if re.search(r"(?i)^Once there lived", out):
        out = re.sub(r"(?i)^Once there lived", "Once, there lived", out, count=1)
        reasons.append("story_open")
    out = re.sub(r"\s+", " ", out).strip()
    return out, reasons


def _clean_title_for_speech(text: str) -> str:
    m = _DUP_STORY.match(text.strip())
    if m:
        return f"Story, part {m.group(2)}."
    t = re.sub(r"\s*[—\-–]\s*", ", ", text)
    t = re.sub(r"\s*:\s*", ". ", t)
    t = re.sub(r"\s+", " ", t).strip()
    if t and t[-1] not in ".!?":
        t += "."
    return t


def rewrite_for_tts(
    text: str,
    *,
    section_title: str = "",
    is_title: bool = False,
    log: bool = True,
) -> dict[str, Any]:
    """Return spoken text plus whether/why a rewrite happened.

    On-screen captions must keep the original ``text``.
    """
    original = (text or "").strip()
    if not original:
        return {
            "spoken": "Pause.",
            "original": original,
            "did_rewrite": True,
            "reasons": ["empty"],
        }

    spoken = original
    reasons: list[str] = []

    if is_title:
        spoken = _clean_title_for_speech(spoken)
        if spoken != original:
            reasons.append("title_clean")

    # Read and Enjoy / story: speak the textbook line as written (whitespace only).
    if _is_story_section(section_title) and not is_title:
        spoken = re.sub(r"\s+", " ", spoken).strip()
        spoken = re.sub(r"\s+,", ",", spoken)
        did = spoken != original
        result = {
            "spoken": spoken or original,
            "original": original,
            "did_rewrite": did,
            "reasons": reasons + (["whitespace"] if did else []),
            "section_title": section_title,
            "is_title": is_title,
            "grammar_section": False,
        }
        if log:
            _agent_log(
                "B",
                "spoken_text.py:rewrite_for_tts",
                "story TTS verbatim (no oralize)",
                {
                    "original": original[:400],
                    "spoken": spoken[:400],
                    "did_rewrite": did,
                    "section_title": section_title,
                },
            )
        return result

    g_out, g_reasons = _expand_grammar_formulas(spoken)
    spoken, reasons = g_out, reasons + g_reasons

    p_out, p_reasons = _pronounce_hard_words(spoken)
    spoken, reasons = p_out, reasons + p_reasons

    spoken = re.sub(r"\s+", " ", spoken).strip()
    spoken = re.sub(r"\s+,", ",", spoken)
    did = spoken != original
    result = {
        "spoken": spoken or original,
        "original": original,
        "did_rewrite": did,
        "reasons": reasons,
        "section_title": section_title,
        "is_title": is_title,
        "grammar_section": _is_grammar_section(section_title, original),
    }
    if log:
        _agent_log(
            "A" if result["grammar_section"] or "plus_er" in reasons else "B",
            "spoken_text.py:rewrite_for_tts",
            "tts rewrite decision",
            {
                "original": original[:400],
                "spoken": spoken[:400],
                "did_rewrite": did,
                "reasons": reasons,
                "section_title": section_title,
                "is_title": is_title,
            },
        )
    return result


# Piper has no SSML / instructions field. The "TTS prompt" is the spoken line
# itself: phonetic spelling, short sentences, commas for breath. See:
# ElevenLabs skill (phonetic dashes, never use "..." as a pause),
# Azure neural (friendly teacher register), OpenAI gpt-4o-mini-tts instructions.
TTS_ANALYST_SYSTEM = """You are a Grade-4 English audio editor for Piper TTS.

Piper is a local neural voice. It has NO SSML and NO style prompt.
It only reads the words you output. Your job is to ANALYZE the source line
and rewrite it for speech when needed.

Delivery (prompting style for this voice):
- Warm, energetic classroom storyteller — not a robot reading a textbook.
- Short sentences. Commas for breath. Periods between ideas.
- Never use an ellipsis (...) as a pause; Piper may say "dot dot dot".
- Spell hard names so Piper can say them: Swamiji → Swami-jee, Darshan → Dar-shun, Ganges → Gan-jeez.
- Grammar suffixes must be spoken as letters: "+ er" → "plus E R", "+ est" → "plus E S T", "=" → "equals", "e.g." → "for example", "___" → "blank".
- Do not dump table headers. Turn "Young Younger Youngest" into "Young, younger, youngest."
- Keep the same meaning. Do not add new story facts.
- If the line is already easy to say, return it unchanged.

Return JSON only:
{"spoken": "<line the narrator should say>", "changed": true, "why": "<one short reason>"}
"""

_LLM_CACHE: dict[str, dict[str, Any]] = {}


def _llm_enabled() -> bool:
    return os.environ.get("EDUCATIONAL_TTS_LLM", "1").strip() not in {"0", "false", "no"}


def _parse_llm_json(raw: str) -> dict[str, Any] | None:
    t = (raw or "").strip()
    if t.startswith("```"):
        t = re.sub(r"^```(?:json)?\s*", "", t)
        t = re.sub(r"\s*```$", "", t)
    try:
        data = json.loads(t)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", t, re.S)
        if not m:
            return None
        try:
            data = json.loads(m.group(0))
        except json.JSONDecodeError:
            return None
    if not isinstance(data, dict):
        return None
    spoken = str(data.get("spoken") or "").strip()
    if not spoken:
        return None
    return {
        "spoken": spoken,
        "changed": bool(data.get("changed")),
        "why": str(data.get("why") or ""),
    }


def _llm_refine_spoken(
    original: str,
    draft_spoken: str,
    *,
    section_title: str,
    is_title: bool,
) -> dict[str, Any]:
    """Ask ModelsLab chat to analyze/correct the line before TTS. Fail open."""
    from lib.env_loader import load_env

    load_env()
    api_key = os.environ.get("MODELSLAB_API_KEY", "").strip()
    if not api_key:
        _agent_log(
            "E",
            "spoken_text.py:_llm_refine_spoken",
            "llm skipped — no MODELSLAB_API_KEY",
            {"section_title": section_title},
        )
        return {"ok": False, "reason": "no_api_key"}

    cache_key = f"{section_title}|{int(is_title)}|{original}"
    if cache_key in _LLM_CACHE:
        hit = dict(_LLM_CACHE[cache_key])
        hit["cached"] = True
        return hit

    kind = "title" if is_title else (
        "grammar" if _is_grammar_section(section_title, original) else (
            "story" if _is_story_section(section_title) else "lesson"
        )
    )
    user = (
        f"Section type: {kind}\n"
        f"Section title: {section_title or '(none)'}\n"
        f"SOURCE (do not change meaning):\n{original}\n\n"
        f"RULE DRAFT (may already expand grammar):\n{draft_spoken}\n"
    )
    model = os.environ.get(
        "EDUCATIONAL_TTS_LLM_MODEL", "meta-llama-3-8B-instruct"
    ).strip()
    try:
        import requests

        resp = requests.post(
            "https://modelslab.com/api/v7/llm/chat/completions",
            json={
                "key": api_key,
                "model_id": model,
                "messages": [
                    {"role": "system", "content": TTS_ANALYST_SYSTEM},
                    {"role": "user", "content": user},
                ],
                "max_tokens": 400,
                "temperature": 0.2,
                "response_format": {"type": "json_object"},
            },
            timeout=25,
        )
        payload = resp.json()
        raw = ""
        if isinstance(payload, dict):
            choices = payload.get("choices") or []
            if choices:
                raw = str((choices[0].get("message") or {}).get("content") or "")
            elif payload.get("status") == "error":
                raise RuntimeError(str(payload.get("message") or "llm error"))
        parsed = _parse_llm_json(raw)
        if not parsed:
            _agent_log(
                "B",
                "spoken_text.py:_llm_refine_spoken",
                "llm parse failed",
                {"raw": raw[:300], "http": resp.status_code},
            )
            return {"ok": False, "reason": "parse_failed"}
        result = {"ok": True, "cached": False, "model": model, **parsed}
        _LLM_CACHE[cache_key] = result
        _agent_log(
            "B",
            "spoken_text.py:_llm_refine_spoken",
            "llm refined spoken line",
            {
                "original": original[:300],
                "spoken": parsed["spoken"][:300],
                "changed": parsed["changed"],
                "why": parsed["why"],
                "kind": kind,
            },
        )
        return result
    except Exception as exc:
        _agent_log(
            "E",
            "spoken_text.py:_llm_refine_spoken",
            "llm refine failed — using rule draft",
            {"error": str(exc)[:240], "section_title": section_title},
        )
        return {"ok": False, "reason": str(exc)[:240]}


def prepare_spoken_line(
    text: str,
    *,
    section_title: str = "",
    is_title: bool = False,
    use_llm: bool | None = None,
) -> dict[str, Any]:
    """Analyze and correct a line for TTS. Captions must keep ``text``.

    1. Rule rewrite (grammar formulas, names, titles)
    2. Optional LLM analyze/correct (ModelsLab chat)
    3. Rule rewrite again so +er / names cannot slip through
    """
    if use_llm is None:
        # Never LLM-rewrite textbook story / Read and Enjoy.
        if _is_story_section(section_title) and not is_title:
            use_llm = False
        else:
            use_llm = _llm_enabled()

    rules = rewrite_for_tts(
        text, section_title=section_title, is_title=is_title, log=True
    )
    spoken = rules["spoken"]
    llm = {"ok": False, "reason": "skipped"}
    if use_llm:
        llm = _llm_refine_spoken(
            text,
            spoken,
            section_title=section_title,
            is_title=is_title,
        )
        if llm.get("ok") and llm.get("spoken"):
            spoken = str(llm["spoken"])

    safety = rewrite_for_tts(
        spoken, section_title=section_title, is_title=is_title, log=False
    )
    spoken = safety["spoken"]
    result = {
        "original": (text or "").strip(),
        "spoken": spoken,
        "did_rewrite": spoken != (text or "").strip(),
        "rule_reasons": rules.get("reasons") or [],
        "safety_reasons": safety.get("reasons") or [],
        "llm": {k: llm.get(k) for k in ("ok", "reason", "changed", "why", "model", "cached")},
        "section_title": section_title,
        "is_title": is_title,
        "grammar_section": _is_grammar_section(section_title, text or ""),
    }
    _agent_log(
        "D",
        "spoken_text.py:prepare_spoken_line",
        "final spoken vs caption original",
        {
            "caption_original": result["original"][:300],
            "tts_spoken": spoken[:300],
            "did_rewrite": result["did_rewrite"],
            "llm_ok": bool(llm.get("ok")),
            "section_title": section_title,
            "is_title": is_title,
        },
        run_id="pre-fix",
    )
    return result
