#!/usr/bin/env python3
"""Generate full Lesson 10 video in LIVE mode."""
from pathlib import Path
from lib.educational_chapter.chapter_runner import run_chapter

if __name__ == "__main__":
       result = run_chapter(
           textbook_lesson_path=Path("projects/lesson10_live/artifacts/textbook_lesson.json"),
           teaching_plan_path=Path("projects/lesson10_live/artifacts/teaching_plan.json"),
           project_dir=Path("projects/lesson10_live"),
           generation_mode="LIVE",
           resume=False,  # Force fresh generation with Qwen + Wan 2.2
       )
    
    print("\n" + "=" * 80)
    print("CHAPTER GENERATION COMPLETE")
    print("=" * 80)
    print(f"Success: {result['success']}")
    print(f"Final video: {result['final_chapter_mp4']}")
    print(f"Sections rendered: {len(result['sections'])}")
    print(f"API calls: {result['api_calls']}")
    print(f"Total cost: ${result['cost_usd']:.2f}")
    if result.get("blockers"):
        print(f"Blockers: {result['blockers']}")
    print("=" * 80)
