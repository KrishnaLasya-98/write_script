"""Step 3: Asset QA wiring, failed-shot retry, reuse, invalidation, polling.

No paid APIs. Provider tools and ffmpeg compositor tails are mocked.
"""

from __future__ import annotations

import json
import sys
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from lib.educational_chapter.scripts import build_section_package
from lib.educational_chapter.shot_retry import (
    allow_asset_qa_model_fallback,
    invalidate_shot_downstream,
    load_asset_qa_log,
    max_asset_qa_attempts,
    record_asset_qa_attempt,
    retry_shot,
    shot_artifact_paths,
)
from lib.qa.prompt_qa import PromptQAResult
from lib.qa.qa_agent import AssetQAAgent
from tools.video.modelslab_video import (
    allow_modelslab_model_fallback,
    resolve_video_poll_settings,
    run_poll_loop,
)


MINI_LESSON = {
    "version": "1.0",
    "source": {"grade": "4", "subject": "English", "pdf_path": "x.pdf"},
    "lesson": {"id": "lesson-12", "title": "The Secret Tunnel Under the School"},
    "components": [
        {
            "id": "warm_up",
            "raw_text": "Look at the picture. What do you think is under the school?",
            "pages": [48],
        },
        {
            "id": "read_and_enjoy",
            "raw_text": (
                "Ravi and his friends never expected an ordinary day would turn "
                "into an adventure. Ravi found a loose tile. Beneath it was a "
                "dark tunnel. Meera and Arjun crawled inside with flashlights."
            ),
            "pages": [48, 49],
        },
    ],
}

MINI_SECTION = {
    "id": "section-02",
    "title": "Story — Part 1: Opening",
    "source_components": ["read_and_enjoy"],
    "content_summary": (
        "Ravi found a loose tile. Beneath it was a dark tunnel. "
        "Meera and Arjun crawled inside with flashlights."
    ),
    "visual_strategies": ["STORY_ANIMATION", "CHARACTER_SCENE"],
    "source_pages": [48, 49],
    "narrative_beat": "Opening",
}


@pytest.fixture
def section_package():
    return build_section_package(
        textbook_lesson=MINI_LESSON,
        teaching_section=MINI_SECTION,
    )


def _write_png(path: Path, size=(1024, 576), color=(90, 110, 80)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)


def _write_dummy(path: Path, size: int = 80_000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x00" * size)


# ─────────────────────────────────────────────────────────────────────────────
# AssetQAAgent unit checks
# ─────────────────────────────────────────────────────────────────────────────


class TestAssetQAChecks:
    def test_missing_file_is_critical(self, tmp_path: Path):
        agent = AssetQAAgent(probe_media=lambda p: {"exists": False})
        result = agent.review_shot_asset(
            path=tmp_path / "missing.png",
            asset_type="image",
        )
        assert result["blocking"] is True
        assert result["status"] == "rejected"
        assert any(f["category"] == "missing_asset" for f in result["findings"])

    def test_black_image_is_critical(self, tmp_path: Path):
        path = tmp_path / "black.png"
        _write_png(path, color=(0, 0, 0))
        agent = AssetQAAgent()
        result = agent.review_shot_asset(
            path=path,
            asset_type="image",
            expected={"width": 1024, "height": 576},
        )
        assert result["blocking"] is True
        assert any(f["category"] == "black_frame" for f in result["findings"])

    def test_wrong_resolution_is_high(self, tmp_path: Path):
        path = tmp_path / "small.png"
        _write_png(path, size=(64, 64), color=(80, 90, 100))
        agent = AssetQAAgent()
        result = agent.review_shot_asset(
            path=path,
            asset_type="image",
            expected={"width": 1024, "height": 576},
        )
        assert result["blocking"] is True
        assert any(f["category"] == "invalid_resolution" for f in result["findings"])

    def test_ok_image_is_approved(self, tmp_path: Path):
        path = tmp_path / "ok.png"
        _write_png(path)
        agent = AssetQAAgent()
        result = agent.review_shot_asset(
            path=path,
            asset_type="image",
            expected={"width": 1024, "height": 576},
        )
        assert result["blocking"] is False
        assert result["status"] == "approved"

    def test_corrupt_video_is_critical(self, tmp_path: Path):
        path = tmp_path / "bad.mp4"
        _write_dummy(path, 80_000)
        agent = AssetQAAgent(probe_media=lambda p: {"exists": True, "duration": None})
        result = agent.review_shot_asset(path=path, asset_type="video")
        assert result["blocking"] is True
        assert any(f["category"] == "corrupt_asset" for f in result["findings"])

    def test_wrong_duration_and_fps(self, tmp_path: Path):
        path = tmp_path / "clip.mp4"
        _write_dummy(path, 80_000)
        agent = AssetQAAgent(
            probe_media=lambda p: {
                "exists": True,
                "duration": 0.2,
                "width": 1024,
                "height": 576,
                "fps": 8,
            },
            visual_qa=_NoFramesQA(),
        )
        result = agent.review_shot_asset(
            path=path,
            asset_type="video",
            expected={"fps": 16, "min_duration": 0.5, "duration": 5.0},
        )
        cats = {f["category"] for f in result["findings"]}
        assert "wrong_duration" in cats
        assert "invalid_fps" in cats
        assert result["blocking"] is True

    def test_frozen_frames_are_high(self, tmp_path: Path):
        frames = []
        for i in range(3):
            fp = tmp_path / f"f{i}.png"
            _write_png(fp, size=(64, 36), color=(40, 40, 40))
            frames.append(str(fp))
        path = tmp_path / "frozen.mp4"
        _write_dummy(path, 80_000)
        agent = AssetQAAgent(
            probe_media=lambda p: {
                "exists": True,
                "duration": 5.0,
                "width": 1024,
                "height": 576,
                "fps": 16,
            },
            visual_qa=_FramesQA(frames),
        )
        result = agent.review_shot_asset(
            path=path,
            asset_type="video",
            expected={"fps": 16, "min_duration": 0.5},
        )
        assert any(f["category"] == "frozen_frames" for f in result["findings"])
        assert result["blocking"] is True

    def test_frozen_frames_warning_for_educational_hold(self, tmp_path: Path):
        frames = []
        for i in range(3):
            fp = tmp_path / f"f{i}.png"
            _write_png(fp, size=(64, 36), color=(40, 40, 40))
            frames.append(str(fp))
        path = tmp_path / "edu_hold.mp4"
        _write_dummy(path, 80_000)
        agent = AssetQAAgent(
            probe_media=lambda p: {
                "exists": True,
                "duration": 5.0,
                "width": 1024,
                "height": 576,
                "fps": 16,
            },
            visual_qa=_FramesQA(frames),
        )
        result = agent.review_shot_asset(
            path=path,
            asset_type="video",
            shot={
                "visual_type": "EDUCATIONAL_TEXT",
                "generation": {
                    "video_operation": "hold_still",
                    "animation_intent": "edu_card_hold",
                    "render_backend": "pillow_overlay",
                },
            },
            expected={"fps": 16, "min_duration": 0.5},
        )
        frozen = [f for f in result["findings"] if f["category"] == "frozen_frames"]
        assert frozen
        assert all(f["severity"] == "warning" for f in frozen)
        assert result["blocking"] is False

    def test_character_mismatch_is_warning_only(self, tmp_path: Path):
        sheet = tmp_path / "CHAR_RAVI.png"
        gen = tmp_path / "shot.png"
        _write_png(sheet, size=(64, 64), color=(200, 30, 30))
        _write_png(gen, size=(1024, 576), color=(20, 180, 200))
        agent = AssetQAAgent()
        result = agent.review_shot_asset(
            path=gen,
            asset_type="image",
            shot={"characters": ["CHAR_RAVI"]},
            expected={"width": 1024, "height": 576},
            reference_image_paths=[sheet],
        )
        mismatch = [f for f in result["findings"] if f["category"] == "character_environment_mismatch"]
        assert mismatch
        assert all(f["severity"] == "warning" for f in mismatch)
        assert result["blocking"] is False

    def test_review_asset_still_returns_a_list(self, tmp_path: Path):
        path = tmp_path / "ok.png"
        _write_png(path)
        findings = AssetQAAgent().review_asset(
            {"type": "image", "path": str(path), "expected_resolution": [1024, 576]},
            expected_scene={},
            textbook_lesson={},
        )
        assert isinstance(findings, list)


class _FramesQA:
    def __init__(self, frames: list[str]) -> None:
        self.frames = frames

    def execute(self, inputs):
        return type("R", (), {"success": True, "data": {"frames": [{"path": p} for p in self.frames]}})()


class _NoFramesQA:
    def execute(self, inputs):
        return type("R", (), {"success": False, "data": {}})()


# ─────────────────────────────────────────────────────────────────────────────
# Invalidation + retry_shot
# ─────────────────────────────────────────────────────────────────────────────


class TestShotInvalidation:
    def test_invalidates_only_the_failed_shot(self, tmp_path: Path):
        project = tmp_path / "proj"
        section = project / "sections" / "sec-1"
        a = shot_artifact_paths(section, "S1")
        b = shot_artifact_paths(section, "S2")
        for p in list(a.values()) + list(b.values()):
            _write_dummy(p, 100)
        timeline = section / "meta" / "timeline.json"
        _write_dummy(timeline, 20)
        other_progress = section / "meta" / "shot_progress.json"
        other_progress.parent.mkdir(parents=True, exist_ok=True)
        other_progress.write_text(
            json.dumps({"completed_shots": ["S1", "S2"]}), encoding="utf-8"
        )
        stages = project / "meta" / "stages"
        stages.mkdir(parents=True, exist_ok=True)
        (stages / "chapter.done.json").write_text("{}", encoding="utf-8")

        result = invalidate_shot_downstream(
            section, "S1", include_image=True, include_video=True
        )
        assert not a["image"].exists()
        assert not a["video"].exists()
        assert b["image"].exists()
        assert b["video"].exists()
        assert not timeline.exists()
        assert "S1" not in result["completed_shots"]
        assert "S2" in result["completed_shots"]
        assert not (stages / "chapter.done.json").exists()

    def test_retry_shot_does_not_require_completed(self, tmp_path: Path):
        project = tmp_path / "proj"
        section = project / "sections" / "sec-1"
        meta = section / "meta"
        meta.mkdir(parents=True)
        pkg = {
            "shot_plan": [{"shot_id": "S1", "generation": {"image_model": "qwen"}}],
            "section": {"id": "sec-1"},
        }
        (meta / "section_package.json").write_text(
            json.dumps(pkg), encoding="utf-8"
        )
        (meta / "shot_progress.json").write_text(
            json.dumps({"completed_shots": []}), encoding="utf-8"
        )
        called = {}

        def fake_render(*, package, section_dir, generation_mode, resume):
            called["package"] = package
            called["resume"] = resume
            called["section_dir"] = section_dir
            return {"success": True}

        with patch(
            "lib.educational_chapter.section_render.render_section",
            side_effect=fake_render,
        ):
            out = retry_shot(project, "sec-1", "S1", generation_mode="LIVE")
        assert out["success"] is True
        assert called["resume"] is True
        assert called["package"]["shot_plan"][0]["shot_id"] == "S1"

    def test_override_params_ignored_without_fallback_policy(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.delenv("EDUCATIONAL_ASSET_QA_ALLOW_MODEL_FALLBACK", raising=False)
        assert allow_asset_qa_model_fallback() is False
        project = tmp_path / "proj"
        section = project / "sections" / "sec-1"
        meta = section / "meta"
        meta.mkdir(parents=True)
        pkg = {
            "shot_plan": [{"shot_id": "S1", "generation": {"video_model": "wan2.2"}}],
            "section": {"id": "sec-1"},
        }
        (meta / "section_package.json").write_text(json.dumps(pkg), encoding="utf-8")
        seen = {}

        def fake_render(*, package, **kwargs):
            seen["model"] = (package["shot_plan"][0].get("generation") or {}).get(
                "video_model"
            )
            return {"success": True}

        with patch(
            "lib.educational_chapter.section_render.render_section",
            side_effect=fake_render,
        ):
            retry_shot(
                project,
                "sec-1",
                "S1",
                override_params={"video_model": "ltx-2.3"},
            )
        assert seen["model"] == "wan2.2"

    def test_retry_limits_default_to_two(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.delenv("EDUCATIONAL_ASSET_QA_MAX_ATTEMPTS", raising=False)
        assert max_asset_qa_attempts() == 2
        monkeypatch.setenv("EDUCATIONAL_ASSET_QA_MAX_ATTEMPTS", "3")
        assert max_asset_qa_attempts() == 3

    def test_attempt_log_records_reason_and_model(self, tmp_path: Path):
        record_asset_qa_attempt(
            tmp_path,
            shot_id="S1",
            attempt=1,
            asset_type="image",
            provider="modelslab",
            model="qwen",
            result="failed",
            failure_reason="black_frame",
            findings=[{"severity": "critical", "category": "black_frame"}],
        )
        log = load_asset_qa_log(tmp_path, "S1")
        assert log["shot_id"] == "S1"
        assert log["attempts"][0]["attempt"] == 1
        assert log["attempts"][0]["model"] == "qwen"
        assert log["attempts"][0]["failure_reason"] == "black_frame"
        assert log["attempts"][0]["result"] == "failed"


# ─────────────────────────────────────────────────────────────────────────────
# Production wiring through render_section
# ─────────────────────────────────────────────────────────────────────────────


def _trim_package(pkg: dict, n: int = 1) -> dict:
    shots = pkg["shot_plan"][:n]
    keep = {s["narration_beat_id"] for s in shots}
    pkg = dict(pkg)
    pkg["shot_plan"] = shots
    pkg["narration_beats"] = [
        b for b in pkg["narration_beats"] if b["beat_id"] in keep
    ]
    return pkg


def _write_wav(text, out_path, *, duration_fallback, section_title="", is_title=False):
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(b"RIFF" + b"\x00" * 8000)
    return {"status": "fixture_tone", "duration": duration_fallback}


class _OkResult:
    success = True
    error = None
    data = {"image_url": "https://example.invalid/img.png", "i2v_model": "wan2.2"}


def _live_context(
    tmp_path: Path,
    pkg: dict,
    *,
    fake_img,
    qa_side_effect,
    extra_patches=(),
):
    from lib.educational_chapter import section_render as sr

    fake_vid = MagicMock(name="ModelsLabVideo")
    fake_vid.get_status.return_value.value = "available"
    fake_vid.execute.return_value = _OkResult()

    def write_video(*, shot, beat, img_path, vid_path, **kwargs):
        _write_dummy(Path(vid_path), 80_000)
        return {
            "status": "i2v",
            "backend": "modelslab_i2v",
            "model": "wan2.2",
            "api_called": True,
        }

    def fit(src, aud, dest):
        _write_dummy(Path(dest), 80_000)
        return 1.5

    def overlay(*, segment, **kwargs):
        Path(segment).parent.mkdir(parents=True, exist_ok=True)
        if not Path(segment).is_file():
            _write_dummy(Path(segment), 80_000)
        return Path(segment)

    def fake_cast_dir(section_dir):
        d = Path(section_dir) / "cast"
        d.mkdir(parents=True, exist_ok=True)
        return d

    patches = [
        patch.object(sr, "local_tts_available", return_value=True),
        patch.object(sr, "_synth_narration_wav", side_effect=_write_wav),
        patch.object(sr, "_ffprobe_duration", return_value=1.5),
        patch.object(sr, "_cast_dir_for_section", side_effect=fake_cast_dir),
        patch.object(sr, "_ensure_character_sheets", return_value={}),
        patch("tools.graphics.modelslab_image.ModelsLabImage", return_value=fake_img),
        patch("tools.video.modelslab_video.ModelsLabVideo", return_value=fake_vid),
        patch.object(sr, "render_shot_video", side_effect=write_video),
        patch.object(sr, "_run_ffmpeg", return_value=None),
        patch.object(sr, "_fit_video_to_audio", side_effect=fit),
        patch.object(sr, "_apply_edu_overlay_to_segment", side_effect=overlay),
        patch.object(sr, "burn_captions_drawtext", return_value={}),
        patch.object(sr, "attach_soft_subtitles", return_value={}),
        patch.object(sr, "_concat_segments", return_value=None),
        patch.object(
            sr._prompt_qa_agent,
            "review_shot_prompt",
            return_value=PromptQAResult(
                shot_id="x", status="approved", findings=[], confidence=1.0
            ),
        ),
        patch.object(sr._asset_qa_agent, "review_shot_asset", side_effect=qa_side_effect),
        *extra_patches,
    ]
    stack = ExitStack()
    for p in patches:
        stack.enter_context(p)
    return stack, sr


class TestAssetQAWiring:
    def test_qa_runs_after_image_and_video(self, tmp_path: Path, section_package):
        pkg = _trim_package(section_package, 1)
        shot_id = pkg["shot_plan"][0]["shot_id"]
        seen: list[str] = []

        fake_img = MagicMock(name="ModelsLabImage")
        fake_img.get_status.return_value.value = "available"

        def execute_img(payload):
            _write_png(Path(payload["output_path"]))
            return _OkResult()

        fake_img.execute.side_effect = execute_img

        def qa(*, path, asset_type, **kwargs):
            seen.append(asset_type)
            return {"status": "approved", "blocking": False, "findings": []}

        stack, sr = _live_context(tmp_path, pkg, fake_img=fake_img, qa_side_effect=qa)
        with stack:
            report = sr.render_section(
                package=pkg,
                section_dir=tmp_path / "section",
                generation_mode="LIVE",
                resume=False,
            )
        assert fake_img.execute.call_count == 1
        assert seen.count("image") >= 1
        assert seen.count("video") >= 1
        log = load_asset_qa_log(tmp_path / "section", shot_id)
        assert log["attempts"]
        assert any(a["asset_type"] == "image" and a["result"] == "passed" for a in log["attempts"])
        assert any(a["asset_type"] == "video" and a["result"] == "passed" for a in log["attempts"])
        progress = json.loads(
            (tmp_path / "section" / "meta" / "shot_progress.json").read_text(
                encoding="utf-8"
            )
        )
        assert shot_id in progress["completed_shots"]
        assert report["success"] is True or shot_id in [
            s["shot_id"] for s in report.get("shots", [])
        ]

    def test_failed_shot_retries_only_that_asset(self, tmp_path: Path, section_package):
        pkg = _trim_package(section_package, 2)
        first = pkg["shot_plan"][0]["shot_id"]
        second = pkg["shot_plan"][1]["shot_id"]
        img_calls = {"n": 0}
        qa_image_tries = {first: 0, second: 0}

        fake_img = MagicMock(name="ModelsLabImage")
        fake_img.get_status.return_value.value = "available"

        def execute_img(payload):
            img_calls["n"] += 1
            _write_png(Path(payload["output_path"]))
            return _OkResult()

        fake_img.execute.side_effect = execute_img

        def qa(*, path, asset_type, shot=None, **kwargs):
            sid = (shot or {}).get("shot_id")
            if asset_type == "image" and sid == first:
                qa_image_tries[first] += 1
                if qa_image_tries[first] == 1:
                    return {
                        "status": "rejected",
                        "blocking": True,
                        "findings": [
                            {
                                "severity": "critical",
                                "category": "black_frame",
                                "message": "near-black",
                            }
                        ],
                    }
            return {"status": "approved", "blocking": False, "findings": []}

        stack, sr = _live_context(tmp_path, pkg, fake_img=fake_img, qa_side_effect=qa)
        with stack:
            sr.render_section(
                package=pkg,
                section_dir=tmp_path / "section",
                generation_mode="LIVE",
                resume=False,
            )

        # First shot image generated twice (fail then pass); second shot once.
        assert fake_img.execute.call_count == 3
        log1 = load_asset_qa_log(tmp_path / "section", first)
        assert any(a["result"] == "failed" for a in log1["attempts"])
        assert any(a["result"] == "passed" and a["asset_type"] == "image" for a in log1["attempts"])
        log2 = load_asset_qa_log(tmp_path / "section", second)
        failed_second = [a for a in log2["attempts"] if a["result"] == "failed"]
        assert not failed_second

    def test_successful_shot_reuses_existing_files(
        self, tmp_path: Path, section_package
    ):
        pkg = _trim_package(section_package, 1)
        shot_id = pkg["shot_plan"][0]["shot_id"]
        section = tmp_path / "section"
        img = section / "assets" / "images" / f"{shot_id}.png"
        vid = section / "assets" / "videos" / f"{shot_id}.mp4"
        _write_png(img)
        _write_dummy(vid, 80_000)
        (section / "assets" / "images" / f"{shot_id}.url.txt").parent.mkdir(
            parents=True, exist_ok=True
        )
        (section / "assets" / "images" / f"{shot_id}.url.txt").write_text(
            "https://example.invalid/img.png", encoding="utf-8"
        )

        fake_img = MagicMock(name="ModelsLabImage")
        fake_img.get_status.return_value.value = "available"
        fake_img.execute.side_effect = AssertionError("must reuse existing still")

        def qa(*, path, asset_type, **kwargs):
            return {"status": "approved", "blocking": False, "findings": []}

        stack, sr = _live_context(tmp_path, pkg, fake_img=fake_img, qa_side_effect=qa)
        with stack:
            sr.render_section(
                package=pkg,
                section_dir=section,
                generation_mode="LIVE",
                resume=True,
            )
        assert fake_img.execute.call_count == 0

    def test_completed_shots_are_not_regenerated(
        self, tmp_path: Path, section_package
    ):
        pkg = _trim_package(section_package, 2)
        first = pkg["shot_plan"][0]["shot_id"]
        section = tmp_path / "section"
        meta = section / "meta"
        meta.mkdir(parents=True)
        (meta / "shot_progress.json").write_text(
            json.dumps({"completed_shots": [first]}), encoding="utf-8"
        )
        mux = section / "assets" / "segments" / f"{first}_muxed.mp4"
        aud = section / "assets" / "audio" / f"{first}.wav"
        _write_dummy(mux, 80_000)
        _write_dummy(aud, 8000)

        fake_img = MagicMock(name="ModelsLabImage")
        fake_img.get_status.return_value.value = "available"
        generated_ids: list[str] = []

        def execute_img(payload):
            generated_ids.append(Path(payload["output_path"]).stem)
            _write_png(Path(payload["output_path"]))
            return _OkResult()

        fake_img.execute.side_effect = execute_img

        def qa(*, path, asset_type, **kwargs):
            return {"status": "approved", "blocking": False, "findings": []}

        stack, sr = _live_context(tmp_path, pkg, fake_img=fake_img, qa_side_effect=qa)
        with stack:
            sr.render_section(
                package=pkg,
                section_dir=section,
                generation_mode="LIVE",
                resume=True,
            )
        assert first not in generated_ids

    def test_retry_limit_stops_and_skips_complete(
        self, tmp_path: Path, section_package, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setenv("EDUCATIONAL_ASSET_QA_MAX_ATTEMPTS", "2")
        pkg = _trim_package(section_package, 1)
        shot_id = pkg["shot_plan"][0]["shot_id"]

        fake_img = MagicMock(name="ModelsLabImage")
        fake_img.get_status.return_value.value = "available"

        def execute_img(payload):
            _write_png(Path(payload["output_path"]))
            return _OkResult()

        fake_img.execute.side_effect = execute_img

        def qa(*, path, asset_type, **kwargs):
            if asset_type == "image":
                return {
                    "status": "rejected",
                    "blocking": True,
                    "findings": [
                        {
                            "severity": "high",
                            "category": "invalid_resolution",
                            "message": "bad size",
                        }
                    ],
                }
            return {"status": "approved", "blocking": False, "findings": []}

        stack, sr = _live_context(tmp_path, pkg, fake_img=fake_img, qa_side_effect=qa)
        with stack:
            report = sr.render_section(
                package=pkg,
                section_dir=tmp_path / "section",
                generation_mode="LIVE",
                resume=False,
            )
        assert fake_img.execute.call_count == 2
        progress_path = tmp_path / "section" / "meta" / "shot_progress.json"
        completed = []
        if progress_path.is_file():
            completed = json.loads(progress_path.read_text(encoding="utf-8")).get(
                "completed_shots", []
            )
        assert shot_id not in completed
        assert any("Asset QA" in b for b in report.get("blockers", []))


# ─────────────────────────────────────────────────────────────────────────────
# ModelsLab polling / timeout
# ─────────────────────────────────────────────────────────────────────────────


class TestModelsLabPolling:
    def test_default_initial_delay_is_not_120(self):
        settings = resolve_video_poll_settings({"timeout_seconds": 180})
        assert settings["timeout_seconds"] == 180
        assert settings["initial_poll_delay_seconds"] < 30
        assert settings["poll_interval_seconds"] >= 0.1

    def test_initial_delay_cannot_consume_the_whole_timeout(self):
        settings = resolve_video_poll_settings(
            {
                "timeout_seconds": 10,
                "poll_interval_seconds": 2,
                "initial_poll_delay_seconds": 999,
            }
        )
        assert settings["initial_poll_delay_seconds"] == 8
        assert settings["initial_poll_delay_seconds"] + settings["poll_interval_seconds"] == 10

    def test_clock_starts_before_initial_sleep(self):
        now = [0.0]
        sleeps: list[float] = []

        def monotonic() -> float:
            return now[0]

        def sleep(seconds: float) -> None:
            sleeps.append(seconds)
            now[0] += seconds

        polls = {"n": 0}

        def poll_once() -> bool:
            polls["n"] += 1
            return False

        ok = run_poll_loop(
            timeout_seconds=10,
            poll_interval_seconds=3,
            initial_poll_delay_seconds=4,
            poll_once=poll_once,
            sleep=sleep,
            monotonic=monotonic,
        )
        assert ok is False
        assert sleeps[0] == 4
        assert sum(sleeps) <= 10 + 1e-9
        assert now[0] <= 10 + 1e-9
        assert polls["n"] >= 2

    def test_120s_initial_with_180s_timeout_leaves_poll_budget(self):
        now = [0.0]
        sleeps: list[float] = []

        def monotonic() -> float:
            return now[0]

        def sleep(seconds: float) -> None:
            sleeps.append(seconds)
            now[0] += seconds

        settings = resolve_video_poll_settings(
            {
                "timeout_seconds": 180,
                "poll_interval_seconds": 5,
                "initial_poll_delay_seconds": 120,
            }
        )
        run_poll_loop(
            timeout_seconds=settings["timeout_seconds"],
            poll_interval_seconds=settings["poll_interval_seconds"],
            initial_poll_delay_seconds=settings["initial_poll_delay_seconds"],
            poll_once=lambda: False,
            sleep=sleep,
            monotonic=monotonic,
        )
        assert sleeps[0] == 120
        # Remaining budget after the first sleep is still polled.
        assert sum(sleeps) <= 180 + 1e-9
        assert sum(sleeps) - sleeps[0] >= 50

    def test_seedance_fallback_off_by_default(self):
        assert allow_modelslab_model_fallback({}) is False
        assert allow_modelslab_model_fallback({"allow_model_fallback": False}) is False
        assert allow_modelslab_model_fallback({"allow_model_fallback": True}) is True
