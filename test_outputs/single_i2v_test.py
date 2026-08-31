"""Single high-quality I2V test with transitions and camera movement."""

import sys
import os
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from tools.video.modelslab_video import ModelsLabVideo

# Use best Qwen image
BASE_IMAGE = Path(__file__).parent / "scene_qwen_i2i.png"
OUTPUT_VIDEO = Path(__file__).parent / "i2v_high_quality_test.mp4"

# Comprehensive prompt with transitions, camera movement, and natural motion
PROMPT = """
Cinematic scene with smooth camera movements:
- Slow push-in dolly shot towards Swami's face over 5 seconds
- Swami gestures gracefully with right hand while speaking
- Natural breathing motion in chest and shoulders
- Gentle head nod emphasizing wisdom
- Devotee on right side listens attentively, subtle responsive nods
- Children in background maintain natural seated postures with slight movements
- Soft wind gently moves tree leaves in background
- Natural ambient lighting with subtle shadows shifting
- River water flows smoothly in distant background
- Smooth transition from wide establishing shot to medium close-up
- Professional 24fps cinematic motion, no jarring cuts
- Organic, lifelike character animation
- Peaceful hermitage atmosphere maintained throughout
"""

NEGATIVE_PROMPT = """
blurry, distorted, inconsistent character, morphing face, character drift,
flicker, jitter, stuttering motion, frozen frames, robotic movement,
unnatural transitions, jump cuts, harsh cuts, teleporting,
warped geometry, melting, artifacts, glitches, pixelation,
text, watermark, logo, oversaturated, underexposed, low quality
"""

def main():
    print("=" * 80)
    print("High-Quality I2V Test - Wan 2.2")
    print("=" * 80)
    
    if not BASE_IMAGE.exists():
        print(f"Error: Base image not found: {BASE_IMAGE}")
        return 1
    
    print(f"\nInput image: {BASE_IMAGE.name}")
    print(f"Output video: {OUTPUT_VIDEO.name}")
    print(f"\nPrompt:\n{PROMPT.strip()}\n")
    
    # Upload image to get URL
    print("Uploading base image...")
    import base64
    import requests
    
    with open(BASE_IMAGE, "rb") as f:
        image_data = f.read()
        base64_image = base64.b64encode(image_data).decode("utf-8")
    
    api_key = os.environ.get("MODELSLAB_API_KEY", "").strip()
    if not api_key:
        print("Error: MODELSLAB_API_KEY not found")
        return 1
    
    upload_url = "https://modelslab.com/api/v6/image_editing/base64_to_url"
    response = requests.post(
        upload_url,
        json={
            "key": api_key,
            "init_image": f"data:image/png;base64,{base64_image}",
        },
        timeout=60,
    )
    response.raise_for_status()
    data = response.json()
    
    if data.get("status") == "success" and data.get("output"):
        output = data["output"]
        image_url = output[0] if isinstance(output, list) else output
        print(f"✓ Image URL: {image_url}\n")
    else:
        print(f"Failed to upload image: {data}")
        return 1
    
    # Generate video
    print("Generating video with Wan 2.2...\n")
    tool = ModelsLabVideo()
    
    result = tool.execute({
        "operation": "image_to_video",
        "model": "wan2.2",
        "api_variant": "ultra",
        "reference_image_url": image_url,
        "prompt": PROMPT.strip(),
        "negative_prompt": NEGATIVE_PROMPT.strip(),
        "fps": 24,
        "num_frames": 120,  # 5 seconds at 24fps
        "resolution": 720,  # 720p for best quality
        "portrait": False,
        "output_path": str(OUTPUT_VIDEO),
        "timeout_seconds": 900,  # 15 minutes
        "poll_interval_seconds": 10,  # Check every 10 seconds
    })
    
    print("\n" + "=" * 80)
    if result.success:
        print("✓ SUCCESS!")
        print(f"Video saved to: {OUTPUT_VIDEO}")
        print(f"Generation time: {result.duration_seconds}s")
        print(f"Video URL: {result.data.get('video_url')}")
        print("\nOpen the video to check:")
        print("- Camera push-in smooth?")
        print("- Hand gestures natural?")
        print("- Character face stable?")
        print("- Transitions smooth?")
        print("- Motion quality cinematic?")
        return 0
    else:
        print("✗ FAILED")
        print(f"Error: {result.error}")
        return 1

if __name__ == "__main__":
    sys.exit(main())
