"""Generate 3 I2V motion tests using Wan 2.2 for Lesson 10 character consistency."""

import sys
import os
import time
import base64
import requests
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

# Add parent directory to path to import tools
sys.path.insert(0, str(Path(__file__).parent.parent))

from tools.video.modelslab_video import ModelsLabVideo

# Base image from I2I winner
BASE_IMAGE = Path(__file__).parent / "scene_flux_low_strength_i2i.png"
OUTPUT_DIR = Path(__file__).parent

# Test scenarios
SCENARIOS = [
    {
        "name": "scenario1_teaching",
        "prompt": """Slow gentle push-in camera movement towards Swami's face,
Swami gestures with right hand while speaking wisdom,
devotee sits still listening attentively,
warm peaceful atmosphere,
natural subtle motion, cinematic 24fps pacing""",
        "description": "Teaching Dialogue (Most Common in Lesson 10)",
        "checks": [
            "Camera push-in smooth and professional?",
            "Hand gesture natural and organic?",
            "Character face stable during motion (no morphing)?",
            "Devotee remains still and attentive?",
        ],
    },
    {
        "name": "scenario2_reaction",
        "prompt": """Close-up shot, camera slowly dollies in on devotee's face,
devotee's eyes widen slightly with curiosity and wonder,
subtle head tilt forward showing interest,
gentle facial expression change from neutral to understanding,
soft intimate lighting, emotional moment""",
        "description": "Emotional Reaction (Close-up)",
        "checks": [
            "Facial expression changes smooth and natural?",
            "Eye movement convincing?",
            "Character identity stable during emotion?",
            "Camera movement enhances intimacy?",
        ],
    },
    {
        "name": "scenario3_environment",
        "prompt": """Gentle slow pan right across peaceful hermitage scene,
tree leaves sway softly in morning breeze,
river water flows naturally in background,
warm golden sunlight filtering through foliage,
serene establishing shot, cinematic parallax""",
        "description": "Environmental Atmosphere (Establishing)",
        "checks": [
            "Camera pan smooth with natural motion blur?",
            "Environmental elements animate naturally (leaves, water)?",
            "Parallax depth feels cinematic?",
            "Atmospheric mood maintained throughout?",
        ],
    },
]


def upload_image_to_url(image_path: Path) -> str:
    """
    Upload image to get a URL using ModelsLab's base64-to-url endpoint.
    """
    # Read image as base64
    with open(image_path, "rb") as f:
        image_data = f.read()
        base64_image = base64.b64encode(image_data).decode("utf-8")
    
    # Upload using ModelsLab base64-to-url endpoint
    api_key = os.environ.get("MODELSLAB_API_KEY", "").strip()
    if not api_key:
        raise ValueError("MODELSLAB_API_KEY not found in environment")
    
    # Try the image_editing base64_to_url endpoint with init_image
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
        # output is an array, get the first URL
        output = data["output"]
        if isinstance(output, list) and output:
            return output[0]
        return output
    
    raise ValueError(f"Failed to upload image: {data}")


def generate_video(scenario: dict, image_url: str) -> dict:
    """Generate a single I2V video."""
    print(f"\nGenerating: {scenario['description']}")
    print(f"Prompt: {scenario['prompt'][:80]}...")
    
    tool = ModelsLabVideo()
    output_path = OUTPUT_DIR / f"i2v_{scenario['name']}.mp4"
    
    # Try wan2.2 first (Ultra API), fallback to ltx-2.3
    for model in ["wan2.2", "ltx-2.3"]:
        print(f"  Trying model: {model}")
        result = tool.execute({
            "operation": "image_to_video",
            "model": model,
            "api_variant": "ultra",  # Use Ultra API for wan2.2
            "reference_image_url": image_url,
            "prompt": scenario["prompt"],
            "negative_prompt": "blurry, distorted, inconsistent character, flicker, morphing face, character drift, text, watermark",
            "fps": 24,  # Cinematic 24fps  
            "num_frames": 120,  # 5 seconds at 24fps
            "output_path": str(output_path),
            "timeout_seconds": 900,  # 15 minutes max
        })
        
        if result.success:
            print(f"✓ Generated with {model}: {output_path.name}")
            return {
                "scenario": scenario,
                "success": True,
                "model_used": model,
                "output_path": str(output_path),
                "duration": result.duration_seconds,
                "video_url": result.data.get("video_url"),
            }
        else:
            print(f"  {model} failed: {result.error}")
    
    # If both failed
    print(f"✗ All models failed for {scenario['name']}")
    return {
        "scenario": scenario,
        "success": False,
        "error": f"Both wan2.2 and ltx-2.3 failed",
    }


def main():
    print("=" * 80)
    print("I2V Motion Test Generation - Wan 2.2")
    print("=" * 80)
    
    # Check if base image exists
    if not BASE_IMAGE.exists():
        print(f"Error: Base image not found: {BASE_IMAGE}")
        return 1
    
    print(f"\nBase image: {BASE_IMAGE.name}")
    
    # Upload image to get URL
    print("\nUploading base image to get URL...")
    try:
        image_url = upload_image_to_url(BASE_IMAGE)
        print(f"✓ Image URL: {image_url}")
    except Exception as e:
        print(f"✗ Failed to upload image: {e}")
        return 1
    
    # Generate videos in parallel
    print(f"\nGenerating {len(SCENARIOS)} videos in parallel...")
    results = []
    
    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = {
            executor.submit(generate_video, scenario, image_url): scenario
            for scenario in SCENARIOS
        }
        
        for future in as_completed(futures):
            result = future.result()
            results.append(result)
    
    # Print summary
    print("\n" + "=" * 80)
    print("GENERATION SUMMARY")
    print("=" * 80)
    
    successful = [r for r in results if r["success"]]
    failed = [r for r in results if not r["success"]]
    
    print(f"\n✓ Successful: {len(successful)}/{len(SCENARIOS)}")
    for r in successful:
        print(f"  - {r['scenario']['name']}: {r['output_path']}")
    
    if failed:
        print(f"\n✗ Failed: {len(failed)}/{len(SCENARIOS)}")
        for r in failed:
            print(f"  - {r['scenario']['name']}: {r['error']}")
    
    # Save results for report generation
    results_file = OUTPUT_DIR / "i2v_generation_results.json"
    import json
    with open(results_file, "w") as f:
        json.dump(
            {
                "image_url": image_url,
                "results": results,
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            },
            f,
            indent=2,
        )
    print(f"\nResults saved to: {results_file}")
    
    return 0 if len(successful) == len(SCENARIOS) else 1


if __name__ == "__main__":
    sys.exit(main())
