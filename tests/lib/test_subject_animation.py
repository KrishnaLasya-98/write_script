"""Step 6: subject-aware educational animation + learner-text policy."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from lib.educational_chapter.edu_overlays import infer_overlay_spec
from lib.educational_chapter.remotion_compose import build_educational_chapter_props
from lib.educational_chapter.subject_animation import (
    DOMAIN_GK,
    DOMAIN_GRAMMAR,
    DOMAIN_MATH,
    DOMAIN_SCIENCE,
    DOMAIN_SOCIAL,
    DOMAIN_STORY,
    DOMAIN_VOCAB,
    LEARNER_TEXT_POLICY,
    LEARNER_TEXT_RENDERER,
    assert_no_generative_learner_text,
    build_shot_animation_plan,
    classify_domain,
)


def test_learner_text_policy_constant():
    assert "deterministic" in LEARNER_TEXT_POLICY.lower() or "Remotion" in LEARNER_TEXT_POLICY
    assert "never" in LEARNER_TEXT_POLICY.lower()
    assert LEARNER_TEXT_RENDERER == "remotion_deterministic"


def test_assert_rejects_generative_text_flag():
    with pytest.raises(ValueError, match="never be trusted"):
        assert_no_generative_learner_text({"generativeMediaRendersText": True})


def test_classify_domains_subject_aware():
    assert classify_domain(subject="English", section_title="Story — Opening", visual_type="STORY_ANIMATION") == DOMAIN_STORY
    assert classify_domain(subject="English", section_title="Vocabulary", visual_type="EDUCATIONAL_TEXT") == DOMAIN_VOCAB
    assert classify_domain(subject="English", section_title="Grammar", visual_type="TABLE") == DOMAIN_GRAMMAR
    assert classify_domain(subject="Mathematics", section_title="Fractions", visual_type="MOTION_GRAPHIC") == DOMAIN_MATH
    assert classify_domain(subject="EVS", section_title="Water cycle process", visual_type="DIAGRAM") == DOMAIN_SCIENCE
    assert classify_domain(subject="Social Science", section_title="Timeline of freedom", visual_type="EDUCATIONAL_TEXT") == DOMAIN_SOCIAL
    assert classify_domain(subject="GK", section_title="MCQ practice", visual_type="QUIZ") == DOMAIN_GK


def test_story_motion_plan_and_events():
    plan = build_shot_animation_plan(
        subject="English",
        section_title="Story — Part 1",
        shot={
            "shot_id": "S1",
            "visual_type": "STORY_ANIMATION",
            "characters": ["CHAR_RAVI"],
            "location": "LOC_SCHOOL",
            "generation": {"animation_intent": "parallax_push_in"},
        },
        overlay=None,
        narration="Ravi found a loose tile under the school.",
        words=[
            {"word": "Ravi", "start": 0.0, "end": 0.3, "shot_id": "S1"},
            {"word": "found", "start": 0.35, "end": 0.6, "shot_id": "S1"},
            {"word": "tile", "start": 0.9, "end": 1.2, "shot_id": "S1"},
        ],
        shot_start=0.0,
        duration=2.0,
        beat_index=0,
    )
    assert plan["domain"] == DOMAIN_STORY
    assert plan["mode"] == "story_motion"
    assert plan["learnerTextRenderer"] == LEARNER_TEXT_RENDERER
    assert plan["generativeMediaRendersText"] is False
    assert plan["continuity"]["characters"] == ["CHAR_RAVI"]
    types = {e["type"] for e in plan["events"]}
    assert "reveal_overlay" in types
    assert plan["cameraMotion"]


def test_grammar_and_vocab_plans():
    vocab = build_shot_animation_plan(
        subject="English",
        section_title="Vocabulary",
        shot={"shot_id": "V1", "visual_type": "EDUCATIONAL_TEXT"},
        overlay={"kind": "vocabulary", "word": "TUNNEL", "definition": "a passage under ground"},
        narration="tunnel : a passage under ground",
        words=[{"word": "tunnel", "start": 0.1, "end": 0.4, "shot_id": "V1"}],
        shot_start=0.0,
        duration=3.0,
        beat_index=0,
    )
    assert vocab["mode"] == "vocab_reveal"
    assert vocab["overlay"]["kind"] == "vocab_reveal"
    assert vocab["overlay"]["pronunciation"]
    assert any(e["type"] == "diagram_step" for e in vocab["events"])

    grammar = build_shot_animation_plan(
        subject="English",
        section_title="Grammar",
        shot={"shot_id": "G1", "visual_type": "TABLE"},
        overlay={"kind": "grammar"},
        narration="tall + er = taller than",
        words=[],
        shot_start=0.0,
        duration=2.5,
        beat_index=1,
    )
    assert grammar["mode"] == "grammar_build"
    assert grammar["overlay"]["tokens"]
    assert any(e["type"] == "sentence_transform" for e in grammar["events"])


def test_math_science_social_gk_flows():
    math = build_shot_animation_plan(
        subject="Mathematics",
        section_title="Fractions",
        shot={"shot_id": "M1", "visual_type": "MOTION_GRAPHIC"},
        overlay=None,
        narration="1/2 + 1/4 = 3/4. First add the parts.",
        words=[],
        shot_start=0.0,
        duration=4.0,
        beat_index=0,
    )
    assert math["mode"] == "math_steps"
    assert math["overlay"]["visual"] in {"fraction", "equation", "number_line"}
    assert any(e["type"] == "diagram_step" for e in math["events"])

    science = build_shot_animation_plan(
        subject="EVS",
        section_title="Water cycle process",
        shot={"shot_id": "E1", "visual_type": "DIAGRAM"},
        overlay=None,
        narration="Evaporation then condensation then rain.",
        words=[],
        shot_start=0.0,
        duration=3.0,
        beat_index=0,
    )
    assert science["mode"] == "process_diagram"
    assert any(e["type"] == "arrow_show" for e in science["events"])

    social = build_shot_animation_plan(
        subject="Social Science",
        section_title="Timeline of freedom",
        shot={"shot_id": "H1", "visual_type": "EDUCATIONAL_TEXT"},
        overlay=None,
        narration="1857 revolt. 1947 independence.",
        words=[],
        shot_start=0.0,
        duration=3.0,
        beat_index=0,
    )
    assert social["mode"] == "map_timeline"

    gk = build_shot_animation_plan(
        subject="GK",
        section_title="MCQ practice",
        shot={"shot_id": "Q1", "visual_type": "QUIZ"},
        overlay=None,
        narration="Capital of India?\nA) Mumbai\nB) Delhi\nC) Kolkata\nD) Chennai\nAnswer: B",
        words=[],
        shot_start=0.0,
        duration=5.0,
        beat_index=0,
    )
    assert gk["mode"] == "gk_flow"
    assert gk["overlay"]["kind"] == "gk_mcq"
    types = [e["type"] for e in gk["events"]]
    assert "thinking_pause" in types
    assert "answer_reveal" in types


def test_infer_overlay_respects_subject():
    math = infer_overlay_spec(
        section_title="Add fractions",
        visual_type="MOTION_GRAPHIC",
        narration="1/2 + 1/4 = 3/4",
        beat_index=0,
        subject="Mathematics",
    )
    assert math["kind"] == "math_steps"
    gk = infer_overlay_spec(
        section_title="True/False bits",
        visual_type="QUIZ",
        narration="True or false: The sun rises in the east.",
        beat_index=0,
        subject="GK",
    )
    assert str(gk["kind"]).startswith("gk_")


def test_props_include_animation_plan_and_text_policy(tmp_path):
    section = tmp_path / "sections" / "sec-story"
    meta = section / "meta"
    meta.mkdir(parents=True)
    (section / "audio").mkdir(parents=True)
    (section / "assets" / "images").mkdir(parents=True)
    (section / "audio" / "S1.wav").write_bytes(b"\x00" * 32)
    (section / "assets" / "images" / "S1.png").write_bytes(b"\x00" * 32)
    package = {
        "subject": "English",
        "section": {"id": "sec-story", "title": "Story — Opening", "title_card": {"mode": "none"}},
        "narration_beats": [
            {"beat_id": "b1", "narration": "Ravi found a loose tile under the school."}
        ],
        "shot_plan": [
            {
                "shot_id": "S1",
                "narration_beat_id": "b1",
                "visual_type": "STORY_ANIMATION",
                "characters": ["CHAR_RAVI"],
                "location": "LOC_TUNNEL",
                "generation": {"animation_intent": "parallax_push_in"},
            }
        ],
    }
    timeline = {
        "total_duration_seconds": 2.0,
        "shots": [
            {
                "shot_id": "S1",
                "start": 0.0,
                "end": 2.0,
                "duration": 2.0,
                "visual_type": "STORY_ANIMATION",
            }
        ],
        "words": [
            {"word": "Ravi", "start": 0.0, "end": 0.4, "shot_id": "S1"},
            {"word": "tile", "start": 1.0, "end": 1.4, "shot_id": "S1"},
        ],
    }
    (meta / "section_package.json").write_text(json.dumps(package), encoding="utf-8")
    (meta / "timeline.json").write_text(json.dumps(timeline), encoding="utf-8")
    (meta / "compositor_caption_data.json").write_text(
        json.dumps({"words": timeline["words"], "caption_channel": "closed_caption"}),
        encoding="utf-8",
    )
    props = build_educational_chapter_props(tmp_path, title="Lesson 12")
    assert props["learnerTextRenderer"] == LEARNER_TEXT_RENDERER
    assert props["generativeMediaRendersText"] is False
    assert LEARNER_TEXT_POLICY in props["learnerTextPolicy"]
    shot = props["shots"][0]
    assert shot["animationPlan"]["mode"] == "story_motion"
    assert shot["animationPlan"]["remotionCutType"] == "anime_scene"
    assert shot["generativeMediaRendersText"] is False
    assert shot["continuity"]["location"] == "LOC_TUNNEL"


def test_tsx_subject_layer_and_text_rule():
    src = (PROJECT_ROOT / "remotion-composer" / "src" / "EducationalChapter.tsx").read_text(
        encoding="utf-8"
    )
    assert "SubjectEduLayer" in src
    assert "generative" in src.lower() or "learner-facing" in src.lower()
    layer = (
        PROJECT_ROOT / "remotion-composer" / "src" / "components" / "edu" / "SubjectEduLayer.tsx"
    ).read_text(encoding="utf-8")
    assert "VocabReveal" in layer
    assert "GkFlow" in layer
    assert "MathBoard" in layer
    assert "CalloutBox" in layer
    assert "StatCard" in layer
    assert "ProgressBar" in layer
    assert 'from "../CaptionOverlay"' not in layer
    assert "remotionCutType" in (
        PROJECT_ROOT / "lib" / "educational_chapter" / "subject_animation.py"
    ).read_text(encoding="utf-8")
