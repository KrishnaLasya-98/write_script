"""Prompt adaptation + QA gate + timeout-config regression tests (Step 2).

These tests prove the invariants promised by Step 2:

1. Adapters are actually called for every shot.
2. Base and adapted prompts are BOTH preserved on the shot.
3. Prompt QA reviews BOTH ``image_prompt`` and ``video_prompt``.
4. A rejected prompt blocks BOTH image and video generation calls.
5. Provider/model names stay isolated to the provider layer (nothing under
   ``lib/educational_chapter`` or ``lib/qa`` reaches into
   ``tools/video/modelslab_video`` or ``tools/graphics/modelslab_image``
   for a hard-coded provider name).
6. ModelsLab video timeout config has ONE source of truth
   (``MODELSLAB_VIDEO_DEFAULT_TIMEOUT_SECONDS`` in the tool). The section
   renderer imports it; both agree on the effective ceiling.

No network is used and no paid API is hit. The renderer test drives
``render_section`` with fully mocked tools, so it also proves that a
rejected prompt short-circuits before any tool call.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from lib.capabilities.prompt_adapter import (
    PROMPT_ADAPTERS,
    QwenPromptAdapter,
    Wan22PromptAdapter,
    get_prompt_adapter,
)
from lib.educational_chapter.scripts import build_section_package
from lib.qa.prompt_qa import (
    BAKED_TEXT_TERMS,
    CAMERA_MOTION_CUES,
    PromptQAAgent,
    PromptQAResult,
    SUBJECT_MOTION_CUES,
)


# ─────────────────────────────────────────────────────────────────────────────
# Fixtures
# ─────────────────────────────────────────────────────────────────────────────

MINI_LESSON = {
    "version": "1.0",
    "source": {"grade": "4", "subject": "English", "pdf_path": "x.pdf"},
    "lesson": {"id": "lesson-12", "title": "The Secret Tunnel Under the School"},
    "components": [
        {
            "id": "warm_up",
            "raw_text": (
                "Look at the picture. What do you think is under the school?"
            ),
            "pages": [48],
        },
        {
            "id": "read_and_enjoy",
            "raw_text": (
                "Ravi and his friends never expected an ordinary day would turn "
                "into an adventure. Ravi found a loose tile. Beneath it was a "
                "dark tunnel. Meera and Arjun crawled inside with flashlights.\n\n"
                "The Hidden Room\n"
                "They found a rusty door and a hidden room under the school."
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
    """A real package produced by the production ``build_section_package``."""
    return build_section_package(
        textbook_lesson=MINI_LESSON,
        teaching_section=MINI_SECTION,
    )


@pytest.fixture
def qa_agent():
    return PromptQAAgent()


# ═════════════════════════════════════════════════════════════════════════════
# 1. Adapters are actually called (and both base + adapted prompts survive)
# ═════════════════════════════════════════════════════════════════════════════


class TestAdaptersInvoked:
    def test_every_shot_gets_adapted_prompts(self, section_package):
        assert section_package["shot_plan"], "package produced no shots"
        for shot in section_package["shot_plan"]:
            assert "image_prompt" in shot
            assert "video_prompt" in shot
            assert "image_prompt_base" in shot
            assert "video_prompt_base" in shot

    def test_adapter_metadata_recorded_per_shot(self, section_package):
        for shot in section_package["shot_plan"]:
            meta = shot.get("prompt_adapters")
            assert isinstance(meta, dict), f"shot {shot['shot_id']} missing adapters"
            assert meta["image"]["model"] == "qwen"
            assert meta["image"]["adapter"] == "QwenPromptAdapter"
            assert meta["video"]["model"] in {"wan2.2", "wan22"}
            assert meta["video"]["adapter"] == "Wan22PromptAdapter"

    def test_qwen_adapter_actually_modifies_image_prompt(self, section_package):
        """Qwen adapter must alter the base image prompt (aspect + quality tokens)."""
        for shot in section_package["shot_plan"]:
            base = shot["image_prompt_base"]
            adapted = shot["image_prompt"]
            assert base and adapted
            # Qwen adds "--ar" aspect flag and a "highly detailed" quality token.
            assert "--ar" in adapted, (
                f"Qwen aspect-ratio flag missing on {shot['shot_id']}: "
                f"{adapted!r}"
            )
            assert "highly detailed" in adapted.lower()
            assert adapted != base

    def test_wan22_adapter_actually_modifies_video_prompt(self, section_package):
        """Wan 2.2 adapter must produce a video prompt distinct from base."""
        differences = 0
        for shot in section_package["shot_plan"]:
            base = shot["video_prompt_base"]
            adapted = shot["video_prompt"]
            assert base and adapted
            if adapted != base:
                differences += 1
        assert differences >= 1, (
            "Wan22 adapter never modified any video prompt across the section"
        )

    def test_qwen_adapter_keeps_character_lock_from_base(self, section_package):
        for shot in section_package["shot_plan"]:
            if not shot.get("characters"):
                continue
            base = shot["image_prompt_base"]
            adapted = shot["image_prompt"]
            assert "Character lock" in base
            assert "Character lock" in adapted
            assert "--ar 16:9" in adapted
            break
        else:
            pytest.skip("no character shots in mini package")

    def test_wan22_front_loads_camera_motion(self, section_package):
        camera_hits = 0
        for shot in section_package["shot_plan"]:
            adapted = shot["video_prompt"].lower()
            if any(cue in adapted for cue in ("camera", "push", "dolly", "orbit", "pan")):
                camera_hits += 1
        assert camera_hits >= 1

    def test_adapter_for_capability_resolves_without_class_imports(self):
        from lib.capabilities import Capability, adapter_for_capability

        img_name, img_adapter = adapter_for_capability(Capability.IMAGE_TEXT_TO_IMAGE)
        vid_name, vid_adapter = adapter_for_capability(Capability.VIDEO_IMAGE_TO_VIDEO)
        assert img_name == "qwen"
        assert vid_name == "wan2.2"
        assert isinstance(img_adapter, QwenPromptAdapter)
        assert isinstance(vid_adapter, Wan22PromptAdapter)

    def test_adapters_use_capability_registry_not_direct_imports(self):
        """The scripts module resolves adapters through adapter_for_capability."""
        src = Path(PROJECT_ROOT / "lib" / "educational_chapter" / "scripts.py").read_text(
            encoding="utf-8"
        )
        assert "adapter_for_capability" in src
        assert "get_prompt_adapter" not in src
        assert "QwenPromptAdapter" not in src
        assert "Wan22PromptAdapter" not in src
        assert 'image_model_name = "qwen"' not in src
        assert 'video_model_name = "wan2.2"' not in src


# ═════════════════════════════════════════════════════════════════════════════
# 2. Prompt QA reviews BOTH prompts
# ═════════════════════════════════════════════════════════════════════════════


class TestQAReviewsBothPrompts:
    def test_findings_can_target_video_prompt(self, qa_agent):
        """A video-only issue must produce a finding tagged prompt=video."""
        shot = {
            "shot_id": "shot_test",
            "characters": ["CHAR_HOST"],
            "camera": {"intent": "static staging"},
            "animation_intent": "camera_only",
            "generation": {"video_operation": "text_to_video"},
        }
        # Adapter output: image OK, video has NO motion cue at all.
        result = qa_agent.review_shot_prompt(
            shot_spec=shot,
            adapted_prompt={
                "image_prompt": (
                    "medium shot classroom staging, Grade 4 educational, warm "
                    "natural lighting --ar 16:9, highly detailed, "
                    "professional quality"
                ),
                "video_prompt": "quiet room, everything perfectly still",
            },
            source_grounding={
                "lesson_text": "classroom", "section_source_text": "",
                "character_ids": ["CHAR_HOST"], "location_ids": [],
            },
        )
        kinds = {f.get("prompt") for f in result.findings}
        assert "video" in kinds, "no video-prompt finding was produced"
        # Categorised as wan22 motion issue on the video prompt.
        assert any(
            f["prompt"] == "video" and "motion" in f["category"]
            for f in result.findings
        )

    def test_findings_can_target_image_prompt(self, qa_agent):
        """Baked-text detection triggers on image prompt only."""
        shot = {"shot_id": "shot_baked", "characters": [], "camera": {}}
        result = qa_agent.review_shot_prompt(
            shot_spec=shot,
            adapted_prompt={
                "image_prompt": (
                    "a school classroom with a sign that says HELLO WORLD in "
                    "big letters"
                ),
                "video_prompt": "camera slowly pushing forward through classroom",
            },
        )
        image_findings = [f for f in result.findings if f["prompt"] == "image"]
        assert image_findings, "no image-prompt finding for baked text"
        assert any(f["category"] == "baked_text_forbidden" for f in image_findings)

    def test_qa_result_reports_confidence_and_findings(self, qa_agent):
        result = qa_agent.review_shot_prompt(
            shot_spec={"shot_id": "s1", "characters": []},
            adapted_prompt={
                "image_prompt": "a calm scene",
                "video_prompt": "camera pans left slowly",
            },
        )
        assert isinstance(result, PromptQAResult)
        assert 0.0 <= result.confidence <= 1.0
        # 'approved' or 'requires_revision' both accepted for clean prompts
        assert result.status in {"approved", "requires_revision", "rejected"}


# ═════════════════════════════════════════════════════════════════════════════
# 3. Wan 2.2 & Qwen specific checks
# ═════════════════════════════════════════════════════════════════════════════


class TestWan22Checks:
    def test_motion_cue_required(self, qa_agent):
        result = qa_agent.review_shot_prompt(
            shot_spec={"shot_id": "s1", "characters": []},
            adapted_prompt={"video_prompt": "a peaceful still image"},
        )
        assert result.status == "rejected"
        assert any(
            f["category"] in {"wan22_no_motion", "wan22_missing_motion_cue"}
            for f in result.findings
        )

    def test_camera_cue_satisfies_motion_check(self, qa_agent):
        for cue in ("camera slowly pushing forward", "camera panning left"):
            result = qa_agent.review_shot_prompt(
                shot_spec={"shot_id": "s1", "characters": []},
                adapted_prompt={"video_prompt": cue},
            )
            assert not any(
                f["category"].startswith("wan22_no_motion")
                for f in result.findings
            ), f"camera cue {cue!r} should satisfy motion check"

    def test_subject_cue_satisfies_motion_check(self, qa_agent):
        for cue in ("boy walking down the hall", "friends jumping over a rope"):
            result = qa_agent.review_shot_prompt(
                shot_spec={"shot_id": "s1", "characters": []},
                adapted_prompt={"video_prompt": cue},
            )
            assert not any(
                f["category"].startswith("wan22_no_motion")
                for f in result.findings
            ), f"subject cue {cue!r} should satisfy motion check"

    def test_baked_text_terms_rejected_in_video(self, qa_agent):
        result = qa_agent.review_shot_prompt(
            shot_spec={"shot_id": "s1", "characters": []},
            adapted_prompt={
                "video_prompt": (
                    "camera pans right, text saying WELCOME appears"
                )
            },
        )
        assert result.status == "rejected"
        assert any(
            f["category"] == "baked_text_forbidden" and f["prompt"] == "video"
            for f in result.findings
        )

    def test_prompt_length_hard_limit_warns(self, qa_agent):
        long_prompt = "camera slowly pushes forward, " + ("motion word " * 100)
        result = qa_agent.review_shot_prompt(
            shot_spec={"shot_id": "s1", "characters": []},
            adapted_prompt={"video_prompt": long_prompt},
        )
        assert any(
            f["category"] == "prompt_too_long" and f["prompt"] == "video"
            for f in result.findings
        )


class TestQwenChecks:
    def test_negated_speech_bubble_is_not_baked_text(self, qa_agent):
        result = qa_agent.review_shot_prompt(
            shot_spec={"shot_id": "s1", "characters": []},
            adapted_prompt={
                "image_prompt": (
                    "classroom scene, no speech bubbles, no captions, "
                    "silent picture only"
                ),
                "video_prompt": "camera slowly pushing forward",
            },
        )
        assert not any(f["category"] == "baked_text_forbidden" for f in result.findings)
        for phrase in (
            "a sign that says HELLO",
            "a poster with the words STOP written on it",
            "a chalkboard spelling out MATH",
        ):
            result = qa_agent.review_shot_prompt(
                shot_spec={"shot_id": "s1", "characters": []},
                adapted_prompt={
                    "image_prompt": f"classroom scene, {phrase}",
                    "video_prompt": "camera pushes forward",
                },
            )
            assert result.status == "rejected", f"phrase {phrase!r} not rejected"
            assert any(
                f["category"] == "baked_text_forbidden" and f["prompt"] == "image"
                for f in result.findings
            )

    def test_character_identity_warning_when_missing(self, qa_agent):
        result = qa_agent.review_shot_prompt(
            shot_spec={"shot_id": "s1", "characters": ["CHAR_RAVI"]},
            adapted_prompt={
                "image_prompt": (
                    "a bright classroom with warm lighting, wide shot "
                    "--ar 16:9, highly detailed, professional quality"
                ),
                "video_prompt": "camera slowly pushes forward",
            },
            source_grounding={
                "lesson_text": "Ravi found a tunnel", "section_source_text": "",
                "character_ids": ["CHAR_RAVI"], "location_ids": [],
            },
        )
        assert any(
            f["category"] == "identity_not_referenced" and f["prompt"] == "image"
            for f in result.findings
        )

    def test_unknown_character_id_is_critical(self, qa_agent):
        result = qa_agent.review_shot_prompt(
            shot_spec={"shot_id": "s1", "characters": ["CHAR_GHOST"]},
            adapted_prompt={
                "image_prompt": "classroom",
                "video_prompt": "camera pushes forward",
            },
            source_grounding={
                "lesson_text": "kids", "section_source_text": "",
                "character_ids": ["CHAR_RAVI", "CHAR_MEERA"],
                "location_ids": [],
            },
        )
        assert result.status == "rejected"
        assert any(f["category"] == "character_hallucination" for f in result.findings)


# ═════════════════════════════════════════════════════════════════════════════
# 4. Source grounding really uses lesson text (not just heuristics)
# ═════════════════════════════════════════════════════════════════════════════


class TestSourceGrounding:
    def test_names_absent_from_lesson_flagged(self, qa_agent):
        result = qa_agent.review_shot_prompt(
            shot_spec={"shot_id": "s1", "characters": []},
            adapted_prompt={
                "image_prompt": (
                    "portrait of Zorlan the Warlord standing next to Grexnor, "
                    "epic fantasy scene"
                ),
                "video_prompt": "camera pushes forward",
            },
            source_grounding={
                "lesson_text": "Ravi found a tunnel. Meera helped him.",
                "section_source_text": "Meera and Arjun crawled inside.",
                "character_ids": ["CHAR_RAVI", "CHAR_MEERA"],
                "location_ids": [],
            },
        )
        assert any(
            f["category"] == "potential_hallucination" for f in result.findings
        )

    def test_names_in_lesson_pass(self, qa_agent):
        result = qa_agent.review_shot_prompt(
            shot_spec={"shot_id": "s1", "characters": ["CHAR_RAVI"]},
            adapted_prompt={
                "image_prompt": (
                    "wide shot of Ravi in the classroom under warm afternoon "
                    "light --ar 16:9, highly detailed"
                ),
                "video_prompt": (
                    "camera slowly pushes forward as Ravi walks toward the door"
                ),
            },
            source_grounding={
                "lesson_text": "Ravi and his friends. Meera helped Ravi.",
                "section_source_text": "Ravi found a loose tile.",
                "character_ids": ["CHAR_RAVI"], "location_ids": [],
            },
        )
        assert not any(
            f["category"] == "potential_hallucination" for f in result.findings
        )

    def test_no_grounding_disables_check(self, qa_agent):
        """When grounding is unavailable the check must not fabricate warnings."""
        result = qa_agent.review_shot_prompt(
            shot_spec={"shot_id": "s1", "characters": []},
            adapted_prompt={
                "image_prompt": "Some Name Not In Any Lesson doing something",
                "video_prompt": "camera pushes forward",
            },
            source_grounding={
                "lesson_text": "", "section_source_text": "",
                "character_ids": [], "location_ids": [],
            },
        )
        assert not any(
            f["category"] == "potential_hallucination" for f in result.findings
        )


# ═════════════════════════════════════════════════════════════════════════════
# 5. Package carries source grounding
# ═════════════════════════════════════════════════════════════════════════════


class TestPackageGrounding:
    def test_source_grounding_present(self, section_package):
        g = section_package.get("source_grounding")
        assert isinstance(g, dict)
        assert g.get("lesson_title") == "The Secret Tunnel Under the School"
        assert "loose tile" in g["lesson_text"] or "Ravi" in g["lesson_text"]
        assert isinstance(g.get("character_ids"), list)
        assert isinstance(g.get("location_ids"), list)

    def test_source_grounding_size_capped(self, section_package):
        g = section_package["source_grounding"]
        assert len(g["lesson_text"]) <= 2000
        assert len(g["section_source_text"]) <= 2000

    def test_production_adapted_prompts_are_not_rejected(self, section_package, qa_agent):
        """Adapters must not produce prompts that the QA gate would block."""
        rejected = []
        for shot in section_package["shot_plan"]:
            result = qa_agent.review_shot_prompt(
                shot_spec=shot,
                adapted_prompt={
                    "image_prompt": shot["image_prompt"],
                    "video_prompt": shot["video_prompt"],
                },
                source_grounding=section_package.get("source_grounding"),
            )
            if result.status == "rejected":
                rejected.append((shot["shot_id"], result.critical_messages()))
        assert not rejected, f"production adapters produced rejected prompts: {rejected}"


# ═════════════════════════════════════════════════════════════════════════════
# 6. Model-agnostic isolation
# ═════════════════════════════════════════════════════════════════════════════


class TestProviderIsolation:
    """Non-provider layers must not hard-code specific model tool names."""

    def test_prompt_qa_has_no_provider_imports(self):
        src = Path(PROJECT_ROOT / "lib" / "qa" / "prompt_qa.py").read_text(
            encoding="utf-8"
        )
        for banned in (
            "from tools.video.modelslab_video",
            "from tools.graphics.modelslab_image",
            "import modelslab_video",
            "import modelslab_image",
        ):
            assert banned not in src, f"{banned!r} leaked into prompt_qa.py"

    def test_scripts_has_no_provider_class_imports(self):
        src = Path(
            PROJECT_ROOT / "lib" / "educational_chapter" / "scripts.py"
        ).read_text(encoding="utf-8")
        # scripts uses adapter *registry*, not adapter *classes*, and never
        # touches provider tool modules directly.
        for banned in (
            "from tools.video.modelslab_video",
            "from tools.graphics.modelslab_image",
            "QwenPromptAdapter",
            "Wan22PromptAdapter",
            "LTXPromptAdapter",
            "FluxPromptAdapter",
        ):
            assert banned not in src, f"{banned!r} leaked into scripts.py"

    def test_registry_returns_correct_adapters_by_name(self):
        assert isinstance(get_prompt_adapter("qwen"), QwenPromptAdapter)
        assert isinstance(get_prompt_adapter("wan2.2"), Wan22PromptAdapter)
        # Unknown provider falls back to passthrough (no explosion).
        adapter = get_prompt_adapter("this-model-does-not-exist-anywhere")
        # Passthrough returns the base prompt unchanged.
        assert adapter.adapt_image_prompt({}, "hello", {}) == "hello"


# ═════════════════════════════════════════════════════════════════════════════
# 7. Rejected prompts never call the generation API
# ═════════════════════════════════════════════════════════════════════════════


class TestQAGatesGeneration:
    """render_section must not hit image/video tools when QA rejects a prompt.

    We drive the LIVE branch of ``render_section`` with fully mocked tools
    and a package containing one shot whose image prompt bakes text
    (rejectable by Qwen check). No provider tool ``.execute`` may be
    called on that shot.
    """

    def test_rejected_shot_blocks_both_image_and_video_execute(
        self, tmp_path: Path, section_package
    ):
        # Pick the first shot and poison the image prompt with a baked-text
        # phrase so QA will reject it.
        pkg = section_package
        shot = pkg["shot_plan"][0]
        shot["image_prompt"] = (
            "a school scene with a sign that says HELLO WORLD in big letters"
        )
        # Keep video prompt clean so we know rejection came from image side.
        shot["video_prompt"] = "camera slowly pushes forward"
        # Trim to just this shot so the test is fast and deterministic.
        pkg["shot_plan"] = [shot]
        pkg["narration_beats"] = [
            b for b in pkg["narration_beats"]
            if b["beat_id"] == shot["narration_beat_id"]
        ]

        # Mock the provider tools and TTS. Any .execute call is a violation.
        fake_img = MagicMock(name="ModelsLabImage")
        fake_img.get_status.return_value.value = "available"
        fake_img.execute.side_effect = AssertionError(
            "image tool must NOT be called when prompt QA rejects the shot"
        )
        fake_vid = MagicMock(name="ModelsLabVideo")
        fake_vid.get_status.return_value.value = "available"
        fake_vid.execute.side_effect = AssertionError(
            "video tool must NOT be called when prompt QA rejects the shot"
        )

        # local_tts_available -> True; _synth_narration_wav -> writes a
        # placeholder WAV big enough to clear the renderer's ``> 1000`` byte
        # size check. Real audio content is irrelevant — the test never
        # reaches the ffmpeg/muxing stage; QA gates the shot first.
        def _write_wav(text, out_path, *, duration_fallback, section_title=""):
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(b"RIFF" + b"\x00" * 8000)
            return {"status": "fixture_tone", "duration": duration_fallback}

        with (
            patch(
                "lib.educational_chapter.section_render.local_tts_available",
                return_value=True,
            ),
            patch(
                "lib.educational_chapter.section_render._synth_narration_wav",
                side_effect=_write_wav,
            ),
            patch(
                "lib.educational_chapter.section_render._ffprobe_duration",
                return_value=1.5,
            ),
            patch(
                "lib.educational_chapter.section_render._ensure_character_sheets",
                return_value={},
            ),
            patch(
                "tools.graphics.modelslab_image.ModelsLabImage",
                return_value=fake_img,
            ),
            patch(
                "tools.video.modelslab_video.ModelsLabVideo",
                return_value=fake_vid,
            ),
        ):
            from lib.educational_chapter.section_render import render_section

            report = render_section(
                package=pkg,
                section_dir=tmp_path / "section",
                generation_mode="LIVE",
                resume=False,
            )

        # Neither the image nor the video tool was executed for this shot.
        # TTS is also skipped because QA now runs before any generation.
        assert not fake_img.execute.called, "image tool was called despite QA rejection"
        assert not fake_vid.execute.called, "video tool was called despite QA rejection"
        # The QA report is on disk.
        qa_file = tmp_path / "section" / "meta" / "prompt_qa" / (
            f"{shot['shot_id']}_qa.json"
        )
        assert qa_file.is_file(), "prompt QA report was not written"
        # The report records rejection.
        assert any(
            "prompt rejected by QA" in b for b in report.get("blockers", [])
        )


# ═════════════════════════════════════════════════════════════════════════════
# 8. Timeout configuration is consistent
# ═════════════════════════════════════════════════════════════════════════════


class TestTimeoutConsistency:
    def test_tool_and_renderer_share_default(self):
        from tools.video.modelslab_video import (
            MODELSLAB_VIDEO_DEFAULT_TIMEOUT_SECONDS as tool_default,
        )
        # section_render imports the SAME constant; verify by re-import.
        from lib.educational_chapter.section_render import (
            MODELSLAB_VIDEO_DEFAULT_TIMEOUT_SECONDS as renderer_default,
        )
        assert tool_default == renderer_default
        assert tool_default > 0

    def test_schema_default_matches_constant(self):
        from tools.video.modelslab_video import (
            MODELSLAB_VIDEO_DEFAULT_TIMEOUT_SECONDS,
            ModelsLabVideo,
        )
        schema_default = ModelsLabVideo.input_schema["properties"][
            "timeout_seconds"
        ]["default"]
        assert schema_default == MODELSLAB_VIDEO_DEFAULT_TIMEOUT_SECONDS

    def test_no_duplicate_hardcoded_timeout_in_renderer(self):
        """The renderer must not re-encode the 180 / 900 magic number.

        It should read the shared constant instead. Grep the file for a
        literal ``MODELSLAB_VIDEO_TIMEOUT`` env-var call (the old duplicate);
        there should be none.
        """
        src = Path(
            PROJECT_ROOT / "lib" / "educational_chapter" / "section_render.py"
        ).read_text(encoding="utf-8")
        # os.environ.get("MODELSLAB_VIDEO_TIMEOUT", ...) is the ex-duplicate.
        pattern = re.compile(
            r"os\.environ\.get\(\s*[\"']MODELSLAB_VIDEO_TIMEOUT[\"']"
        )
        assert not pattern.search(src), (
            "section_render still reads MODELSLAB_VIDEO_TIMEOUT directly; "
            "it must use the shared constant from tools.video.modelslab_video"
        )
