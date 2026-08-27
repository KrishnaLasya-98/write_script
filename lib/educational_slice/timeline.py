"""Audio-led timeline + caption builders for educational slices.

Timing source of truth is the **final TTS audio duration** for each beat.
Word-level closed captions come from real STT timestamps on that audio
(when available), not from estimated line slicing of the narration text.

Educational on-screen overlays are a separate channel — this module only
builds closed-caption / compositor caption data.
"""

from __future__ import annotations

from typing import Any


# Soft tolerances — not hard-coded beat durations. Relative to measured audio.
CAPTION_COVERAGE_SLACK_SECONDS = 0.15
CAPTION_OVERLAP_EPSILON_SECONDS = 0.02
CAPTION_GAP_WARN_SECONDS = 0.35
WORD_DRIFT_FRACTION = 0.25  # of beat duration
WORD_DRIFT_MIN_SECONDS = 0.4


def _srt_ts(seconds: float) -> str:
    if seconds < 0:
        seconds = 0.0
    ms = int(round(seconds * 1000))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, milli = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{milli:03d}"


def split_caption_lines(text: str, max_chars: int = 38) -> list[str]:
    words = text.split()
    lines: list[str] = []
    cur: list[str] = []
    for w in words:
        trial = (" ".join(cur + [w])).strip()
        if cur and len(trial) > max_chars:
            lines.append(" ".join(cur))
            cur = [w]
        else:
            cur.append(w)
    if cur:
        lines.append(" ".join(cur))
    if len(lines) <= 2:
        return lines
    mid = max(1, len(lines) // 2)
    return [" ".join(lines[:mid]), " ".join(lines[mid:])]


def align_script_words_to_timings(
    script: str,
    stt_words: list[dict[str, Any]],
    *,
    audio_duration: float,
) -> list[dict[str, Any]]:
    """Map script narration words onto measured STT (or span) timings.

    Caption **text** stays script-faithful; **times** come from the final
    TTS audio (STT word boundaries when present). Never invents a beat
    duration — ``audio_duration`` must be the probed TTS length.
    """
    script_words = [w for w in str(script or "").split() if w]
    if not script_words:
        return []

    cleaned_stt: list[dict[str, Any]] = []
    for w in stt_words or []:
        token = str(w.get("word") or "").strip()
        if not token:
            continue
        try:
            start = float(w["start"])
            end = float(w["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if end < start:
            end = start
        cleaned_stt.append({"word": token, "start": start, "end": end})

    dur = max(0.05, float(audio_duration))

    if cleaned_stt and len(cleaned_stt) == len(script_words):
        return [
            {
                "word": sw,
                "start": round(float(st["start"]), 3),
                "end": round(float(st["end"]), 3),
            }
            for sw, st in zip(script_words, cleaned_stt)
        ]

    if cleaned_stt:
        t0 = float(cleaned_stt[0]["start"])
        t1 = float(cleaned_stt[-1]["end"])
        if t1 <= t0:
            t1 = t0 + dur
    else:
        t0 = 0.0
        t1 = dur
    span = max(0.05, t1 - t0)
    step = span / len(script_words)
    out: list[dict[str, Any]] = []
    for i, sw in enumerate(script_words):
        start = t0 + i * step
        end = t1 if i == len(script_words) - 1 else t0 + (i + 1) * step
        out.append(
            {
                "word": sw,
                "start": round(start, 3),
                "end": round(max(end, start + 0.04), 3),
            }
        )
    return out


def words_to_caption_cues(
    words: list[dict[str, Any]],
    *,
    beat_id: str,
    offset: float = 0.0,
    max_words_per_cue: int = 8,
    max_chars_per_line: int = 42,
) -> list[dict[str, Any]]:
    """Group word timings into display cues via SubtitleGen (no duplicate logic)."""
    if not words:
        return []
    segments = [
        {
            "text": " ".join(w["word"] for w in words),
            "start": float(words[0]["start"]),
            "end": float(words[-1]["end"]),
            "words": words,
        }
    ]
    from tools.subtitle.subtitle_gen import SubtitleGen

    cues = SubtitleGen()._build_cues(segments, max_words_per_cue, max_chars_per_line)
    out: list[dict[str, Any]] = []
    for cue in cues:
        out.append(
            {
                "index": 0,  # renumbered by caller
                "start": round(float(cue["start"]) + offset, 3),
                "end": round(float(cue["end"]) + offset, 3),
                "text": cue["text"],
                "beat_id": beat_id,
                "words": [
                    {
                        "word": w["word"],
                        "start": round(float(w["start"]) + offset, 3),
                        "end": round(float(w["end"]) + offset, 3),
                    }
                    for w in (cue.get("words") or [])
                ],
                "channel": "closed_caption",
            }
        )
    return out


def build_audio_led_timeline(
    package: dict[str, Any],
    *,
    beat_audio_durations: dict[str, float],
    beat_word_timings: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Build beat/shot/caption timing from actual TTS audio durations.

    ``beat_word_timings`` maps ``beat_id`` → list of ``{word, start, end}``
    in **beat-local** seconds (0 = start of that beat's TTS file). When
    present, captions are built from those timings. When absent, script
    words are distributed across the measured audio duration (still
    audio-led — never uses estimated package durations for CC).
    """
    beat_word_timings = beat_word_timings or {}
    beats_by_id = {b["beat_id"]: b for b in package["narration_beats"]}
    cursor = 0.0
    beat_timeline: list[dict[str, Any]] = []
    shot_timeline: list[dict[str, Any]] = []
    caption_cues: list[dict[str, Any]] = []
    section_words: list[dict[str, Any]] = []

    for shot in package["shot_plan"]:
        beat_id = shot["narration_beat_id"]
        beat = beats_by_id[beat_id]
        dur = float(beat_audio_durations[beat_id])
        start = cursor
        end = cursor + dur

        local_stt = list(beat_word_timings.get(beat_id) or [])
        timing_source = "stt_word_timestamps" if local_stt else "audio_duration_words"
        aligned = align_script_words_to_timings(
            beat["narration"],
            local_stt,
            audio_duration=dur,
        )
        section_aligned = [
            {
                "word": w["word"],
                "start": round(float(w["start"]) + start, 3),
                "end": round(float(w["end"]) + start, 3),
                "beat_id": beat_id,
                "shot_id": shot["shot_id"],
            }
            for w in aligned
        ]
        section_words.extend(section_aligned)

        cues = words_to_caption_cues(
            aligned,
            beat_id=beat_id,
            offset=start,
        )
        if not cues and beat["narration"].strip():
            # Absolute last resort: one cue spanning the measured audio.
            cues = [
                {
                    "index": 0,
                    "start": round(start, 3),
                    "end": round(end, 3),
                    "text": str(beat["narration"]).strip(),
                    "beat_id": beat_id,
                    "words": section_aligned,
                    "channel": "closed_caption",
                }
            ]
        for cue in cues:
            cue["index"] = len(caption_cues) + 1
            caption_cues.append(cue)

        beat_entry = {
            "beat_id": beat_id,
            "shot_id": shot["shot_id"],
            "narration": beat["narration"],
            "audio_start": round(start, 3),
            "audio_end": round(end, 3),
            "audio_duration": round(dur, 3),
            "visual_start": round(start, 3),
            "visual_end": round(end, 3),
            "visual_duration": round(dur, 3),
            "timing_model": "audio_led",
            "word_timing_source": timing_source,
            "word_count": len(aligned),
            # Visuals follow audio — never the reverse.
            "hold_policy": "clone_last_frame_if_clip_shorter_than_audio",
            "no_speech_timestretch": True,
        }
        beat_timeline.append(beat_entry)
        shot_timeline.append(
            {
                "shot_id": shot["shot_id"],
                "narration_beat_id": beat_id,
                "start": round(start, 3),
                "end": round(end, 3),
                "duration": round(dur, 3),
                "visual_type": shot["visual_type"],
                "hold_policy": "clone_last_frame_if_clip_shorter_than_audio",
                "no_speech_timestretch": True,
            }
        )
        cursor = end

    timing_issues = validate_caption_timing(
        {
            "total_duration_seconds": round(cursor, 3),
            "beats": beat_timeline,
            "captions": caption_cues,
            "words": section_words,
        }
    )

    return {
        "timing_model": "audio_led",
        "total_duration_seconds": round(cursor, 3),
        "beats": beat_timeline,
        "shots": shot_timeline,
        "captions": caption_cues,
        "words": section_words,
        # Compositor / CC channel — distinct from educational overlays.
        "caption_channel": "closed_caption",
        "educational_text_channel": "overlay_separate",
        "timing_issues": timing_issues,
    }


def validate_caption_timing(timeline: dict[str, Any]) -> dict[str, Any]:
    """Detect timing drift, missing coverage, overlaps, and gaps.

    Returns ``{errors, warnings, checks}`` without mutating the timeline.
    """
    errors: list[str] = []
    warnings: list[str] = []
    captions = list(timeline.get("captions") or [])
    words = list(timeline.get("words") or [])
    beats = list(timeline.get("beats") or [])
    total = float(timeline.get("total_duration_seconds") or 0.0)

    if total <= 0:
        errors.append("Timeline total_duration_seconds missing/zero")

    if not captions:
        errors.append("No caption cues produced")
    else:
        cap_start = min(float(c["start"]) for c in captions)
        cap_end = max(float(c["end"]) for c in captions)
        if cap_start > CAPTION_COVERAGE_SLACK_SECONDS:
            errors.append(
                f"Captions start late at {cap_start:.3f}s (expected ~0)"
            )
        if abs(cap_end - total) > CAPTION_COVERAGE_SLACK_SECONDS:
            errors.append(
                f"Caption end {cap_end:.3f}s does not cover audio {total:.3f}s"
            )

        ordered = sorted(captions, key=lambda c: (float(c["start"]), float(c["end"])))
        for prev, cur in zip(ordered, ordered[1:]):
            gap = float(cur["start"]) - float(prev["end"])
            if gap < -CAPTION_OVERLAP_EPSILON_SECONDS:
                errors.append(
                    f"Caption overlap between cue #{prev.get('index')} "
                    f"and #{cur.get('index')}: {gap:.3f}s"
                )
            elif gap > CAPTION_GAP_WARN_SECONDS:
                warnings.append(
                    f"Caption gap {gap:.3f}s between cue #{prev.get('index')} "
                    f"and #{cur.get('index')}"
                )

    for bt in beats:
        bid = bt.get("beat_id")
        a_dur = float(bt.get("audio_duration") or 0)
        v_dur = float(bt.get("visual_duration") or 0)
        if abs(a_dur - v_dur) > 0.05:
            errors.append(
                f"Narration/visual timing mismatch on {bid}: "
                f"audio={a_dur:.3f}s visual={v_dur:.3f}s"
            )
        if bt.get("no_speech_timestretch") is False:
            errors.append(f"{bid} allows speech timestretch (forbidden)")

        beat_words = [w for w in words if w.get("beat_id") == bid]
        if not beat_words and a_dur > 0:
            errors.append(f"Missing word timings for beat {bid}")
            continue
        if not beat_words:
            continue
        w0 = float(beat_words[0]["start"])
        w1 = float(beat_words[-1]["end"])
        a0 = float(bt["audio_start"])
        a1 = float(bt["audio_end"])
        drift_start = abs(w0 - a0)
        drift_end = abs(w1 - a1)
        limit = max(WORD_DRIFT_MIN_SECONDS, WORD_DRIFT_FRACTION * a_dur)
        if drift_start > limit or drift_end > limit:
            errors.append(
                f"Word timing drift on {bid}: words=[{w0:.3f},{w1:.3f}] "
                f"audio=[{a0:.3f},{a1:.3f}]"
            )

        # Intra-beat word overlaps / reverse order
        for prev, cur in zip(beat_words, beat_words[1:]):
            if float(cur["start"]) + CAPTION_OVERLAP_EPSILON_SECONDS < float(prev["start"]):
                errors.append(f"Non-monotonic word timings on {bid}")
                break
            overlap = float(prev["end"]) - float(cur["start"])
            if overlap > 0.15:
                warnings.append(
                    f"Word overlap on {bid}: '{prev.get('word')}' / '{cur.get('word')}'"
                )

    return {
        "errors": errors,
        "warnings": warnings,
        "checks": {
            "full_audio_coverage": not any("does not cover" in e for e in errors),
            "no_caption_overlaps": not any("overlap" in e.lower() for e in errors),
            "narration_visual_sync": not any("Narration/visual" in e for e in errors),
            "word_timing_present": all(
                any(w.get("beat_id") == bt.get("beat_id") for w in words)
                for bt in beats
            )
            if beats
            else False,
            "no_word_drift": not any("drift" in e.lower() for e in errors),
        },
    }


def render_srt(cues: list[dict[str, Any]]) -> str:
    blocks: list[str] = []
    for i, cue in enumerate(cues, start=1):
        blocks.append(
            f"{i}\n{_srt_ts(float(cue['start']))} --> {_srt_ts(float(cue['end']))}\n"
            f"{cue['text']}\n"
        )
    return "\n".join(blocks).rstrip() + "\n"


def render_vtt(cues: list[dict[str, Any]]) -> str:
    lines = ["WEBVTT", ""]
    for cue in cues:
        start = _srt_ts(float(cue["start"])).replace(",", ".")
        end = _srt_ts(float(cue["end"])).replace(",", ".")
        lines.append(f"{start} --> {end}")
        lines.append(str(cue["text"]))
        lines.append("")
    return "\n".join(lines)


def timeline_to_subtitle_gen_segments(timeline: dict[str, Any]) -> list[dict[str, Any]]:
    """Convert timeline word/caption data into subtitle_gen segments.

    Prefers section-level ``words`` (real timings). Falls back to per-cue
    ``words``; never invents equal-sliced word times when real ones exist.
    """
    words = list(timeline.get("words") or [])
    if words:
        # Group by beat to keep segments coherent for SubtitleGen.
        by_beat: dict[str, list[dict[str, Any]]] = {}
        order: list[str] = []
        for w in words:
            bid = str(w.get("beat_id") or "_")
            if bid not in by_beat:
                by_beat[bid] = []
                order.append(bid)
            by_beat[bid].append(
                {
                    "word": w["word"],
                    "start": w["start"],
                    "end": w["end"],
                }
            )
        segments: list[dict[str, Any]] = []
        for bid in order:
            group = by_beat[bid]
            segments.append(
                {
                    "text": " ".join(w["word"] for w in group),
                    "start": group[0]["start"],
                    "end": group[-1]["end"],
                    "words": group,
                    "beat_id": bid,
                }
            )
        return segments

    # Legacy cue path — only if words were embedded on cues.
    segments = []
    for cue in timeline.get("captions") or []:
        cue_words = cue.get("words") or []
        if cue_words:
            segments.append(
                {
                    "text": cue["text"],
                    "start": cue["start"],
                    "end": cue["end"],
                    "words": cue_words,
                }
            )
            continue
        # Last resort equal slice within the cue's *measured* span only.
        text_words = str(cue.get("text") or "").split()
        if not text_words:
            continue
        span = max(0.05, float(cue["end"]) - float(cue["start"]))
        step = span / len(text_words)
        t = float(cue["start"])
        word_objs = []
        for w in text_words:
            word_objs.append({"word": w, "start": round(t, 3), "end": round(t + step, 3)})
            t += step
        segments.append(
            {
                "text": cue["text"],
                "start": cue["start"],
                "end": cue["end"],
                "words": word_objs,
            }
        )
    return segments
