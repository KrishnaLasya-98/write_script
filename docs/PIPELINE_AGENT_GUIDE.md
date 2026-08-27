# Educational Video Pipeline — Agent Guide

This guide is for AI coding agents (Claude Code, OpenClaw, Cursor, Hermes, Codex) using the **educational video pipeline** to autonomously generate videos from PDF textbooks.

> **Note:** For the main OpenMontage agent contract, see [`../AGENT_GUIDE.md`](../AGENT_GUIDE.md). This document covers the PDF-to-video educational pipeline specifically.

## Quick Start for Agents

### 1. Basic Usage

```python
from lib.pipeline_orchestrator import run_pipeline

# Run complete pipeline
result = run_pipeline(
    pdf_path="textbooks/grade4_english.pdf",
    output_dir="projects",
    grade="4",
    subject="English",
    lesson_number=10,
    generation_mode="LIVE",  # or "DRY_RUN" for testing
)

if result.final_video_path:
    print(f"Success! Video: {result.final_video_path}")
else:
    print(f"Failed at stage: {result.current_stage}")
    print(f"Errors: {result.stage_results[result.current_stage.value].errors}")
```

### 2. CLI Usage

```bash
# Run complete pipeline
python cli_agent.py run textbooks/grade4_english.pdf --grade 4 --subject English --lesson 10

# Resume from checkpoint
python cli_agent.py resume projects/abc123

# Check status
python cli_agent.py status projects/abc123

# Validate outputs
python cli_agent.py validate projects/abc123

# List all projects
python cli_agent.py list
```

## Pipeline Architecture

The pipeline follows a clear linear structure:

```
upload -> extract -> structure -> plan -> generate -> QA -> render -> publish
```

Each stage is:
- **Resumable:** Checkpoint-based, can restart from any stage
- **Observable:** Full logging and state tracking
- **Safe:** Automatic retries with exponential backoff
- **Validated:** QA checks at each stage

## Configuration

All configuration is dynamic — no hard-coded values:

```python
from lib.pipeline_orchestrator import PipelineConfig

config = PipelineConfig(
    # Input
    pdf_path="path/to/textbook.pdf",
    output_dir="projects",

    # Content selection
    grade="4",
    subject="English",
    lesson_number=10,

    # Generation
    generation_mode="LIVE",           # DRY_RUN | LIVE

    # Performance
    parallel_sections=True,
    max_parallel_workers=3,

    # Quality
    enable_visual_inspection=True,
    enable_prompt_qa=True,
    enable_asset_qa=True,
    enable_final_qa=True,

    # Retry/Resume
    resume=True,
    max_retries_per_stage=3,

    # Models (changeable without code changes)
    image_model="qwen",
    video_model="wan2.2",
    tts_backend="azure",
)
```

## Stage Details

### Stage 1: Extract & Structure
- Extracts text and images from PDF
- Analyzes document structure
- Identifies lessons and components
- Optional: VLM inspection for diagrams/tables

**Artifacts:**
- `artifacts/textbook_lesson.json` — Normalized lesson structure

### Stage 2: Plan
- Creates educational teaching plan
- Defines learning objectives
- Plans sections and visual beats
- Estimates duration

**Artifacts:**
- `artifacts/teaching_plan.json` — Educational structure

### Stage 3: Generate
- Generates narration (TTS)
- Creates images (T2I or I2I)
- Generates videos (T2V or I2V)
- Applies overlays and captions

**Artifacts:**
- `sections/{id}/` — Per-section assets
- `meta/chapter_report.json` — Generation report

### Stage 4: QA
- Validates prompts before generation
- Checks assets after generation
- Analyzes final video quality
- Reports issues by severity

**Artifacts:**
- `meta/qa_report.json` — QA findings

### Stage 5: Render
- Assembles all sections
- Burns in captions
- Applies final effects
- Exports final video

**Artifacts:**
- `renders/final_chapter.mp4` — Final video

## Resumption & Retry

The pipeline automatically:
1. Saves state after each stage
2. Resumes from last completed stage
3. Retries failed stages with exponential backoff
4. Skips completed work

### Resume Example

```python
from lib.pipeline_orchestrator import run_pipeline

# First run (fails at generate stage)
result = run_pipeline(
    pdf_path="test.pdf",
    output_dir="projects",
    lesson_number=10,
)

# Resume from checkpoint
result = run_pipeline(
    pdf_path="test.pdf",
    output_dir="projects",  # Same directory
    lesson_number=10,
    resume=True,            # Will skip extract/plan, retry generate
)
```

## Error Handling for Agents

### Check Status
```python
from pathlib import Path
from lib.pipeline_orchestrator import PipelineState

state = PipelineState.load(Path("projects/abc123"))

if state.completed_at:
    print("Pipeline completed successfully")
else:
    current_stage = state.current_stage
    result = state.stage_results.get(current_stage.value)

    if result:
        print(f"Failed at: {current_stage}")
        print(f"Errors: {result.errors}")
        print(f"Retry count: {result.retry_count}")
```

### Handle Common Failures

```python
from lib.pipeline_orchestrator import PipelineStage, run_pipeline

result = run_pipeline(pdf_path="test.pdf", output_dir="projects")

if not result.final_video_path:
    failed_stage = result.current_stage
    stage_result = result.stage_results.get(failed_stage.value)

    if failed_stage == PipelineStage.EXTRACT:
        print("PDF extraction failed - check PDF format/permissions")

    elif failed_stage == PipelineStage.GENERATE:
        print("Generation failed - check API keys/quotas")

    elif failed_stage == PipelineStage.QA:
        print("Quality issues found:")
        for error in stage_result.errors:
            print(f"  - {error}")
```

## Inspecting Outputs

### Check Artifacts
```python
import json
from pathlib import Path
from lib.pipeline_orchestrator import PipelineState

state = PipelineState.load(Path("projects/abc123"))

if state.textbook_lesson_path:
    lesson = json.loads(state.textbook_lesson_path.read_text(encoding="utf-8"))
    print(f"Lesson: {lesson['lesson']['title']}")
    print(f"Components: {len(lesson['components'])}")

if state.teaching_plan_path:
    plan = json.loads(state.teaching_plan_path.read_text(encoding="utf-8"))
    print(f"Sections: {len(plan['sections'])}")
    print(f"Duration: {plan['estimated_duration_seconds']}s")

if state.chapter_report_path:
    report = json.loads(state.chapter_report_path.read_text(encoding="utf-8"))
    print(f"Success: {report.get('success')}")
    print(f"Total shots: {report.get('total_shots', 0)}")
```

### Validate Video
```python
from lib.media_utils import validate_media_file

if state.final_video_path:
    is_valid, errors = validate_media_file(
        state.final_video_path,
        min_duration=60.0,
        expected_width=1920,
        expected_height=1080,
        expected_fps=30.0,
    )

    if is_valid:
        print("Video meets requirements")
    else:
        print("Video validation failed:")
        for error in errors:
            print(f"  - {error}")
```

## Testing

### Run Tests
```bash
# Run all pipeline tests
pytest tests/pipelines/

# Run media utility tests
pytest tests/lib/

# Run with coverage
pytest --cov=lib --cov-report=html

# Run only integration tests
pytest -m integration
```

## Code Structure

```
lib/
├── pipeline_orchestrator.py      # Main orchestrator (START HERE)
├── media_utils.py                # Shared FFprobe/font utilities
├── capabilities/                 # Model abstraction
│   ├── provider_abstraction.py  # Capability routing
│   └── prompt_adapter.py        # Model-specific prompts
├── qa/                          # Quality assurance
│   ├── prompt_qa.py             # Pre-generation QA
│   └── qa_agent.py              # Post-generation QA
├── assets/                      # Reusable assets
│   └── reusable_library.py      # Character/environment library
├── textbook_pdf/                # PDF processing
│   ├── pipeline.py              # PDF ingestion
│   └── visual_inspection.py     # VLM analysis
├── teaching_plan/               # Educational planning
└── educational_chapter/         # Video generation
    ├── chapter_runner.py        # Chapter orchestration
    ├── section_render.py        # Section rendering
    ├── scripts.py               # Script generation
    └── shot_retry.py            # Shot-level retry

tests/
├── pipelines/                   # Pipeline tests
│   └── test_pipeline_orchestrator.py
└── lib/                        # Component tests
    └── test_media_utils.py

cli_agent.py                     # CLI interface (root)
```

## Best Practices for Agents

### 1. Always Use Configuration
```python
# GOOD: Dynamic configuration
config = PipelineConfig(
    pdf_path=user_input_path,
    generation_mode="LIVE",
)

# BAD: Hard-coded values in code
config.parallel_workers = 3  # Don't hard-code
```

### 2. Check State Before Actions
```python
# GOOD: Check existing state
state = PipelineState.load(project_dir)
if state and state.completed_at:
    print("Already completed")
else:
    run_pipeline(...)
```

### 3. Handle Failures Gracefully
```python
# GOOD: Specific error handling with state inspection
try:
    result = run_pipeline(...)
except Exception:
    state = PipelineState.load(project_dir)
    if state:
        # Can resume from checkpoint
        pass
```

### 4. Use Shared Utilities
```python
# GOOD: Reuse shared utilities
from lib.media_utils import ffprobe_duration
duration = ffprobe_duration(video_path)
```

### 5. Validate Outputs
```python
from lib.media_utils import validate_media_file
is_valid, errors = validate_media_file(video_path)
```

## Common Agent Workflows

### Workflow 1: New Video Generation
```python
from lib.pipeline_orchestrator import run_pipeline
from lib.media_utils import validate_media_file

result = run_pipeline(
    pdf_path="textbook.pdf",
    output_dir="projects",
    lesson_number=10,
)

if not result.final_video_path:
    print(f"Failed: {result.stage_results}")
else:
    is_valid, errors = validate_media_file(result.final_video_path)
    if is_valid:
        print(f"Success: {result.final_video_path}")
    else:
        print(f"Validation failed: {errors}")
```

### Workflow 2: Resume Failed Generation
```python
from pathlib import Path
from lib.pipeline_orchestrator import PipelineOrchestrator, PipelineState

state = PipelineState.load(Path("projects/abc123"))
if state:
    orchestrator = PipelineOrchestrator(state.config)
    new_state = orchestrator.run(resume=True)
```

### Workflow 3: Batch Processing
```python
from lib.pipeline_orchestrator import run_pipeline

textbooks = [
    {"path": "grade4_english.pdf", "grade": "4", "subject": "English"},
    {"path": "grade4_math.pdf", "grade": "4", "subject": "Math"},
]

for book in textbooks:
    for lesson_num in range(1, 11):
        result = run_pipeline(
            pdf_path=book["path"],
            output_dir="projects",
            grade=book["grade"],
            subject=book["subject"],
            lesson_number=lesson_num,
        )
        status = "OK" if result.final_video_path else "FAIL"
        print(f"[{status}] {book['subject']} Lesson {lesson_num}")
```

## Performance Optimization

### Enable Parallel Processing
```python
config = PipelineConfig(
    pdf_path="textbook.pdf",
    output_dir="projects",
    parallel_sections=True,
    max_parallel_workers=4,
)
```

### Disable Expensive QA
```python
config = PipelineConfig(
    pdf_path="textbook.pdf",
    output_dir="projects",
    enable_visual_inspection=False,
    enable_prompt_qa=False,
    enable_final_qa=False,
)
```

### Use Dry-Run Mode
```python
config = PipelineConfig(
    pdf_path="textbook.pdf",
    output_dir="projects",
    generation_mode="DRY_RUN",  # No actual generation calls
)
```

## Further Reading

- [`../AGENT_GUIDE.md`](../AGENT_GUIDE.md) — Main OpenMontage agent contract
- `lib/pipeline_orchestrator.py` — Main pipeline implementation
- `lib/capabilities/` — Model abstraction layer
- `lib/qa/` — Quality assurance system
- `tests/pipelines/` — Test examples
- `cli_agent.py` — CLI interface
