"""Step 5: Remotion EducationalChapter compositor.

Covers props generation, dynamic duration, CC timing, transitions,
resolution handling, and compositor invocation (Remotion mocked).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from lib.educational_chapter.remotion_compose import (
    build_educational_chapter_props,
    captions_ms_to_cues,
    compose_engine_from_env,
    compose_final_chapter,
    invoke_remotion_educational,
    resolve_title_card_duration,
    transition_duration_seconds,
    verify_chapter_alignment,
    write_chapter_caption_files,
    write_chapter_props,
)
from lib.educational_slice.resolution import PROJECT_RESOLUTION
from tools.video.video_compose import VideoCompose

COMPOSER_TSX = (
    PROJECT_ROOT / "remotion-composer" / "src" / "EducationalChapter.tsx"
)

def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _touch(path: Path, size: int = 32) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x00" * size)


def _seed_section(
    project_dir: Path,
    section_id: str,
    *,
    body_dur: float = 4.0,
    title_mode: str = "none",
    title_dur: float = 1.0,
    visual_types: list[str] | None = None,
) -> Path:
    """Minimal section artifacts matching Step 4 timeline + caption layout."""
    section_dir = project_dir / "sections" / section_id
    visual_types = visual_types or ["STORY_ANIMATION", "EDUCATIONAL_TEXT"]
    shot_ids = [f"S{i+1}" for i in range(len(visual_types))]
    per = body_dur / len(shot_ids)

    shot_plan = []
    beats = []
    tl_shots = []
    words = []
    cursor = 0.0
    for i, (sid, vt) in enumerate(zip(shot_ids, visual_types)):
        beat_id = f"b{i+1}"
        narr = f"Narration for {sid} in {section_id}."
        beats.append(
            {
                "beat_id": beat_id,
                "narration": narr,
                "overlay_spec": {
                    "kind": "lesson_card" if vt != "QUIZ" else "comprehension",
                    "heading": f"Head {sid}",
                    "body": narr[:40],
                    "question": narr if vt == "QUIZ" else "",
                },
            }
        )
        shot_plan.append(
            {
                "shot_id": sid,
                "narration_beat_id": beat_id,
                "visual_type": vt,
                "generation": {"animation_intent": "parallax_push_in"},
                "camera": {"movement": "slow_push"},
                "overlay_spec": beats[-1]["overlay_spec"],
            }
        )
        tl_shots.append(
            {
                "shot_id": sid,
                "start": round(cursor, 3),
                "end": round(cursor + per, 3),
                "duration": round(per, 3),
                "visual_type": vt,
            }
        )
        tokens = narr.split()
        span = per / max(1, len(tokens))
        for wi, tok in enumerate(tokens):
            words.append(
                {
                    "word": tok,
                    "start": round(cursor + wi * span, 3),
                    "end": round(cursor + (wi + 1) * span, 3),
                    "shot_id": sid,
                    "beat_id": beat_id,
                }
            )
        cursor += per
        _touch(section_dir / "audio" / f"{sid}.wav")
        if vt == "STORY_ANIMATION":
            _touch(section_dir / "assets" / "images" / f"{sid}.png")
        else:
            _touch(section_dir / "assets" / "videos" / f"{sid}.mp4")

    package = {
        "section": {
            "id": section_id,
            "title": f"Section {section_id}",
            "display_title": f"Display {section_id}",
            "title_card": {
                "mode": title_mode,
                "title": f"Title {section_id}",
                "subtitle": "Subtitle",
                "max_duration_seconds": title_dur,
            },
        },
        "narration_beats": beats,
        "shot_plan": shot_plan,
        "voice": {"language": "english"},
    }
    timeline = {
        "timing_model": "audio_led",
        "total_duration_seconds": round(body_dur, 3),
        "shots": tl_shots,
        "words": words,
        "captions": [],
        "caption_channel": "closed_caption",
        "educational_text_channel": "overlay_separate",
    }
    caption_data = {
        "caption_channel": "closed_caption",
        "educational_text_channel": "overlay_separate",
        "total_duration_seconds": round(body_dur, 3),
        "words": words,
        "captions": [],
    }
    _write(section_dir / "meta" / "section_package.json", package)
    _write(section_dir / "meta" / "timeline.json", timeline)
    _write(section_dir / "meta" / "compositor_caption_data.json", caption_data)
    if title_mode != "none":
        _touch(section_dir / "titles" / "section_title.png")
        _touch(section_dir / "titles" / "section_title.wav")
    return section_dir


class TestComposeEngineSwitch:
    def test_env_values(self, monkeypatch):
        monkeypatch.setenv("EDUCATIONAL_COMPOSE_ENGINE", "remotion")
        assert compose_engine_from_env() == "remotion"
        monkeypatch.setenv("EDUCATIONAL_COMPOSE_ENGINE", "ffmpeg")
        assert compose_engine_from_env() == "ffmpeg"
        assert compose_engine_from_env("auto") == "auto"
        assert compose_engine_from_env("weird") == "auto"


class TestPropsGeneration:
    def test_builds_shots_from_timeline(self, tmp_path):
        _seed_section(tmp_path, "sec-a", body_dur=3.0)
        _seed_section(
            tmp_path,
            "sec-b",
            body_dur=5.0,
            visual_types=["QUIZ", "TABLE", "MOTION_GRAPHIC"],
        )
        props = build_educational_chapter_props(tmp_path, title="Lesson")
        assert props["renderer_family"] == "educational-chapter"
        assert props["timing_model"] == "audio_led"
        assert props["caption_channel"] == "closed_caption"
        assert props["educational_text_channel"] == "overlay_separate"
        assert len(props["shots"]) == 5  # 2 + 3
        assert props["shots"][0]["startSeconds"] == 0.0
        # Second section starts after first body duration
        assert props["shots"][2]["startSeconds"] == pytest.approx(3.0, abs=0.05)
        assert props["total_duration_seconds"] == pytest.approx(8.0, abs=0.05)

    def test_title_card_offsets_body_and_captions(self, tmp_path, monkeypatch):
        # Without a real WAV, fall back is fine for offset wiring.
        monkeypatch.setattr(
            "lib.educational_chapter.remotion_compose.probe_media_duration",
            lambda _p: None,
        )
        _seed_section(
            tmp_path, "sec-a", body_dur=2.0, title_mode="spoken", title_dur=1.2
        )
        props = build_educational_chapter_props(tmp_path)
        assert props["shots"][0]["id"].endswith("__title")
        assert props["shots"][0]["durationSeconds"] == pytest.approx(1.2)
        body = props["shots"][1]
        assert body["startSeconds"] == pytest.approx(1.2)
        assert props["captions"], "expected word-level CC"
        assert props["captions"][0]["startMs"] >= 1200
        assert "startMs" in props["captions"][0]
        assert "endMs" in props["captions"][0]

    def test_title_uses_probed_audio_not_package_max(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            "lib.educational_chapter.remotion_compose.probe_media_duration",
            lambda path: 0.87 if path and str(path).endswith(".wav") else None,
        )
        _seed_section(
            tmp_path,
            "sec-a",
            body_dur=2.0,
            title_mode="spoken",
            title_dur=1.2,  # package max — must NOT win
        )
        props = build_educational_chapter_props(tmp_path)
        title = props["shots"][0]
        assert title["durationSeconds"] == pytest.approx(0.87)
        assert title["titleDurationSource"] == "probed_audio"
        assert props["shots"][1]["startSeconds"] == pytest.approx(0.87)
        assert props["section_offsets"][0]["title_duration_source"] == "probed_audio"
        # Captions follow probed title offset, not max_duration
        assert props["captions"][0]["startMs"] >= 870
        assert props["captions"][0]["startMs"] < 1200

    def test_resolve_title_prefers_section_report_over_max(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            "lib.educational_chapter.remotion_compose.probe_media_duration",
            lambda _p: None,
        )
        section = _seed_section(
            tmp_path, "sec-a", body_dur=1.0, title_mode="spoken", title_dur=1.2
        )
        _write(
            section / "meta" / "section_report.json",
            {"title_card_duration": 0.55, "title_card_mode": "spoken"},
        )
        dur, source = resolve_title_card_duration(
            section, {"mode": "spoken", "max_duration_seconds": 1.2}
        )
        assert dur == pytest.approx(0.55)
        assert source == "section_report"

    def test_prefers_native_media_not_normalized(self, tmp_path):
        section = _seed_section(tmp_path, "sec-a", body_dur=2.0, visual_types=["STORY_ANIMATION"])
        norm = section / "assets" / "videos_normalized" / "S1.mp4"
        _touch(norm)
        props = build_educational_chapter_props(tmp_path)
        media = props["shots"][0]["media"]
        assert media is not None
        assert "videos_normalized" not in media["src"]
        assert media["src"].endswith("S1.png") or "images" in media["src"]

    def test_visual_types_and_transitions(self, tmp_path):
        types = [
            "STORY_ANIMATION",
            "CHARACTER_SCENE",
            "EDUCATIONAL_TEXT",
            "QUIZ",
            "TABLE",
            "DIAGRAM",
            "MOTION_GRAPHIC",
        ]
        _seed_section(tmp_path, "sec-a", body_dur=7.0, visual_types=types)
        props = build_educational_chapter_props(tmp_path)
        assert [s["visualType"] for s in props["shots"]] == types
        assert props["shots"][0]["transitionIn"] == "none"
        assert all(s["transitionIn"] for s in props["shots"])
        assert props["shots"][0]["cameraMotion"] in {
            "parallax",
            "zoom-in",
            "ken-burns",
            "static",
            "pan-right",
        }
        edu = [s for s in props["shots"] if s["visualType"] in {"QUIZ", "TABLE"}]
        assert all(s.get("eduOverlay") for s in edu)

    def test_resolution_from_project_canvas(self, tmp_path):
        _seed_section(tmp_path, "sec-a", body_dur=1.0, visual_types=["DIAGRAM"])
        props = build_educational_chapter_props(tmp_path)
        assert props["width"] == PROJECT_RESOLUTION["target_width"]
        assert props["height"] == PROJECT_RESOLUTION["target_height"]
        assert props["fps"] == PROJECT_RESOLUTION["fps"]

    def test_dynamic_duration_not_hard_coded(self, tmp_path):
        _seed_section(tmp_path, "sec-a", body_dur=2.5, visual_types=["STORY_ANIMATION"])
        short = build_educational_chapter_props(tmp_path)
        # Extend timeline artificially
        section = tmp_path / "sections" / "sec-a"
        tl = json.loads((section / "meta" / "timeline.json").read_text(encoding="utf-8"))
        tl["shots"][0]["duration"] = 9.5
        tl["shots"][0]["end"] = 9.5
        tl["total_duration_seconds"] = 9.5
        _write(section / "meta" / "timeline.json", tl)
        long = build_educational_chapter_props(tmp_path)
        assert long["total_duration_seconds"] > short["total_duration_seconds"]
        assert long["shots"][0]["durationSeconds"] == pytest.approx(9.5)
        # No fixed chapter length constant in props
        assert long["total_duration_seconds"] != 60
        assert long["total_duration_seconds"] != 30


class TestCcTiming:
    def test_cc_separate_and_chapter_absolute(self, tmp_path):
        _seed_section(tmp_path, "a", body_dur=2.0, visual_types=["STORY_ANIMATION"])
        _seed_section(tmp_path, "b", body_dur=2.0, visual_types=["QUIZ"])
        props = build_educational_chapter_props(tmp_path)
        assert props["caption_channel"] == "closed_caption"
        # Words from section b should start at >= 2s
        late = [c for c in props["captions"] if c["startMs"] >= 2000]
        assert late, "expected section-b captions shifted by chapter offset"
        # Educational overlays are on shots, not in captions list
        assert all("word" in c and "startMs" in c for c in props["captions"])


class TestCompositorInvocation:
    def test_invoke_routes_educational_family(self, tmp_path):
        out = tmp_path / "final_chapter.mp4"
        captured: dict = {}

        def fake_render(payload):
            captured.update(payload)
            out.write_bytes(b"mp4")
            return SimpleNamespace(success=True, data={"ok": True}, error=None)

        props = {
            "renderer_family": "educational-chapter",
            "shots": [{"id": "x", "startSeconds": 0, "durationSeconds": 1}],
            "captions": [],
        }
        result = invoke_remotion_educational(props, out, remotion_render=fake_render)
        assert result["composition_id"] == "EducationalChapter"
        assert captured["operation"] == "remotion_render"
        assert captured["edit_decisions"]["renderer_family"] == "educational-chapter"
        assert VideoCompose._get_composition_id("educational-chapter") == "EducationalChapter"

    def test_compose_remotion_path(self, tmp_path):
        _seed_section(tmp_path, "sec-a", body_dur=2.0)
        out = tmp_path / "renders" / "final_chapter.mp4"
        stitch = MagicMock()

        def fake_render(payload):
            Path(payload["output_path"]).parent.mkdir(parents=True, exist_ok=True)
            Path(payload["output_path"]).write_bytes(b"remotion")
            return SimpleNamespace(success=True, data={}, error=None)

        report = compose_final_chapter(
            tmp_path,
            out,
            section_mp4s=[tmp_path / "missing.mp4"],
            engine="remotion",
            stitch_fn=stitch,
            remotion_render=fake_render,
        )
        assert report["compose_engine"] == "remotion"
        assert out.is_file()
        assert (tmp_path / "meta" / "remotion_chapter_props.json").is_file()
        assert report.get("intermediate_section_encode") is False
        assert report["caption_delivery"]["owner"] == "remotion"
        assert (tmp_path / "renders" / "captions" / "final_chapter.srt").is_file()
        stitch.assert_not_called()

    def test_compose_ffmpeg_explicit(self, tmp_path):
        out = tmp_path / "renders" / "final_chapter.mp4"
        clip = tmp_path / "sec.mp4"
        _touch(clip)

        def stitch(clips, dest):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"ffmpeg")

        report = compose_final_chapter(
            tmp_path,
            out,
            section_mp4s=[clip],
            engine="ffmpeg",
            stitch_fn=stitch,
        )
        assert report["compose_engine"] == "ffmpeg_pillow"
        assert out.read_bytes() == b"ffmpeg"

    def test_auto_falls_back_when_remotion_fails(self, tmp_path):
        _seed_section(tmp_path, "sec-a", body_dur=1.0, visual_types=["DIAGRAM"])
        out = tmp_path / "renders" / "final_chapter.mp4"
        clip = tmp_path / "sec.mp4"
        _touch(clip)

        def boom(_payload):
            return SimpleNamespace(success=False, error="npx failed", data=None)

        def stitch(clips, dest):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"fallback")

        report = compose_final_chapter(
            tmp_path,
            out,
            section_mp4s=[clip],
            engine="auto",
            stitch_fn=stitch,
            remotion_render=boom,
        )
        assert report["fallback_used"] is True
        assert report["compose_engine"] == "ffmpeg_pillow"
        assert out.read_bytes() == b"fallback"

    def test_write_chapter_props(self, tmp_path):
        _seed_section(tmp_path, "sec-a", body_dur=1.5, visual_types=["TABLE"])
        path = write_chapter_props(tmp_path)
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["shots"]
        assert data["fps"] == 30


class TestMediaStagingKeys:
    def test_stages_audio_src(self, tmp_path):
        public = tmp_path / "public"
        wav = tmp_path / "shot.wav"
        _touch(wav)
        props = {
            "shots": [
                {
                    "id": "s1",
                    "audioSrc": str(wav),
                    "media": {"kind": "image", "src": str(wav)},
                }
            ],
            "narrationAudioSrc": str(wav),
        }
        count = VideoCompose._stage_remotion_media(props, public)
        assert count >= 1
        assert not Path(props["shots"][0]["audioSrc"]).is_absolute()
        assert props["narrationAudioSrc"]  # rewritten to staged name


class TestStep51Stabilization:
    def test_transition_duration_content_derived(self):
        assert transition_duration_seconds("none", 5.0) == 0.0
        t = transition_duration_seconds("fade", 2.0)
        assert 0.12 <= t <= 0.35
        assert t == transition_duration_seconds("fade", 2.0)

    def test_props_include_transition_durations(self, tmp_path):
        _seed_section(
            tmp_path,
            "sec-a",
            body_dur=3.0,
            visual_types=["STORY_ANIMATION", "EDUCATIONAL_TEXT"],
        )
        props = build_educational_chapter_props(tmp_path)
        assert props["useTransitionSeries"] is True
        assert props["shots"][0]["transitionDurationSeconds"] == 0.0
        assert props["shots"][1]["transitionDurationSeconds"] > 0
        assert props["alignment"]["ok"] is True

    def test_tsx_uses_transition_series(self):
        src = COMPOSER_TSX.read_text(encoding="utf-8")
        assert "TransitionSeries" in src
        assert "@remotion/transitions" in src
        assert "VisualTransitionTrack" in src
        # Audio must stay absolute (not inside TransitionSeries sequences)
        assert 'key={`audio-${shot.id}`}' in src or 'key={`audio-' in src

    def test_cc_files_from_props_not_section_burn(self, tmp_path):
        _seed_section(tmp_path, "sec-a", body_dur=2.0, title_mode="spoken", title_dur=0.5)
        # Ensure we do not read section burned intermediates
        burned = tmp_path / "sections" / "sec-a" / "renders" / "section_burned.mp4"
        assert not burned.exists()
        props = build_educational_chapter_props(tmp_path)
        meta = write_chapter_caption_files(tmp_path, props)
        assert meta["source"] == "remotion_chapter_props"
        assert meta["cue_count"] >= 1
        srt = Path(meta["srt"])
        text = srt.read_text(encoding="utf-8")
        assert "-->" in text
        cues = captions_ms_to_cues(props["captions"])
        assert cues[0]["channel"] == "closed_caption"
        assert cues[0]["start"] >= 0

    def test_alignment_detects_gap(self):
        props = {
            "fps": 30,
            "total_duration_seconds": 3.0,
            "shots": [
                {
                    "id": "a",
                    "startSeconds": 0.0,
                    "durationSeconds": 1.0,
                    "audioSrc": "x.wav",
                    "transitionDurationSeconds": 0,
                },
                {
                    "id": "b",
                    "startSeconds": 2.0,  # gap
                    "durationSeconds": 1.0,
                    "audioSrc": "y.wav",
                    "transitionDurationSeconds": 0.2,
                },
            ],
            "captions": [{"word": "hi", "startMs": 0, "endMs": 200}],
            "caption_channel": "closed_caption",
            "educational_text_channel": "overlay_separate",
        }
        # After verify on non-contiguous starts — warnings; total mismatch → errors
        result = verify_chapter_alignment(props)
        assert result["ok"] is False or result["warnings"]

    def test_remotion_compose_skips_section_mp4_dependency(
        self, tmp_path, monkeypatch
    ):
        _seed_section(tmp_path, "sec-a", body_dur=1.5)
        out = tmp_path / "renders" / "final_chapter.mp4"
        monkeypatch.setattr(
            "lib.educational_chapter.remotion_compose.attach_remotion_soft_subs",
            lambda video, srt: {
                "mode": "remotion_burned_plus_soft",
                "soft": True,
                "srt": str(srt),
            },
        )

        def fake_render(payload):
            Path(payload["output_path"]).write_bytes(b"one-shot")
            return SimpleNamespace(success=True, data={}, error=None)

        report = compose_final_chapter(
            tmp_path,
            out,
            section_mp4s=None,  # Remotion must not need section encodes
            engine="remotion",
            stitch_fn=None,
            remotion_render=fake_render,
        )
        assert report["compose_engine"] == "remotion"
        assert report["caption_delivery"]["owner"] == "remotion"
        assert report["caption_delivery"]["burned"] == "CaptionOverlay"
        assert out.read_bytes() == b"one-shot"

    def test_strict_remotion_raises_no_silent_ffmpeg_fallback(self, tmp_path):
        _seed_section(tmp_path, "sec-a", body_dur=1.0, visual_types=["QUIZ"])
        out = tmp_path / "renders" / "final_chapter.mp4"

        def boom(_payload):
            return SimpleNamespace(success=False, error="chromium missing", data=None)

        with pytest.raises(RuntimeError, match="chromium|Remotion|failed"):
            compose_final_chapter(
                tmp_path,
                out,
                section_mp4s=[tmp_path / "x.mp4"],
                engine="remotion",
                stitch_fn=lambda c, d: d.write_bytes(b"nope"),
                remotion_render=boom,
            )
