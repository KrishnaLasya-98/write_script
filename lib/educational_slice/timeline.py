"""Audio-led timeline + caption builders for educational slices."""

from __future__ import annotations

from typing import Any


def _srt_ts(seconds: float) -> str:
    if seconds < 0:
        seconds = 0.0
    ms = int(round(seconds * 1000))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, milli = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{milli:03d}"


def split_caption_lines(text: str, max_chars: int = 42) -> list[str]:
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
    # Prefer at most 2 lines per cue for readability
    if len(lines) <= 2:
        return lines
    # Re-chunk into ~2 display lines by merging
    mid = max(1, len(lines) // 2)
    return [" ".join(lines[:mid]), " ".join(lines[mid:])]


def build_audio_led_timeline(
    package: dict[str, Any],
    *,
    beat_audio_durations: dict[str, float],
) -> dict[str, Any]:
    """Build beat/shot timing from actual (or mock) audio durations."""
    beats_by_id = {b["beat_id"]: b for b in package["narration_beats"]}
    cursor = 0.0
    beat_timeline: list[dict[str, Any]] = []
    shot_timeline: list[dict[str, Any]] = []
    caption_cues: list[dict[str, Any]] = []

    for shot in package["shot_plan"]:
        beat_id = shot["narration_beat_id"]
        beat = beats_by_id[beat_id]
        dur = float(beat_audio_durations[beat_id])
        start = cursor
        end = cursor + dur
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
        # Caption cues from narration (source of truth) — split long lines
        lines = split_caption_lines(beat["narration"])
        # Time-slice caption lines proportionally within the beat
        if len(lines) == 1:
            caption_cues.append(
                {
                    "index": len(caption_cues) + 1,
                    "start": start,
                    "end": end,
                    "text": lines[0],
                    "beat_id": beat_id,
                }
            )
        else:
            slice_dur = dur / len(lines)
            for i, line in enumerate(lines):
                c_start = start + i * slice_dur
                c_end = end if i == len(lines) - 1 else start + (i + 1) * slice_dur
                caption_cues.append(
                    {
                        "index": len(caption_cues) + 1,
                        "start": round(c_start, 3),
                        "end": round(c_end, 3),
                        "text": line,
                        "beat_id": beat_id,
                    }
                )
        cursor = end

    return {
        "timing_model": "audio_led",
        "total_duration_seconds": round(cursor, 3),
        "beats": beat_timeline,
        "shots": shot_timeline,
        "captions": caption_cues,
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
    """Convert caption cues into subtitle_gen-compatible segments."""
    segments: list[dict[str, Any]] = []
    for cue in timeline["captions"]:
        words = str(cue["text"]).split()
        if not words:
            continue
        span = max(0.05, float(cue["end"]) - float(cue["start"]))
        step = span / len(words)
        word_objs = []
        t = float(cue["start"])
        for w in words:
            word_objs.append(
                {"word": w, "start": round(t, 3), "end": round(t + step, 3)}
            )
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
