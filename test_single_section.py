#!/usr/bin/env python3
"""Test rendering a single section to diagnose issues."""
import json
import logging
from pathlib import Path
from lib.educational_chapter.section_render import render_section
from lib.educational_chapter.scripts import build_section_package
from lib.educational_chapter.characters import build_lesson_cast

logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')

# Load textbook and plan
textbook = json.loads(Path("projects/lesson10_live/artifacts/textbook_lesson.json").read_text(encoding="utf-8"))
plan = json.loads(Path("projects/lesson10_live/artifacts/teaching_plan.json").read_text(encoding="utf-8"))

# Get first section
first_section = plan["sections"][0]
print(f"\n{'='*80}")
print(f"Testing Section: {first_section['id']}")
print(f"Title: {first_section.get('title', 'N/A')}")
print(f"{'='*80}\n")

# Build character cast
cast = build_lesson_cast(textbook)
print(f"Characters: {len(cast['characters'])}")
print(f"Locations: {len(cast['locations'])}\n")

# Build section package
package = build_section_package(
    section=first_section,
    textbook=textbook,
    cast=cast,
    generation_config={
        "image_model": "qwen",
        "video_model": "wan2.2",
        "video_operation": "image_to_video",
        "prefer_i2i_continuity": True,
        "i2i_strength": 0.45,
    }
)

print(f"Package built: {len(package['shots'])} shots")
print(f"Estimated duration: {package.get('estimated_duration_sec', 0)}s\n")

# Render section
project_dir = Path("projects/lesson10_live")
section_dir = project_dir / "sections" / first_section["id"]
section_dir.mkdir(parents=True, exist_ok=True)

print("Starting render...")
result = render_section(
    package=package,
    section_dir=section_dir,
    generation_mode="LIVE",
)

print(f"\n{'='*80}")
print(f"RENDER COMPLETE")
print(f"{'='*80}")
print(f"Success: {result.get('success', False)}")
print(f"Output: {result.get('section_mp4', 'N/A')}")
print(f"Shots rendered: {result.get('shots_rendered', 0)}")
if result.get('errors'):
    print(f"Errors: {result['errors']}")
print(f"{'='*80}")
