"""Caption burn must be one ffmpeg pass, not N sequential re-encodes."""

from __future__ import annotations

from pathlib import Path

from lib.educational_chapter.overlays import burn_captions_drawtext


def test_burn_captions_single_ffmpeg_call(tmp_path: Path, monkeypatch):
    video = tmp_path / "in.mp4"
    video.write_bytes(b"fake")
    srt = tmp_path / "a.srt"
    srt.write_text(
        "1\n00:00:00,000 --> 00:00:01,000\nHello world\n\n"
        "2\n00:00:01,000 --> 00:00:02,000\nSecond cue\n",
        encoding="utf-8",
    )
    out = tmp_path / "out.mp4"
    work = tmp_path / "work"
    calls: list[list[str]] = []

    def fake_run(args, cwd=None):
        calls.append(list(args))
        Path(args[-1]).write_bytes(b"ok")

    monkeypatch.setattr("lib.educational_chapter.overlays._run_ffmpeg", fake_run)
    result = burn_captions_drawtext(video, srt, out, work_dir=work)
    assert result["cue_count"] == 2
    assert result["mode"] == "burned_png_overlay_one_pass"
    assert len(calls) == 1
    assert calls[0].count("-i") >= 3
    assert "-filter_complex" in calls[0]
