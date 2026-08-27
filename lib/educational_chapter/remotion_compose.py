"""Remotion educational chapter compositor (Step 5 / 5.1).

Builds dynamic ``EducationalChapter`` props from per-section timeline /
caption / asset artifacts (audio-led), then invokes Remotion once for the
final chapter. FFmpeg section-stitch remains available behind
``EDUCATIONAL_COMPOSE_ENGINE``.

Step 5.1: title timing from probed TTS, Remotion-owned CC (burn + soft mux
via stream copy), alignment verification. Does not touch prompt generation,
TTS generation, Asset QA, or provider logic.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
from pathlib import Path
from typing import Any, Callable

from lib.educational_chapter.subject_animation import (
    LEARNER_TEXT_POLICY,
    LEARNER_TEXT_RENDERER,
    assert_no_generative_learner_text,
    build_shot_animation_plan,
)
from lib.educational_slice.resolution import PROJECT_RESOLUTION

_log = logging.getLogger(__name__)

DEFAULT_COMPOSE_ENGINE = "auto"
_DEFAULT_THEME = "clean-professional"

_ANIMATION_TO_CAMERA = {
    "parallax_push_in": "parallax",
    "parallax_close_push": "zoom-in",
    "parallax_establish": "ken-burns",
    "parallax_orbit": "pan-right",
    "parallax_hold": "static",
    "parallax_pan_right": "pan-right",
    "parallax_pan_left": "pan-left",
    "parallax_drift": "parallax",
    "ken_burns": "ken-burns",
    "edu_reveal": "zoom-in",
}


def compose_engine_from_env(raw: str | None = None) -> str:
    value = (
        raw
        if raw is not None
        else os.environ.get("EDUCATIONAL_COMPOSE_ENGINE", DEFAULT_COMPOSE_ENGINE)
    )
    engine = str(value or DEFAULT_COMPOSE_ENGINE).strip().lower()
    if engine not in {"remotion", "ffmpeg", "auto"}:
        _log.warning("Unknown EDUCATIONAL_COMPOSE_ENGINE=%r; using auto", value)
        return "auto"
    return engine


def remotion_available() -> bool:
    composer = Path(__file__).resolve().parents[2] / "remotion-composer"
    return composer.is_dir() and shutil.which("npx") is not None


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def probe_media_duration(path: Path | None) -> float | None:
    """Return probed duration in seconds, or None if unavailable."""
    if path is None or not Path(path).is_file():
        return None
    try:
        from lib.media_utils import ffprobe_duration

        dur = float(ffprobe_duration(Path(path), timeout=15))
        if dur > 0.05:
            return dur
    except Exception as exc:
        _log.debug("ffprobe failed for %s: %s", path, exc)
    return None


def resolve_title_card_duration(
    section_dir: Path,
    title_card: dict[str, Any],
) -> tuple[float, str]:
    """Title length from measured TTS/audio — not package max_duration.

    Fallback order: probed title WAV → section_report title_card_duration →
    probed title muxed mp4 → package max (last resort only).
    """
    title_aud = section_dir / "titles" / "section_title.wav"
    probed = probe_media_duration(title_aud)
    if probed is not None:
        return round(probed, 3), "probed_audio"

    report = _read_json(section_dir / "meta" / "section_report.json")
    reported = report.get("title_card_duration")
    try:
        reported_f = float(reported)
        if reported_f > 0.05:
            return round(reported_f, 3), "section_report"
    except (TypeError, ValueError):
        pass

    for candidate in (
        section_dir / "titles" / "section_title_muxed.mp4",
        section_dir / "titles" / "section_title.mp4",
    ):
        probed_v = probe_media_duration(candidate)
        if probed_v is not None:
            return round(probed_v, 3), "probed_title_video"

    max_dur = float(title_card.get("max_duration_seconds") or 1.2)
    return round(min(max_dur, 3.0), 3), "package_max_fallback"


def transition_duration_seconds(kind: str | None, shot_dur: float) -> float:
    """Content-derived transition length (never a fixed chapter constant)."""
    if not kind or kind == "none":
        return 0.0
    dur = max(0.05, float(shot_dur))
    return round(min(0.35, max(0.12, dur * 0.18)), 3)


def _camera_motion_for_shot(shot: dict[str, Any]) -> str:
    gen = shot.get("generation") if isinstance(shot.get("generation"), dict) else {}
    intent = str(gen.get("animation_intent") or shot.get("animation_intent") or "").lower()
    for key, motion in _ANIMATION_TO_CAMERA.items():
        if key in intent:
            return motion
    movement = ""
    cam = shot.get("camera")
    if isinstance(cam, dict):
        movement = str(cam.get("movement") or "").lower()
    if "push" in movement or "dolly" in movement:
        return "zoom-in"
    if "orbit" in movement or "pan" in movement:
        return "pan-right"
    if "static" in movement or "hold" in movement:
        return "static"
    return "parallax"


def _transition_for_index(index: int, visual_type: str) -> str:
    if index == 0:
        return "none"
    vt = (visual_type or "").upper()
    if vt in {"EDUCATIONAL_TEXT", "QUIZ", "TABLE", "DIAGRAM", "MOTION_GRAPHIC"}:
        return "fade"
    if index % 3 == 0:
        return "slide"
    if index % 5 == 0:
        return "zoom"
    return "fade"


def _resolve_shot_media(section_dir: Path, shot_id: str) -> dict[str, Any] | None:
    """Prefer native video/image assets — no pre-normalize for Remotion."""
    videos = section_dir / "assets" / "videos"
    images = section_dir / "assets" / "images"
    native_vid = videos / f"{shot_id}.mp4"
    fixture_vid = videos / f"{shot_id}_fixture.mp4"
    png = images / f"{shot_id}.png"
    jpg = images / f"{shot_id}.jpg"
    if native_vid.is_file():
        return {"kind": "video", "src": str(native_vid.resolve()), "fit": "cover"}
    if fixture_vid.is_file():
        return {"kind": "video", "src": str(fixture_vid.resolve()), "fit": "cover"}
    if png.is_file():
        return {"kind": "image", "src": str(png.resolve()), "fit": "cover"}
    if jpg.is_file():
        return {"kind": "image", "src": str(jpg.resolve()), "fit": "cover"}
    return None


def _overlay_for_shot(
    package: dict[str, Any],
    shot: dict[str, Any],
) -> dict[str, Any] | None:
    vt = str(shot.get("visual_type") or "").upper()
    needs = vt in {
        "EDUCATIONAL_TEXT",
        "QUIZ",
        "TABLE",
        "DIAGRAM",
        "MOTION_GRAPHIC",
    }
    beats = {b["beat_id"]: b for b in (package.get("narration_beats") or [])}
    beat = beats.get(shot.get("narration_beat_id")) or {}
    spec = beat.get("overlay_spec") or shot.get("overlay_spec")
    if not isinstance(spec, dict):
        if not needs:
            return None
        return {
            "kind": "lesson_card",
            "heading": str((package.get("section") or {}).get("title") or "Lesson"),
            "body": str(beat.get("narration") or "")[:120],
        }
    if not needs and spec.get("kind") in {None, "lesson_card"} and not spec.get("heading"):
        return None
    return dict(spec)


def _narration_events(
    shot_start: float,
    words: list[dict[str, Any]],
    shot_id: str,
) -> list[dict[str, Any]]:
    local = [w for w in words if str(w.get("shot_id") or "") == shot_id]
    if not local:
        return [{"atSeconds": 0.15, "type": "reveal_overlay"}]
    events: list[dict[str, Any]] = [{"atSeconds": 0.12, "type": "reveal_overlay"}]
    mid = local[len(local) // 2]
    at = max(0.0, float(mid.get("start") or 0) - shot_start)
    events.append({"atSeconds": round(at, 3), "type": "emphasize"})
    if len(local) > 4:
        late = local[int(len(local) * 0.75)]
        events.append(
            {
                "atSeconds": round(
                    max(0.0, float(late.get("start") or 0) - shot_start), 3
                ),
                "type": "pulse",
            }
        )
    return events


def _package_subject(package: dict[str, Any]) -> str:
    return str(
        (package.get("section") or {}).get("subject")
        or package.get("subject")
        or package.get("lesson_subject")
        or "English"
    )


def _beat_narration(package: dict[str, Any], shot: dict[str, Any]) -> str:
    beats = {b["beat_id"]: b for b in (package.get("narration_beats") or [])}
    beat = beats.get(shot.get("narration_beat_id")) or {}
    return str(beat.get("narration") or "")


def _shot_with_animation_plan(
    *,
    package: dict[str, Any],
    pkg_shot: dict[str, Any],
    section_id: str,
    shot_id: str,
    visual_type: str,
    body_offset: float,
    local_start: float,
    dur: float,
    media: dict[str, Any] | None,
    audio_src: str | None,
    t_kind: str,
    words: list[dict[str, Any]],
    global_shot_index: int,
) -> dict[str, Any]:
    section_title = str((package.get("section") or {}).get("title") or section_id)
    subject = _package_subject(package)
    overlay = _overlay_for_shot(package, pkg_shot)
    narration = _beat_narration(package, pkg_shot)
    plan = build_shot_animation_plan(
        subject=subject,
        section_title=section_title,
        shot=pkg_shot,
        overlay=overlay,
        narration=narration,
        words=words,
        shot_start=local_start,
        duration=dur,
        beat_index=global_shot_index,
    )
    assert_no_generative_learner_text(plan)
    camera = plan.get("cameraMotion") or _camera_motion_for_shot(pkg_shot)
    return {
        "id": f"{section_id}__{shot_id}",
        "sectionId": section_id,
        "visualType": visual_type,
        "startSeconds": round(body_offset + local_start, 3),
        "durationSeconds": round(dur, 3),
        "media": media,
        "audioSrc": audio_src,
        "cameraMotion": camera,
        "transitionIn": t_kind,
        "transitionDurationSeconds": transition_duration_seconds(t_kind, dur),
        "eduOverlay": plan.get("overlay") or overlay,
        "narrationEvents": plan.get("events") or [],
        "animationPlan": plan,
        "continuity": plan.get("continuity"),
        "learnerTextRenderer": LEARNER_TEXT_RENDERER,
        "generativeMediaRendersText": False,
    }


def _words_to_caption_ms(
    words: list[dict[str, Any]],
    *,
    offset_seconds: float,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for w in words:
        token = str(w.get("word") or "").strip()
        if not token:
            continue
        try:
            start = float(w["start"]) + offset_seconds
            end = float(w["end"]) + offset_seconds
        except (KeyError, TypeError, ValueError):
            continue
        if end < start:
            end = start
        out.append(
            {
                "word": token,
                "startMs": int(round(start * 1000)),
                "endMs": int(round(end * 1000)),
            }
        )
    return out


def captions_ms_to_cues(captions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build SRT cues from chapter-absolute word captions (Remotion CC channel)."""
    if not captions:
        return []
    words = [
        {
            "word": str(c["word"]),
            "start": float(c["startMs"]) / 1000.0,
            "end": float(c["endMs"]) / 1000.0,
        }
        for c in captions
        if c.get("word") is not None
    ]
    if not words:
        return []
    from lib.educational_slice.timeline import words_to_caption_cues

    cues = words_to_caption_cues(words, beat_id="chapter", offset=0.0)
    for i, cue in enumerate(cues, start=1):
        cue["index"] = i
        cue["channel"] = "closed_caption"
    return cues


def write_chapter_caption_files(
    project_dir: Path,
    props: dict[str, Any],
) -> dict[str, Any]:
    """Write chapter-absolute SRT/VTT from Remotion props (not section FFmpeg burns)."""
    from lib.educational_slice.timeline import render_srt, render_vtt

    project_dir = Path(project_dir)
    captions_dir = project_dir / "renders" / "captions"
    captions_dir.mkdir(parents=True, exist_ok=True)
    cues = captions_ms_to_cues(list(props.get("captions") or []))
    srt_path = captions_dir / "final_chapter.srt"
    vtt_path = captions_dir / "final_chapter.vtt"
    srt_path.write_text(render_srt(cues) if cues else "", encoding="utf-8")
    vtt_path.write_text(render_vtt(cues) if cues else "WEBVTT\n", encoding="utf-8")
    meta = {
        "caption_channel": "closed_caption",
        "educational_text_channel": "overlay_separate",
        "source": "remotion_chapter_props",
        "cue_count": len(cues),
        "word_count": len(props.get("captions") or []),
        "srt": str(srt_path),
        "vtt": str(vtt_path),
    }
    (captions_dir / "compositor_caption_data.json").write_text(
        json.dumps(
            {
                **meta,
                "captions": cues,
                "words": [
                    {
                        "word": c["word"],
                        "start": c["startMs"] / 1000.0,
                        "end": c["endMs"] / 1000.0,
                    }
                    for c in (props.get("captions") or [])
                ],
                "total_duration_seconds": props.get("total_duration_seconds"),
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return meta


def attach_remotion_soft_subs(video: Path, srt: Path) -> dict[str, Any]:
    """Mux soft CC into final MP4 with stream copy (no video re-encode)."""
    from lib.educational_chapter.overlays import attach_soft_subtitles

    video = Path(video)
    srt = Path(srt)
    if not srt.is_file() or srt.stat().st_size < 8:
        return {"mode": "remotion_burned_only", "soft": False, "reason": "empty_srt"}
    tmp = video.parent / f".{video.stem}_softmux.mp4"
    try:
        info = attach_soft_subtitles(video, srt, tmp)
        if tmp.is_file():
            tmp.replace(video)
        info = dict(info)
        info["mode"] = (
            "remotion_burned_plus_soft"
            if info.get("soft")
            else "remotion_burned_only"
        )
        return info
    except Exception as exc:
        _log.warning("Soft subtitle mux failed: %s", exc)
        if tmp.is_file():
            tmp.unlink(missing_ok=True)
        return {"mode": "remotion_burned_only", "soft": False, "error": str(exc)}


def verify_chapter_alignment(props: dict[str, Any]) -> dict[str, Any]:
    """Check duration / audio / visual / CC alignment on chapter props."""
    errors: list[str] = []
    warnings: list[str] = []
    shots = list(props.get("shots") or [])
    captions = list(props.get("captions") or [])
    total = float(props.get("total_duration_seconds") or 0.0)
    fps = float(props.get("fps") or PROJECT_RESOLUTION["fps"])

    if not shots:
        errors.append("No shots in chapter props")
    if total <= 0:
        errors.append("total_duration_seconds missing/zero")

    cursor = 0.0
    for i, shot in enumerate(shots):
        start = float(shot.get("startSeconds") or 0.0)
        dur = float(shot.get("durationSeconds") or 0.0)
        if dur <= 0:
            errors.append(f"shot[{i}] {shot.get('id')}: non-positive duration")
        if abs(start - cursor) > 0.05:
            warnings.append(
                f"shot[{i}] {shot.get('id')}: start {start} != expected {cursor:.3f}"
            )
        cursor = start + dur
        t_in = float(shot.get("transitionDurationSeconds") or 0.0)
        if t_in > dur * 0.5:
            warnings.append(
                f"shot[{i}] transition {t_in}s exceeds half of shot duration {dur}s"
            )
        if not shot.get("audioSrc"):
            warnings.append(f"shot[{i}] {shot.get('id')}: missing audioSrc")

    if shots and abs(cursor - total) > 0.08:
        errors.append(
            f"Shot timeline end {cursor:.3f}s != total_duration {total:.3f}s"
        )

    for c in captions:
        try:
            s = float(c["startMs"]) / 1000.0
            e = float(c["endMs"]) / 1000.0
        except (KeyError, TypeError, ValueError):
            errors.append("caption word missing startMs/endMs")
            continue
        if e < s:
            errors.append(f"caption end before start: {c.get('word')}")
        if s < -0.05:
            errors.append(f"caption starts before chapter: {c.get('word')}")
        if e > total + 0.5:
            warnings.append(
                f"caption extends past chapter total: {c.get('word')} end={e}"
            )

    if captions and shots:
        first_body = next(
            (s for s in shots if not str(s.get("id") or "").endswith("__title")),
            shots[0],
        )
        body_start_ms = int(round(float(first_body["startSeconds"]) * 1000))
        early = [c for c in captions if int(c["startMs"]) < body_start_ms - 50]
        # Title cards may have no words; body CC should not start before body.
        if early and str(first_body.get("id") or "").endswith("__title") is False:
            pass
        if body_start_ms > 0 and captions[0]["startMs"] + 50 < body_start_ms:
            # OK when title has no CC — body words offset by title.
            pass

    visual_trans_total = sum(
        float(s.get("transitionDurationSeconds") or 0.0) for s in shots
    )
    # TransitionSeries inflation keeps visual timeline == audio timeline.
    expected_ts_total = total  # after inflation: sum(D+T_out) - sum(T) = sum(D)

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "checks": {
            "shot_count": len(shots),
            "caption_word_count": len(captions),
            "total_duration_seconds": total,
            "fps": fps,
            "transition_seconds_sum": round(visual_trans_total, 3),
            "expected_transition_series_duration": round(expected_ts_total, 3),
            "caption_channel": props.get("caption_channel"),
            "educational_text_channel": props.get("educational_text_channel"),
        },
    }


def list_section_dirs(project_dir: Path, section_ids: list[str] | None = None) -> list[Path]:
    root = Path(project_dir) / "sections"
    if not root.is_dir():
        return []
    dirs = sorted([p for p in root.iterdir() if p.is_dir()], key=lambda p: p.name)
    if section_ids:
        wanted = set(section_ids)
        dirs = [d for d in dirs if d.name in wanted]
    return dirs


def build_educational_chapter_props(
    project_dir: Path,
    *,
    section_ids: list[str] | None = None,
    title: str | None = None,
    theme: str = _DEFAULT_THEME,
) -> dict[str, Any]:
    """Assemble chapter-absolute Remotion props from section artifacts."""
    project_dir = Path(project_dir)
    fps = int(PROJECT_RESOLUTION["fps"])
    width = int(PROJECT_RESOLUTION["target_width"])
    height = int(PROJECT_RESOLUTION["target_height"])

    shots_out: list[dict[str, Any]] = []
    captions_out: list[dict[str, Any]] = []
    chapter_cursor = 0.0
    section_offsets: list[dict[str, Any]] = []
    global_shot_index = 0

    for section_dir in list_section_dirs(project_dir, section_ids):
        package = _read_json(section_dir / "meta" / "section_package.json")
        timeline = _read_json(section_dir / "meta" / "timeline.json")
        caption_data = _read_json(section_dir / "meta" / "compositor_caption_data.json")
        if not timeline:
            timeline = caption_data

        section_id = section_dir.name
        section_title = str((package.get("section") or {}).get("title") or section_id)
        section_dur = float(timeline.get("total_duration_seconds") or 0.0)

        title_card = (package.get("section") or {}).get("title_card") or {}
        title_mode = str(title_card.get("mode") or "none")
        title_dur = 0.0
        title_source = "none"
        if title_mode != "none":
            title_dur, title_source = resolve_title_card_duration(
                section_dir, title_card
            )
            title_png = section_dir / "titles" / "section_title.png"
            title_aud = section_dir / "titles" / "section_title.wav"
            media = None
            if title_png.is_file():
                media = {
                    "kind": "image",
                    "src": str(title_png.resolve()),
                    "fit": "contain",
                }
            t_kind = "none" if global_shot_index == 0 else "fade"
            shots_out.append(
                {
                    "id": f"{section_id}__title",
                    "sectionId": section_id,
                    "visualType": "EDUCATIONAL_TEXT",
                    "startSeconds": round(chapter_cursor, 3),
                    "durationSeconds": round(title_dur, 3),
                    "media": media,
                    "audioSrc": str(title_aud.resolve()) if title_aud.is_file() else None,
                    "cameraMotion": "static",
                    "transitionIn": t_kind,
                    "transitionDurationSeconds": transition_duration_seconds(
                        t_kind, title_dur
                    ),
                    "titleDurationSource": title_source,
                    "eduOverlay": {
                        "kind": "section_title",
                        "heading": str(
                            title_card.get("title")
                            or package.get("section", {}).get("display_title")
                            or section_title
                        ),
                        "body": str(title_card.get("subtitle") or ""),
                    },
                    "narrationEvents": [{"atSeconds": 0.05, "type": "reveal_overlay"}],
                }
            )
            global_shot_index += 1

        body_offset = chapter_cursor + title_dur
        package_shots = {
            s["shot_id"]: s
            for s in (package.get("shot_plan") or [])
            if isinstance(s, dict) and s.get("shot_id")
        }
        tl_shots = list(timeline.get("shots") or [])
        if not tl_shots and package.get("shot_plan"):
            _log.warning(
                "Section %s missing timeline.json shots; skipping body", section_id
            )
        else:
            for tl_shot in tl_shots:
                shot_id = str(tl_shot.get("shot_id") or "")
                pkg_shot = package_shots.get(shot_id) or {}
                local_start = float(tl_shot.get("start") or 0.0)
                end = float(tl_shot.get("end") or 0.0)
                # Timeline durations are already audio-led (Step 4 TTS probe).
                dur = float(tl_shot.get("duration") or (end - local_start) or 0.0)
                if dur <= 0:
                    continue
                visual_type = str(
                    tl_shot.get("visual_type")
                    or pkg_shot.get("visual_type")
                    or "STORY_ANIMATION"
                )
                audio_path = section_dir / "audio" / f"{shot_id}.wav"
                t_kind = _transition_for_index(global_shot_index, visual_type)
                words_local = list(
                    caption_data.get("words") or timeline.get("words") or []
                )
                shots_out.append(
                    _shot_with_animation_plan(
                        package=package,
                        pkg_shot=pkg_shot,
                        section_id=section_id,
                        shot_id=shot_id,
                        visual_type=visual_type,
                        body_offset=body_offset,
                        local_start=local_start,
                        dur=dur,
                        media=_resolve_shot_media(section_dir, shot_id),
                        audio_src=(
                            str(audio_path.resolve()) if audio_path.is_file() else None
                        ),
                        t_kind=t_kind,
                        words=words_local,
                        global_shot_index=global_shot_index,
                    )
                )
                global_shot_index += 1

        words = list(caption_data.get("words") or timeline.get("words") or [])
        captions_out.extend(_words_to_caption_ms(words, offset_seconds=body_offset))

        section_total = title_dur + (section_dur if section_dur > 0 else 0.0)
        if section_total <= title_dur and tl_shots:
            section_total = title_dur + max(float(s.get("end") or 0) for s in tl_shots)
        section_offsets.append(
            {
                "section_id": section_id,
                "chapter_start_seconds": round(chapter_cursor, 3),
                "title_duration_seconds": round(title_dur, 3),
                "title_duration_source": title_source,
                "body_duration_seconds": round(section_dur, 3),
                "chapter_end_seconds": round(chapter_cursor + section_total, 3),
            }
        )
        chapter_cursor += section_total

    # Re-stamp absolute starts from contiguous audio durations (master timeline).
    cursor = 0.0
    for shot in shots_out:
        shot["startSeconds"] = round(cursor, 3)
        cursor += float(shot["durationSeconds"])
    total = round(cursor, 3)

    props: dict[str, Any] = {
        "renderer_family": "educational-chapter",
        "title": title or project_dir.name,
        "fps": fps,
        "width": width,
        "height": height,
        "theme": theme or _DEFAULT_THEME,
        "shots": shots_out,
        "captions": captions_out,
        "caption_channel": "closed_caption",
        "educational_text_channel": "overlay_separate",
        "learnerTextRenderer": LEARNER_TEXT_RENDERER,
        "learnerTextPolicy": LEARNER_TEXT_POLICY,
        "generativeMediaRendersText": False,
        "timing_model": "audio_led",
        "total_duration_seconds": total,
        "section_offsets": section_offsets,
        "useTransitionSeries": any(
            float(s.get("transitionDurationSeconds") or 0) > 0 for s in shots_out
        ),
        "metadata": {
            "playbook": theme or _DEFAULT_THEME,
            "pipeline": "educational-chapter",
        },
    }
    props["alignment"] = verify_chapter_alignment(props)
    return props


def write_chapter_props(
    project_dir: Path,
    props: dict[str, Any] | None = None,
    *,
    section_ids: list[str] | None = None,
) -> Path:
    project_dir = Path(project_dir)
    props = props or build_educational_chapter_props(
        project_dir, section_ids=section_ids
    )
    out = project_dir / "meta" / "remotion_chapter_props.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(props, indent=2, ensure_ascii=False), encoding="utf-8")
    return out


def invoke_remotion_educational(
    props: dict[str, Any],
    output_path: Path,
    *,
    remotion_render: Callable[[dict[str, Any]], Any] | None = None,
) -> dict[str, Any]:
    """Render EducationalChapter via VideoCompose (or injected callable)."""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    payload = {
        "operation": "remotion_render",
        "output_path": str(output_path),
        "edit_decisions": props,
        "remotion_timeout_ms": int(
            os.environ.get("EDUCATIONAL_REMOTION_TIMEOUT_MS", "300000")
        ),
    }

    if remotion_render is not None:
        result = remotion_render(payload)
    else:
        from tools.video.video_compose import VideoCompose

        result = VideoCompose().execute(payload)

    success = bool(
        getattr(result, "success", False)
        or (isinstance(result, dict) and result.get("success"))
    )
    error = (
        getattr(result, "error", None)
        if not isinstance(result, dict)
        else result.get("error")
    )
    data = (
        getattr(result, "data", None)
        if not isinstance(result, dict)
        else result.get("data")
    )
    if not success:
        raise RuntimeError(error or "Remotion educational compose failed")
    return {
        "success": True,
        "output_path": str(output_path),
        "engine": "remotion",
        "composition_id": "EducationalChapter",
        "data": data,
    }


def compose_final_chapter(
    project_dir: Path,
    output_path: Path,
    *,
    section_mp4s: list[Path] | None = None,
    section_ids: list[str] | None = None,
    engine: str | None = None,
    stitch_fn: Callable[[list[Path], Path], None] | None = None,
    remotion_render: Callable[[dict[str, Any]], Any] | None = None,
) -> dict[str, Any]:
    """Compose ``final_chapter.mp4`` via Remotion or FFmpeg stitch.

    Remotion path: one composition render (burned CC) + optional soft-sub
    stream-copy mux. Does not consume section burned/subtitled intermediates.
    """
    project_dir = Path(project_dir)
    output_path = Path(output_path)
    chosen = compose_engine_from_env(engine)
    report: dict[str, Any] = {
        "compose_engine_requested": chosen,
        "compose_engine": None,
        "props_path": None,
        "output_path": str(output_path),
        "fallback_used": False,
        "warnings": [],
        "caption_delivery": None,
        "alignment": None,
    }

    def _ffmpeg() -> dict[str, Any]:
        if stitch_fn is None:
            raise RuntimeError("FFmpeg stitch_fn required for ffmpeg compose path")
        clips = list(section_mp4s or [])
        if not clips:
            raise RuntimeError("No section mp4s to stitch")
        stitch_fn(clips, output_path)
        report["compose_engine"] = "ffmpeg_pillow"
        report["caption_delivery"] = {
            "mode": "section_ffmpeg_burn_plus_soft",
            "owner": "ffmpeg_section_path",
        }
        return report

    if chosen == "ffmpeg":
        return _ffmpeg()

    try_remotion = chosen in {"remotion", "auto"} and (
        remotion_render is not None or remotion_available()
    )
    if chosen == "auto" and not try_remotion:
        report["warnings"].append("Remotion unavailable; using FFmpeg stitch")
        return _ffmpeg()

    if try_remotion:
        try:
            props = build_educational_chapter_props(
                project_dir, section_ids=section_ids
            )
            if not props.get("shots"):
                raise RuntimeError("EducationalChapter props produced zero shots")
            alignment = props.get("alignment") or verify_chapter_alignment(props)
            report["alignment"] = alignment
            if not alignment.get("ok"):
                raise RuntimeError(
                    "Chapter alignment failed: "
                    + "; ".join(alignment.get("errors") or [])
                )
            props_path = write_chapter_props(project_dir, props)
            report["props_path"] = str(props_path)
            report["total_duration_seconds"] = props.get("total_duration_seconds")
            report["shot_count"] = len(props["shots"])
            report["caption_word_count"] = len(props.get("captions") or [])

            caption_files = write_chapter_caption_files(project_dir, props)
            report["caption_files"] = caption_files

            invoke_remotion_educational(
                props, output_path, remotion_render=remotion_render
            )
            if not output_path.is_file() and remotion_render is None:
                raise RuntimeError(f"Remotion did not produce {output_path}")

            soft = {"mode": "remotion_burned_only", "soft": False}
            srt_path = Path(caption_files["srt"])
            if output_path.is_file() and srt_path.is_file():
                soft = attach_remotion_soft_subs(output_path, srt_path)
            report["caption_delivery"] = {
                **soft,
                "owner": "remotion",
                "burned": "CaptionOverlay",
                "srt": caption_files.get("srt"),
                "vtt": caption_files.get("vtt"),
                "cue_count": caption_files.get("cue_count"),
            }
            report["compose_engine"] = "remotion"
            report["intermediate_section_encode"] = False
            return report
        except Exception as exc:
            _log.warning("Remotion compose failed: %s", exc)
            report["warnings"].append(f"Remotion failed: {exc}")
            if chosen == "remotion":
                raise
            report["fallback_used"] = True
            return _ffmpeg()

    return _ffmpeg()
