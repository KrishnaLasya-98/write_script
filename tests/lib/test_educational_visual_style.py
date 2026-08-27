"""Educational visual style bible + prompt clauses (storybook look, no scene copy)."""

from __future__ import annotations

from lib.educational_chapter.characters import (
    IMAGE_STYLE,
    STYLE_REFERENCE_CLAUSE,
    STYLE_SCENE_ANTI_COPY,
    VIDEO_STYLE_CLAUSE,
    build_image_prompt,
    build_video_prompt,
    style_package_meta,
    style_reference_path,
)
from lib.educational_chapter.section_render import _pick_init_image


def test_default_style_reference_is_user_2d_still(monkeypatch):
    monkeypatch.delenv("EDUCATIONAL_STYLE_REFERENCE_IMAGE", raising=False)
    ref = style_reference_path().replace("\\", "/")
    assert ref.endswith("assets/styles/grade4_2d_character_style.png")
    monkeypatch.setenv(
        "EDUCATIONAL_STYLE_REFERENCE_IMAGE",
        "assets/styles/educational_storybook_host.png",
    )
    assert style_reference_path() == ""


def test_style_package_meta_marks_prompt_only_usage():
    meta = style_package_meta()
    assert meta["style_reference_usage"] == "prompt_clause_only_never_init_image"
    assert meta["learner_text_renderer"] == "remotion_deterministic"
    assert "storybook" in meta["image_style"].lower() or "cinematic" in meta["image_style"].lower()
    assert "style-bible" in meta["style_scene_anti_copy"] or "worksheet" in meta["style_scene_anti_copy"]


def test_image_prompt_includes_style_and_anti_copy_not_chart_scene():
    prompt = build_image_prompt(
        visual_type="STORY",
        narration="Ravi and Meera find a tunnel.",
        characters=[
            {
                "id": "CHAR_RAVI",
                "name": "Ravi",
                "canonical_description": "Indian boy age 9 short dark hair teal shirt",
            }
        ],
        location={
            "id": "LOC_TUNNEL",
            "canonical_description": "dim brick tunnel under the school",
        },
        visual_intent="Ravi peeking into a dark tunnel entrance, curious",
        camera={"shot_size": "medium", "angle": "eye_level", "intent": "curiosity"},
    )
    low = prompt.lower()
    assert "storybook" in low or "cinematic" in low
    assert "remotion" in low
    assert "do not copy" in low or "do not recreate" in low or "style-bible" in low
    # Must stage the lesson action, not the style still
    assert "tunnel" in low
    assert "peeking" in low or "curious" in low
    assert "labeled cards" in low or "style still" in low or "style-bible" in low


def test_video_prompt_leads_with_character_action():
    prompt = build_video_prompt(
        visual_type="STORY",
        narration="The boy replied, To serve my country.",
        camera={"movement": "slow_push", "shot_size": "medium", "intent": "talking"},
        emotional_intent="encouraging, clear",
        characters=[{"id": "CHAR_BOY", "name": "Boy"}],
        character_actions=[
            {
                "name": "Boy",
                "action": "talking",
                "gesture": "mouth moving while speaking",
                "expression": "earnest",
            }
        ],
        animation_intent="i2v_character_action",
    )
    low = prompt.lower()
    assert low.startswith("boy: talking")
    assert "camera slowly pushing" not in low.split("priority")[0]
    assert "do not replace character motion" in low
    assert "Preserve exact faces" in prompt


def test_banned_style_stills_never_selected_as_init_image():
    banned = "d:/video_pipeline/write_script/assets/styles/educational_storybook_primary.png"
    picked = _pick_init_image(
        shot={"characters": ["CHAR_RAVI"]},
        cast_urls={"CHAR_RAVI": banned},
        continuity_url=banned,
    )
    assert picked is None

    cast_url = "https://cdn.example/cast/CHAR_RAVI-sheet.jpg"
    picked2 = _pick_init_image(
        shot={"characters": ["CHAR_RAVI"]},
        cast_urls={"CHAR_RAVI": cast_url},
        continuity_url=None,
    )
    assert picked2 == cast_url


def test_image_style_constants_cover_learner_text_policy():
    blob = f"{IMAGE_STYLE}\n{VIDEO_STYLE_CLAUSE}\n{STYLE_REFERENCE_CLAUSE}"
    assert "no text" in IMAGE_STYLE.lower() or "absolutely no text" in IMAGE_STYLE.lower()
    assert "storybook" in VIDEO_STYLE_CLAUSE.lower() or "2d" in VIDEO_STYLE_CLAUSE.lower()
    assert "do not copy" in STYLE_REFERENCE_CLAUSE.lower()
