"""Wan 2.2 I2V must post to v7 fusion like origin/dev, not Ultra."""

from __future__ import annotations

from unittest.mock import MagicMock

from tools.video.modelslab_video import ModelsLabVideo, _should_use_ultra


def test_wan_i2v_does_not_use_ultra_even_if_variant_says_ultra(monkeypatch):
    monkeypatch.delenv("MODELSLAB_WAN_I2V_ULTRA", raising=False)
    assert _should_use_ultra("image_to_video", "wan2.2", "ultra") is False
    assert _should_use_ultra("image_to_video", "wan2.2", "v7") is False
    assert _should_use_ultra("image_to_video", "ltx-2.3", "ultra") is True


def test_wan_i2v_posts_v7_array_init_image(monkeypatch):
    captured: dict = {}

    def fake_post(url, json=None, timeout=None):
        captured["url"] = url
        captured["payload"] = {k: v for k, v in (json or {}).items() if k != "key"}
        resp = MagicMock()
        resp.status_code = 200
        resp.raise_for_status = lambda: None
        resp.json.return_value = {"status": "error", "message": "probe-only"}
        return resp

    monkeypatch.setenv("MODELSLAB_API_KEY", "test-key")
    monkeypatch.delenv("MODELSLAB_WAN_I2V_ULTRA", raising=False)
    monkeypatch.setattr("tools.video.modelslab_video.requests.post", fake_post)

    result = ModelsLabVideo().execute(
        {
            "prompt": "teacher talking, mouth moving",
            "operation": "image_to_video",
            "model": "wan2.2",
            "api_variant": "ultra",
            "reference_image_url": "https://example.com/still.jpg",
        }
    )
    assert result.success is False
    assert captured["url"].endswith("/api/v7/video-fusion/image-to-video")
    assert captured["payload"]["init_image"] == ["https://example.com/still.jpg"]
    assert captured["payload"]["fps"] == "16"
    assert captured["payload"]["num_frames"] == "81"
    assert captured["payload"]["output_type"] == "mp4"
    assert "resolution" not in captured["payload"]
