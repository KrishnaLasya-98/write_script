"""Story I2V shots must not silently Ken Burns when Wan fails."""

from __future__ import annotations

from pathlib import Path

from lib.educational_chapter.render_router import render_shot_video


class _Fail:
    success = False
    error = "ModelsLab generation failed: not_found"


def test_i2v_failure_does_not_write_parallax(tmp_path: Path):
    img = tmp_path / "still.png"
    img.write_bytes(b"png")
    vid = tmp_path / "out.mp4"
    ffmpeg_called = {"n": 0}

    def run_ffmpeg(_args):
        ffmpeg_called["n"] += 1
        vid.write_bytes(b"fake")

    out = render_shot_video(
        shot={
            "shot_id": "S1",
            "generation": {
                "video_operation": "image_to_video",
                "animation_intent": "i2v_character_action",
                "render_backend": "modelslab_i2v",
            },
            "camera": {},
        },
        beat={
            "intents": {
                "animation_intent": "i2v_character_action",
                "render_backend": "modelslab_i2v",
            }
        },
        img_path=img,
        vid_path=vid,
        image_url="https://example.com/still.jpg",
        duration=5.0,
        neg="blurry",
        i2v_disabled=False,
        run_ffmpeg=run_ffmpeg,
        run_i2v=lambda **_kw: _Fail(),
    )
    assert out["status"] == "i2v_failed"
    assert ffmpeg_called["n"] == 0
    assert not vid.exists()
