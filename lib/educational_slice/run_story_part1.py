"""Run Phase 3 Story Part 1 vertical slice (DRY_RUN or LIVE).

Planning logic is shared. Paid APIs run only when generation_mode=LIVE.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Optional


def _ffprobe_duration(path: Path) -> float:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    out = subprocess.check_output(cmd, text=True).strip()
    return float(out)


def _run_ffmpeg(args: list[str]) -> None:
    cmd = ["ffmpeg", "-y", *args]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr[-2000:] or proc.stdout[-2000:] or "ffmpeg failed")


def _fit_video_to_audio(
    video: Path,
    audio: Path,
    output: Path,
    *,
    already_normalized: bool,
    scale_filter: str | None,
) -> float:
    """Audio-led mux. Scale at most once if not already normalized."""
    a_dur = _ffprobe_duration(audio)
    v_dur = _ffprobe_duration(video)
    output.parent.mkdir(parents=True, exist_ok=True)
    vf_parts: list[str] = []
    if not already_normalized and scale_filter:
        vf_parts.append(scale_filter)
    if a_dur > v_dur + 0.05:
        pad = a_dur - v_dur
        vf_parts.append(f"tpad=stop_mode=clone:stop_duration={pad:.3f}")
    vf = ",".join(vf_parts) if vf_parts else None
    args = ["-i", str(video), "-i", str(audio)]
    if vf:
        args += ["-vf", vf]
    if a_dur <= v_dur + 0.05:
        args += ["-t", f"{a_dur:.3f}"]
    args += [
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-shortest",
        str(output),
    ]
    _run_ffmpeg(args)
    return a_dur


def _concat_segments(segments: list[Path], output: Path) -> None:
    lst = output.parent / "concat_list.txt"
    with lst.open("w", encoding="utf-8") as f:
        for seg in segments:
            p = seg.resolve().as_posix().replace("'", "'\\''")
            f.write(f"file '{p}'\n")
    _run_ffmpeg(
        ["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(output)]
    )


def _burn_subtitles(video: Path, srt: Path, output: Path) -> None:
    sub_escaped = str(srt.resolve()).replace("\\", "/").replace(":", "\\:")
    style = (
        "FontName=Arial,FontSize=22,PrimaryColour=&H00FFFFFF,"
        "OutlineColour=&H00000000,BorderStyle=3,Outline=1,Shadow=0,"
        "MarginV=40,Alignment=2"
    )
    _run_ffmpeg(
        [
            "-i",
            str(video),
            "-vf",
            f"subtitles='{sub_escaped}':force_style='{style}'",
            "-c:a",
            "copy",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(output),
        ]
    )


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def run_story_part1_slice(
    *,
    textbook_lesson_path: Path,
    project_dir: Path,
    generation_mode: str = "DRY_RUN",
    generate_media: bool | None = None,
) -> dict[str, Any]:
    from lib.educational_slice.fixtures import SHOT_COLORS, make_mock_narration_wav, make_mock_shot_video
    from lib.educational_slice.jobs import build_generation_jobs
    from lib.educational_slice.quality_gates import run_quality_gates
    from lib.educational_slice.resolution import PROJECT_RESOLUTION, mark_normalized
    from lib.educational_slice.story_part1 import build_story_part1_package
    from lib.educational_slice.timeline import (
        build_audio_led_timeline,
        render_srt,
        render_vtt,
        timeline_to_subtitle_gen_segments,
    )
    from tools.subtitle.subtitle_gen import SubtitleGen

    # Backward-compat: generate_media True maps to LIVE
    mode = str(generation_mode or "DRY_RUN").upper()
    if generate_media is True:
        mode = "LIVE"
    elif generate_media is False and generation_mode is None:
        mode = "DRY_RUN"
    if mode not in {"DRY_RUN", "LIVE"}:
        raise ValueError("generation_mode must be DRY_RUN or LIVE")

    lesson = json.loads(Path(textbook_lesson_path).read_text(encoding="utf-8"))
    package = build_story_part1_package(lesson)
    package["generation_mode"] = mode

    project_dir = Path(project_dir)
    dirs = {
        "root": project_dir,
        "meta": project_dir / "meta",
        "images": project_dir / "assets" / "images",
        "videos": project_dir / "assets" / "videos",
        "videos_norm": project_dir / "assets" / "videos_normalized",
        "audio": project_dir / "assets" / "audio",
        "segments": project_dir / "assets" / "segments",
        "captions": project_dir / "assets" / "captions",
        "renders": project_dir / "renders",
    }
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)

    plan_path = dirs["meta"] / "story_part1_package.json"
    _write_json(plan_path, package)

    jobs = build_generation_jobs(package, generation_mode=mode)
    jobs_path = dirs["meta"] / "generation_jobs.json"
    _write_json(jobs_path, jobs)

    report: dict[str, Any] = {
        "generation_mode": mode,
        "package_path": str(plan_path),
        "jobs_path": str(jobs_path),
        "blockers": [],
        "api_calls": 0,
        "shots": [],
        "final_mp4": None,
        "success": False,
    }

    beat_audio_durations: dict[str, float] = {}
    resolution_assets: list[dict[str, Any]] = []
    segments: list[Path] = []
    assets_present: dict[str, bool] = {}

    if mode == "DRY_RUN":
        # Local fixtures only — zero paid API calls
        for shot, tts_job, vid_job in zip(
            package["shot_plan"], jobs["tts_jobs"], jobs["video_jobs"]
        ):
            beat_id = shot["narration_beat_id"]
            shot_id = shot["shot_id"]
            dur = float(shot["duration"])
            aud_path = dirs["audio"] / f"{shot_id}.wav"
            vid_path = dirs["videos"] / f"{shot_id}_fixture.mp4"
            # Fixture already at 1920x1080 — single-pass identity normalize
            make_mock_narration_wav(aud_path, dur)
            actual_a = _ffprobe_duration(aud_path)
            beat_audio_durations[beat_id] = actual_a
            transform = make_mock_shot_video(
                vid_path,
                duration_seconds=min(actual_a, 5.0),  # short clip; hold extends to audio
                label=f"{shot_id} DRY_RUN",
                color=SHOT_COLORS.get(shot_id, "0x2A4A6A"),
            )
            # Mux audio-led segment without second resize
            seg_path = dirs["segments"] / f"{shot_id}_muxed.mp4"
            _fit_video_to_audio(
                vid_path,
                aud_path,
                seg_path,
                already_normalized=True,
                scale_filter=None,
            )
            segments.append(seg_path)
            assets_present[f"audio:{shot_id}"] = aud_path.is_file()
            assets_present[f"video:{shot_id}"] = vid_path.is_file()
            assets_present[f"segment:{shot_id}"] = seg_path.is_file()
            tts_job["status"] = "dry_run_fixture"
            tts_job["api_called"] = False
            tts_job["actual_duration_seconds"] = actual_a
            vid_job["status"] = "dry_run_fixture"
            vid_job["api_called"] = False
            for img_job in jobs["image_jobs"]:
                if img_job["shot_id"] == shot_id:
                    img_job["status"] = "planned_not_executed"
                    img_job["api_called"] = False
            resolution_assets.append(
                {
                    "shot_id": shot_id,
                    "transform": transform,
                    "scheduled_resize_passes": 0,
                    "source": "dry_run_fixture",
                }
            )
            report["shots"].append(
                {
                    "shot_id": shot_id,
                    "beat_id": beat_id,
                    "status": "dry_run_fixture",
                    "audio": {"path": str(aud_path), "duration_seconds": actual_a},
                    "video": {"path": str(vid_path)},
                    "segment": {"path": str(seg_path)},
                }
            )
        if jobs.get("character_reference_job"):
            jobs["character_reference_job"]["status"] = "planned_not_executed"
            jobs["character_reference_job"]["api_called"] = False

    else:
        # LIVE — paid providers
        from tools.audio.dashscope_tts import DashscopeTTS
        from tools.graphics.modelslab_image import ModelsLabImage
        from tools.video.modelslab_video import ModelsLabVideo

        img_tool = ModelsLabImage()
        vid_tool = ModelsLabVideo()
        tts_tool = DashscopeTTS()
        if img_tool.get_status().value != "available":
            report["blockers"].append("modelslab_image unavailable — set MODELSLAB_API_KEY")
        if vid_tool.get_status().value != "available":
            report["blockers"].append("modelslab_video unavailable — set MODELSLAB_API_KEY")
        if tts_tool.get_status().value != "available":
            report["blockers"].append("dashscope_tts unavailable — set DASHSCOPE_API_KEY")
        if report["blockers"]:
            _write_json(dirs["meta"] / "slice_report.json", report)
            report["report_path"] = str(dirs["meta"] / "slice_report.json")
            return report

        voice = package["voice"]
        style_neg = package["style"]["negative_prompt"]
        beats_by_id = {b["beat_id"]: b for b in package["narration_beats"]}
        char_ref_url: Optional[str] = None

        for shot in package["shot_plan"]:
            beat = beats_by_id[shot["narration_beat_id"]]
            shot_id = shot["shot_id"]
            img_path = dirs["images"] / f"{shot_id}.png"
            vid_path = dirs["videos"] / f"{shot_id}.mp4"
            aud_path = dirs["audio"] / f"{shot_id}.wav"
            seg_path = dirs["segments"] / f"{shot_id}_muxed.mp4"
            shot_rec: dict[str, Any] = {"shot_id": shot_id, "beat_id": beat["beat_id"]}

            tres = tts_tool.execute(
                {
                    "text": beat["narration"],
                    "model": voice["model"],
                    "voice": voice["voice"],
                    "language_type": voice["language_type"],
                    "output_path": str(aud_path),
                }
            )
            report["api_calls"] += 1
            if not tres.success:
                report["blockers"].append(f"{shot_id} TTS failed: {tres.error}")
                continue
            a_dur = _ffprobe_duration(aud_path)
            beat_audio_durations[beat["beat_id"]] = a_dur
            shot_rec["audio"] = {"path": str(aud_path), "duration_seconds": a_dur}

            i_inputs: dict[str, Any] = {
                "prompt": shot["image_prompt"],
                "model": "flux-2-dev",
                "negative_prompt": style_neg,
                "width": 1024,
                "height": 576,
                "output_path": str(img_path),
            }
            if char_ref_url:
                i_inputs["init_image"] = char_ref_url
            ires = img_tool.execute(i_inputs)
            report["api_calls"] += 1
            if not ires.success:
                report["blockers"].append(f"{shot_id} image failed: {ires.error}")
                continue
            image_url = ires.data.get("image_url")
            shot_rec["image"] = {"path": str(img_path), "image_url": image_url}

            vres = vid_tool.execute(
                {
                    "prompt": shot["video_prompt"],
                    "operation": "image_to_video",
                    "model": "ltx-2.3",
                    "api_variant": "ultra",
                    "reference_image_url": image_url,
                    "fps": 16,
                    "num_frames": 81,
                    "negative_prompt": style_neg,
                    "output_path": str(vid_path),
                }
            )
            report["api_calls"] += 1
            if not vres.success:
                report["blockers"].append(f"{shot_id} I2V failed: {vres.error}")
                continue
            shot_rec["video"] = {"path": str(vid_path), "model": "ltx-2.3"}

            # Normalize ONCE to project resolution, then mux (no further scale)
            scale = shot["resolution"]["video"]["transform_once"]["filter"]
            norm_path = dirs["videos_norm"] / f"{shot_id}.mp4"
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
                    str(norm_path),
                ]
            )
            transform = mark_normalized(dict(shot["resolution"]["video"]))
            resolution_assets.append(
                {
                    "shot_id": shot_id,
                    "transform": transform,
                    "scheduled_resize_passes": 1,
                    "normalized_path": str(norm_path),
                }
            )
            _fit_video_to_audio(
                norm_path,
                aud_path,
                seg_path,
                already_normalized=True,
                scale_filter=None,
            )
            segments.append(seg_path)
            assets_present[f"audio:{shot_id}"] = True
            assets_present[f"video:{shot_id}"] = True
            assets_present[f"segment:{shot_id}"] = True
            report["shots"].append(shot_rec)
            time.sleep(0.5)

    # Timeline + captions from audio durations
    if len(beat_audio_durations) != len(package["narration_beats"]):
        # Fill from estimates if LIVE partially failed
        for b in package["narration_beats"]:
            beat_audio_durations.setdefault(
                b["beat_id"], float(b["estimated_duration_seconds"])
            )

    timeline = build_audio_led_timeline(package, beat_audio_durations=beat_audio_durations)
    timeline_path = dirs["meta"] / "audio_led_timeline.json"
    _write_json(timeline_path, timeline)
    report["timeline_path"] = str(timeline_path)

    srt_path = dirs["captions"] / "story_part1.srt"
    vtt_path = dirs["captions"] / "story_part1.vtt"
    srt_path.write_text(render_srt(timeline["captions"]), encoding="utf-8")
    vtt_path.write_text(render_vtt(timeline["captions"]), encoding="utf-8")

    # Also produce via existing subtitle_gen for compatibility
    seg_for_tool = timeline_to_subtitle_gen_segments(timeline)
    sub_out = dirs["captions"] / "story_part1.subtitle_gen.srt"
    SubtitleGen().execute(
        {
            "segments": seg_for_tool,
            "format": "srt",
            "output_path": str(sub_out),
            "max_chars_per_line": 42,
            "max_words_per_cue": 12,
        }
    )
    report["captions"] = {
        "srt": str(srt_path),
        "vtt": str(vtt_path),
        "subtitle_gen_srt": str(sub_out),
        "cue_count": len(timeline["captions"]),
    }

    resolution_manifest = {
        "project": dict(PROJECT_RESOLUTION),
        "assets": resolution_assets,
        "policy": {
            "normalize_once": True,
            "forbid_double_resize": True,
            "no_auto_upscale_if_already_sufficient": True,
        },
    }
    res_path = dirs["meta"] / "resolution_manifest.json"
    _write_json(res_path, resolution_manifest)
    report["resolution_manifest_path"] = str(res_path)

    # Persist updated jobs
    _write_json(jobs_path, jobs)

    gates = run_quality_gates(
        package=package,
        jobs=jobs,
        timeline=timeline,
        resolution_manifest=resolution_manifest,
        assets_present=assets_present,
        generation_mode=mode,
    )
    gates_path = dirs["meta"] / "quality_gates.json"
    _write_json(gates_path, gates)
    report["quality_gates"] = gates
    report["quality_gates_path"] = str(gates_path)

    if not gates["passed"]:
        report["blockers"].extend(gates["errors"])
        report_path = dirs["meta"] / "slice_report.json"
        _write_json(report_path, report)
        report["report_path"] = str(report_path)
        return report

    # Compose rough MP4 then burn CC
    rough = dirs["renders"] / "story_part1_rough_nocc.mp4"
    final = dirs["renders"] / "story_part1_rough.mp4"
    if len(segments) == len(package["shot_plan"]):
        if len(segments) == 1:
            shutil.copy2(segments[0], rough)
        else:
            _concat_segments(segments, rough)
        # Burn captions (video already at project resolution — no scale here)
        _burn_subtitles(rough, srt_path, final)
        report["final_mp4"] = str(final)
        report["actual_duration_seconds"] = _ffprobe_duration(final)
        report["success"] = True
        report["has_closed_captions"] = True
    else:
        report["blockers"].append(
            f"Only {len(segments)}/{len(package['shot_plan'])} segments ready"
        )

    report_path = dirs["meta"] / "slice_report.json"
    _write_json(report_path, report)
    report["report_path"] = str(report_path)
    return report
