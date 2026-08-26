"""Render one internal chapter section (DRY_RUN or LIVE)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Optional

from lib.educational_chapter.overlays import (
    attach_soft_subtitles,
    burn_captions_drawtext,
    image_to_video,
    render_educational_overlay,
    render_title_card,
    shift_srt,
)
from lib.educational_chapter.local_tts import (
    local_tts_available,
    synthesize_local_wav,
)
from lib.educational_chapter.characters import (
    NEGATIVE,
    build_character_sheet_prompt,
    character_seed,
)
from lib.educational_slice.fixtures import SHOT_COLORS, make_mock_narration_wav, make_mock_shot_video
from lib.educational_slice.quality_gates import run_quality_gates
from lib.educational_slice.resolution import PROJECT_RESOLUTION, mark_normalized
from lib.educational_slice.timeline import (
    build_audio_led_timeline,
    render_srt,
    render_vtt,
    timeline_to_subtitle_gen_segments,
)

# LIVE narration: local Piper (OpenMontage piper_tts) is primary.
# Opt into ModelsLab only with EDUCATIONAL_TTS_PROVIDER=modelslab.
_TTS_PROVIDER_ENV = "EDUCATIONAL_TTS_PROVIDER"


def _prefer_modelslab_tts() -> bool:
    return os.environ.get(_TTS_PROVIDER_ENV, "piper").strip().lower() in {
        "modelslab",
        "modelslab_tts",
        "qwen",
        "qwen-tts",
    }


def _is_wallet_exhausted(error: str | None) -> bool:
    msg = (error or "").lower()
    return "exhausted your third party" in msg or "fund your wallet" in msg


def _ffprobe_duration(path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        text=True,
    ).strip()
    return float(out)


def _run_ffmpeg(args: list[str]) -> None:
    proc = subprocess.run(["ffmpeg", "-y", *args], capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr[-2000:] or "ffmpeg failed")


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def _synth_narration_wav(
    text: str,
    path: Path,
    *,
    duration_fallback: float,
    section_title: str = "",
    is_title: bool = False,
) -> dict:
    """Prefer real local speech; fall back to audible tone only if TTS missing.

    Captions keep ``text``. Piper gets an analyzed/rewritten spoken line.
    """
    from lib.educational_chapter.spoken_text import prepare_spoken_line

    prepared = prepare_spoken_line(
        text, section_title=section_title, is_title=is_title
    )
    spoken = prepared["spoken"]
    sidecar = path.with_name(path.stem + ".spoken.json")
    _write_json(sidecar, prepared)
    # #region agent log
    try:
        import json as _json
        import time as _time

        with open(
            r"d:\video_pipeline\write_script\debug-23190e.log",
            "a",
            encoding="utf-8",
        ) as _fh:
            _fh.write(
                _json.dumps(
                    {
                        "sessionId": "23190e",
                        "runId": "pre-fix",
                        "hypothesisId": "A",
                        "location": "section_render.py:_synth_narration_wav",
                        "message": "TTS input after script analysis",
                        "data": {
                            "path": str(path),
                            "caption_original": (text or "")[:300],
                            "tts_spoken": spoken[:300],
                            "did_rewrite": prepared.get("did_rewrite"),
                            "llm_ok": (prepared.get("llm") or {}).get("ok"),
                            "is_title": is_title,
                            "section_title": section_title,
                        },
                        "timestamp": int(_time.time() * 1000),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
    except OSError:
        pass
    # #endregion
    if local_tts_available():
        info = synthesize_local_wav(spoken, path)
        return {
            "status": "local_tts",
            **info,
            "api_called": False,
            "spoken_rewrite": prepared.get("did_rewrite"),
            "spoken_sidecar": str(sidecar),
        }
    make_mock_narration_wav(path, duration_fallback)
    return {
        "status": "fixture_tone",
        "provider": "ffmpeg_sine",
        "api_called": False,
        "warning": "No local TTS (Piper/Windows SAPI); used tone placeholder",
        "spoken_rewrite": prepared.get("did_rewrite"),
        "spoken_sidecar": str(sidecar),
    }


def _fit_video_to_audio(video: Path, audio: Path, output: Path) -> float:
    a_dur = _ffprobe_duration(audio)
    v_dur = _ffprobe_duration(video)
    output.parent.mkdir(parents=True, exist_ok=True)
    if a_dur <= v_dur + 0.05:
        _run_ffmpeg(
            [
                "-i",
                str(video),
                "-i",
                str(audio),
                "-t",
                f"{a_dur:.3f}",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-shortest",
                str(output),
            ]
        )
    else:
        pad = a_dur - v_dur
        _run_ffmpeg(
            [
                "-i",
                str(video),
                "-i",
                str(audio),
                "-filter_complex",
                f"[0:v]tpad=stop_mode=clone:stop_duration={pad:.3f}[v]",
                "-map",
                "[v]",
                "-map",
                "1:a",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-shortest",
                str(output),
            ]
        )
    return a_dur


def _concat_segments(segments: list[Path], output: Path) -> None:
    lst = output.parent / "concat_list.txt"
    with lst.open("w", encoding="utf-8") as f:
        for seg in segments:
            p = seg.resolve().as_posix().replace("'", "'\\''")
            f.write(f"file '{p}'\n")
    _run_ffmpeg(["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(output)])


def _needs_edu_overlay(visual_type: str) -> bool:
    return visual_type in {
        "EDUCATIONAL_TEXT",
        "QUIZ",
        "TABLE",
        "MOTION_GRAPHIC",
        "DIAGRAM",
    }


def _apply_edu_overlay_to_segment(
    *,
    segment: Path,
    shot: dict[str, Any],
    beat: dict[str, Any],
    overlays_dir: Path,
) -> Path:
    if not _needs_edu_overlay(str(shot.get("visual_type") or "")):
        return segment
    overlays_dir.mkdir(parents=True, exist_ok=True)
    shot_id = shot["shot_id"]
    png = overlays_dir / f"{shot_id}_edu.png"
    heading = (shot.get("visual_type") or "Lesson").replace("_", " ").title()
    body = (beat.get("narration") or shot.get("description") or "")[:220]
    render_educational_overlay(png, heading=heading, body=body)
    out = overlays_dir / f"{shot_id}_edu_muxed.mp4"
    # Full-duration overlay (educational card visible for whole shot)
    from lib.educational_chapter.overlays import composite_overlay_timed

    dur = max(0.5, _ffprobe_duration(segment))
    composite_overlay_timed(segment, png, out, start=0.0, end=dur)
    return out


def _chunk_text(text: str, max_chars: int = 900) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    words = text.split()
    chunks: list[str] = []
    cur: list[str] = []
    for w in words:
        trial = " ".join(cur + [w])
        if len(trial) > max_chars and cur:
            chunks.append(" ".join(cur))
            cur = [w]
        else:
            cur.append(w)
    if cur:
        chunks.append(" ".join(cur))
    return chunks


def _cast_dir_for_section(section_dir: Path) -> Path:
    """projects/<lesson>/cast — shared across sections for identity lock."""
    # section_dir = .../sections/section-01 → project root is parents[1]
    return Path(section_dir).resolve().parent.parent / "cast"


def _ensure_character_sheets(
    *,
    package: dict[str, Any],
    cast_dir: Path,
    img_tool: Any,
    report: dict[str, Any],
    resume: bool,
) -> dict[str, str]:
    """Generate once-per-lesson portrait refs; return {char_id: image_url}."""
    cast_dir.mkdir(parents=True, exist_ok=True)
    neg = (package.get("style") or {}).get("negative_prompt") or NEGATIVE
    urls: dict[str, str] = {}
    for char in package.get("characters") or []:
        cid = str(char.get("id") or "")
        if not cid:
            continue
        png = cast_dir / f"{cid}.png"
        url_side = cast_dir / f"{cid}.url.txt"
        if resume and url_side.is_file() and png.is_file():
            urls[cid] = url_side.read_text(encoding="utf-8").strip()
            continue
        if resume and url_side.is_file():
            urls[cid] = url_side.read_text(encoding="utf-8").strip()
            continue
        prompt = build_character_sheet_prompt(char)
        seed = int(char.get("seed") or character_seed(cid))
        ires = img_tool.execute(
            {
                "prompt": prompt,
                "model": "flux-2-dev",
                "negative_prompt": neg,
                "width": 768,
                "height": 768,
                "seed": seed,
                "output_path": str(png),
            }
        )
        report["api_calls"] = int(report.get("api_calls") or 0) + 1
        if not ires.success:
            report.setdefault("warnings", []).append(
                f"cast sheet {cid} failed: {ires.error}"
            )
            continue
        image_url = ires.data.get("image_url")
        if image_url:
            url_side.write_text(image_url, encoding="utf-8")
            urls[cid] = image_url
            jobs_note = report.setdefault("cast_sheets", [])
            if isinstance(jobs_note, list):
                jobs_note.append(
                    {"character_id": cid, "url": image_url, "path": str(png)}
                )
    # Persist continuity sidecar path
    (cast_dir / "continuity.url.txt").touch(exist_ok=True)
    return urls


def _pick_init_image(
    *,
    shot: dict[str, Any],
    cast_urls: dict[str, str],
    continuity_url: Optional[str],
) -> Optional[str]:
    """Prefer prior-shot continuity, else first story character sheet."""
    if continuity_url:
        return continuity_url
    for cid in shot.get("characters") or []:
        if cid in cast_urls and cid != "CHAR_HOST":
            return cast_urls[cid]
    for cid in shot.get("characters") or []:
        if cid in cast_urls:
            return cast_urls[cid]
    return None


def _ffmpeg_hold_still(img_path: Path, vid_path: Path, *, duration: float = 5.0) -> None:
    """Film-like Ken Burns fallback when LTX I2V is unavailable (wallet/API).

    Slow zoom + slight pan beats a frozen still slideshow while audio leads.
    """
    dur = max(3.0, float(duration))
    frames = max(48, int(dur * 24))
    zexpr = f"min(1.12,1+0.12*on/{frames})"
    _run_ffmpeg(
        [
            "-loop",
            "1",
            "-i",
            str(img_path),
            "-t",
            f"{dur:.3f}",
            "-vf",
            (
                "scale=2200:1238:force_original_aspect_ratio=increase,"
                f"zoompan=z='{zexpr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                f"d={frames}:s=1920x1080:fps=24,"
                "setsar=1"
            ),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(vid_path),
        ]
    )


def _run_i2v(
    *,
    vid_tool: Any,
    shot: dict[str, Any],
    image_url: str,
    vid_path: Path,
    neg: str,
) -> Any:
    """Prefer LTX, then Wan, before giving up to Ken Burns."""
    timeout = float(os.environ.get("MODELSLAB_VIDEO_TIMEOUT", "180"))
    models = ["ltx-2.3", "wan2.2"]
    last = None
    for model in models:
        last = vid_tool.execute(
            {
                "prompt": shot["video_prompt"],
                "operation": "image_to_video",
                "model": model,
                "api_variant": "ultra",
                "reference_image_url": image_url,
                "fps": 16,
                "num_frames": 81,
                "resolution": 480,
                "negative_prompt": neg,
                "output_path": str(vid_path),
                "timeout_seconds": timeout,
            }
        )
        if last.success:
            last.data = {**(last.data or {}), "i2v_model": model}
            return last
        if not _is_wallet_exhausted(last.error):
            # Transient / prompt error — don't burn a second paid attempt blindly
            break
    return last


def render_section(
    *,
    package: dict[str, Any],
    section_dir: Path,
    generation_mode: str = "DRY_RUN",
    resume: bool = True,
) -> dict[str, Any]:
    mode = generation_mode.upper()
    section_dir = Path(section_dir)
    dirs = {
        "root": section_dir,
        "meta": section_dir / "meta",
        "images": section_dir / "assets" / "images",
        "videos": section_dir / "assets" / "videos",
        "videos_norm": section_dir / "assets" / "videos_normalized",
        "audio": section_dir / "assets" / "audio",
        "segments": section_dir / "assets" / "segments",
        "overlays": section_dir / "assets" / "overlays",
        "captions": section_dir / "assets" / "captions",
        "renders": section_dir / "renders",
        "titles": section_dir / "assets" / "titles",
    }
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)

    _write_json(dirs["meta"] / "section_package.json", package)
    report: dict[str, Any] = {
        "section_id": package["section"]["id"],
        "generation_mode": mode,
        "api_calls": 0,
        "cost_usd": 0.0,
        "blockers": [],
        "shots": [],
        "success": False,
        "section_mp4": None,
    }

    final = dirs["renders"] / "section.mp4"
    if resume and final.is_file() and _ffprobe_duration(final) > 1:
        report["success"] = True
        report["section_mp4"] = str(final)
        report["resumed"] = True
        report["actual_duration_seconds"] = _ffprobe_duration(final)
        _write_json(dirs["meta"] / "section_report.json", report)
        return report

    beat_audio_durations: dict[str, float] = {}
    segments: list[Path] = []
    assets_present: dict[str, bool] = {}
    resolution_assets: list[dict[str, Any]] = []
    jobs: dict[str, Any] = {
        "generation_mode": mode,
        "image_jobs": [],
        "video_jobs": [],
        "tts_jobs": [],
    }

    if mode == "DRY_RUN":
        beats_by_id = {b["beat_id"]: b for b in package["narration_beats"]}
        for shot in package["shot_plan"]:
            shot_id = shot["shot_id"]
            beat_id = shot["narration_beat_id"]
            beat = beats_by_id[beat_id]
            dur = float(shot["duration"])
            aud = dirs["audio"] / f"{shot_id}.wav"
            vid = dirs["videos"] / f"{shot_id}_fixture.mp4"
            seg = dirs["segments"] / f"{shot_id}_muxed.mp4"
            if not (resume and aud.is_file()):
                tts_info = _synth_narration_wav(
                    beat["narration"], aud, duration_fallback=dur
                )
            else:
                tts_info = {"status": "resumed", "api_called": False}
            a_dur = _ffprobe_duration(aud)
            beat_audio_durations[beat_id] = a_dur
            if not (resume and vid.is_file()):
                transform = make_mock_shot_video(
                    vid,
                    duration_seconds=min(a_dur, 5.0),
                    label=f"{package['section']['id']} {shot_id}",
                    color=SHOT_COLORS.get(shot_id, "0x2A4A6A"),
                )
            else:
                transform = mark_normalized(
                    {
                        "native_width": 1920,
                        "native_height": 1080,
                        "target_width": 1920,
                        "target_height": 1080,
                        "normalization_applied": True,
                        "resize_status": "not_required",
                    }
                )
            if not (resume and seg.is_file()):
                _fit_video_to_audio(vid, aud, seg)
            seg = _apply_edu_overlay_to_segment(
                segment=seg,
                shot=shot,
                beat=beat,
                overlays_dir=dirs["overlays"],
            )
            segments.append(seg)
            assets_present[f"audio:{shot_id}"] = True
            assets_present[f"video:{shot_id}"] = True
            assets_present[f"segment:{shot_id}"] = True
            resolution_assets.append(
                {"shot_id": shot_id, "transform": transform, "scheduled_resize_passes": 0}
            )
            jobs["tts_jobs"].append(
                {
                    "job_id": f"tts_{shot_id}",
                    **tts_info,
                }
            )
            jobs["image_jobs"].append(
                {"job_id": f"img_{shot_id}", "status": "planned_not_executed", "api_called": False}
            )
            jobs["video_jobs"].append(
                {"job_id": f"vid_{shot_id}", "status": "dry_run_fixture", "api_called": False}
            )
            report["shots"].append({"shot_id": shot_id, "status": "dry_run_fixture"})
    else:
        from tools.graphics.modelslab_image import ModelsLabImage
        from tools.video.modelslab_video import ModelsLabVideo

        img = ModelsLabImage()
        vid_tool = ModelsLabVideo()
        for tool, name in (
            (img, "modelslab_image"),
            (vid_tool, "modelslab_video"),
        ):
            if tool.get_status().value != "available":
                report["blockers"].append(f"{name} unavailable")

        use_modelslab_tts = _prefer_modelslab_tts()
        tts = None
        if use_modelslab_tts:
            from tools.audio.modelslab_tts import ModelsLabTTS

            tts = ModelsLabTTS()
            if tts.get_status().value != "available":
                report.setdefault("warnings", []).append(
                    "modelslab_tts unavailable; falling back to local Piper/SAPI"
                )
                use_modelslab_tts = False

        if not use_modelslab_tts and not local_tts_available():
            report["blockers"].append(
                "No narration TTS available (install Piper: pip install piper-tts, "
                "or ensure Windows SAPI works). ModelsLab TTS is skipped by default; "
                f"set {_TTS_PROVIDER_ENV}=modelslab to opt in."
            )
        if report["blockers"]:
            _write_json(dirs["meta"] / "section_report.json", report)
            return report

        voice = package["voice"]
        neg = package["style"]["negative_prompt"]
        beats = {b["beat_id"]: b for b in package["narration_beats"]}
        i2v_disabled_reason: Optional[str] = None
        cast_dir = _cast_dir_for_section(section_dir)
        cast_urls = _ensure_character_sheets(
            package=package,
            cast_dir=cast_dir,
            img_tool=img,
            report=report,
            resume=resume,
        )
        continuity_side = cast_dir / "continuity.url.txt"
        continuity_url: Optional[str] = None
        if resume and continuity_side.is_file():
            raw = continuity_side.read_text(encoding="utf-8").strip()
            continuity_url = raw or None

        for shot in package["shot_plan"]:
            beat = beats[shot["narration_beat_id"]]
            shot_id = shot["shot_id"]
            aud = dirs["audio"] / f"{shot_id}.wav"
            img_path = dirs["images"] / f"{shot_id}.png"
            vid_path = dirs["videos"] / f"{shot_id}.mp4"
            norm = dirs["videos_norm"] / f"{shot_id}.mp4"
            seg = dirs["segments"] / f"{shot_id}_muxed.mp4"

            if not (resume and aud.is_file()):
                tts_ok = False
                # PRIMARY: local Piper (OpenMontage piper_tts path) / Windows SAPI
                if not use_modelslab_tts:
                    try:
                        tts_info = _synth_narration_wav(
                            beat["narration"],
                            aud,
                            duration_fallback=float(shot["duration"]),
                        )
                        if tts_info.get("status") == "fixture_tone":
                            report.setdefault("warnings", []).append(
                                f"{shot_id} TTS used sine tone placeholder — install Piper"
                            )
                        jobs["tts_jobs"].append(
                            {
                                "job_id": f"tts_{shot_id}",
                                **tts_info,
                                "api_called": False,
                            }
                        )
                        tts_ok = aud.is_file() and aud.stat().st_size > 1000
                    except Exception as exc:
                        report["blockers"].append(f"{shot_id} local TTS failed: {exc}")
                        continue
                else:
                    # Opt-in ModelsLab path — fail fast then fall back to Piper
                    assert tts is not None
                    chunks = _chunk_text(beat["narration"], 900)
                    chunk_paths: list[Path] = []
                    tts_failed = False
                    for ci, chunk in enumerate(chunks):
                        cpath = dirs["audio"] / f"{shot_id}_c{ci}.wav"
                        tres = tts.execute(
                            {
                                "text": chunk,
                                "model": voice.get("model", "qwen-tts"),
                                "language": voice.get("language", "english"),
                                "output_path": str(cpath),
                                "timeout_seconds": float(
                                    os.environ.get("MODELSLAB_TTS_TIMEOUT", "45")
                                ),
                            }
                        )
                        report["api_calls"] += 1
                        if not tres.success:
                            tts_failed = True
                            report.setdefault("warnings", []).append(
                                f"{shot_id} modelslab_tts failed ({tres.error}); "
                                "falling back to local Piper/SAPI"
                            )
                            break
                        chunk_paths.append(cpath)
                    if not tts_failed and chunk_paths:
                        if len(chunk_paths) == 1:
                            shutil.copy2(chunk_paths[0], aud)
                        else:
                            lst = dirs["audio"] / f"{shot_id}_alist.txt"
                            with lst.open("w", encoding="utf-8") as f:
                                for cp in chunk_paths:
                                    f.write(f"file '{cp.resolve().as_posix()}'\n")
                            _run_ffmpeg(
                                [
                                    "-f",
                                    "concat",
                                    "-safe",
                                    "0",
                                    "-i",
                                    str(lst),
                                    "-c",
                                    "copy",
                                    str(aud),
                                ]
                            )
                        jobs["tts_jobs"].append(
                            {
                                "job_id": f"tts_{shot_id}",
                                "status": "modelslab",
                                "api_called": True,
                            }
                        )
                        tts_ok = True
                    else:
                        if not local_tts_available():
                            report["blockers"].append(
                                f"{shot_id} TTS: modelslab failed and no local TTS"
                            )
                            continue
                        tts_info = _synth_narration_wav(
                            beat["narration"],
                            aud,
                            duration_fallback=float(shot["duration"]),
                        )
                        jobs["tts_jobs"].append(
                            {
                                "job_id": f"tts_{shot_id}",
                                "status": "local_tts_fallback",
                                **tts_info,
                                "api_called": True,
                            }
                        )
                        tts_ok = aud.is_file()
                if not tts_ok:
                    report["blockers"].append(f"{shot_id} TTS produced no audio file")
                    continue
            a_dur = _ffprobe_duration(aud)
            beat_audio_durations[beat["beat_id"]] = a_dur

            image_url: Optional[str] = None
            init_ref = _pick_init_image(
                shot=shot, cast_urls=cast_urls, continuity_url=continuity_url
            )
            i2i_strength = float(
                (shot.get("generation") or {}).get("i2i_strength")
                or os.environ.get("MODELSLAB_I2I_STRENGTH", "0.45")
            )
            img_payload: dict[str, Any] = {
                "prompt": shot["image_prompt"],
                "model": "flux-2-dev",
                "negative_prompt": neg,
                "width": 1024,
                "height": 576,
                "output_path": str(img_path),
            }
            if init_ref:
                img_payload["init_image"] = init_ref
                img_payload["strength"] = i2i_strength
                # Keep seed stable when using primary character sheet
                for cid in shot.get("characters") or []:
                    if cid in cast_urls and cid != "CHAR_HOST":
                        img_payload["seed"] = character_seed(cid)
                        break

            if not (resume and img_path.is_file()):
                ires = img.execute(img_payload)
                report["api_calls"] += 1
                if not ires.success:
                    report["blockers"].append(f"{shot_id} image: {ires.error}")
                    continue
                image_url = ires.data.get("image_url")
                jobs["image_jobs"].append(
                    {
                        "job_id": f"img_{shot_id}",
                        "status": "i2i" if init_ref else "t2i",
                        "init_image": bool(init_ref),
                        "api_called": True,
                    }
                )
            else:
                meta = dirs["images"] / f"{shot_id}.url.txt"
                if meta.is_file():
                    image_url = meta.read_text(encoding="utf-8").strip()
                else:
                    ires = img.execute(img_payload)
                    report["api_calls"] += 1
                    image_url = ires.data.get("image_url") if ires.success else None
            if image_url:
                (dirs["images"] / f"{shot_id}.url.txt").write_text(
                    image_url, encoding="utf-8"
                )
                # Lock continuity for subsequent shots in this lesson
                if shot.get("visual_type") in {
                    "STORY_ANIMATION",
                    "CHARACTER_SCENE",
                    "ROLEPLAY",
                }:
                    continuity_url = image_url
                    continuity_side.write_text(image_url, encoding="utf-8")

            op = shot["generation"]["video_operation"]
            if op == "hold_still" or i2v_disabled_reason:
                if op == "image_to_video" and i2v_disabled_reason:
                    report.setdefault("warnings", []).append(
                        f"{shot_id} I2V skipped ({i2v_disabled_reason}); hold_still"
                    )
                if not (resume and vid_path.is_file()):
                    _ffmpeg_hold_still(img_path, vid_path, duration=min(a_dur, 8.0))
                transform = mark_normalized(
                    {
                        **dict(shot["resolution"]["video"]),
                        "native_width": 1920,
                        "native_height": 1080,
                        "normalization_applied": True,
                        "resize_status": "applied_once",
                    }
                )
                shutil.copy2(vid_path, norm)
                jobs["video_jobs"].append(
                    {
                        "job_id": f"vid_{shot_id}",
                        "status": "hold_still",
                        "api_called": False,
                    }
                )
            else:
                if not image_url:
                    report["blockers"].append(f"{shot_id} missing image_url for I2V")
                    continue
                if not (resume and vid_path.is_file()):
                    vres = _run_i2v(
                        vid_tool=vid_tool,
                        shot=shot,
                        image_url=image_url,
                        vid_path=vid_path,
                        neg=neg,
                    )
                    report["api_calls"] += 1
                    if not vres.success:
                        if _is_wallet_exhausted(vres.error):
                            i2v_disabled_reason = (
                                "ModelsLab third-party wallet exhausted — "
                                "fund wallet for LTX/Wan I2V"
                            )
                        _ffmpeg_hold_still(
                            img_path, vid_path, duration=min(a_dur, 8.0)
                        )
                        report.setdefault("warnings", []).append(
                            f"{shot_id} I2V fallback to Ken Burns: {vres.error}"
                        )
                        jobs["video_jobs"].append(
                            {
                                "job_id": f"vid_{shot_id}",
                                "status": "ken_burns_fallback",
                                "error": vres.error,
                                "api_called": True,
                            }
                        )
                    else:
                        jobs["video_jobs"].append(
                            {
                                "job_id": f"vid_{shot_id}",
                                "status": "ltx_i2v",
                                "model": (vres.data or {}).get("i2v_model"),
                                "api_called": True,
                            }
                        )
                scale = shot["resolution"]["video"]["transform_once"]["filter"]
                if not (resume and norm.is_file()):
                    _run_ffmpeg(
                        [
                            "-i",
                            str(vid_path),
                            "-vf",
                            scale,
                            "-c:v",
                            "libx264",
                            "-pix_fmt",
                            "yuv420p",
                            str(norm),
                        ]
                    )
                transform = mark_normalized(dict(shot["resolution"]["video"]))

            if not (resume and seg.is_file()):
                _fit_video_to_audio(norm if norm.is_file() else vid_path, aud, seg)
            seg = _apply_edu_overlay_to_segment(
                segment=seg,
                shot=shot,
                beat=beat,
                overlays_dir=dirs["overlays"],
            )
            segments.append(seg)
            assets_present[f"audio:{shot_id}"] = True
            assets_present[f"video:{shot_id}"] = True
            assets_present[f"segment:{shot_id}"] = True
            resolution_assets.append(
                {"shot_id": shot_id, "transform": transform, "scheduled_resize_passes": 1}
            )
            report["shots"].append(
                {
                    "shot_id": shot_id,
                    "status": "live_ok",
                    "i2i": bool(init_ref),
                    "video_op": (
                        "ken_burns"
                        if i2v_disabled_reason or op == "hold_still"
                        else op
                    ),
                }
            )
            time.sleep(0.3)

    for b in package["narration_beats"]:
        beat_audio_durations.setdefault(
            b["beat_id"], float(b["estimated_duration_seconds"])
        )

    timeline = build_audio_led_timeline(package, beat_audio_durations=beat_audio_durations)
    _write_json(dirs["meta"] / "timeline.json", timeline)
    srt = dirs["captions"] / "section.srt"
    vtt = dirs["captions"] / "section.vtt"
    srt.write_text(render_srt(timeline["captions"]), encoding="utf-8")
    vtt.write_text(render_vtt(timeline["captions"]), encoding="utf-8")
    try:
        from tools.subtitle.subtitle_gen import SubtitleGen

        SubtitleGen().execute(
            {
                "segments": timeline_to_subtitle_gen_segments(timeline),
                "format": "srt",
                "output_path": str(dirs["captions"] / "section.subtitle_gen.srt"),
            }
        )
    except Exception:
        pass

    res_manifest = {
        "project": dict(PROJECT_RESOLUTION),
        "assets": resolution_assets,
        "policy": {"normalize_once": True, "forbid_double_resize": True},
    }
    _write_json(dirs["meta"] / "resolution_manifest.json", res_manifest)
    gates = run_quality_gates(
        package=package,
        jobs=jobs,
        timeline=timeline,
        resolution_manifest=res_manifest,
        assets_present=assets_present,
        generation_mode=mode,
    )
    _write_json(dirs["meta"] / "quality_gates.json", gates)
    if not gates["passed"]:
        report["blockers"].extend(gates["errors"])
        _write_json(dirs["meta"] / "section_report.json", report)
        return report

    if len(segments) != len(package["shot_plan"]):
        report["blockers"].append(
            f"segments {len(segments)}/{len(package['shot_plan'])}"
        )
        _write_json(dirs["meta"] / "section_report.json", report)
        return report

    # Title card (on-screen title text via Pillow — not AI text)
    title_png = dirs["titles"] / "section_title.png"
    title_vid = dirs["titles"] / "section_title.mp4"
    title_aud = dirs["titles"] / "section_title.wav"
    title_seg = dirs["titles"] / "section_title_muxed.mp4"
    render_title_card(
        title_png,
        title=str(package["section"].get("title") or "Lesson Section"),
        subtitle=str(package.get("lesson", {}).get("title") or ""),
    )
    image_to_video(title_png, title_vid, duration=2.5)
    title_line = str(package["section"].get("title") or "Lesson Section")
    _synth_narration_wav(title_line, title_aud, duration_fallback=2.5)
    _fit_video_to_audio(title_vid, title_aud, title_seg)

    body = dirs["renders"] / "section_body.mp4"
    if len(segments) == 1:
        shutil.copy2(segments[0], body)
    else:
        _concat_segments(segments, body)

    # Burned-in captions on body (PNG overlays — works without libass)
    burned = dirs["renders"] / "section_burned.mp4"
    burn_info = burn_captions_drawtext(
        body, srt, burned, work_dir=dirs["captions"] / "burn_work"
    )

    # Prepend title; soft SRT must be shifted by title duration
    titled = dirs["renders"] / "section_titled.mp4"
    _concat_segments([title_seg, burned], titled)
    title_dur = _ffprobe_duration(title_seg)
    srt_shifted = dirs["captions"] / "section_with_title.srt"
    srt_shifted.write_text(
        shift_srt(srt.read_text(encoding="utf-8"), title_dur), encoding="utf-8"
    )
    soft_info = attach_soft_subtitles(titled, srt_shifted, final)

    report["section_mp4"] = str(final)
    report["actual_duration_seconds"] = _ffprobe_duration(final)
    report["success"] = True
    report["has_closed_captions"] = True
    report["has_title_card"] = True
    report["has_text_overlays"] = any(
        _needs_edu_overlay(str(s.get("visual_type") or "")) for s in package["shot_plan"]
    )
    report["caption_delivery"] = {**burn_info, **soft_info}
    report["timeline_total_seconds"] = timeline["total_duration_seconds"]
    _write_json(dirs["meta"] / "section_report.json", report)
    return report
