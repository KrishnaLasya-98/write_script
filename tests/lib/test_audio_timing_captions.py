"""Step 4: audio-led timing + word-level closed captions.

No paid APIs. STT / subtitle tools are mocked where needed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from lib.educational_slice.quality_gates import run_quality_gates
from lib.educational_slice.timeline import (
    align_script_words_to_timings,
    build_audio_led_timeline,
    timeline_to_subtitle_gen_segments,
    validate_caption_timing,
)


def _mini_package() -> dict:
    return {
        "section": {"id": "sec-1", "title": "Opening", "title_card": {"mode": "none"}},
        "characters": [{"id": "CHAR_RAVI"}],
        "narration_beats": [
            {
                "beat_id": "b1",
                "narration": "Ravi found a loose tile under the school.",
                "estimated_duration_seconds": 99.0,  # must NOT drive timeline
            },
            {
                "beat_id": "b2",
                "narration": "Meera and Arjun crawled inside.",
                "estimated_duration_seconds": 99.0,
            },
        ],
        "shot_plan": [
            {
                "shot_id": "S1",
                "narration_beat_id": "b1",
                "visual_type": "STORY_ANIMATION",
                "characters": ["CHAR_RAVI"],
                "generation": {
                    "animation_intent": "parallax_push_in",
                    "render_backend": "ffmpeg_parallax",
                },
            },
            {
                "shot_id": "S2",
                "narration_beat_id": "b2",
                "visual_type": "STORY_ANIMATION",
                "characters": ["CHAR_RAVI"],
                "generation": {
                    "animation_intent": "parallax_drift",
                    "render_backend": "ffmpeg_parallax",
                },
            },
        ],
        "voice": {"language": "english"},
    }


class TestWordTimingAlignment:
    def test_equal_count_uses_stt_boundaries(self):
        script = "one two three"
        stt = [
            {"word": "won", "start": 0.1, "end": 0.4},
            {"word": "too", "start": 0.45, "end": 0.7},
            {"word": "free", "start": 0.75, "end": 1.2},
        ]
        aligned = align_script_words_to_timings(script, stt, audio_duration=1.2)
        assert [w["word"] for w in aligned] == ["one", "two", "three"]
        assert aligned[0]["start"] == 0.1
        assert aligned[-1]["end"] == 1.2

    def test_mismatched_count_spans_real_stt_window(self):
        script = "one two three four"
        stt = [
            {"word": "a", "start": 0.2, "end": 0.5},
            {"word": "b", "start": 0.6, "end": 1.0},
        ]
        aligned = align_script_words_to_timings(script, stt, audio_duration=1.0)
        assert len(aligned) == 4
        assert aligned[0]["start"] == 0.2
        assert aligned[-1]["end"] == 1.0
        assert aligned[0]["start"] <= aligned[1]["start"] <= aligned[-1]["start"]

    def test_no_stt_uses_measured_audio_duration_not_estimate(self):
        aligned = align_script_words_to_timings(
            "alpha beta", [], audio_duration=4.0
        )
        assert aligned[0]["start"] == 0.0
        assert aligned[-1]["end"] == 4.0


class TestAudioLedTimelineWords:
    def test_timeline_uses_actual_audio_not_estimates(self):
        pkg = _mini_package()
        stt_b1 = [
            {"word": w, "start": i * 0.4, "end": (i + 1) * 0.4}
            for i, w in enumerate("Ravi found a loose tile under the school.".split())
        ]
        # nudge last end to exact duration
        stt_b1[-1]["end"] = 3.2
        stt_b2 = [
            {"word": w, "start": i * 0.35, "end": (i + 1) * 0.35}
            for i, w in enumerate("Meera and Arjun crawled inside.".split())
        ]
        stt_b2[-1]["end"] = 2.1

        timeline = build_audio_led_timeline(
            pkg,
            beat_audio_durations={"b1": 3.2, "b2": 2.1},
            beat_word_timings={"b1": stt_b1, "b2": stt_b2},
        )
        assert timeline["total_duration_seconds"] == pytest.approx(5.3)
        assert timeline["beats"][0]["audio_duration"] == 3.2
        assert timeline["beats"][0]["visual_duration"] == 3.2
        assert timeline["beats"][0]["no_speech_timestretch"] is True
        # Must not use estimated_duration_seconds (99).
        assert timeline["total_duration_seconds"] < 10

    def test_captions_built_from_word_timings_not_line_slice(self):
        pkg = _mini_package()
        words = [
            {"word": w, "start": i * 0.5, "end": (i + 1) * 0.5}
            for i, w in enumerate("Ravi found a loose tile under the school.".split())
        ]
        words[-1]["end"] = 4.0
        timeline = build_audio_led_timeline(
            pkg,
            beat_audio_durations={"b1": 4.0, "b2": 2.0},
            beat_word_timings={"b1": words, "b2": []},
        )
        assert timeline["words"], "section words must be present"
        assert all("start" in w and "end" in w for w in timeline["words"])
        # Captions carry word arrays (not empty estimated slices).
        b1_cues = [c for c in timeline["captions"] if c["beat_id"] == "b1"]
        assert b1_cues
        assert any(c.get("words") for c in b1_cues)
        assert timeline["caption_channel"] == "closed_caption"
        assert timeline["educational_text_channel"] == "overlay_separate"

    def test_subtitle_gen_segments_reuse_real_words(self):
        pkg = _mini_package()
        words = [
            {"word": "Hello", "start": 0.0, "end": 0.4},
            {"word": "world", "start": 0.4, "end": 0.9},
        ]
        # Override narration to match.
        pkg["narration_beats"][0]["narration"] = "Hello world"
        pkg["narration_beats"][1]["narration"] = "Hi"
        timeline = build_audio_led_timeline(
            pkg,
            beat_audio_durations={"b1": 0.9, "b2": 0.5},
            beat_word_timings={
                "b1": words,
                "b2": [{"word": "Hi", "start": 0.0, "end": 0.5}],
            },
        )
        segments = timeline_to_subtitle_gen_segments(timeline)
        assert segments
        assert segments[0]["words"][0]["start"] == 0.0
        # Must not invent equal 0.05 steps when real words exist.
        assert segments[0]["words"][0]["end"] == 0.4

    def test_full_audio_coverage_and_narration_visual_sync(self):
        pkg = _mini_package()
        timeline = build_audio_led_timeline(
            pkg,
            beat_audio_durations={"b1": 3.0, "b2": 2.0},
            beat_word_timings={},
        )
        issues = validate_caption_timing(timeline)
        assert issues["checks"]["full_audio_coverage"] is True
        assert issues["checks"]["narration_visual_sync"] is True
        assert issues["checks"]["word_timing_present"] is True
        assert not any("Narration/visual" in e for e in issues["errors"])


class TestGapOverlapDrift:
    def test_detects_caption_overlap(self):
        timeline = {
            "total_duration_seconds": 4.0,
            "beats": [
                {
                    "beat_id": "b1",
                    "audio_start": 0.0,
                    "audio_end": 4.0,
                    "audio_duration": 4.0,
                    "visual_duration": 4.0,
                    "no_speech_timestretch": True,
                }
            ],
            "captions": [
                {"index": 1, "start": 0.0, "end": 2.5, "text": "a", "beat_id": "b1"},
                {"index": 2, "start": 2.0, "end": 4.0, "text": "b", "beat_id": "b1"},
            ],
            "words": [
                {"word": "a", "start": 0.0, "end": 2.0, "beat_id": "b1"},
                {"word": "b", "start": 2.0, "end": 4.0, "beat_id": "b1"},
            ],
        }
        issues = validate_caption_timing(timeline)
        assert any("overlap" in e.lower() for e in issues["errors"])

    def test_detects_coverage_gap_at_end(self):
        timeline = {
            "total_duration_seconds": 5.0,
            "beats": [
                {
                    "beat_id": "b1",
                    "audio_start": 0.0,
                    "audio_end": 5.0,
                    "audio_duration": 5.0,
                    "visual_duration": 5.0,
                    "no_speech_timestretch": True,
                }
            ],
            "captions": [
                {"index": 1, "start": 0.0, "end": 3.0, "text": "short", "beat_id": "b1"},
            ],
            "words": [
                {"word": "short", "start": 0.0, "end": 3.0, "beat_id": "b1"},
            ],
        }
        issues = validate_caption_timing(timeline)
        assert any("does not cover" in e for e in issues["errors"])

    def test_detects_word_timing_drift(self):
        timeline = {
            "total_duration_seconds": 4.0,
            "beats": [
                {
                    "beat_id": "b1",
                    "audio_start": 0.0,
                    "audio_end": 4.0,
                    "audio_duration": 4.0,
                    "visual_duration": 4.0,
                    "no_speech_timestretch": True,
                }
            ],
            "captions": [
                {"index": 1, "start": 1.5, "end": 2.0, "text": "late", "beat_id": "b1"},
            ],
            "words": [
                {"word": "late", "start": 1.5, "end": 2.0, "beat_id": "b1"},
            ],
        }
        issues = validate_caption_timing(timeline)
        assert any("drift" in e.lower() for e in issues["errors"])

    def test_detects_narration_visual_mismatch(self):
        timeline = {
            "total_duration_seconds": 3.0,
            "beats": [
                {
                    "beat_id": "b1",
                    "audio_start": 0.0,
                    "audio_end": 3.0,
                    "audio_duration": 3.0,
                    "visual_duration": 2.0,  # bad: visuals shorter, would need speech stretch
                    "no_speech_timestretch": True,
                }
            ],
            "captions": [
                {"index": 1, "start": 0.0, "end": 3.0, "text": "ok", "beat_id": "b1"},
            ],
            "words": [
                {"word": "ok", "start": 0.0, "end": 3.0, "beat_id": "b1"},
            ],
        }
        issues = validate_caption_timing(timeline)
        assert any("Narration/visual" in e for e in issues["errors"])


class TestQualityGatesWordTiming:
    def test_gates_pass_on_healthy_timeline(self):
        pkg = _mini_package()
        timeline = build_audio_led_timeline(
            pkg,
            beat_audio_durations={"b1": 3.0, "b2": 2.0},
            beat_word_timings={},
        )
        gates = run_quality_gates(
            package=pkg,
            jobs={"image_jobs": [], "video_jobs": [], "tts_jobs": []},
            timeline=timeline,
            resolution_manifest={
                "project": {
                    "target_width": 1920,
                    "target_height": 1080,
                    "fps": 30,
                },
                "assets": [],
            },
            assets_present={
                "audio:S1": True,
                "video:S1": True,
                "segment:S1": True,
                "audio:S2": True,
                "video:S2": True,
                "segment:S2": True,
            },
            generation_mode="DRY_RUN",
        )
        assert gates["passed"] is True
        assert gates["checks"]["word_timing_present"] is True
        assert gates["checks"]["cc_separate_from_edu_overlay"] is True


class TestSectionRenderWordTimingWire:
    def test_transcribe_helper_uses_cache_and_writes_timeline_words(
        self, tmp_path: Path
    ):
        from lib.educational_chapter.section_render import (
            _load_cached_word_timings,
            _transcribe_beat_words,
        )

        cache = tmp_path / "words.json"
        cache.write_text(
            json.dumps(
                {
                    "word_timestamps": [
                        {"word": "Hello", "start": 0.0, "end": 0.3},
                        {"word": "world", "start": 0.3, "end": 0.7},
                    ]
                }
            ),
            encoding="utf-8",
        )
        words, source = _transcribe_beat_words(
            tmp_path / "missing.wav",
            cache_path=cache,
            resume=True,
        )
        assert source == "cache"
        assert len(words) == 2
        assert _load_cached_word_timings(cache)[0]["word"] == "Hello"

    def test_render_section_passes_word_timings_into_timeline(
        self, tmp_path: Path
    ):
        from lib.educational_chapter.scripts import build_section_package

        lesson = {
            "version": "1.0",
            "source": {"grade": "4", "subject": "English", "pdf_path": "x.pdf"},
            "lesson": {"id": "l1", "title": "Tunnel"},
            "components": [
                {
                    "id": "read_and_enjoy",
                    "raw_text": "Ravi found a loose tile. Meera crawled inside.",
                    "pages": [1],
                }
            ],
        }
        section = {
            "id": "section-02",
            "title": "Story — Part 1: Opening",
            "source_components": ["read_and_enjoy"],
            "content_summary": "Ravi found a loose tile. Meera crawled inside.",
            "visual_strategies": ["STORY_ANIMATION"],
            "source_pages": [1],
            "narrative_beat": "Opening",
        }
        pkg = build_section_package(textbook_lesson=lesson, teaching_section=section)
        # Keep two shots max for speed.
        pkg["shot_plan"] = pkg["shot_plan"][:2]
        keep = {s["narration_beat_id"] for s in pkg["shot_plan"]}
        pkg["narration_beats"] = [
            b for b in pkg["narration_beats"] if b["beat_id"] in keep
        ]

        fake_words = {
            b["beat_id"]: [
                {
                    "word": w,
                    "start": i * 0.25,
                    "end": (i + 1) * 0.25,
                }
                for i, w in enumerate(b["narration"].split())
            ]
            for b in pkg["narration_beats"]
        }
        for bid, wl in fake_words.items():
            if wl:
                wl[-1]["end"] = max(wl[-1]["end"], 1.0)

        def fake_transcribe(audio_path, *, cache_path, language=None, resume=True):
            # Map shot file stem → beat via package
            stem = Path(audio_path).stem
            shot = next(s for s in pkg["shot_plan"] if s["shot_id"] == stem)
            return fake_words[shot["narration_beat_id"]], "transcriber"

        with (
            patch(
                "lib.educational_chapter.section_render.local_tts_available",
                return_value=True,
            ),
            patch(
                "lib.educational_chapter.section_render._transcribe_beat_words",
                side_effect=fake_transcribe,
            ),
            patch(
                "lib.educational_chapter.section_render._ffprobe_duration",
                return_value=1.0,
            ),
        ):
            from lib.educational_chapter.section_render import render_section

            # DRY_RUN still exercises timeline + word wiring without image APIs.
            report = render_section(
                package=pkg,
                section_dir=tmp_path / "section",
                generation_mode="DRY_RUN",
                resume=False,
            )

        timeline_path = tmp_path / "section" / "meta" / "timeline.json"
        assert timeline_path.is_file()
        timeline = json.loads(timeline_path.read_text(encoding="utf-8"))
        assert timeline["words"], "word timings must reach compositor timeline"
        assert timeline["caption_channel"] == "closed_caption"
        assert timeline["educational_text_channel"] == "overlay_separate"
        assert all(b["audio_duration"] == b["visual_duration"] for b in timeline["beats"])
        assert all(b.get("no_speech_timestretch") is True for b in timeline["beats"])

        compositor = json.loads(
            (tmp_path / "section" / "meta" / "compositor_caption_data.json").read_text(
                encoding="utf-8"
            )
        )
        assert compositor["words"]
        assert compositor["caption_channel"] == "closed_caption"
        assert report.get("success") is True or (tmp_path / "section" / "renders").exists()
