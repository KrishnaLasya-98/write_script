#!/usr/bin/env python3
"""
Generate I2I comparison test using correct ModelsLab API endpoints.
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


def image_to_url(image_path):
    """Upload local image to ModelsLab and get URL."""
    print(f"  Uploading {image_path} to ModelsLab...")
    
    with open(image_path, "rb") as f:
        image_b64 = base64.b64encode(f.read()).decode('utf-8')
    
    # Add data URI prefix for PNG
    data_uri = f"data:image/png;base64,{image_b64}"
    
    # Use general base64-to-url endpoint
    response = requests.post(
        "https://modelslab.com/api/v6/base64_to_url",
        json={
            "key": API_KEY,
            "base64_string": data_uri
        },
        timeout=30
    )
    
    data = response.json()
    if data.get("status") == "success":
        output = data.get("output", [])
        if output:
            url = output[0]
            print(f"  ✓ Uploaded: {url}")
            return url
        else:
            raise Exception("No URL returned from upload")
    else:
        raise Exception(f"Upload failed: {data.get('message', 'Unknown error')}")


def poll_result_v6(request_id, timeout=300):
    """Poll for v6 API results."""
    start = time.time()
    print(f"  Polling for result (ID: {request_id})...")
    
    while time.time() - start < timeout:
        resp = requests.post(
            f"https://modelslab.com/api/v6/images/fetch/{request_id}",
            json={"key": API_KEY},
            timeout=30
        )
        data = resp.json()
        
        status = data.get("status")
        if status == "success":
            output = data.get("output", [])
            if output:
                print(f"  ✓ Generation complete!")
                return output[0]
        elif status == "failed" or status == "error":
            raise Exception(f"Generation failed: {data.get('message', 'Unknown error')}")
        
        eta = data.get("eta", "?")
        print(f"  ⏳ Processing... (ETA: {eta}s)")
        time.sleep(3)
    
    raise Exception(f"Timeout after {timeout}s")


def poll_enterprise(request_id, server_name, timeout=300):
    """Poll for Enterprise API results."""
    start = time.time()
    print(f"  Polling for result (ID: {request_id})...")
    
    while time.time() - start < timeout:
        resp = requests.post(
            f"https://modelslab.com/api/v1/enterprise/{server_name}/fetch",
            json={"key": API_KEY, "request_id": request_id},
            timeout=30
        )
        data = resp.json()
        
        status = data.get("status")
        if status == "success":
            output = data.get("output", [])
            if output:
                print(f"  ✓ Generation complete!")
                return output[0]
        elif status == "failed" or status == "error":
            raise Exception(f"Generation failed: {data.get('message', 'Unknown error')}")
        
        print(f"  ⏳ Processing...")
        time.sleep(3)
    
    raise Exception(f"Timeout after {timeout}s")


def download_image(url, output_path):
    """Download generated image to local path."""
    print(f"  Downloading to {output_path}...")
    response = requests.get(url, stream=True, timeout=30)
    response.raise_for_status()
    
    with open(output_path, 'wb') as f:
        for chunk in response.iter_content(chunk_size=8192):
            f.write(chunk)
    
    print(f"  ✓ Saved: {output_path}")


def generate_flux_klein(init_image_url, prompt, strength, width, height, output_filename):
    """Generate with Flux Klein (Enterprise API)."""
    print(f"\n{'='*60}")
    print(f"TEST A: FLUX KLEIN 9B")
    print(f"{'='*60}")
    
    payload = {
        "key": API_KEY,
        "deploy_type": "flux_klein",
        "prompt": prompt,
        "negative_prompt": "text, letters, captions, watermark, signature, blurry, low quality",
        "init_image": [init_image_url],
        "strength": strength,
        "width": str(width),
        "height": str(height),
        "samples": "1",
        "temp": False,
        "safety_checker": False,
        "seed": None,
        "webhook": None,
        "track_id": None
    }
    
    print("  Sending request to Flux Klein Enterprise API...")
    response = requests.post(
        "https://modelslab.com/api/v1/enterprise/flux_klein/img2img",
        json=payload,
        timeout=30
    )
    
    data = response.json()
    print(f"  Response status: {data.get('status')}")
    
    if data.get("status") == "success":
        image_url = data["output"][0]
    elif data.get("status") == "processing":
        image_url = poll_enterprise(data["id"], "flux_klein")
    else:
        raise Exception(f"API Error: {data.get('message', 'Unknown error')}")
    
    output_path = OUTPUT_DIR / output_filename
    download_image(image_url, output_path)
    return str(output_path)


def generate_flux_2_dev(init_image_url, prompt, strength, width, height, output_filename):
    """Generate with Flux 2 Dev (Enterprise API)."""
    print(f"\n{'='*60}")
    print(f"TEST B: FLUX 2 DEV (Low Strength)")
    print(f"{'='*60}")
    
    payload = {
        "key": API_KEY,
        "deploy_type": "flux_2_dev",
        "prompt": prompt,
        "negative_prompt": "text, letters, captions, watermark, signature, blurry, low quality",
        "init_image": [init_image_url],
        "strength": strength,
        "width": str(width),
        "height": str(height),
        "samples": "1",
        "temp": False,
        "safety_checker": False,
        "seed": None,
        "webhook": None,
        "track_id": None
    }
    
    print("  Sending request to Flux 2 Dev Enterprise API...")
    response = requests.post(
        "https://modelslab.com/api/v1/enterprise/flux/img2img",
        json=payload,
        timeout=30
    )
    
    data = response.json()
    print(f"  Response status: {data.get('status')}")
    
    if data.get("status") == "success":
        image_url = data["output"][0]
    elif data.get("status") == "processing":
        image_url = poll_enterprise(data["id"], "flux")
    else:
        raise Exception(f"API Error: {data.get('message', 'Unknown error')}")
    
    output_path = OUTPUT_DIR / output_filename
    download_image(image_url, output_path)
    return str(output_path)


def generate_qwen(init_image_url, prompt, width, height, output_filename):
    """Generate with Qwen Edit."""
    print(f"\n{'='*60}")
    print(f"TEST C: QWEN EDIT")
    print(f"{'='*60}")
    
    payload = {
        "key": API_KEY,
        "prompt": prompt,
        "init_image": [init_image_url],
        "safety_checker": True,
        "model_id": "qwen-edit-2509",
        "base64": False,
        "webhook": None,
        "track_id": None
    }
    
    print("  Sending request to Qwen Edit API...")
    response = requests.post(
        "https://modelslab.com/api/v6/image_editing/qwen_edit",
        json=payload,
        timeout=30
    )
    
    data = response.json()
    print(f"  Response status: {data.get('status')}")
    
    if data.get("status") == "success":
        image_url = data["output"][0]
    elif data.get("status") == "processing":
        image_url = poll_result_v6(data["id"])
    else:
        raise Exception(f"API Error: {data.get('message', 'Unknown error')}")
    
    output_path = OUTPUT_DIR / output_filename
    download_image(image_url, output_path)
    return str(output_path)


def main():
    """Run all 3 I2I comparison tests."""
    print("\n" + "="*60)
    print("I2I CHARACTER IDENTITY COMPARISON TEST")
    print("="*60)
    print(f"Reference: {REFERENCE_IMAGE}")
    print(f"Output Dir: {OUTPUT_DIR}")
    
    # Upload reference image to get URL
    print("\n📸 Uploading reference image...")
    init_image_url = image_to_url(REFERENCE_IMAGE)
    
    results = {}
    
    # Test A: Flux Klein 9B I2I
    try:
        results['flux_klein'] = generate_flux_klein(
            init_image_url=init_image_url,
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
        results['flux_2_dev'] = generate_flux_2_dev(
            init_image_url=init_image_url,
            prompt=SCENE_PROMPT,
            strength=0.25,
            width=1024,
            height=576,
            output_filename="scene_flux_low_strength_i2i.png"
        )
    except Exception as e:
        print(f"  ❌ Flux 2 Dev failed: {e}")
        results['flux_2_dev'] = None
    
    # Test C: Qwen I2I
    try:
        results['qwen'] = generate_qwen(
            init_image_url=init_image_url,
            prompt=SCENE_PROMPT,
            width=1024,
            height=1024,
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
