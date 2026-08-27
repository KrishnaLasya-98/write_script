"""Prompt QA agent for pre-generation quality review.

Every paid generation call must go through this agent first. It reviews the
**adapted** image and video prompts (whatever the model-specific adapter
produced) against source grounding pulled from the textbook lesson and shot
spec. Failures block generation; warnings surface in the section report.

Design principles
-----------------
* Model-agnostic: this file must not import anything from
  ``tools/video/modelslab_video`` or ``tools/graphics/modelslab_image``.
  All model-specific behavior lives in ``lib.capabilities.prompt_adapter``.
* Source-grounded: hallucination and character-continuity checks compare
  the prompt against real textbook/lesson content, not just keyword
  heuristics on the shot spec.
* Reviews BOTH prompts: an old version of this agent only reviewed
  ``image_prompt``; ``video_prompt`` was slipping through to Wan 2.2 with
  no check.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Literal


# ─────────────────────────────────────────────────────────────────────────────
# Public data model
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class PromptQAResult:
    """Result of prompt quality review.

    Attributes
    ----------
    shot_id
        Identifier for the reviewed shot.
    status
        Overall gate decision. ``rejected`` blocks all generation; any other
        value permits generation.
    findings
        Every issue detected, tagged with ``severity`` (``critical`` /
        ``warning`` / ``info``) and the ``prompt`` it applies to
        (``image`` / ``video`` / ``both``).
    confidence
        A 0.0–1.0 score used for logs; not enforced.
    """

    shot_id: str
    status: Literal["approved", "requires_revision", "rejected"]
    findings: list[dict] = field(default_factory=list)
    confidence: float = 1.0

    def is_blocking(self) -> bool:
        return self.status == "rejected"

    def has_critical_issues(self) -> bool:
        return any(f.get("severity") == "critical" for f in self.findings)

    def critical_messages(self, *, prompt_kind: str | None = None) -> list[str]:
        """Return critical messages, optionally filtered to one prompt kind."""
        out = []
        for f in self.findings:
            if f.get("severity") != "critical":
                continue
            if prompt_kind and f.get("prompt") not in (prompt_kind, "both"):
                continue
            out.append(f.get("message", ""))
        return out

    def to_dict(self) -> dict[str, Any]:
        return {
            "shot_id": self.shot_id,
            "status": self.status,
            "confidence": self.confidence,
            "findings": list(self.findings),
        }


# ─────────────────────────────────────────────────────────────────────────────
# Rule tables (declarative so unit tests can inspect / extend them)
# ─────────────────────────────────────────────────────────────────────────────

# Age-inappropriate keywords for Grade 4 (9–10 y/o).
INAPPROPRIATE_KEYWORDS = frozenset({
    "scary", "frightening", "terrifying", "horrifying",
    "violent", "blood", "gore", "weapon", "gun", "knife",
    "romantic", "kiss", "kissing", "dating",
    "alcohol", "drunk", "beer", "wine",
    "death", "dying", "dead", "killed",
    "adult", "mature", "explicit",
    "nude", "naked",
})

# Terms that indicate the prompt is asking the model to bake text into
# the image (Qwen forbidden — captions and titles are burned later).
BAKED_TEXT_TERMS = frozenset({
    "text saying", "text reading", "sign reading", "sign saying",
    "sign that says", "sign that reads", "sign with the words",
    "the word ", "the words ", "the letters ", "spelling out",
    "written on", "labelled", "labeled", "caption reading",
    "subtitle reading", "banner reading",
    "text overlay", "text bubble", "speech bubble",
    "typography", "handwriting reads",
})

# Motion / camera cues acceptable for Wan 2.2 video prompts.
CAMERA_MOTION_CUES = frozenset({
    "push", "pull", "zoom", "dolly", "pan", "tilt", "orbit",
    "handheld", "tracking", "static camera", "camera stays",
    "slow motion", "time lapse",
})

SUBJECT_MOTION_CUES = frozenset({
    "walk", "walks", "walking", "run", "runs", "running",
    "jump", "jumps", "jumping", "turn", "turns", "turning",
    "look", "looks", "looking", "reach", "reaches", "reaching",
    "point", "points", "pointing", "wave", "waves", "waving",
    "gesture", "gestures", "smile", "smiles", "smiling",
    "nod", "nods", "sit", "sits", "sitting", "stand", "stands",
    "standing", "open", "opens", "opening", "close", "closes",
    "moving", "sway", "flow", "drift", "float", "rise",
    "fall", "falling", "spin", "rotate", "dance",
    "talk", "talks", "talking", "speak", "speaks", "speaking",
    "mouth", "nodding", "glance", "reacts",
})


# ─────────────────────────────────────────────────────────────────────────────
# QA agent
# ─────────────────────────────────────────────────────────────────────────────

class PromptQAAgent:
    """Independent prompt review before any paid generation call.

    ``review_shot_prompt`` is the entry point. It runs six check families
    against both the image and video prompts and returns a
    :class:`PromptQAResult` with a ``rejected`` / ``requires_revision`` /
    ``approved`` gate decision.
    """

    # Char limits per model. Kept generic (image ≤ 700, video ≤ 500) plus
    # a Wan 2.2 tightening (≤ 220) applied conditionally.
    IMAGE_PROMPT_HARD_LIMIT = 700
    VIDEO_PROMPT_HARD_LIMIT = 500
    WAN22_VIDEO_PROMPT_SOFT_LIMIT = 220

    def __init__(
        self,
        *,
        inappropriate_keywords: frozenset[str] | None = None,
        baked_text_terms: frozenset[str] | None = None,
    ) -> None:
        self.inappropriate_keywords = inappropriate_keywords or INAPPROPRIATE_KEYWORDS
        self.baked_text_terms = baked_text_terms or BAKED_TEXT_TERMS

    # ── public entry point ─────────────────────────────────────────────

    def review_shot_prompt(
        self,
        *,
        shot_spec: dict[str, Any],
        adapted_prompt: dict[str, str],
        textbook_lesson: dict[str, Any] | None = None,
        teaching_section: dict[str, Any] | None = None,
        source_grounding: dict[str, Any] | None = None,
    ) -> PromptQAResult:
        """Review adapted prompts before generation.

        Parameters
        ----------
        shot_spec
            The shot dict (must include ``shot_id``; usually includes
            ``characters``, ``environment``, ``generation``, ``camera``).
        adapted_prompt
            Must contain either ``image_prompt`` or ``video_prompt`` (or
            both). Prompts absent from the dict are skipped, not treated
            as empty errors.
        textbook_lesson
            Full textbook lesson artifact (optional; used to derive
            ``source_grounding`` if not supplied).
        teaching_section
            Section from the teaching plan (optional).
        source_grounding
            Pre-computed grounding data. If supplied, this is authoritative
            and ``textbook_lesson`` is not re-parsed. Expected shape::

                {
                    "lesson_text": str,
                    "section_source_text": str,
                    "character_ids": list[str],
                    "location_ids": list[str],
                    "lesson_title": str,
                }
        """
        teaching_section = teaching_section or {}
        grounding = source_grounding or self._derive_grounding(
            textbook_lesson or {}, teaching_section
        )

        findings: list[dict] = []

        # Runs the same check on each provided prompt, tagging findings
        # with which prompt they apply to.
        for kind in ("image", "video"):
            key = f"{kind}_prompt"
            prompt = adapted_prompt.get(key)
            if prompt is None:
                continue
            if not isinstance(prompt, str):
                findings.append(self._finding(
                    "critical", "invalid_prompt_type", kind,
                    f"{key} is not a string (got {type(prompt).__name__})",
                    "Ensure the adapter returns a string.",
                ))
                continue
            findings.extend(self._check_age_appropriateness(prompt, kind))
            findings.extend(self._check_source_grounding(prompt, kind, grounding))
            findings.extend(self._check_character_continuity(
                prompt, kind, shot_spec, grounding
            ))

        # Model-specific compatibility (may depend on both prompts).
        findings.extend(self._check_qwen_image_compatibility(
            shot_spec, adapted_prompt.get("image_prompt")
        ))
        findings.extend(self._check_wan22_video_compatibility(
            shot_spec, adapted_prompt.get("video_prompt")
        ))
        findings.extend(self._check_i2v_requirements(shot_spec, adapted_prompt))

        # Gate decision.
        critical = sum(1 for f in findings if f.get("severity") == "critical")
        warnings = sum(1 for f in findings if f.get("severity") == "warning")
        if critical > 0:
            status: Literal["rejected", "requires_revision", "approved"] = "rejected"
        elif warnings > 5:
            status = "requires_revision"
        else:
            status = "approved"

        return PromptQAResult(
            shot_id=str(shot_spec.get("shot_id", "unknown")),
            status=status,
            findings=findings,
            confidence=self._confidence(findings),
        )

    # ── check families ─────────────────────────────────────────────────

    def _check_age_appropriateness(
        self, prompt: str, kind: str
    ) -> list[dict]:
        """Flag age-inappropriate keywords for Grade 4."""
        text = prompt.lower()
        hits = [
            kw for kw in self.inappropriate_keywords
            if re.search(r"\b" + re.escape(kw) + r"\b", text)
        ]
        if not hits:
            return []
        return [self._finding(
            "critical", "age_inappropriate", kind,
            f"{kind}_prompt contains inappropriate keywords for Grade 4: "
            f"{sorted(hits)}",
            "Remove or replace with age-appropriate alternatives.",
        )]

    def _check_source_grounding(
        self,
        prompt: str,
        kind: str,
        grounding: dict[str, Any],
    ) -> list[dict]:
        """Real source-grounded hallucination check.

        Extracts multi-word capitalized names from the prompt (a proxy for
        entities) and complains when none of them appear anywhere in the
        lesson text, section text, or the shot's own narration.

        Notes
        -----
        Single capitalized words at sentence starts are ignored to avoid
        false positives.
        """
        lesson_text = (grounding.get("lesson_text") or "").lower()
        section_text = (grounding.get("section_source_text") or "").lower()
        extra_names = " ".join(
            str(n) for n in (
                list(grounding.get("character_names") or [])
                + list(grounding.get("location_names") or [])
            )
        ).lower()
        haystack = f"{lesson_text} {section_text} {extra_names}"
        if not haystack.strip():
            return []  # no grounding available → don't fabricate findings

        # Find name-shaped tokens. Skip common English capitalized starters
        # ("The", "A", "An", …) — those are grammar, not proper nouns.
        stopwords = {
            "The", "A", "An", "This", "That", "These", "Those",
            "He", "She", "It", "They", "Then", "There", "Here",
            "Shot", "Scene", "Camera", "Close", "Wide", "Medium",
            "Grade", "English", "Indian", "Warm", "Cool", "Soft",
            "Silent", "No", "All", "One", "Two",
            "Three", "Four", "Five", "Kids", "Children", "Boys",
            "Girls", "Group",
            # Prompt-structure labels from the base builders (not entities).
            "Action", "Cast", "Character", "Characters", "Framing",
            "Locked", "Mood", "Preserve", "Subjects", "Location",
            "Presenter", "Educational", "Picture", "Reference",
            "Primary", "Identity", "Staging", "Visual", "Style",
            "Quality", "Professional", "Detailed", "Lighting",
            "Natural", "Cinematic", "Storybook", "Illustration",
            "Setting", "Exactly", "Exact", "Same", "Faces",
            # Style-bible / Remotion ownership clauses (Step 7/8 prompts).
            "Match", "Remotion", "Simple", "Silent", "Absolutely",
            "Titles", "Questions", "Answers", "Vocabulary", "Grammar",
            "Labels", "Subtitles", "Never", "Added", "Later", "Zero",
            "Painted", "Into", "Image", "Model", "Finish", "Bible",
            "Adapt", "Emotion", "Textbook", "Only", "Do", "Not",
            "Recreate", "Stills", "Diagram", "Paper", "Cards",
            "Chalkboard", "Duplicate", "Classroom", "Presentation",
            "Pose", "Stage", "Lesson", "Cast", "Primary", "Motion",
            "Body", "Hands", "Environment", "Stable", "Camera",
            "Slowly", "Pushing", "Forward", "Gentle", "Meaningful",
            "Expressive", "Indian", "School", "Children", "Detailed",
            "Painted", "Environments", "Directional", "Window",
            "Light", "Soft", "Shadows", "Shallow", "Depth", "Field",
            "Foreground", "Subject", "Background", "Polished",
            "Animation", "Setting", "Watermark", "Logo",
        }
        candidates = re.findall(r"\b[A-Z][a-zA-Z]{2,}\b", prompt)
        suspect: list[str] = []
        for candidate in candidates:
            if candidate.isupper():
                continue
            if candidate in stopwords:
                continue
            if candidate.lower() in haystack:
                continue
            # Grounding cue: character/location IDs may embed the name.
            if any(
                candidate.lower() in cid.lower()
                for cid in grounding.get("character_ids", [])
                + grounding.get("location_ids", [])
            ):
                continue
            suspect.append(candidate)

        if not suspect:
            return []

        # 1-off names are warnings, ≥3 unknowns is critical.
        severity = "critical" if len(set(suspect)) >= 3 else "warning"
        return [self._finding(
            severity, "potential_hallucination", kind,
            f"{kind}_prompt references entities absent from lesson/section: "
            f"{sorted(set(suspect))[:6]}",
            "Verify these names appear in the textbook, or remove them.",
        )]

    def _check_character_continuity(
        self,
        prompt: str,
        kind: str,
        shot_spec: dict[str, Any],
        grounding: dict[str, Any],
    ) -> list[dict]:
        """Enforce identity continuity for the characters this shot uses."""
        findings: list[dict] = []
        text = prompt.lower()

        # 1) Age/appearance conflict: a young character must not be drawn
        #    with facial hair (per the OpenMontage character-rule set).
        young_indicators = ("child", "kid", "boy", "girl", "teen", "student", "youngster")
        facial_hair = ("beard", "mustache", "moustache", "goatee", "stubble")
        has_young = any(t in text for t in young_indicators)
        has_facial = any(t in text for t in facial_hair)
        if has_young and has_facial:
            findings.append(self._finding(
                "critical", "age_appearance_conflict", kind,
                f"{kind}_prompt describes a young character with facial hair "
                "(violates age <20 clean-face rule).",
                "Remove facial hair descriptors or use an adult character.",
            ))

        # 2) When the shot references specific character IDs, the prompt
        #    should mention them (name or ID token) so the adapter's
        #    identity anchor survives adaptation.
        shot_chars = shot_spec.get("characters") or []
        if isinstance(shot_chars, list) and shot_chars and kind == "image":
            valid_chars = set(grounding.get("character_ids") or [])
            # If we know the cast, unknown character IDs = critical.
            unknown = [c for c in shot_chars if valid_chars and c not in valid_chars]
            if unknown:
                findings.append(self._finding(
                    "critical", "character_hallucination", kind,
                    f"Shot references character IDs not in lesson cast: {unknown}",
                    f"Use only IDs from the lesson cast: {sorted(valid_chars)}",
                ))
            # Warn (not fail) when the prompt is silent about the assigned
            # characters — adapters should include a descriptor.
            if not unknown and not any(
                cid.lower() in text or cid.replace("_", " ").lower() in text
                or cid.replace("CHAR_", "").lower() in text
                for cid in shot_chars
            ):
                findings.append(self._finding(
                    "warning", "identity_not_referenced", kind,
                    f"{kind}_prompt does not mention any of the assigned "
                    f"characters {shot_chars}.",
                    "Ensure the base builder or adapter includes each "
                    "character's canonical description.",
                ))

        return findings

    def _check_qwen_image_compatibility(
        self,
        shot_spec: dict[str, Any],
        image_prompt: str | None,
    ) -> list[dict]:
        """Qwen-specific image prompt checks.

        Rules
        -----
        * No baked-text terms (captions are burned later in editing).
        * Reasonable length (≤ ``IMAGE_PROMPT_HARD_LIMIT`` chars).
        * When the shot spec assigns characters, some character descriptor
          should be present (delegated to ``_check_character_continuity``).
        """
        if image_prompt is None:
            return []
        findings: list[dict] = []

        # Baked-text detection (ignore negated "no speech bubbles" style).
        baked = self._positive_baked_text_hits(image_prompt)
        if baked:
            findings.append(self._finding(
                "critical", "baked_text_forbidden", "image",
                "Image prompt asks the model to render text/captions in the "
                f"frame ({sorted(baked)[:3]}). Captions must be burned in "
                "post, never generated.",
                "Remove baked-text phrases from the image prompt. Add the "
                "text later via caption/overlay layers.",
            ))

        if len(image_prompt) > self.IMAGE_PROMPT_HARD_LIMIT:
            findings.append(self._finding(
                "warning", "prompt_too_long", "image",
                f"Image prompt is {len(image_prompt)} chars "
                f"(> {self.IMAGE_PROMPT_HARD_LIMIT}).",
                "Shorten the prompt; Qwen truncates long inputs.",
            ))

        if not image_prompt.strip():
            findings.append(self._finding(
                "critical", "empty_prompt", "image",
                "Image prompt is empty.",
                "Rebuild the shot's image_prompt from the base builder.",
            ))

        return findings

    def _check_wan22_video_compatibility(
        self,
        shot_spec: dict[str, Any],
        video_prompt: str | None,
    ) -> list[dict]:
        """Wan 2.2-specific video prompt checks.

        Rules
        -----
        * At least one camera-motion OR subject-motion cue is present.
        * No baked-text terms (captions are burned later).
        * Reasonable length (≤ ``VIDEO_PROMPT_HARD_LIMIT`` hard,
          soft-warning at ``WAN22_VIDEO_PROMPT_SOFT_LIMIT``).
        * Continuity: when the shot has a reference image, the prompt
          should not contradict identity ("different face", "new outfit").
        """
        if video_prompt is None:
            return []
        findings: list[dict] = []
        text = video_prompt.lower()

        # Motion cue presence — Wan 2.2 without motion cue tends to freeze.
        # Fall back to intents from the shot spec when the prompt itself is
        # silent (adapters may inline them into shot_spec.character_actions
        # or camera).
        has_camera = any(cue in text for cue in CAMERA_MOTION_CUES)
        has_subject = any(cue in text for cue in SUBJECT_MOTION_CUES)
        camera_intent = (
            (shot_spec.get("camera") or {}).get("intent")
            if isinstance(shot_spec.get("camera"), dict)
            else shot_spec.get("camera")
        )
        if not (has_camera or has_subject):
            # If shot_spec declares a camera or action, treat as warning
            # (adapter oversight); otherwise as critical.
            if camera_intent or shot_spec.get("animation_intent"):
                findings.append(self._finding(
                    "warning", "wan22_missing_motion_cue", "video",
                    "Video prompt has no explicit camera or subject motion "
                    "cue, though the shot spec declares one. Wan 2.2 tends "
                    "to freeze without motion words.",
                    "Include either a camera move (push/pull/pan/…) or a "
                    "subject action verb.",
                ))
            else:
                findings.append(self._finding(
                    "critical", "wan22_no_motion", "video",
                    "Video prompt has no motion cue and shot spec declares "
                    "none. Wan 2.2 will produce a near-static clip.",
                    "Add a camera or subject motion cue to the video "
                    "prompt or set shot_spec.animation_intent.",
                ))

        # Baked text — same rule as image (ignore negated mentions).
        baked = self._positive_baked_text_hits(video_prompt)
        if baked:
            findings.append(self._finding(
                "critical", "baked_text_forbidden", "video",
                "Video prompt asks the model to render text/captions in the "
                f"frame ({sorted(baked)[:3]}). Captions must be burned in "
                "post, never generated.",
                "Remove baked-text phrases from the video prompt.",
            ))

        if len(video_prompt) > self.VIDEO_PROMPT_HARD_LIMIT:
            findings.append(self._finding(
                "warning", "prompt_too_long", "video",
                f"Video prompt is {len(video_prompt)} chars "
                f"(> {self.VIDEO_PROMPT_HARD_LIMIT}).",
                "Shorten the prompt; the video model may truncate.",
            ))
        elif len(video_prompt) > self.WAN22_VIDEO_PROMPT_SOFT_LIMIT:
            findings.append(self._finding(
                "info", "wan22_prompt_soft_limit", "video",
                f"Video prompt is {len(video_prompt)} chars "
                f"(> {self.WAN22_VIDEO_PROMPT_SOFT_LIMIT} soft limit "
                "for Wan 2.2 — shorter prompts steer motion better).",
                "Consider condensing to camera + primary action.",
            ))

        if not video_prompt.strip():
            findings.append(self._finding(
                "critical", "empty_prompt", "video",
                "Video prompt is empty.",
                "Rebuild the shot's video_prompt from the base builder.",
            ))

        # Continuity: identity-change verbs are forbidden for I2V.
        if shot_spec.get("reference_image") or shot_spec.get("has_reference_image"):
            for verb in ("different face", "new face", "new outfit",
                         "change outfit", "swap clothes", "morph"):
                if verb in text:
                    findings.append(self._finding(
                        "warning", "continuity_break", "video",
                        f"Video prompt contains identity-change term "
                        f"({verb!r}) despite an I2V reference image being "
                        "supplied.",
                        "Remove the identity-change term.",
                    ))
                    break

        return findings

    def _check_i2v_requirements(
        self,
        shot_spec: dict[str, Any],
        adapted_prompt: dict[str, Any],
    ) -> list[dict]:
        """Ensure I2V shots have the reference image the adapter expects."""
        animation = str(shot_spec.get("animation_intent") or "").lower()
        gen = shot_spec.get("generation") or {}
        op = str(gen.get("video_operation") or "").lower()
        wants_i2v = op == "image_to_video" or "i2v" in animation
        if not wants_i2v:
            return []
        # A reference URL may live directly on the shot, on the adapter's
        # payload, or be produced later in the pipeline. Only flag when the
        # shot itself declares I2V and offers no way to resolve one.
        has_ref = bool(
            shot_spec.get("reference_image")
            or shot_spec.get("reference_image_url")
            or shot_spec.get("has_reference_image")
            or shot_spec.get("init_ref_source")
        )
        if has_ref:
            return []
        # The chapter pipeline resolves a reference from the character sheet
        # or a prior shot; treat as info-only unless there is truly nothing
        # the runtime can use.
        return [self._finding(
            "info", "i2v_reference_deferred", "video",
            "Shot requests I2V but no reference image is attached to the "
            "shot spec. The runtime is expected to resolve one from the "
            "character sheet or prior shot.",
            "If this shot truly has no continuity source, switch "
            "video_operation to text_to_video.",
        )]

    # ── helpers ────────────────────────────────────────────────────────

    def _derive_grounding(
        self,
        textbook_lesson: dict[str, Any],
        teaching_section: dict[str, Any],
    ) -> dict[str, Any]:
        """Produce a ``source_grounding`` dict from raw lesson artifacts."""
        lesson_meta = textbook_lesson.get("lesson") or {}
        lesson_title = str(lesson_meta.get("title") or "")

        text_parts: list[str] = []
        if lesson_title:
            text_parts.append(lesson_title)
        for component in textbook_lesson.get("components") or []:
            raw = component.get("raw_text")
            if isinstance(raw, str):
                text_parts.append(raw)

        section_text = ""
        if teaching_section:
            section_text = str(teaching_section.get("content_summary") or "")

        return {
            "lesson_title": lesson_title,
            "lesson_text": " ".join(text_parts),
            "section_source_text": section_text,
            "character_ids": [
                c.get("id") for c in textbook_lesson.get("characters") or []
                if isinstance(c, dict) and c.get("id")
            ],
            "location_ids": [
                loc.get("id") for loc in textbook_lesson.get("locations") or []
                if isinstance(loc, dict) and loc.get("id")
            ],
            "character_names": [
                c.get("name") for c in textbook_lesson.get("characters") or []
                if isinstance(c, dict) and c.get("name")
            ],
            "location_names": [
                loc.get("name") for loc in textbook_lesson.get("locations") or []
                if isinstance(loc, dict) and loc.get("name")
            ],
        }

    def _positive_baked_text_hits(self, prompt: str) -> list[str]:
        """Return baked-text terms that are *asked for*, not forbidden.

        ``IMAGE_STYLE`` and ``NO_TEXT_CLAUSE`` say things like
        "no speech bubbles" / "zero captions". Those must not trip the gate.
        """
        lower = prompt.lower()
        hits: list[str] = []
        for term in self.baked_text_terms:
            start = 0
            while True:
                pos = lower.find(term, start)
                if pos < 0:
                    break
                window = lower[max(0, pos - 28):pos]
                if re.search(r"\b(no|zero|without|never|not|absolutely no)\b", window):
                    start = pos + len(term)
                    continue
                hits.append(term)
                break
        return hits

    @staticmethod
    def _finding(
        severity: str,
        category: str,
        prompt_kind: str,
        message: str,
        suggestion: str,
    ) -> dict[str, Any]:
        return {
            "severity": severity,
            "category": category,
            "prompt": prompt_kind,
            "message": message,
            "suggestion": suggestion,
        }

    @staticmethod
    def _confidence(findings: list[dict]) -> float:
        if not findings:
            return 1.0
        score = 1.0
        for f in findings:
            sev = f.get("severity")
            if sev == "critical":
                score -= 0.15
            elif sev == "warning":
                score -= 0.05
            else:
                score -= 0.02
        return max(0.0, score)
