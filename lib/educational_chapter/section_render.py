"""Render one internal chapter section (DRY_RUN or LIVE)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Optional

from lib.educational_chapter.display_titles import title_card_violates_policy
from lib.educational_chapter.edu_overlays import render_structured_overlay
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
from lib.educational_chapter.intent_planner import score_visual_quality
from lib.educational_chapter.render_router import render_shot_video
from lib.educational_slice.timeline import (
    build_audio_led_timeline,
    render_srt,
    render_vtt,
    timeline_to_subtitle_gen_segments,
)
from lib.qa.prompt_qa import PromptQAAgent
from lib.qa.qa_agent import AssetQAAgent
# Shared default so section_render and the tool always agree on the
# effective ModelsLab video timeout. Env var: MODELSLAB_VIDEO_TIMEOUT.
from tools.video.modelslab_video import MODELSLAB_VIDEO_DEFAULT_TIMEOUT_SECONDS

# Reused across every shot in every section. The agent is stateless
# (its rule tables are class-level frozensets) so a single instance is safe.
_prompt_qa_agent = PromptQAAgent()
_asset_qa_agent = AssetQAAgent()

# LIVE narration: local Piper (OpenMontage piper_tts) is primary.
# Opt into ModelsLab only with EDUCATIONAL_TTS_PROVIDER=modelslab.
_TTS_PROVIDER_ENV = "EDUCATIONAL_TTS_PROVIDER"
_DEBUG_LOG = r"d:\video_pipeline\write_script\debug-23190e.log"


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


def _image_model_for_shot(shot: dict[str, Any]) -> str:
    gen = shot.get("generation") or {}
    return str(
        os.environ.get("EDUCATIONAL_IMAGE_MODEL")
        or gen.get("image_model")
        or "qwen"
    ).strip()


def _video_models_for_shot(shot: dict[str, Any]) -> list[str]:
    """Prefer Wan 2.2 (user lock), allow LTX fallback only if Wan fails wallet-safe."""
    gen = shot.get("generation") or {}
    primary = str(
        os.environ.get("EDUCATIONAL_VIDEO_MODEL")
        or gen.get("video_model")
        or "wan2.2"
    ).strip()
    ordered = [primary]
    for alt in ("wan2.2", "ltx-2.3"):
        if alt not in ordered:
            ordered.append(alt)
    return ordered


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


def _run_prompt_qa_gate(
    *,
    package: dict[str, Any],
    shot: dict[str, Any],
    qa_dir: Path,
) -> Any:
    """Review adapted image + video prompts. Writes an audit JSON per shot."""
    result = _prompt_qa_agent.review_shot_prompt(
        shot_spec=shot,
        adapted_prompt={
            "image_prompt": shot.get("image_prompt", ""),
            "video_prompt": shot.get("video_prompt", ""),
        },
        textbook_lesson=package.get("textbook_lesson"),
        teaching_section=package.get("section"),
        source_grounding=package.get("source_grounding"),
    )
    shot_id = shot.get("shot_id", "unknown")
    qa_dir.mkdir(parents=True, exist_ok=True)
    _write_json(
        qa_dir / f"{shot_id}_qa.json",
        {
            "shot_id": shot_id,
            "status": result.status,
            "confidence": result.confidence,
            "findings": result.findings,
            "prompts": {
                "image_prompt": shot.get("image_prompt"),
                "video_prompt": shot.get("video_prompt"),
                "image_prompt_base": shot.get("image_prompt_base"),
                "video_prompt_base": shot.get("video_prompt_base"),
            },
            "adapters": shot.get("prompt_adapters"),
        },
    )
    return result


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
    # #region agent log
    _agent_log(
        "C",
        "section_render.py:_fit_video_to_audio",
        "fit video to audio durations",
        {
            "video": str(video),
            "audio": str(audio),
            "a_dur": a_dur,
            "v_dur": v_dur,
            "pad_seconds": max(0.0, a_dur - v_dur),
            "will_freeze_pad": a_dur > v_dur + 0.05,
        },
        run_id="post-fix",
    )
    # #endregion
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


def _make_silent_wav(path: Path, *, duration: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _run_ffmpeg(
        [
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=48000:cl=mono",
            "-t",
            f"{max(0.3, duration):.3f}",
            "-c:a",
            "pcm_s16le",
            str(path),
        ]
    )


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
    overlay_spec = beat.get("overlay_spec") or shot.get("overlay_spec")
    if overlay_spec:
        render_structured_overlay(png, overlay_spec)
    else:
        heading = (shot.get("visual_type") or "Lesson").replace("_", " ").title()
        body = (beat.get("visual_intent") or shot.get("description") or "")[:120]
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
        sheet_model = str(
            os.environ.get("EDUCATIONAL_IMAGE_MODEL") or "qwen"
        ).strip()
        # #region agent log
        _agent_log(
            "A",
            "section_render.py:_ensure_character_sheets",
            "cast sheet prompt age locks",
            {
                "character_id": cid,
                "model": sheet_model,
                "desc_snip": str(char.get("canonical_description") or "")[:180],
                "has_mustache_word": "mustache" in str(char.get("canonical_description") or "").lower(),
                "has_12_13": "12" in str(char.get("canonical_description") or ""),
            },
            run_id="post-fix",
        )
        # #endregion
        ires = img_tool.execute(
            {
                "prompt": prompt,
                "model": sheet_model,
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
    """Prefer prior-shot continuity, else first story character sheet.

    Never use the educational style-bible still as init — that copies the
    reference classroom/chart scene instead of the lesson shot.
    """
    from lib.educational_chapter.characters import style_reference_path

    style_ref = (style_reference_path() or "").strip().lower()

    def _ok(url: Optional[str]) -> Optional[str]:
        if not url:
            return None
        if style_ref and style_ref in str(url).replace("\\", "/").lower():
            return None
        low = str(url).replace("\\", "/").lower()
        if "/assets/styles/" in low:
            return None
        return url

    if continuity_url:
        picked = _ok(continuity_url)
        if picked:
            return picked
    for cid in shot.get("characters") or []:
        if cid in cast_urls and cid != "CHAR_HOST":
            picked = _ok(cast_urls[cid])
            if picked:
                return picked
    for cid in shot.get("characters") or []:
        if cid in cast_urls:
            picked = _ok(cast_urls[cid])
            if picked:
                return picked
    return None


def _run_t2v(
    *,
    vid_tool: Any,
    prompt: str,
    vid_path: Path,
    neg: str,
) -> Any:
    """Direct text-to-video for atmosphere shots without recurring characters."""
    # Shared default with the underlying tool (MODELSLAB_VIDEO_TIMEOUT env).
    timeout = MODELSLAB_VIDEO_DEFAULT_TIMEOUT_SECONDS
    for model in ("ltx-2.3", "wan2.2"):
        result = vid_tool.execute(
            {
                "prompt": prompt,
                "operation": "text_to_video",
                "model": model,
                "api_variant": "ultra",
                "fps": 16,
                "num_frames": 81,
                "resolution": 480,
                "negative_prompt": neg,
                "output_path": str(vid_path),
                "timeout_seconds": timeout,
            }
        )
        if result.success:
            result.data = {**(result.data or {}), "t2v_model": model}
            return result
    return result


def _ffmpeg_hold_still(img_path: Path, vid_path: Path, *, duration: float = 5.0) -> None:
    """Film-like Ken Burns fallback when LTX I2V is unavailable (wallet/API).

    Slow zoom + slight pan beats a frozen still slideshow while audio leads.
    """
    dur = max(2.5, float(duration))
    fps = PROJECT_RESOLUTION["fps"]
    frames = max(int(fps * 2), int(dur * fps))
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
                f"d={frames}:s=1920x1080:fps={fps},"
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
    locked_video_model: str | None = None,
) -> Any:
    """Prefer Wan 2.2 (user lock), then LTX, before Ken Burns.

    Asset-QA retries pass ``locked_video_model`` so a failed clip is not
    silently hopped to another model unless the fallback env is on.
    """
    from lib.educational_chapter.shot_retry import allow_asset_qa_model_fallback

    # Shared default with the underlying tool (MODELSLAB_VIDEO_TIMEOUT env).
    timeout = MODELSLAB_VIDEO_DEFAULT_TIMEOUT_SECONDS
    if locked_video_model and not allow_asset_qa_model_fallback():
        models = [locked_video_model]
    else:
        models = _video_models_for_shot(shot)
    # #region agent log
    _agent_log(
        "B",
        "section_render.py:_run_i2v",
        "i2v model order",
        {"shot_id": shot.get("shot_id"), "models": models},
        run_id="post-fix",
    )
    # #endregion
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
            # Transient / prompt error — try next model before Ken Burns
            continue
    return last


def _load_cached_word_timings(cache_path: Path) -> list[dict[str, Any]] | None:
    if not cache_path.is_file():
        return None
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    words = data.get("word_timestamps") or data.get("words") or []
    if not isinstance(words, list) or not words:
        words = []
        for seg in data.get("segments") or []:
            words.extend(seg.get("words") or [])
    cleaned: list[dict[str, Any]] = []
    for w in words:
        token = str(w.get("word") or "").strip()
        if not token:
            continue
        try:
            cleaned.append(
                {
                    "word": token,
                    "start": float(w["start"]),
                    "end": float(w["end"]),
                }
            )
        except (KeyError, TypeError, ValueError):
            continue
    return cleaned or None


def _transcribe_beat_words(
    audio_path: Path,
    *,
    cache_path: Path,
    language: str | None = "en",
    resume: bool = True,
) -> tuple[list[dict[str, Any]], str]:
    """Word timestamps from final TTS audio via existing STT tools.

    Prefers a resume cache, then local ``transcriber``, then ``azure_stt``.
    Returns ``(words, source)`` where source is ``cache`` / ``transcriber`` /
    ``azure_stt`` / ``none``.
    """
    if resume:
        cached = _load_cached_word_timings(cache_path)
        if cached is not None:
            return cached, "cache"

    if not audio_path.is_file():
        return [], "none"

    result_data: dict[str, Any] | None = None
    source = "none"

    try:
        from tools.analysis.transcriber import Transcriber

        tool = Transcriber()
        if tool.get_status().value == "available":
            tres = tool.execute(
                {
                    "input_path": str(audio_path),
                    "model_size": os.environ.get("EDUCATIONAL_STT_MODEL", "base"),
                    "language": language,
                    "output_dir": str(cache_path.parent),
                }
            )
            if tres.success and tres.data:
                result_data = dict(tres.data)
                source = "transcriber"
    except Exception:
        result_data = None

    if result_data is None:
        try:
            from tools.analysis.azure_stt import AzureSpeechToText

            tool = AzureSpeechToText()
            if tool.get_status().value == "available":
                tres = tool.execute(
                    {
                        "input_path": str(audio_path),
                        "language": language,
                        "output_dir": str(cache_path.parent),
                    }
                )
                if tres.success and tres.data:
                    result_data = dict(tres.data)
                    source = "azure_stt"
        except Exception:
            result_data = None

    if result_data is not None:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(
            json.dumps(result_data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        words = _load_cached_word_timings(cache_path) or []
        return words, source

    return [], "none"


def _shot_reference_stills(cast_dir: Path, shot: dict[str, Any]) -> list[Path]:
    paths: list[Path] = []
    for cid in shot.get("characters") or []:
        p = Path(cast_dir) / f"{cid}.png"
        if p.is_file():
            paths.append(p)
    return paths


def _gate_generated_asset(
    *,
    section_dir: Path,
    shot: dict[str, Any],
    shot_id: str,
    path: Path,
    asset_type: str,
    attempt: int,
    provider: str,
    model: str | None,
    expected: dict[str, Any],
    reference_image_paths: list[Path] | None = None,
) -> dict[str, Any]:
    from lib.educational_chapter.shot_retry import record_asset_qa_attempt

    result = _asset_qa_agent.review_shot_asset(
        path=path,
        asset_type=asset_type,
        shot=shot,
        expected=expected,
        reference_image_paths=reference_image_paths,
    )
    blocking_findings = [
        f for f in result["findings"] if f.get("severity") in AssetQAAgent.BLOCKING_SEVERITIES
    ]
    reason = None
    if result["blocking"]:
        top = blocking_findings[0] if blocking_findings else {}
        reason = str(top.get("message") or top.get("category") or "asset_qa_failed")
    record_asset_qa_attempt(
        section_dir,
        shot_id=shot_id,
        attempt=attempt,
        asset_type=asset_type,
        provider=provider,
        model=model,
        result="failed" if result["blocking"] else "passed",
        findings=result["findings"],
        failure_reason=reason,
    )
    return result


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
                    beat["narration"],
                    aud,
                    duration_fallback=dur,
                    section_title=str((package.get("section") or {}).get("title") or ""),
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

        # Setup shot-level checkpointing for resume capability
        from lib.educational_chapter.shot_retry import (
            allow_asset_qa_model_fallback,
            invalidate_shot_downstream,
            max_asset_qa_attempts,
            record_asset_qa_attempt,
            setup_shot_level_resume,
        )
        
        completed_shots, mark_shot_complete = setup_shot_level_resume(section_dir)
        if completed_shots:
            report.setdefault("warnings", []).append(
                f"Resuming: {len(completed_shots)} shots already completed"
            )

        for shot in package["shot_plan"]:
            beat = beats[shot["narration_beat_id"]]
            shot_id = shot["shot_id"]
            
            # Skip shots that are already completed
            if shot_id in completed_shots:
                report.setdefault("warnings", []).append(
                    f"{shot_id} skipped (already completed)"
                )
                # Still need to collect the segment for timeline
                seg = dirs["segments"] / f"{shot_id}_muxed.mp4"
                if seg.is_file():
                    segments.append(seg)
                    aud = dirs["audio"] / f"{shot_id}.wav"
                    if aud.is_file():
                        a_dur = _ffprobe_duration(aud)
                        beat_audio_durations[shot["narration_beat_id"]] = a_dur
                continue
            
            aud = dirs["audio"] / f"{shot_id}.wav"
            img_path = dirs["images"] / f"{shot_id}.png"
            vid_path = dirs["videos"] / f"{shot_id}.mp4"
            norm = dirs["videos_norm"] / f"{shot_id}.mp4"
            seg = dirs["segments"] / f"{shot_id}_muxed.mp4"

            # Prompt QA BEFORE any paid generation (TTS / image / video).
            prompt_qa_result = _run_prompt_qa_gate(
                package=package,
                shot=shot,
                qa_dir=dirs["meta"] / "prompt_qa",
            )
            if prompt_qa_result.status == "rejected":
                report["blockers"].append(
                    f"{shot_id} prompt rejected by QA: "
                    + "; ".join(prompt_qa_result.critical_messages())
                )
                continue
            if prompt_qa_result.status == "requires_revision":
                report.setdefault("warnings", []).append(
                    f"{shot_id} prompt has QA concerns: "
                    + "; ".join(
                        f["message"]
                        for f in prompt_qa_result.findings
                        if f.get("severity") == "warning"
                    )
                )

            if not (resume and aud.is_file()):
                tts_ok = False
                # PRIMARY: local Piper (OpenMontage piper_tts path) / Windows SAPI
                if not use_modelslab_tts:
                    try:
                        tts_info = _synth_narration_wav(
                            beat["narration"],
                            aud,
                            duration_fallback=float(shot["duration"]),
                            section_title=str(
                                (package.get("section") or {}).get("title") or ""
                            ),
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
                            section_title=str(
                                (package.get("section") or {}).get("title") or ""
                            ),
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
            img_model = _image_model_for_shot(shot)
            img_payload: dict[str, Any] = {
                "prompt": shot["image_prompt"],
                "model": img_model,
                "negative_prompt": neg,
                "width": 1024,
                "height": 576,
                "output_path": str(img_path),
            }
            
            # #region agent log
            _agent_log(
                "B",
                "section_render.py:render_section",
                "shot image model from generation",
                {
                    "shot_id": shot_id,
                    "image_model": img_model,
                    "video_models": _video_models_for_shot(shot),
                    "a_dur": a_dur,
                    "generation": shot.get("generation"),
                    "prompt_qa_status": prompt_qa_result.status,
                    "prompt_qa_confidence": prompt_qa_result.confidence,
                },
                run_id="post-fix",
            )
            # #endregion
            if init_ref:
                img_payload["init_image"] = init_ref
                img_payload["strength"] = i2i_strength
                # Keep seed stable when using primary character sheet
                for cid in shot.get("characters") or []:
                    if cid in cast_urls and cid != "CHAR_HOST":
                        img_payload["seed"] = character_seed(cid)
                        break

            qa_max = max_asset_qa_attempts()
            ref_stills = _shot_reference_stills(cast_dir, shot)
            image_ok = False
            image_reused = False
            for img_attempt in range(1, qa_max + 1):
                have_image = img_path.is_file()
                reuse_image = bool(resume and have_image and img_attempt == 1)
                if not reuse_image:
                    if have_image:
                        invalidate_shot_downstream(
                            section_dir,
                            shot_id,
                            include_image=True,
                            include_video=True,
                        )
                    ires = img.execute(img_payload)
                    report["api_calls"] += 1
                    if not ires.success:
                        record_asset_qa_attempt(
                            section_dir,
                            shot_id=shot_id,
                            attempt=img_attempt,
                            asset_type="image",
                            provider="modelslab",
                            model=img_model,
                            result="failed",
                            failure_reason=str(ires.error),
                        )
                        if img_attempt >= qa_max:
                            report["blockers"].append(f"{shot_id} image: {ires.error}")
                            break
                        continue
                    image_url = (ires.data or {}).get("image_url")
                    jobs["image_jobs"].append(
                        {
                            "job_id": f"img_{shot_id}",
                            "status": "i2i" if init_ref else "t2i",
                            "init_image": bool(init_ref),
                            "api_called": True,
                            "attempt": img_attempt,
                        }
                    )
                else:
                    image_reused = True
                    meta = dirs["images"] / f"{shot_id}.url.txt"
                    if meta.is_file():
                        image_url = meta.read_text(encoding="utf-8").strip()
                    else:
                        ires = img.execute(img_payload)
                        report["api_calls"] += 1
                        image_url = (ires.data or {}).get("image_url") if ires.success else None

                qa_image = _gate_generated_asset(
                    section_dir=section_dir,
                    shot=shot,
                    shot_id=shot_id,
                    path=img_path,
                    asset_type="image",
                    attempt=img_attempt,
                    provider="modelslab",
                    model=img_model,
                    expected={"width": 1024, "height": 576},
                    reference_image_paths=ref_stills,
                )
                if not qa_image["blocking"]:
                    image_ok = True
                    break
                image_reused = False
                invalidate_shot_downstream(
                    section_dir,
                    shot_id,
                    include_image=True,
                    include_video=True,
                )
            if not image_ok:
                if not any(str(b).startswith(f"{shot_id} image") for b in report["blockers"]):
                    report["blockers"].append(
                        f"{shot_id} image failed Asset QA after {qa_max} attempt(s)"
                    )
                continue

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

            gen = shot.get("generation") or {}
            op = gen.get("video_operation") or "hold_still"
            force_hold = op == "hold_still" or bool(i2v_disabled_reason)
            if force_hold and op == "image_to_video" and i2v_disabled_reason:
                report.setdefault("warnings", []).append(
                    f"{shot_id} I2V skipped ({i2v_disabled_reason}); parallax fallback"
                )

            locked_video_model: Optional[str] = None
            video_ok = False
            route_result: dict[str, Any] = {}
            for vid_attempt in range(1, qa_max + 1):
                have_video = vid_path.is_file()
                reuse_video = bool(resume and have_video and vid_attempt == 1)
                if not reuse_video:
                    if have_video:
                        invalidate_shot_downstream(
                            section_dir,
                            shot_id,
                            include_image=False,
                            include_video=True,
                        )
                    lock_for_retry = locked_video_model
                    route_result = render_shot_video(
                        shot=shot,
                        beat=beat,
                        img_path=img_path,
                        vid_path=vid_path,
                        image_url=image_url,
                        duration=max(a_dur, 2.5),
                        neg=neg,
                        i2v_disabled=force_hold and gen.get("render_backend") != "modelslab_t2v",
                        run_ffmpeg=_run_ffmpeg,
                        run_i2v=lambda **kw: _run_i2v(
                            vid_tool=vid_tool,
                            shot=kw["shot"],
                            image_url=kw["image_url"],
                            vid_path=kw["vid_path"],
                            neg=kw["neg"],
                            locked_video_model=lock_for_retry,
                        ),
                        run_t2v=lambda **kw: _run_t2v(
                            vid_tool=vid_tool,
                            prompt=kw["prompt"],
                            vid_path=kw["vid_path"],
                            neg=kw["neg"],
                        ),
                        resume_has_video=False,
                    )
                    if route_result.get("error") and route_result.get("status") == "parallax_fallback":
                        report.setdefault("warnings", []).append(
                            f"{shot_id} motion fallback ({route_result.get('profile')}): "
                            f"{route_result.get('error')}"
                        )
                    jobs["video_jobs"].append(
                        {
                            "job_id": f"vid_{shot_id}",
                            "status": route_result.get("status"),
                            "backend": route_result.get("backend"),
                            "profile": route_result.get("profile"),
                            "animation_intent": route_result.get("animation_intent")
                            or beat.get("animation_intent"),
                            "model": route_result.get("model"),
                            "api_called": route_result.get("api_called", False),
                            "attempt": vid_attempt,
                            "error": route_result.get("error"),
                        }
                    )
                    if route_result.get("api_called"):
                        report["api_calls"] += 1
                    used_model = route_result.get("model")
                    if (
                        used_model
                        and not allow_asset_qa_model_fallback()
                        and route_result.get("backend") in {"modelslab_i2v", "modelslab_t2v"}
                    ):
                        locked_video_model = str(used_model)
                else:
                    route_result = {"status": "resumed", "backend": gen.get("render_backend")}

                qa_video = _gate_generated_asset(
                    section_dir=section_dir,
                    shot=shot,
                    shot_id=shot_id,
                    path=vid_path,
                    asset_type="video",
                    attempt=vid_attempt,
                    provider="modelslab",
                    model=locked_video_model or route_result.get("model"),
                    # Wan 2.2 / LTX often deliver 16–30 fps; do not hard-fail on
                    # provider-native rates (was rejecting Wan 30fps as != 16).
                    expected={"min_duration": 0.5},
                    reference_image_paths=ref_stills,
                )
                if not qa_video["blocking"]:
                    video_ok = True
                    break
                invalidate_shot_downstream(
                    section_dir,
                    shot_id,
                    include_image=False,
                    include_video=True,
                )
                if (
                    not allow_asset_qa_model_fallback()
                    and route_result.get("backend") in {"modelslab_i2v", "modelslab_t2v"}
                ):
                    locked_video_model = (
                        locked_video_model
                        or route_result.get("model")
                        or _video_models_for_shot(shot)[0]
                    )
            if not video_ok:
                report["blockers"].append(
                    f"{shot_id} video failed Asset QA after {qa_max} attempt(s)"
                )
                continue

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

            err_msg = str(route_result.get("error") or "")
            if _is_wallet_exhausted(err_msg):
                i2v_disabled_reason = (
                    "ModelsLab third-party wallet exhausted — fund wallet for LTX/Wan I2V"
                )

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
            vq = score_visual_quality(
                shot=shot,
                rendered_op=route_result.get("status"),
            )
            report["shots"].append(
                {
                    "shot_id": shot_id,
                    "status": "live_ok",
                    "i2i": bool(init_ref),
                    "video_op": route_result.get("status") or op,
                    "render_backend": route_result.get("backend"),
                    "animation_intent": beat.get("animation_intent"),
                    "parallax_profile": route_result.get("profile"),
                    "visual_quality": vq,
                    "image_reused": image_reused,
                }
            )
            
            # Mark shot as completed for resume capability
            mark_shot_complete(shot_id)
            
            time.sleep(0.3)

    for b in package["narration_beats"]:
        bid = b["beat_id"]
        if bid in beat_audio_durations:
            continue
        # Prefer probed final TTS over package estimates (audio-led).
        matched_shot = next(
            (
                s
                for s in package["shot_plan"]
                if s.get("narration_beat_id") == bid
            ),
            None,
        )
        if matched_shot:
            aud_path = dirs["audio"] / f"{matched_shot['shot_id']}.wav"
            if aud_path.is_file():
                try:
                    beat_audio_durations[bid] = _ffprobe_duration(aud_path)
                    continue
                except Exception:
                    pass
        beat_audio_durations[bid] = float(b["estimated_duration_seconds"])

    # Word-level timestamps from each beat's final TTS audio (resumable cache).
    beat_word_timings: dict[str, list[dict[str, Any]]] = {}
    word_timing_jobs: list[dict[str, Any]] = []
    voice_lang = str((package.get("voice") or {}).get("language") or "english").lower()
    stt_lang = "en" if voice_lang.startswith("en") else None
    for shot in package["shot_plan"]:
        shot_id = shot["shot_id"]
        beat_id = shot["narration_beat_id"]
        aud_path = dirs["audio"] / f"{shot_id}.wav"
        cache_path = dirs["captions"] / "transcripts" / f"{shot_id}_words.json"
        words, source = _transcribe_beat_words(
            aud_path,
            cache_path=cache_path,
            language=stt_lang,
            resume=resume,
        )
        if words:
            beat_word_timings[beat_id] = words
        word_timing_jobs.append(
            {
                "shot_id": shot_id,
                "beat_id": beat_id,
                "source": source,
                "word_count": len(words),
                "audio_path": str(aud_path),
            }
        )
    jobs["word_timing_jobs"] = word_timing_jobs

    timeline = build_audio_led_timeline(
        package,
        beat_audio_durations=beat_audio_durations,
        beat_word_timings=beat_word_timings,
    )
    _write_json(dirs["meta"] / "timeline.json", timeline)
    # Compositor caption payload: word timings + cues (CC channel only).
    _write_json(
        dirs["meta"] / "compositor_caption_data.json",
        {
            "caption_channel": timeline.get("caption_channel"),
            "educational_text_channel": timeline.get("educational_text_channel"),
            "total_duration_seconds": timeline.get("total_duration_seconds"),
            "words": timeline.get("words") or [],
            "captions": timeline.get("captions") or [],
            "beats": [
                {
                    "beat_id": b["beat_id"],
                    "shot_id": b["shot_id"],
                    "audio_start": b["audio_start"],
                    "audio_end": b["audio_end"],
                    "audio_duration": b["audio_duration"],
                    "visual_duration": b["visual_duration"],
                    "word_timing_source": b.get("word_timing_source"),
                    "no_speech_timestretch": b.get("no_speech_timestretch", True),
                }
                for b in (timeline.get("beats") or [])
            ],
        },
    )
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

    body = dirs["renders"] / "section_body.mp4"
    if len(segments) == 1:
        shutil.copy2(segments[0], body)
    else:
        _concat_segments(segments, body)

    burned = dirs["renders"] / "section_burned.mp4"
    burn_info = burn_captions_drawtext(
        body, srt, burned, work_dir=dirs["captions"] / "burn_work"
    )

    # Title card policy — chapter opener once; story parts skip; edu gets short transition
    title_card = (package.get("section") or {}).get("title_card") or {}
    mode = str(title_card.get("mode") or "none")
    title_dur = 0.0
    titled = dirs["renders"] / "section_titled.mp4"
    final = dirs["renders"] / "section.mp4"

    if mode == "none":
        report["title_card_mode"] = "none"
        report["title_card_title"] = ""
        report["title_card_duration"] = 0.0
        soft_info = attach_soft_subtitles(burned, srt, final)
    else:
        title_png = dirs["titles"] / "section_title.png"
        title_vid = dirs["titles"] / "section_title.mp4"
        title_aud = dirs["titles"] / "section_title.wav"
        title_seg = dirs["titles"] / "section_title_muxed.mp4"
        card_title = str(title_card.get("title") or package["section"].get("display_title") or "")
        card_sub = str(title_card.get("subtitle") or "")
        if title_card_violates_policy(card_title):
            card_title = str(package.get("lesson", {}).get("title") or "Lesson")
        max_dur = min(float(title_card.get("max_duration_seconds") or 1.2), 3.0)
        render_title_card(title_png, title=card_title, subtitle=card_sub)
        image_to_video(title_png, title_vid, duration=max_dur)
        if title_card.get("narrate"):
            _synth_narration_wav(
                card_title,
                title_aud,
                duration_fallback=max_dur,
                section_title=str((package.get("section") or {}).get("title") or ""),
                is_title=True,
            )
            title_dur = _fit_video_to_audio(title_vid, title_aud, title_seg)
            title_dur = min(title_dur, max_dur + 0.05)
        else:
            _make_silent_wav(title_aud, duration=max_dur)
            title_dur = _fit_video_to_audio(title_vid, title_aud, title_seg)
        _concat_segments([title_seg, burned], titled)
        report["title_card_mode"] = mode
        report["title_card_title"] = card_title
        report["title_card_duration"] = title_dur
        srt_shifted = dirs["captions"] / "section_with_title.srt"
        srt_shifted.write_text(
            shift_srt(srt.read_text(encoding="utf-8"), title_dur), encoding="utf-8"
        )
        soft_info = attach_soft_subtitles(titled, srt_shifted, final)

    report["section_mp4"] = str(final)
    report["actual_duration_seconds"] = _ffprobe_duration(final)
    report["success"] = True
    report["has_closed_captions"] = True
    report["has_title_card"] = mode != "none"
    report["has_text_overlays"] = any(
        _needs_edu_overlay(str(s.get("visual_type") or "")) for s in package["shot_plan"]
    )
    report["caption_delivery"] = {**burn_info, **soft_info}
    report["timeline_total_seconds"] = timeline["total_duration_seconds"]
    _write_json(dirs["meta"] / "section_report.json", report)
    return report
