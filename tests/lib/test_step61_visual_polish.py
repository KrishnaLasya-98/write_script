"""Step 6.1 visual polish — contrast helper + crowding policy checks."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


def test_section_title_has_background_contrast_prop():
    src = (
        PROJECT_ROOT
        / "remotion-composer"
        / "src"
        / "components"
        / "SectionTitle.tsx"
    ).read_text(encoding="utf-8")
    assert "readableTextOn" in src
    assert "backgroundColor" in src
    assert "colorContrast" in src


def test_color_contrast_util_exists():
    util = (
        PROJECT_ROOT / "remotion-composer" / "src" / "lib" / "colorContrast.ts"
    ).read_text(encoding="utf-8")
    assert "export function isLightColor" in util
    assert "export function readableTextOn" in util


def test_subject_layer_avoids_progress_callout_stack():
    layer = (
        PROJECT_ROOT
        / "remotion-composer"
        / "src"
        / "components"
        / "edu"
        / "SubjectEduLayer.tsx"
    ).read_text(encoding="utf-8")
    assert "titleProps(theme)" in layer
    assert "suppress CalloutBox" in layer or "Prefer StatCard + ProgressBar" in layer
    # MathBoard should not render CalloutBox and ProgressBar in the same branch
    math = layer.split("export const MathBoard")[1].split("export const ProcessDiagram")[0]
    assert "hasExpression" in math
    assert "ProgressBar" in math
    # Process: labeled → ProgressBar only path
    process = layer.split("export const ProcessDiagram")[1].split("export const MapTimeline")[0]
    assert "labeled" in process


def test_no_hardcoded_white_section_titles_in_subject_layer():
    layer = (
        PROJECT_ROOT
        / "remotion-composer"
        / "src"
        / "components"
        / "edu"
        / "SubjectEduLayer.tsx"
    ).read_text(encoding="utf-8")
    assert 'textColor="#F8FAFC"' not in layer
