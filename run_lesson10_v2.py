#!/usr/bin/env python3
"""
Generate Lesson 10 video with v2 architecture:
- Story sections (1-9): Generate UNIQUE images (Qwen) + videos (Wan 2.2)
- Educational sections (10-17): Text-based Remotion animations only
- All sections: Piper TTS narration
- Composition: Remotion/Hyperframes for all sections
"""
from pathlib import Path
import json
import logging
from lib.educational_chapter.chapter_runner import run_chapter

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s'
)

if __name__ == "__main__":
    print("\n" + "="*80)
    print("🎬 LESSON 10 V2 - CLEAN GENERATION")
    print("="*80)
    print("Story sections 1-9: UNIQUE images (Qwen) + videos (Wan 2.2)")
    print("Educational sections 10-17: Remotion text animations")
    print("All sections: Piper TTS narration")
    print("="*80 + "\n")
    
    result = run_chapter(
        textbook_lesson_path=Path("projects/lesson10_v2/artifacts/textbook_lesson.json"),
        teaching_plan_path=Path("projects/lesson10_v2/artifacts/teaching_plan.json"),
        project_dir=Path("projects/lesson10_v2"),
        generation_mode="LIVE",
        resume=False,  # Force fresh generation - NO repetition
        config_override={
            "image_model": "qwen",
            "video_model": "wan2.2",
            "video_operation": "image_to_video",
            "tts_provider": "piper",
            "prefer_i2i_continuity": True,
            "i2i_strength": 0.45,
            "ensure_unique_assets": True,  # Critical: prevent repetition
            "story_sections_only": list(range(1, 10)),  # Only generate visuals for sections 1-9
        }
    )
    
    print("\n" + "="*80)
    print("🎉 CHAPTER GENERATION COMPLETE")
    print("="*80)
    print(f"Success: {result['success']}")
    print(f"Final video: {result['final_chapter_mp4']}")
    print(f"Sections rendered: {len(result['sections'])}")
    print(f"API calls: {result['api_calls']}")
    print(f"Total cost: ${result['cost_usd']:.2f}")
    if result.get("blockers"):
        print(f"⚠️  Blockers: {result['blockers']}")
    if result.get("unique_assets_count"):
        print(f"✅ Unique assets generated: {result['unique_assets_count']}")
    print("="*80 + "\n")
