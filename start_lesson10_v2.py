#!/usr/bin/env python3
"""Generate Lesson 10 V2 with fresh unique assets."""
from pathlib import Path
from lib.educational_chapter.chapter_runner import run_chapter

if __name__ == "__main__":
    print("\n" + "="*80)
    print("🎬 LESSON 10 V2 - FRESH GENERATION")
    print("="*80)
    print("✨ Unique images and videos for story sections")
    print("✨ Text-based animations for educational sections")
    print("✨ Full Backlot tracking enabled")
    print("="*80 + "\n")
    
    result = run_chapter(
        textbook_lesson_path=Path("projects/lesson10_v2/artifacts/textbook_lesson.json"),
        teaching_plan_path=Path("projects/lesson10_v2/artifacts/teaching_plan.json"),
        project_dir=Path("projects/lesson10_v2"),
        generation_mode="LIVE",
        resume=False,
    )
    
    print("\n" + "="*80)
    print("🎉 GENERATION COMPLETE")
    print("="*80)
    print(f"Success: {result['success']}")
    print(f"Final video: {result.get('final_chapter_mp4', 'N/A')}")
    print(f"Sections: {len(result.get('sections', []))}")
    print("="*80 + "\n")
