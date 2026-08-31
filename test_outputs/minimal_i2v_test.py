"""Minimal I2V test matching yesterday's successful request exactly."""

import os
import requests
import time
from pathlib import Path

# Load environment variables
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# Exact parameters from yesterday's successful request
PAYLOAD = {
    "key": os.environ.get("MODELSLAB_API_KEY", "").strip(),
    "prompt": "Slow gentle push-in camera movement towards Swami's face, Swami gestures with right hand while speaking wisdom, devotee sits still listening attentively, warm peaceful atmosphere, natural subtle motion, cinematic 24fps pacing",
    "model_id": "wan2.2",
    "init_image": "https://pub-3626123a908346a7a8be8d9295f44e26.r2.dev/temp/6a8ebee79079a2.32546489.png",
    "portrait": False,
    "negative_prompt": "blurry, distorted, inconsistent character, flicker, morphing face, character drift, text, watermark",
    "num_frames": 120,
    "fps": 24
    # NOTE: No "resolution" parameter - not in yesterday's successful request
}

ENDPOINT = "https://modelslab.com/api/v6/video/img2video_ultra"

print("=" * 80)
print("Minimal I2V Test - Exact Yesterday's Parameters")
print("=" * 80)
print(f"\nEndpoint: {ENDPOINT}")
print(f"Model: {PAYLOAD['model_id']}")
print(f"Frames: {PAYLOAD['num_frames']} @ {PAYLOAD['fps']} fps\n")

print("Sending request...")
response = requests.post(ENDPOINT, json=PAYLOAD, timeout=120)
print(f"Status code: {response.status_code}")

data = response.json()
print(f"\nResponse:")
import json
print(json.dumps(data, indent=2))

status = data.get("status")
task_id = data.get("taskId") or data.get("task_id") or data.get("id")

if status in {"queued", "processing"} or task_id:
    print(f"\n✓ Video queued! Task ID: {task_id}")
    print(f"Status: {status}")
    print(f"ETA: {data.get('eta')} seconds")
    
    # Poll for completion
    fetch_url = f"https://modelslab.com/api/v6/video/fetch/{task_id}"
    eta = data.get('eta', 120)
    
    # Wait 120s minimum, 300s (5min) max before first poll
    wait_time = max(120, min(eta, 300))
    print(f"\nWaiting {wait_time}s for generation to complete...")
    time.sleep(wait_time)
    
    print(f"Polling every 10s...")
    
    for i in range(90):  # 15 minutes max
        time.sleep(10)
        poll_response = requests.get(fetch_url, params={"key": PAYLOAD["key"]}, timeout=60)
        poll_data = poll_response.json()
        poll_status = poll_data.get("status")
        
        print(f"  [{i*10}s] Status: {poll_status}")
        
        if poll_status == "success":
            output = poll_data.get("output") or poll_data.get("links")
            if output:
                video_url = output[0] if isinstance(output, list) else output
                print(f"\n✓ SUCCESS! Video ready: {video_url}")
                
                # Download video
                print("Downloading...")
                video_data = requests.get(video_url, timeout=180).content
                output_path = Path(__file__).parent / "i2v_minimal_test.mp4"
                output_path.write_bytes(video_data)
                print(f"✓ Saved to: {output_path}")
                break
        elif poll_status in {"failed", "error"}:
            print(f"\n✗ Failed: {poll_data}")
            break
else:
    print(f"\n✗ Request failed: {data}")
