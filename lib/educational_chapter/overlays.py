"""Titles, educational text overlays, and burned-in captions (no libass).

Uses Pillow + ffmpeg drawtext/overlay so conda ffmpeg without libass still works.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from lib.educational_slice.resolution import PROJECT_RESOLUTION


def _run_ffmpeg(args: list[str], *, cwd: str | None = None) -> None:
    proc = subprocess.run(
        ["ffmpeg", "-y", *args], capture_output=True, text=True, cwd=cwd
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr[-2500:] or "ffmpeg failed")


def _font(size: int) -> ImageFont.ImageFont:
    candidates = [
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    ]
    for path in candidates:
        if Path(path).is_file():
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    cur: list[str] = []
    for w in words:
        trial = " ".join(cur + [w])
        bbox = draw.textbbox((0, 0), trial, font=font)
        if bbox[2] - bbox[0] <= max_width or not cur:
            cur.append(w)
        else:
            lines.append(" ".join(cur))
            cur = [w]
    if cur:
        lines.append(" ".join(cur))
    return lines or [text]


def parse_srt_cues(srt_text: str) -> list[dict[str, Any]]:
    cues: list[dict[str, Any]] = []
    blocks = re.split(r"\n\s*\n", srt_text.strip())
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        if "-->" in lines[0]:
            timing, text_lines = lines[0], lines[1:]
        elif len(lines) >= 2 and "-->" in lines[1]:
            timing, text_lines = lines[1], lines[2:]
        else:
            continue
        start_s, end_s = [p.strip() for p in timing.split("-->")]
        cues.append(
            {
                "start": _ts_to_seconds(start_s),
                "end": _ts_to_seconds(end_s),
                "text": " ".join(text_lines),
            }
        )
    return cues


def _ts_to_seconds(ts: str) -> float:
    ts = ts.strip().replace(",", ".")
    h, m, rest = ts.split(":")
    return int(h) * 3600 + int(m) * 60 + float(rest)


def render_title_card(
    path: Path,
    *,
    title: str,
    subtitle: str = "",
    width: int | None = None,
    height: int | None = None,
) -> Path:
    w = width or PROJECT_RESOLUTION["target_width"]
    h = height or PROJECT_RESOLUTION["target_height"]
    img = Image.new("RGB", (w, h), (18, 42, 66))
    draw = ImageDraw.Draw(img)
    # Accent bar
    draw.rectangle([0, h - 12, w, h], fill=(70, 160, 120))
    title_font = _font(64)
    sub_font = _font(36)
    title_lines = _wrap(draw, title, title_font, w - 200)
    y = h // 2 - 80
    for line in title_lines[:3]:
        bbox = draw.textbbox((0, 0), line, font=title_font)
        tw = bbox[2] - bbox[0]
        draw.text(((w - tw) // 2, y), line, font=title_font, fill=(255, 255, 255))
        y += 78
    if subtitle:
        for line in _wrap(draw, subtitle, sub_font, w - 240)[:2]:
            bbox = draw.textbbox((0, 0), line, font=sub_font)
            tw = bbox[2] - bbox[0]
            draw.text(((w - tw) // 2, y + 20), line, font=sub_font, fill=(200, 220, 235))
            y += 48
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "PNG")
    return path


def render_educational_overlay(
    path: Path,
    *,
    heading: str,
    body: str,
    width: int | None = None,
    height: int | None = None,
) -> Path:
    """Readable Grade-4 educational card (real text pixels, not AI-generated text)."""
    w = width or PROJECT_RESOLUTION["target_width"]
    h = height or PROJECT_RESOLUTION["target_height"]
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    # Bottom card panel
    panel_top = int(h * 0.58)
    draw.rounded_rectangle(
        [60, panel_top, w - 60, h - 40],
        radius=28,
        fill=(12, 24, 40, 220),
    )
    head_font = _font(44)
    body_font = _font(34)
    y = panel_top + 28
    for line in _wrap(draw, heading[:80], head_font, w - 160)[:2]:
        draw.text((100, y), line, font=head_font, fill=(120, 220, 180, 255))
        y += 54
    for line in _wrap(draw, body[:220], body_font, w - 160)[:4]:
        draw.text((100, y), line, font=body_font, fill=(245, 248, 252, 255))
        y += 42
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "PNG")
    return path


def render_caption_png(
    path: Path,
    text: str,
    *,
    width: int | None = None,
    height: int | None = None,
) -> Path:
    w = width or PROJECT_RESOLUTION["target_width"]
    h = height or PROJECT_RESOLUTION["target_height"]
    clean = _sanitize_caption_text(text)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    font = _font(42)
    lines = _wrap(draw, clean, font, w - 160)[:2]
    # Measure block
    line_heights = []
    max_tw = 0
    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font)
        line_heights.append(bbox[3] - bbox[1])
        max_tw = max(max_tw, bbox[2] - bbox[0])
    block_h = sum(line_heights) + 12 * (len(lines) - 1)
    pad_x, pad_y = 28, 18
    box_w = max_tw + pad_x * 2
    box_h = block_h + pad_y * 2
    box_x = (w - box_w) // 2
    box_y = h - box_h - 70
    # Dark translucent box + white text — distinct from Flux-baked white garbage boxes
    draw.rounded_rectangle(
        [box_x, box_y, box_x + box_w, box_y + box_h],
        radius=16,
        fill=(0, 0, 0, 180),
    )
    y = box_y + pad_y
    for i, line in enumerate(lines):
        bbox = draw.textbbox((0, 0), line, font=font)
        tw = bbox[2] - bbox[0]
        draw.text(((w - tw) // 2, y), line, font=font, fill=(255, 255, 255, 255))
        y += line_heights[i] + 12
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "PNG")
    return path


def _sanitize_caption_text(text: str) -> str:
    """Captions must be clean script/narration only — never STT garbage."""
    t = (text or "").replace("\n", " ")
    t = re.sub(r"\s+", " ", t).strip()
    # Drop obvious non-latin / garbage fragments from bad sources
    t = re.sub(r"[^\x20-\x7E\u2018\u2019\u201c\u201d\u2013\u2014]", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t[:220] if t else "…"


def image_to_video(
    image: Path,
    output: Path,
    *,
    duration: float,
    fps: int | None = None,
) -> None:
    fps = fps or PROJECT_RESOLUTION["fps"]
    w = PROJECT_RESOLUTION["target_width"]
    h = PROJECT_RESOLUTION["target_height"]
    _run_ffmpeg(
        [
            "-loop",
            "1",
            "-i",
            str(image),
            "-t",
            f"{max(0.5, duration):.3f}",
            "-vf",
            f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(output),
        ]
    )


def composite_overlay_timed(
    base_video: Path,
    overlay_png: Path,
    output: Path,
    *,
    start: float,
    end: float,
) -> None:
    enable = f"between(t\\,{start:.3f}\\,{end:.3f})"
    _run_ffmpeg(
        [
            "-i",
            str(base_video),
            "-i",
            str(overlay_png),
            "-filter_complex",
            f"[0:v][1:v]overlay=0:0:enable='{enable}'[v]",
            "-map",
            "[v]",
            "-map",
            "0:a?",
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


def burn_captions_drawtext(
    video: Path,
    srt_path: Path,
    output: Path,
    *,
    work_dir: Path,
) -> dict[str, Any]:
    """Burn captions using timed PNG overlays (works without libass)."""
    cues = parse_srt_cues(srt_path.read_text(encoding="utf-8"))
    if not cues:
        import shutil

        shutil.copy2(video, output)
        return {"mode": "none", "cue_count": 0}

    work_dir.mkdir(parents=True, exist_ok=True)
    pngs: list[tuple[Path, dict[str, Any]]] = []
    for i, cue in enumerate(cues):
        png = work_dir / f"cap_{i:03d}.png"
        render_caption_png(png, cue["text"])
        pngs.append((png, cue))

    inputs: list[str] = ["-i", str(video)]
    for png, _ in pngs:
        inputs += ["-i", str(png)]
    filters: list[str] = []
    last = "0:v"
    for i, (_, cue) in enumerate(pngs, start=1):
        out = f"v{i}"
        enable = f"between(t\\,{float(cue['start']):.3f}\\,{float(cue['end']):.3f})"
        filters.append(f"[{last}][{i}:v]overlay=0:0:enable='{enable}'[{out}]")
        last = out
    _run_ffmpeg(
        [
            *inputs,
            "-filter_complex",
            ";".join(filters),
            "-map",
            f"[{last}]",
            "-map",
            "0:a?",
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
    return {"mode": "burned_png_overlay_one_pass", "cue_count": len(cues)}


def _seconds_to_srt_ts(seconds: float) -> str:
    if seconds < 0:
        seconds = 0.0
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds % 60
    whole = int(s)
    ms = int(round((s - whole) * 1000))
    if ms >= 1000:
        whole += 1
        ms = 0
    return f"{h:02d}:{m:02d}:{whole:02d},{ms:03d}"


def shift_srt(srt_text: str, offset_seconds: float) -> str:
    """Shift all cue times by offset (used after prepending a title card)."""
    cues = parse_srt_cues(srt_text)
    lines: list[str] = []
    for i, cue in enumerate(cues, start=1):
        start = float(cue["start"]) + offset_seconds
        end = float(cue["end"]) + offset_seconds
        lines.append(str(i))
        lines.append(f"{_seconds_to_srt_ts(start)} --> {_seconds_to_srt_ts(end)}")
        lines.append(str(cue["text"]))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def attach_soft_subtitles(video: Path, srt: Path, output: Path) -> dict[str, Any]:
    """Also keep a soft subtitle track when possible."""
    output.parent.mkdir(parents=True, exist_ok=True)
    local_srt = output.parent / "chapter_cc.srt"
    local_srt.write_text(srt.read_text(encoding="utf-8"), encoding="utf-8")
    proc = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(video.resolve()),
            "-i",
            str(local_srt.resolve()),
            "-map",
            "0:v:0",
            "-map",
            "0:a:0?",
            "-map",
            "1:0",
            "-c:v",
            "copy",
            "-c:a",
            "copy",
            "-c:s",
            "mov_text",
            "-metadata:s:s:0",
            "language=eng",
            "-metadata:s:s:0",
            "title=CC",
            str(output.resolve()),
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        import shutil

        shutil.copy2(video, output)
        return {"mode": "burn_only", "soft": False}
    return {"mode": "burn_plus_soft", "soft": True, "srt": str(local_srt)}
