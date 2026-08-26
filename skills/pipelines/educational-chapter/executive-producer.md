# Educational Chapter — Executive Producer

Produce **one** complete chapter video from a selected textbook lesson.

## Product rule

- Input: one lesson (PDF → textbook_lesson → teaching_plan)
- Output: `renders/final_chapter.mp4` only
- Internal sections are intermediate — never user-facing Part 1/Part 2 videos
- **No target duration** — length emerges from narration/TTS

## Models (ModelsLab)

| Stage | Model | Mode |
|-------|--------|------|
| Image | `flux-2-dev` | text-to-image |
| Video | `ltx-2.3` | **image-to-video** (default) |
| Voice | `qwen-tts` | locked `init_audio` for whole chapter |

T2V only when a still is unnecessary. Educational text/quiz often uses still+hold.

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
| `source` | `pdf_ingest` → textbook_lesson | PDF / lesson selected |
| `plan` | `teaching_plan` | Section outline |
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
