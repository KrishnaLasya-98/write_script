#!/usr/bin/env python3
"""
Generate I2I comparison test to find which model maintains character identity best.
"""
import os
import time
import requests
import base64
from pathlib import Path
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

API_KEY = os.getenv("MODELSLAB_API_KEY")
if not API_KEY:
    raise ValueError("MODELSLAB_API_KEY not found in environment")

# File paths
REFERENCE_IMAGE = Path("test_outputs/swami_flux_t2i.png")
OUTPUT_DIR = Path("test_outputs")
OUTPUT_DIR.mkdir(exist_ok=True)

# Scene prompt (same for all 3 tests)
SCENE_PROMPT = """children's educational storybook illustration, warm natural lighting, Indian primary-school setting, soft cinematic color, no text, no letters, no captions. Location: peaceful hermitage by flowing river, traditional thatched-roof hut, lush green trees, morning golden light. Characters: Swami (~70, white beard, saffron robes) sitting on ground teaching; young devotee (24, thin mustache, white kurta) sitting respectfully listening. Framing: medium shot, eye_level angle. Character lock [CHAR_SWAMI]: exact same face, age, beard, clothing as reference sheet — no redesign, no age shift. Action: Swami gestures gently while speaking, devotee listens attentively. Silent picture only: zero text."""


def image_to_base64(image_path):
    """Convert local image to base64 string."""
    with open(image_path, "rb") as f:
        return base64.b64encode(f.read()).decode('utf-8')


def poll_result(request_id, timeout=300):
    """Poll for async generation results."""
    start = time.time()
    print(f"  Polling for result (ID: {request_id})...")
    
    while time.time() - start < timeout:
        resp = requests.post(
            f"https://modelslab.com/api/v7/images/fetch/{request_id}",
            json={"key": API_KEY}
        )
        data = resp.json()
        
        if data["status"] == "success":
            print(f"  ✓ Generation complete!")
            return data["output"][0]
        elif data["status"] == "failed":
            raise Exception(f"Generation failed: {data.get('message', 'Unknown error')}")
        elif data["status"] == "processing":
            eta = data.get("eta", "?")
            print(f"  ⏳ Processing... (ETA: {eta}s)")
        
        time.sleep(3)
    
    raise Exception(f"Timeout after {timeout}s")


def download_image(url, output_path):
    """Download generated image to local path."""
    print(f"  Downloading to {output_path}...")
    response = requests.get(url, stream=True)
    response.raise_for_status()
    
    with open(output_path, 'wb') as f:
        for chunk in response.iter_content(chunk_size=8192):
            f.write(chunk)
    
    print(f"  ✓ Saved: {output_path}")


def generate_i2i(model_id, init_image_b64, prompt, strength, width, height, output_filename):
    """Generate image-to-image with ModelsLab API."""
    print(f"\n{'='*60}")
    print(f"TEST: {output_filename}")
    print(f"Model: {model_id} | Strength: {strength} | Size: {width}x{height}")
    print(f"{'='*60}")
    
    payload = {
        "key": API_KEY,
        "model_id": model_id,
        "prompt": prompt,
        "init_image": init_image_b64,  # base64 string
        "strength": strength,
        "width": width,
        "height": height,
        "samples": 1,
        "guidance_scale": 7.5,
        "negative_prompt": "text, letters, captions, watermark, signature, blurry, low quality, distorted"
    }
    
    print("  Sending request to ModelsLab API...")
    response = requests.post(
        "https://modelslab.com/api/v7/images/image-to-image",
        json=payload,
        timeout=30
    )
    
    data = response.json()
    print(f"  Response status: {data.get('status')}")
    
    if data["status"] == "success":
        image_url = data["output"][0]
        output_path = OUTPUT_DIR / output_filename
        download_image(image_url, output_path)
        return str(output_path)
    elif data["status"] == "processing":
        image_url = poll_result(data["id"])
        output_path = OUTPUT_DIR / output_filename
        download_image(image_url, output_path)
        return str(output_path)
    else:
        raise Exception(f"API Error: {data.get('message', 'Unknown error')}")


def main():
    """Run all 3 I2I comparison tests."""
    print("\n" + "="*60)
    print("I2I CHARACTER IDENTITY COMPARISON TEST")
    print("="*60)
    print(f"Reference: {REFERENCE_IMAGE}")
    print(f"Output Dir: {OUTPUT_DIR}")
    
    # Convert reference image to base64
    print("\n📸 Converting reference image to base64...")
    init_image_b64 = image_to_base64(REFERENCE_IMAGE)
    print(f"  ✓ Encoded ({len(init_image_b64)} chars)")
    
    results = {}
    
    # Test A: Flux Klein 9B I2I
    try:
        results['flux_klein'] = generate_i2i(
            model_id="flux-klein",
            init_image_b64=init_image_b64,
            prompt=SCENE_PROMPT,
            strength=0.45,
            width=1024,
            height=576,
            output_filename="scene_flux_klein_i2i.png"
        )
    except Exception as e:
        print(f"  ❌ Flux Klein failed: {e}")
        results['flux_klein'] = None
    
    # Test B: Flux 2 Dev I2I (LOWER strength)
    try:
        results['flux_2_dev'] = generate_i2i(
            model_id="flux-2-dev",
            init_image_b64=init_image_b64,
            prompt=SCENE_PROMPT,
            strength=0.25,  # LOWER than failed 0.45
            width=1024,
            height=576,
            output_filename="scene_flux_low_strength_i2i.png"
        )
    except Exception as e:
        print(f"  ❌ Flux 2 Dev failed: {e}")
        results['flux_2_dev'] = None
    
    # Test C: Qwen I2I
    try:
        results['qwen'] = generate_i2i(
            model_id="qwen",
            init_image_b64=init_image_b64,
            prompt=SCENE_PROMPT,
            strength=0.45,  # Default strength for Qwen
            width=1024,
            height=1024,  # Qwen prefers square
            output_filename="scene_qwen_i2i.png"
        )
    except Exception as e:
        print(f"  ❌ Qwen failed: {e}")
        results['qwen'] = None
    
    # Summary
    print("\n" + "="*60)
    print("GENERATION COMPLETE")
    print("="*60)
    for model, path in results.items():
        status = "✓" if path else "❌"
        print(f"  {status} {model}: {path or 'FAILED'}")
    
    return results


if __name__ == "__main__":
    main()
