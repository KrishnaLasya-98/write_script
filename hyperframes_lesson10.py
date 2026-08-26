#!/usr/bin/env python3
"""
Lesson 10 V2 - HyperFrames Native Architecture

Story sections (1-9): Generate UNIQUE assets, compose with HyperFrames
Educational sections (10-17): Pure HTML/CSS/GSAP text animations with HyperFrames
All composition: HyperFrames (HTML → MP4)
"""
import json
import logging
from pathlib import Path
from tools.video.hyperframes_compose import HyperFramesCompose
from tools.graphics.modelslab_image import modelslab_image
from tools.video.modelslab_video import modelslab_video
from tools.audio.piper_tts import piper_tts

logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
log = logging.getLogger(__name__)

def generate_story_assets(project_dir: Path):
    """Generate UNIQUE images and videos for story sections 1-9."""
    log.info("🎨 Generating story assets (sections 1-9)")
    
    plan_path = project_dir / "artifacts/teaching_plan.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    
    story_sections = [s for s in plan["sections"] if s["id"].startswith("section-0") and int(s["id"].split("-")[1]) <= 9]
    
    generated_assets = {
        "images": [],
        "videos": [],
        "audio": []
    }
    
    for section in story_sections:
        section_id = section["id"]
        section_dir = project_dir / "sections" / section_id
        section_dir.mkdir(parents=True, exist_ok=True)
        
        # Extract narration from content_summary
        narration = section.get("content_summary", "")[:500]  # First 500 chars as narration
        
        log.info(f"  📝 {section_id}: {section['title']}")
        
        # Generate UNIQUE image (Qwen)
        image_prompt = f"Educational illustration for Grade 4 English: {narration[:200]}. Warm, friendly classroom style."
        image_result = modelslab_image(
            prompt=image_prompt,
            model="qwen",
            resolution="1920x1080",
            output_path=str(section_dir / "assets/images/shot_01.png"),
            generation_mode="LIVE"
        )
        
        if image_result["success"]:
            generated_assets["images"].append(str(section_dir / "assets/images/shot_01.png"))
            log.info(f"    ✅ Image generated")
            
            # Generate UNIQUE video from image (Wan 2.2)
            video_result = modelslab_video(
                input_image=image_result["image_url"],
                prompt=f"Gentle camera movement, subtle animation",
                model="wan2.2",
                output_path=str(section_dir / "assets/videos/shot_01.mp4"),
                generation_mode="LIVE"
            )
            
            if video_result["success"]:
                generated_assets["videos"].append(str(section_dir / "assets/videos/shot_01.mp4"))
                log.info(f"    ✅ Video generated")
        
        # Generate audio narration (Piper TTS)
        audio_result = piper_tts(
            text=narration,
            output_path=str(section_dir / "assets/audio/narration.wav"),
            voice="en_US-lessac-medium"
        )
        
        if audio_result["success"]:
            generated_assets["audio"].append(str(section_dir / "assets/audio/narration.wav"))
            log.info(f"    ✅ Audio generated")
    
    return generated_assets

def build_hyperframes_compositions(project_dir: Path, assets: dict):
    """Build HyperFrames HTML compositions for all sections."""
    log.info("🎬 Building HyperFrames compositions")
    
    # Create HyperFrames workspace
    workspace_dir = project_dir / "hyperframes"
    workspace_dir.mkdir(parents=True, exist_ok=True)
    
    # Initialize HyperFrames workspace
    hyperframes = HyperFramesCompose()
    
    # Scaffold workspace
    scaffold_result = hyperframes.execute({
        "operation": "scaffold_workspace",
        "workspace_path": str(workspace_dir),
        "title": "The Glory of Life - Lesson 10",
        "duration_sec": 600,  # ~10 minutes estimated
        "fps": 30,
        "resolution": "1920x1080"
    })
    
    if not scaffold_result.success:
        log.error(f"Failed to scaffold workspace: {scaffold_result.message}")
        return None
    
    log.info("  ✅ HyperFrames workspace scaffolded")
    
    # TODO: Build HTML compositions for each section
    # - Story sections: Use generated images/videos with GSAP animations
    # - Educational sections: Pure text-based GSAP animations
    
    return workspace_dir

def render_final_video(workspace_dir: Path, output_path: Path):
    """Render final video using HyperFrames."""
    log.info("🎥 Rendering final video with HyperFrames")
    
    hyperframes = HyperFramesCompose()
    
    render_result = hyperframes.execute({
        "operation": "render",
        "workspace_path": str(workspace_dir),
        "output_path": str(output_path),
        "quality": "high",
        "fps": 30
    })
    
    if render_result.success:
        log.info(f"  ✅ Video rendered: {output_path}")
        return output_path
    else:
        log.error(f"  ❌ Render failed: {render_result.message}")
        return None

if __name__ == "__main__":
    print("\n" + "="*80)
    print("🎬 LESSON 10 V2 - HYPERFRAMES NATIVE")
    print("="*80)
    print("✨ Story sections: UNIQUE Qwen images → Wan 2.2 videos")
    print("✨ Educational sections: HTML/CSS/GSAP text animations")
    print("✨ Composition: HyperFrames (HTML → MP4)")
    print("="*80 + "\n")
    
    project_dir = Path("projects/lesson10_v2")
    output_video = project_dir / "renders/final_chapter.mp4"
    output_video.parent.mkdir(parents=True, exist_ok=True)
    
    # Phase 1: Generate assets for story sections
    assets = generate_story_assets(project_dir)
    
    # Phase 2: Build HyperFrames compositions
    workspace = build_hyperframes_compositions(project_dir, assets)
    
    # Phase 3: Render final video
    if workspace:
        final_video = render_final_video(workspace, output_video)
        
        if final_video:
            print("\n" + "="*80)
            print("🎉 SUCCESS!")
            print("="*80)
            print(f"📹 Final video: {final_video}")
            print(f"📊 Assets generated:")
            print(f"   - Images: {len(assets['images'])}")
            print(f"   - Videos: {len(assets['videos'])}")
            print(f"   - Audio: {len(assets['audio'])}")
            print("="*80 + "\n")
        else:
            print("\n⚠️  Render failed. Check logs above.")
    else:
        print("\n⚠️  Workspace creation failed. Check logs above.")
