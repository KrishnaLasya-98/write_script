"""One-shot setup audit for educational chapter pipeline."""
from __future__ import annotations

import importlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))


def ok(v: bool) -> str:
    return "OK" if v else "MISSING"


print("=== Python ===")
print(sys.version.split()[0])

print("=== .env keys ===")
for k in [
    "MODELSLAB_API_KEY",
    "DASHSCOPE_API_KEY",
    "MODELSLAB_QWEN_TTS_INIT_AUDIO",
    "GROQ_API_KEY",
]:
    v = os.environ.get(k, "").strip()
    print(f"{k}: {ok(bool(v))}")

print("=== Commands ===")
for cmd in ["ffmpeg", "ffprobe", "piper"]:
    print(f"{cmd}: {ok(bool(shutil.which(cmd)))}")

print("=== Python packages ===")
for name, mod in [
    ("requests", "requests"),
    ("python-dotenv", "dotenv"),
    ("pymupdf", "fitz"),
    ("jsonschema", "jsonschema"),
    ("PyYAML", "yaml"),
]:
    try:
        importlib.import_module(mod)
        print(f"{name}: OK")
    except Exception as exc:
        print(f"{name}: MISSING ({exc})")

print("=== Tools status ===")
from tools.analysis.generate_chapter import GenerateChapter
from tools.analysis.pdf_ingest import PdfIngest
from tools.analysis.teaching_plan import TeachingPlanTool
from tools.audio.modelslab_tts import ModelsLabTTS
from tools.audio.piper_tts import PiperTTS
from tools.graphics.modelslab_image import ModelsLabImage
from tools.tool_registry import ToolRegistry
from tools.video.modelslab_video import ModelsLabVideo

for tool in [
    PdfIngest(),
    TeachingPlanTool(),
    GenerateChapter(),
    ModelsLabImage(),
    ModelsLabVideo(),
    ModelsLabTTS(),
    PiperTTS(),
]:
    print(f"{tool.name}: {tool.get_status().value}")

reg = ToolRegistry()
reg.discover()
print("=== Registry ===")
for n in [
    "generate_chapter",
    "modelslab_tts",
    "modelslab_image",
    "modelslab_video",
    "pdf_ingest",
    "teaching_plan",
    "subtitle_gen",
    "video_stitch",
]:
    print(f"registry[{n}]: {ok(reg.get(n) is not None)}")

print("=== Artifacts ===")
for p in [
    "projects/lesson12_chapter/meta/textbook_lesson.json",
    "projects/lesson12_chapter/meta/teaching_plan.json",
    "pipeline_defs/educational-chapter.yaml",
    ".env",
]:
    print(f"{p}: {ok((ROOT / p).is_file())}")

out = subprocess.run(
    ["ffmpeg", "-hide_banner", "-h", "filter=subtitles"],
    capture_output=True,
    text=True,
)
text = (out.stderr or "") + (out.stdout or "")
print("=== ffmpeg caption burn-in (libass) ===")
print(
    "subtitles filter:",
    "OK" if "Unknown filter" not in text else "MISSING (soft/sidecar CC only — OK)",
)
