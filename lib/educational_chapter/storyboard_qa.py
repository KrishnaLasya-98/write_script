"""Storyboard QA — offline gate before any paid educational generation (Step 7).

Validates content accuracy, continuity, pacing, duplicate/missing shots,
prompt feasibility, audio-visual sync estimates, and learner-facing text rules.
"""

from __future__ import annotations

import re
from typing import Any

from lib.educational_chapter.subject_animation import (
    LEARNER_TEXT_RENDERER,
    assert_no_generative_learner_text,
)
from lib.qa.prompt_qa import PromptQAAgent

_WORD_RE = re.compile(r"[A-Za-z0-9']+")

_UNSAFE_VISUAL = re.compile(
    r"\b("
    r"gore|gory|bloodbath|dismember|decapitat|nude|naked|porn|sexual|"
    r"suicide|self[- ]harm|terrorist|torture|horror\s+kill"
    r")\b",
    re.I,
)


def _words(text: str) -> list[str]:
    return _WORD_RE.findall(text or "")


def _chapter_boards(storyboard: dict[str, Any]) -> list[dict[str, Any]]:
    if storyboard.get("kind") == "educational_book_storyboard":
        return list(storyboard.get("chapters") or [])
    return [storyboard]


def run_storyboard_qa(
    storyboard: dict[str, Any],
    *,
    teaching_plan: dict[str, Any] | None = None,
    textbook_lesson: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return QA report with status approved|requires_revision|rejected."""
    errors: list[str] = []
    warnings: list[str] = []
    checks: dict[str, Any] = {}
    prompt_agent = PromptQAAgent()

    boards = _chapter_boards(storyboard)
    if not boards:
        errors.append("storyboard has no chapters/shots")
        return _result("rejected", errors, warnings, checks)

    checks["chapter_count"] = len(boards)
    total_shots = 0
    seen_global_ids: set[str] = set()

    for board in boards:
        cid = board.get("chapter_id") or "?"
        shots = list(board.get("shots") or [])
        sections = list(board.get("sections") or [])
        totals = board.get("totals") or {}
        total_shots += len(shots)

        # ── missing / duplicate shots ────────────────────────────────
        if not shots:
            errors.append(f"{cid}: no shots in storyboard")
        shot_ids = [s.get("shot_id") for s in shots]
        if len(shot_ids) != len(set(shot_ids)):
            errors.append(f"{cid}: duplicate shot_id values in chapter")
        for sid in shot_ids:
            key = f"{cid}/{sid}"
            if key in seen_global_ids:
                errors.append(f"duplicate global shot key {key}")
            seen_global_ids.add(key)

        planned_sections = list(
            (board.get("source_of_truth") or {}).get("teaching_plan_sections") or []
        )
        section_ids = [s.get("section_id") for s in sections]
        for ps in planned_sections:
            if ps not in section_ids:
                errors.append(f"{cid}: teaching_plan section `{ps}` missing from storyboard")
        for sec in sections:
            expected = list(sec.get("shot_ids") or [])
            if int(sec.get("shot_count") or 0) != len(expected):
                errors.append(
                    f"{cid}/{sec.get('section_id')}: shot_count mismatch "
                    f"{sec.get('shot_count')} vs {len(expected)}"
                )
            if int(sec.get("shot_count") or 0) == 0:
                errors.append(f"{cid}/{sec.get('section_id')}: section has zero shots")

        if teaching_plan and len(boards) == 1:
            plan_ids = [s.get("id") for s in (teaching_plan.get("sections") or [])]
            for pid in plan_ids:
                if pid and pid not in section_ids:
                    errors.append(f"{cid}: plan section `{pid}` not covered by storyboard")

        # ── per-shot field completeness + learner text + continuity ──
        prior_chars: set[str] | None = None
        prior_env: str | None = None
        char_desc_lock: dict[str, str] = {}
        for shot in shots:
            sid = shot.get("shot_id") or "?"
            label = f"{cid}/{sid}"
            narr = ((shot.get("narration") or {}).get("text") or "").strip()
            vis = shot.get("visual") or {}
            timing = shot.get("timing") or {}
            pipe = shot.get("pipeline") or {}
            edu = (shot.get("educational_overlays") or {}).get("animation_plan") or {}
            cc = shot.get("closed_captions") or {}
            src = shot.get("source_mapping") or {}

            if not narr:
                errors.append(f"{label}: missing narration")
            if not vis.get("description") and not vis.get("image_prompt"):
                errors.append(f"{label}: missing visual description/image_prompt")
            if not vis.get("image_prompt"):
                errors.append(f"{label}: missing image_prompt")
            if not vis.get("video_prompt"):
                warnings.append(f"{label}: missing video_prompt")
            if not shot.get("camera"):
                errors.append(f"{label}: missing camera")
            if not shot.get("transition"):
                errors.append(f"{label}: missing transition")
            if not (shot.get("location") or {}).get("id") and not vis.get("environment"):
                errors.append(f"{label}: missing location")
            if not shot.get("image_prompt_intent") and not vis.get("description"):
                errors.append(f"{label}: missing image_prompt_intent")
            if not shot.get("wan_motion_intent") and not vis.get("video_prompt"):
                warnings.append(f"{label}: missing wan_motion_intent")
            if not (shot.get("action") or {}).get("summary") and not shot.get("characters"):
                warnings.append(f"{label}: missing action summary")
            if not src.get("section_id"):
                errors.append(f"{label}: missing source_mapping.section_id")
            if not (src.get("source_components") or src.get("section_source_excerpt")):
                warnings.append(f"{label}: weak source mapping (no components/excerpt)")

            # Hard rule: audio-led — no target_duration on shots
            if timing.get("no_target_duration") is False:
                errors.append(f"{label}: no_target_duration must be true (audio-led)")
            if "target_duration" in timing or timing.get("target_duration_seconds"):
                errors.append(f"{label}: target_duration is forbidden; timing is audio-led")

            # Learner-facing text rules
            if edu.get("generativeMediaRendersText"):
                errors.append(f"{label}: generativeMediaRendersText must be false")
            if edu.get("learnerTextRenderer") not in {
                None,
                "",
                LEARNER_TEXT_RENDERER,
                "hyperframes_deterministic",
            }:
                errors.append(f"{label}: invalid learnerTextRenderer")
            try:
                assert_no_generative_learner_text(
                    {
                        "generativeMediaRendersText": edu.get(
                            "generativeMediaRendersText", False
                        ),
                        "learnerTextRenderer": edu.get("learnerTextRenderer")
                        or LEARNER_TEXT_RENDERER,
                    }
                )
            except ValueError as exc:
                errors.append(f"{label}: {exc}")

            img_p = str(vis.get("image_prompt") or "")
            vid_p = str(vis.get("video_prompt") or "")
            desc_p = str(vis.get("description") or "")
            intent_p = str(shot.get("image_prompt_intent") or "")
            blob = f"{img_p}\n{vid_p}\n{desc_p}\n{intent_p}\n{narr}"
            # Baked learner text in generative prompts.
            # Scrub anti-text / Remotion-ownership clauses so "no subtitles" / "subtitles … Remotion"
            # do not false-positive.
            img_scrubbed = re.sub(
                r"\b(?:no|without|zero|absolutely no)\s+"
                r"(?:text|letters|words|captions?|subtitles?|speech bubbles?|signs?|"
                r"writing|logos?|watermarks?)\b",
                " ",
                img_p.lower(),
            )
            img_scrubbed = re.sub(
                r"\b(?:titles?|questions?|answers?|vocabulary|grammar|labels?|"
                r"subtitles?|cc|closed captions?)\b[^.]{0,120}\bremotion\b",
                " ",
                img_scrubbed,
            )
            for bad in (
                "closed caption",
                "lower third",
                "write the word",
                "text overlay saying",
                "on-screen text",
                "caption that says",
                "burn in the text",
                "paint the words",
            ):
                if bad in img_scrubbed:
                    errors.append(
                        f"{label}: image_prompt appears to request on-image text ({bad})"
                    )

            # Text leakage: long narration phrases must not appear in image prompts
            narr_clean = " ".join(_words(narr))
            img_words = " ".join(_words(img_p)).lower()
            if len(narr_clean.split()) >= 8:
                # First 8 narration words as a phrase check
                phrase = " ".join(_words(narr)[:8]).lower()
                if phrase and phrase in img_words:
                    errors.append(
                        f"{label}: narration leaked into image_prompt "
                        "(learner text must stay Remotion-only)"
                    )

            # Unsupported / missing visual type
            vtype = str(vis.get("visual_type") or "").strip()
            if not vtype:
                errors.append(f"{label}: missing visual_type")
            elif vtype.upper() in {"UNSUPPORTED", "UNKNOWN", "TODO"}:
                errors.append(f"{label}: unsupported visual_type `{vtype}`")

            # Character continuity: same id must keep same canonical description
            for c in shot.get("characters") or []:
                cid = c.get("character_id")
                desc = (c.get("canonical_description") or "").strip()
                if cid and desc:
                    prev_desc = char_desc_lock.get(str(cid))
                    if prev_desc and prev_desc != desc[:160]:
                        errors.append(
                            f"{label}: character continuity break for {cid} "
                            "(canonical_description changed across shots)"
                        )
                    char_desc_lock[str(cid)] = desc[:160]

            unsafe = _UNSAFE_VISUAL.search(blob)
            if unsafe:
                errors.append(
                    f"{label}: unsafe/inappropriate visual language ({unsafe.group(0)})"
                )

            if cc.get("renderer") != LEARNER_TEXT_RENDERER:
                warnings.append(f"{label}: CC renderer should be {LEARNER_TEXT_RENDERER}")
            if cc.get("channel") != "closed_caption":
                errors.append(f"{label}: CC channel must be closed_caption")

            # Pacing / AV sync estimates
            dur = float(timing.get("estimated_duration_seconds") or 0)
            wcount = len(_words(narr))
            if dur < 1.2:
                errors.append(f"{label}: estimated duration too short ({dur}s)")
            if dur > 45:
                warnings.append(f"{label}: estimated duration very long ({dur}s)")
            if wcount and dur > 0:
                rate = wcount / dur
                if rate > 4.5:
                    warnings.append(
                        f"{label}: narration may be too dense for duration "
                        f"({wcount} words / {dur}s)"
                    )
                if rate < 0.6 and wcount > 3:
                    warnings.append(
                        f"{label}: narration may leave empty AV gap "
                        f"({wcount} words / {dur}s)"
                    )
            cue_n = int(cc.get("cue_count_estimated") or 0)
            if wcount and cue_n and abs(cue_n - wcount) > max(2, wcount // 5):
                warnings.append(
                    f"{label}: CC cue estimate ({cue_n}) diverges from word count ({wcount})"
                )

            # Continuity
            chars = {c.get("character_id") for c in (shot.get("characters") or []) if c.get("character_id")}
            env = str(vis.get("environment") or "")
            if prior_chars is not None and chars and prior_chars and chars.isdisjoint(prior_chars):
                # Not always an error — warn on abrupt full cast swap in story sections
                if (shot.get("intents") or {}).get("narrative") in {
                    "action",
                    "dialogue",
                    "reveal",
                    "reaction",
                }:
                    warnings.append(
                        f"{label}: full cast change from prior shot ({prior_chars} → {chars})"
                    )
            if prior_env and env and env != prior_env and not chars:
                warnings.append(f"{label}: location jump without characters ({prior_env} → {env})")
            if chars:
                prior_chars = chars
            if env:
                prior_env = env

            # Prompt feasibility (offline Prompt QA)
            qa = prompt_agent.review_shot_prompt(
                shot_spec={
                    "shot_id": sid,
                    "characters": [c.get("character_id") for c in (shot.get("characters") or [])],
                    "environment": env,
                    "visual_type": vis.get("visual_type"),
                    "camera": shot.get("camera"),
                    "generation": {
                        "image_model": (pipe.get("image") or {}).get("model"),
                        "video_model": (pipe.get("video") or {}).get("model"),
                    },
                },
                adapted_prompt={
                    "image_prompt": vis.get("image_prompt") or "",
                    "video_prompt": vis.get("video_prompt") or "",
                },
                textbook_lesson=textbook_lesson,
                source_grounding={
                    "lesson_text": (src.get("section_source_excerpt") or "")[:2000],
                    "section_source_text": (src.get("section_source_excerpt") or "")[:2000],
                    "character_ids": list(chars),
                    "location_ids": [env] if env else [],
                    "lesson_title": src.get("lesson_title") or "",
                },
            )
            if qa.status == "rejected":
                for msg in qa.critical_messages():
                    errors.append(f"{label} prompt_qa: {msg}")
            elif qa.status == "requires_revision":
                for f in qa.findings:
                    if f.get("severity") in {"critical", "warning"}:
                        warnings.append(f"{label} prompt_qa: {f.get('message')}")

            # Pipeline routing present
            if not (pipe.get("image") or {}).get("model"):
                errors.append(f"{label}: missing Qwen/image pipeline model")
            if not (pipe.get("remotion") or {}).get("learnerTextRenderer"):
                errors.append(f"{label}: missing Remotion learner text renderer")

        checks[f"{cid}.shot_count"] = len(shots)
        checks[f"{cid}.section_count"] = len(sections)
        checks[f"{cid}.estimated_duration_seconds"] = totals.get(
            "estimated_duration_seconds"
        )

        if board.get("paid_generation"):
            errors.append(f"{cid}: storyboard must have paid_generation=false at Step 7")
        if board.get("learner_text_renderer") != LEARNER_TEXT_RENDERER:
            warnings.append(
                f"{cid}: learner_text_renderer expected {LEARNER_TEXT_RENDERER}"
            )

    checks["total_shots"] = total_shots
    if total_shots == 0:
        errors.append("book/chapter storyboard has zero shots")

    status = "approved"
    if errors:
        status = "rejected"
    elif warnings:
        status = "requires_revision"

    return _result(status, errors, warnings, checks)


def _result(
    status: str,
    errors: list[str],
    warnings: list[str],
    checks: dict[str, Any],
) -> dict[str, Any]:
    return {
        "version": "1.0",
        "status": status,
        "passed": status == "approved",
        "blocking": status == "rejected",
        "errors": errors,
        "warnings": warnings,
        "checks": checks,
        "paid_api_called": False,
    }
