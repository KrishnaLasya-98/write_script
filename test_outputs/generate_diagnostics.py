"""Generate diagnostic test images and videos for Lesson 10 educational chapter.

This script tests different model combinations to identify issues like face drift,
caption garbage, and motion quality before committing to model choices.
"""

import os
import sys
from pathlib import Path

# Add parent directory to path to import tools
sys.path.insert(0, str(Path(__file__).parent.parent))

from tools.graphics.modelslab_image import ModelsLabImage
from tools.graphics.dashscope_image import DashscopeImage
from tools.video.modelslab_video import ModelsLabVideo
from PIL import Image, ImageDraw, ImageFont

# Test output directory
TEST_DIR = Path(__file__).parent

# Character definitions from lib/educational_chapter/characters.py
IMAGE_STYLE = (
    "children's educational storybook illustration, warm natural lighting, "
    "Indian primary-school setting, soft cinematic color, detailed but age-appropriate, "
    "no text, no letters, no captions"
)

SWAMI_DESCRIPTION = (
    "elderly Indian monk about 70 years old, bald crown with a thin "
    "ring of short white hair on the sides, full neatly trimmed white beard and mustache "
    "(same beard shape every shot), warm crinkled eyes, small red tilak on forehead, "
    "one small gold hoop earring in left ear, bright saffron-orange robe draped over left "
    "shoulder, calm gentle smile, medium-dark brown skin"
)

NO_TEXT_CLAUSE = (
    "Silent picture only: zero text, zero letters, zero numbers, zero captions."
)


def test_1_character_portraits():
    """Test 1: Generate Swami portrait with both Flux 2 Dev and Qwen T2I."""
    print("\n=== TEST 1: Character Portrait (T2I) ===\n")
    
    # Build character portrait prompt
    prompt = f"{IMAGE_STYLE}. Character reference sheet portrait of Swami: {SWAMI_DESCRIPTION}, sitting cross-legged in meditation pose, serene backdrop. {NO_TEXT_CLAUSE}"
    
    print(f"Prompt: {prompt}\n")
    
    # Test A1: Flux 2 Dev
    print("Generating A1: Flux 2 Dev portrait...")
    flux_tool = ModelsLabImage()
    flux_result = flux_tool.execute({
        "prompt": prompt,
        "model": "flux-2-dev",
        "width": 1024,
        "height": 576,
        "output_path": str(TEST_DIR / "swami_flux_t2i.png")
    })
    
    if flux_result.success:
        print(f"✓ Success: {flux_result.data.get('output')}")
        print(f"  Duration: {flux_result.duration_seconds}s")
    else:
        print(f"✗ Failed: {flux_result.error}")
    
    # Test A2: Qwen T2I
    print("\nGenerating A2: Qwen T2I portrait...")
    qwen_tool = DashscopeImage()
    qwen_result = qwen_tool.execute({
        "prompt": prompt,
        "model": "qwen-image-2.0-pro",
        "size": "1024*576",
        "output_path": str(TEST_DIR / "swami_qwen_t2i.png")
    })
    
    if qwen_result.success:
        print(f"✓ Success: {qwen_result.data.get('output')}")
        print(f"  Duration: {qwen_result.duration_seconds}s")
    else:
        print(f"✗ Failed: {qwen_result.error}")
    
    return flux_result.success and flux_result.data.get('output'), qwen_result.success and qwen_result.data.get('output')


def test_2_scene_with_reference(flux_portrait, qwen_portrait):
    """Test 2: Generate scene using better portrait as I2I reference."""
    print("\n=== TEST 2: Scene with Reference (I2I) ===\n")
    
    # Choose better portrait (default to flux if both exist)
    reference_image = flux_portrait if flux_portrait else qwen_portrait
    
    if not reference_image:
        print("✗ Skipping Test 2: No portrait reference available")
        return None, None
    
    print(f"Using reference image: {reference_image}\n")
    
    # Build scene prompt
    scene_prompt = (
        f"{IMAGE_STYLE}. Location: peaceful hermitage by a flowing river, "
        "traditional thatched-roof hut, lush green trees, morning golden light. "
        f"Characters: Swami (~70, white beard, saffron robes) sitting on ground teaching; "
        "young devotee (24, thin mustache, white kurta) sitting respectfully listening. "
        f"Framing: medium shot, eye_level angle. Character lock [CHAR_SWAMI]: "
        f"exact same face, age, beard, clothing as reference sheet — no redesign, no age shift. "
        f"Action: Swami gestures gently while speaking, devotee listens attentively. {NO_TEXT_CLAUSE}"
    )
    
    print(f"Prompt: {scene_prompt}\n")
    
    # Test B1: Flux 2 Dev I2I
    print("Generating B1: Flux 2 Dev I2I...")
    flux_tool = ModelsLabImage()
    flux_result = flux_tool.execute({
        "prompt": scene_prompt,
        "model": "flux-2-dev",
        "init_image": reference_image,
        "strength": 0.45,
        "width": 1024,
        "height": 576,
        "output_path": str(TEST_DIR / "scene01_flux_i2i.png")
    })
    
    if flux_result.success:
        print(f"✓ Success: {flux_result.data.get('output')}")
        print(f"  Duration: {flux_result.duration_seconds}s")
    else:
        print(f"✗ Failed: {flux_result.error}")
    
    # Test B2: Qwen I2I (not directly supported by dashscope_image, skip for now)
    print("\n⚠ Qwen I2I not yet implemented in dashscope_image tool")
    print("  (Would use /api/v7/images/image-to-image endpoint)")
    
    return flux_result.success and flux_result.data.get('output'), None


def test_3_different_angle(reference_image):
    """Test 3: Generate different angle to test face consistency."""
    print("\n=== TEST 3: Different Angle (I2I Continuity Test) ===\n")
    
    if not reference_image:
        print("✗ Skipping Test 3: No reference image available")
        return None, None
    
    print(f"Using reference image: {reference_image}\n")
    
    # Build close-up prompt
    closeup_prompt = (
        f"{IMAGE_STYLE}. Location: same hermitage by river. "
        "Characters: close-up of Swami's face as he smiles warmly while teaching. "
        f"Framing: close-up shot, slight low angle looking up at Swami. "
        f"Character lock [CHAR_SWAMI]: identical face, beard, robes as prior shot. {NO_TEXT_CLAUSE}"
    )
    
    print(f"Prompt: {closeup_prompt}\n")
    
    # Test with Flux I2I
    print("Generating: Flux 2 Dev I2I close-up...")
    flux_tool = ModelsLabImage()
    flux_result = flux_tool.execute({
        "prompt": closeup_prompt,
        "model": "flux-2-dev",
        "init_image": reference_image,
        "strength": 0.45,
        "width": 1024,
        "height": 576,
        "output_path": str(TEST_DIR / "scene02_flux_i2i.png")
    })
    
    if flux_result.success:
        print(f"✓ Success: {flux_result.data.get('output')}")
        print(f"  Duration: {flux_result.duration_seconds}s")
    else:
        print(f"✗ Failed: {flux_result.error}")
    
    return flux_result.success and flux_result.data.get('output'), None


def test_4_motion_i2v(scene_image):
    """Test 4: Generate motion video with Wan 2.2 I2V."""
    print("\n=== TEST 4: Motion (I2V) ===\n")
    
    if not scene_image:
        print("✗ Skipping Test 4: No scene image available")
        return None
    
    print(f"Using scene image: {scene_image}\n")
    
    # Build motion prompt
    motion_prompt = (
        "Gentle slow push-in camera movement, Swami gestures with hands while speaking, "
        "devotee nods understanding, slight breeze moves tree leaves in background, "
        "natural organic motion, no sudden movements, cinematic pacing."
    )
    
    print(f"Motion prompt: {motion_prompt}\n")
    
    # Test with Wan 2.2 I2V
    print("Generating: Wan 2.2 I2V...")
    print("⚠ Note: This requires image to be uploaded to a URL first")
    print("  For now, skipping I2V test (requires URL, not local file path)")
    
    # Would need to:
    # 1. Upload scene_image to a temporary URL (e.g., via ModelsLab upload endpoint)
    # 2. Then call I2V with that URL
    # video_tool = ModelsLabVideo()
    # video_result = video_tool.execute({
    #     "prompt": motion_prompt,
    #     "model": "wan2.2",
    #     "operation": "image_to_video",
    #     "reference_image_url": uploaded_url,
    #     "output_path": str(TEST_DIR / "scene01_wan_i2v.mp4")
    # })
    
    return None


def test_5_caption_burn(scene_image):
    """Test 5: Burn clean script caption to verify no garbage text."""
    print("\n=== TEST 5: Caption Burn Test ===\n")
    
    if not scene_image:
        print("✗ Skipping Test 5: No scene image available")
        return None
    
    print(f"Using scene image: {scene_image}\n")
    
    caption_text = "Once upon a time, there was a devotee who went to see his Guru."
    
    try:
        # Load image
        img = Image.open(scene_image)
        draw = ImageDraw.Draw(img)
        
        # Use default font (or try to load a better one)
        try:
            # Try to use a nicer font if available
            font = ImageFont.truetype("arial.ttf", 32)
        except:
            font = ImageFont.load_default()
        
        # Calculate text position (bottom center)
        bbox = draw.textbbox((0, 0), caption_text, font=font)
        text_width = bbox[2] - bbox[0]
        text_height = bbox[3] - bbox[1]
        
        img_width, img_height = img.size
        x = (img_width - text_width) // 2
        y = img_height - text_height - 40  # 40px from bottom
        
        # Draw text with black background
        padding = 10
        bg_bbox = [x - padding, y - padding, x + text_width + padding, y + text_height + padding]
        draw.rectangle(bg_bbox, fill=(0, 0, 0, 200))
        draw.text((x, y), caption_text, fill=(255, 255, 255), font=font)
        
        # Save
        output_path = TEST_DIR / "scene01_with_caption.png"
        img.save(output_path)
        
        print(f"✓ Success: {output_path}")
        return str(output_path)
        
    except Exception as e:
        print(f"✗ Failed: {e}")
        return None


def main():
    """Run all diagnostic tests."""
    print("=" * 70)
    print("LESSON 10 DIAGNOSTIC TEST SUITE")
    print("=" * 70)
    
    # Verify API keys
    if not os.environ.get("MODELSLAB_API_KEY"):
        print("\n⚠ Warning: MODELSLAB_API_KEY not set. ModelsLab tests will fail.")
    if not os.environ.get("DASHSCOPE_API_KEY"):
        print("⚠ Warning: DASHSCOPE_API_KEY not set. Qwen tests will fail.")
    
    # Run tests
    flux_portrait, qwen_portrait = test_1_character_portraits()
    
    # Choose better portrait for subsequent tests
    better_portrait = flux_portrait if flux_portrait else qwen_portrait
    
    scene_flux, scene_qwen = test_2_scene_with_reference(better_portrait, qwen_portrait)
    
    # Use best scene for subsequent tests
    best_scene = scene_flux if scene_flux else None
    
    closeup_flux, closeup_qwen = test_3_different_angle(better_portrait)
    
    motion_video = test_4_motion_i2v(best_scene)
    
    caption_image = test_5_caption_burn(best_scene)
    
    # Summary
    print("\n" + "=" * 70)
    print("TEST SUMMARY")
    print("=" * 70)
    print(f"\nTest 1 (Portraits):")
    print(f"  Flux 2 Dev: {'✓' if flux_portrait else '✗'}")
    print(f"  Qwen T2I:   {'✓' if qwen_portrait else '✗'}")
    print(f"\nTest 2 (Scene I2I):")
    print(f"  Flux I2I:   {'✓' if scene_flux else '✗'}")
    print(f"  Qwen I2I:   ⚠ Not implemented")
    print(f"\nTest 3 (Continuity):")
    print(f"  Flux I2I:   {'✓' if closeup_flux else '✗'}")
    print(f"\nTest 4 (Motion I2V):")
    print(f"  Wan 2.2:    {'✓' if motion_video else '✗'}")
    print(f"\nTest 5 (Caption):")
    print(f"  Clean burn: {'✓' if caption_image else '✗'}")
    print("\n" + "=" * 70)
    print(f"\nAll outputs saved to: {TEST_DIR}")
    print("\nNext: Review outputs and create comparison_report.md")


if __name__ == "__main__":
    main()
