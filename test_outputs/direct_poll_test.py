"""Poll video URL directly instead of fetch endpoint."""

import os
import requests
import time
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

PAYLOAD = {
    "key": os.environ.get("MODELSLAB_API_KEY", "").strip(),
    "prompt": "Slow gentle push-in camera movement towards Swami's face, Swami gestures with right hand while speaking wisdom, devotee sits still listening attentively, warm peaceful atmosphere, natural subtle motion, cinematic 24fps pacing",
    "model_id": "wan2.2",
    "init_image": "https://pub-3626123a908346a7a8be8d9295f44e26.r2.dev/temp/6a8ebee79079a2.32546489.png",
    "portrait": False,
    "negative_prompt": "blurry, distorted, inconsistent character, flicker, morphing face, character drift, text, watermark",
    "num_frames": 120,
    "fps": 24
}

ENDPOINT = "https://modelslab.com/api/v6/video/img2video_ultra"

print("=" * 80)
print("I2V Test - Poll Video URL Directly")
print("=" * 80)

print("\nSending request...")
response = requests.post(ENDPOINT, json=PAYLOAD, timeout=120)
data = response.json()

video_url = None
if data.get("future_links"):
    video_url = data["future_links"][0]
elif data.get("output"):
    output = data["output"]
    video_url = output[0] if isinstance(output, list) else output

if not video_url:
    print(f"✗ No video URL in response: {data}")
    exit(1)

print(f"✓ Video URL: {video_url}")
print(f"ETA: {data.get('eta')}s")

# Wait 2 minutes, then poll video URL directly
print("\nWaiting 120s...")
time.sleep(120)

print("Polling video URL every 15s...")
for i in range(20):  # 5 minutes max
    try:
        probe = requests.head(video_url, timeout=10)
        if probe.status_code == 200:
            content_type = probe.headers.get('content-type', '')
            content_length = probe.headers.get('content-length', '0')
            
            if 'video' in content_type and int(content_length) > 1000:
                print(f"\n✓ Video ready! ({content_length} bytes)")
                
                # Download
                print("Downloading...")
                video_data = requests.get(video_url, timeout=180).content
                output_path = Path(__file__).parent / "i2v_direct_poll_test.mp4"
                output_path.write_bytes(video_data)
                print(f"✓ Saved to: {output_path}")
                exit(0)
            else:
                print(f"  [{i*15}s] Waiting (content-type: {content_type}, size: {content_length})")
        else:
            print(f"  [{i*15}s] Status: {probe.status_code}")
    except Exception as e:
        print(f"  [{i*15}s] Not ready yet ({type(e).__name__})")
    
    time.sleep(15)

print("\n✗ Timeout after 5 minutes")
