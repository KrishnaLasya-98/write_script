# Educational Chapter — Executive Producer

Produce **one** complete chapter video from a selected textbook lesson.

## Product rule

- Input: one lesson (PDF → textbook_lesson → teaching_plan)
- Output: `renders/final_chapter.mp4` only
- Internal sections are intermediate — never user-facing Part 1/Part 2 videos
- **No target duration** — if the video is long, let it be. Length emerges from narration/TTS
- **Textbook script is 100%** — Read and Enjoy / story units speak the full extracted `raw_text` (heading strip only). Never paraphrase, oralize, LLM-rewrite, or use `content_summary` as the script

## Models (ModelsLab / local)

| Stage | Model | Mode |
|-------|--------|------|
| Image | `qwen` | text-to-image + I2I continuity from cast sheets |
| Video | `wan2.2` | **image-to-video** (default; LTX only as wallet fallback) |
| Voice | local Piper (`en_US-lessac-medium`) | primary; ModelsLab TTS opt-in via `EDUCATIONAL_TTS_PROVIDER=modelslab` |

Audio-led short beats (~2–5s). T2V only when a still is unnecessary. Educational text/quiz often uses still+hold.

## Tool

```text
generate_chapter
  textbook_lesson_path
  teaching_plan_path
  project_dir
  generation_mode: DRY_RUN | LIVE
  resume: true
```

## Backlot stages (same UI rail as other OpenMontage pipelines)

| Stage | What happens | Board shows |
|-------|----------------|-------------|
| `research` | `pdf_ingest` → textbook_lesson | PDF / lesson selected |
| `proposal` | `teaching_plan` | Section outline |
| `idea` | Story-derived lesson characters | Character bible |
| `script` | Narration packages | Screenplay card |
| `scene_plan` | Shots as scenes | Empty filmstrip |
| `assets` | Image → video → TTS per shot | Filmstrip fills live |
| `compose` | Stitch + captions → `final_chapter.mp4` | Render + approval gate |

Open the board:

```bash
python -m backlot open lesson10_chapter
```

`generate_chapter` writes checkpoints + `artifacts/script.json`,
`scene_plan.json`, `asset_manifest.json`, `render_report.json` so Backlot
updates without a separate UI path.

## QA before done

- Source coverage / no invented story events
- Audio present, ordered, CC synced
- 16:9 1920x1080, normalize once
- Characters CHAR_* continuous
- Backlot rail shows all six stages (not only source/plan/produce)
