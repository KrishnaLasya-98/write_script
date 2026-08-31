"""One-shot ModelsLab I2V payload probe. Prints first JSON only (no full poll)."""
from __future__ import annotations

import json
import os
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
key = os.environ.get("MODELSLAB_API_KEY", "").strip()
if not key:
    raise SystemExit("MODELSLAB_API_KEY missing")

img = (
    ROOT
    / "projects/lesson09_dreams/sections/section-01/assets/images/section-01__shot_01.url.txt"
).read_text(encoding="utf-8").strip()
prompt = (
    "The teacher nods and speaks with a moving mouth, the boy listens and "
    "shifts his weight, natural body motion, talking characters, not a still photo"
)

print("image_url", img[:80], "...")
head = requests.head(img, timeout=20, allow_redirects=True)
print("image_head", head.status_code, head.headers.get("content-type"), head.headers.get("content-length"))

variants = [
    (
        "current_ultra",
        "https://modelslab.com/api/v6/video/img2video_ultra",
        {
            "key": key,
            "model_id": "wan2.2",
            "prompt": prompt,
            "portrait": False,
            "negative_prompt": "blurry, static, still photo, text, watermark",
            "fps": 16,
            "num_frames": 81,
            "resolution": 480,
            "init_image": img,
        },
    ),
    (
        "ultra_docs",
        "https://modelslab.com/api/v6/video/img2video_ultra",
        {
            "key": key,
            "model_id": "wan2.2",
            "prompt": prompt,
            "negative_prompt": "low quality, static, still photo",
            "resolution": 480,
            "num_frames": 92,
            "num_inference_steps": 8,
            "guidance_scale": 1.0,
            "init_image": img,
        },
    ),
    (
        "dev_v7",
        "https://modelslab.com/api/v7/video-fusion/image-to-video",
        {
            "key": key,
            "model_id": "wan2.2",
            "prompt": prompt,
            "portrait": False,
            "negative_prompt": "blurry, distorted, inconsistent character, flicker, text, watermark",
            "output_type": "mp4",
            "fps": str(16),
            "num_frames": str(81),
            "init_image": [img],
        },
    ),
]

for name, url, payload in variants:
    print("\n====", name, url)
    try:
        r = requests.post(url, json=payload, timeout=60)
        print("http", r.status_code)
        data = r.json()
    except Exception as exc:
        print("EXC", type(exc).__name__, str(exc)[:400])
        continue
    redacted = json.loads(json.dumps(data))
    if isinstance(redacted, dict):
        redacted.pop("key", None)
        # keep message/status/id/eta/output
        keep = {
            k: redacted.get(k)
            for k in (
                "status",
                "message",
                "id",
                "taskId",
                "task_id",
                "eta",
                "output",
                "future_links",
                "fetch_result",
                "tip",
                "error",
                "messege",
            )
            if k in redacted
        }
        print(json.dumps(keep, indent=2)[:2000])
        if not keep:
            print(json.dumps({k: v for k, v in redacted.items() if k != "meta"}, default=str)[:1500])
    else:
        print(str(redacted)[:1500])
