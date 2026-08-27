#!/usr/bin/env python3
"""Generate Lesson 10 V2 with fresh unique assets (audio-led, Qwen + Wan 2.2)."""
from pathlib import Path
from lib.educational_chapter.chapter_runner import run_chapter

if __name__ == "__main__":
    print("\n" + "=" * 80)
    print("LESSON 10 V2 - FRESH GENERATION (audio-led)")
    print("=" * 80)
    print("Cast: Swami 50-55 (beard, no mustache); Devotee 12-13 (no facial hair)")
    print("Models: Qwen image + Wan 2.2 I2V; Piper TTS first, then visuals per beat")
    print("Shots: short 2-5s beats so video does not freeze under long narration")
    print("=" * 80 + "\n")

    result = run_chapter(
        textbook_lesson_path=Path("projects/lesson10_v2/artifacts/textbook_lesson.json"),
        teaching_plan_path=Path("projects/lesson10_v2/artifacts/teaching_plan.json"),
        project_dir=Path("projects/lesson10_v2"),
        generation_mode="LIVE",
        resume=False,
    )

    print("\n" + "=" * 80)
    print("GENERATION COMPLETE")
    print("=" * 80)
    print(f"Success: {result['success']}")
    print(f"Final video: {result.get('final_chapter_mp4', 'N/A')}")
    print(f"Sections: {len(result.get('sections', []))}")
    print("=" * 80 + "\n")
