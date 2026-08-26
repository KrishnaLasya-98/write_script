"""PDF textbook ingestion — analyze, chunk, optionally embed, then structure.

Phase 1 educational source layer. Produces a ``textbook_lesson`` artifact
with page-level traceability. Does not plan teaching, scripts, or duration.

Pipeline (mandatory order):

    extract → analyze format → chunk → embed if needed → structure → select
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from tools.base_tool import (
    BaseTool,
    Determinism,
    ExecutionMode,
    ResourceProfile,
    ToolResult,
    ToolStability,
    ToolStatus,
    ToolTier,
)


class PdfIngest(BaseTool):
    name = "pdf_ingest"
    version = "0.2.0"
    tier = ToolTier.ANALYZE
    capability = "analysis"
    provider = "local"
    stability = ToolStability.EXPERIMENTAL
    execution_mode = ExecutionMode.SYNC
    determinism = Determinism.DETERMINISTIC

    dependencies = ["pip:pymupdf"]
    install_instructions = "pip install pymupdf"

    capabilities = [
        "extract_pdf_text",
        "analyze_pdf_format",
        "chunk_textbook",
        "embed_chunks",
        "detect_textbook_structure",
        "select_lesson",
        "textbook_lesson_artifact",
    ]

    input_schema = {
        "type": "object",
        "required": ["pdf_path"],
        "properties": {
            "pdf_path": {
                "type": "string",
                "description": "Path to the textbook PDF",
            },
            "grade": {
                "type": "string",
                "description": "Grade level (e.g. '4'); stored in artifact source metadata",
            },
            "subject": {
                "type": "string",
                "description": (
                    "Subject (English, Math, EVS, Social, GK, ...). "
                    "Used as catalog hints after format analysis — not a hard layout assumption."
                ),
            },
            "lesson": {
                "type": "string",
                "description": (
                    "Lesson selector: number ('12', 'Lesson 12'), title, or "
                    "'Lesson 12 — Title'."
                ),
            },
            "lesson_number": {
                "type": "integer",
                "minimum": 1,
                "description": "Select lesson by number",
            },
            "lesson_title": {
                "type": "string",
                "description": "Select lesson by title (exact, substring, or embedding-assisted)",
            },
            "unit_id": {
                "type": "string",
                "description": "Select by unit/chapter identifier when applicable",
            },
            "extractor": {
                "type": "string",
                "enum": ["pymupdf"],
                "default": "pymupdf",
                "description": "PDF extraction strategy",
            },
            "component_catalog": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "Optional explicit component headings for this book. "
                    "When omitted, subject hints + headings discovered after analysis are used."
                ),
            },
            "chunk_strategy": {
                "type": "string",
                "enum": ["page", "sliding", "heading_aware"],
                "description": (
                    "Override chunk strategy. Default: chosen by PDF format analysis."
                ),
            },
            "use_embeddings": {
                "type": "boolean",
                "description": (
                    "Force embeddings on/off. Default: follow analysis recommendation "
                    "(e.g. weak TOC, mixed layouts)."
                ),
            },
            "embedding_backend": {
                "type": "string",
                "enum": ["hashing", "clip"],
                "default": "hashing",
                "description": (
                    "hashing = lightweight local vectors (default). "
                    "clip = optional CLIP text embeddings when installed."
                ),
            },
            "output_path": {
                "type": "string",
                "description": "Where to write textbook_lesson JSON",
            },
            "structure_output_path": {
                "type": "string",
                "description": "Optional path for full textbook structure JSON",
            },
            "analysis_output_path": {
                "type": "string",
                "description": "Optional path for PDF format analysis JSON",
            },
        },
    }

    resource_profile = ResourceProfile(
        cpu_cores=1,
        ram_mb=512,
        vram_mb=0,
        disk_mb=50,
        network_required=False,
    )
    idempotency_key_fields = [
        "pdf_path",
        "lesson",
        "lesson_number",
        "lesson_title",
        "unit_id",
        "extractor",
        "chunk_strategy",
        "use_embeddings",
        "embedding_backend",
    ]
    side_effects = ["writes textbook_lesson JSON to output_path"]
    user_visible_verification = [
        "Confirm analysis profile looks right for this book format",
        "Confirm lesson title and page range match the PDF",
        "Spot-check component headings and chunk page ranges",
        "Check warnings for low-confidence / image-heavy pages",
    ]

    def get_status(self) -> ToolStatus:
        try:
            import pymupdf  # noqa: F401
        except ImportError:
            return ToolStatus.UNAVAILABLE
        return ToolStatus.AVAILABLE

    def estimate_cost(self, inputs: dict[str, Any]) -> float:
        return 0.0

    def execute(self, inputs: dict[str, Any]) -> ToolResult:
        from lib.textbook_pdf.pipeline import ingest_textbook_pdf
        from schemas.artifacts import validate_artifact

        pdf_path = Path(inputs["pdf_path"])
        if not pdf_path.is_file():
            return ToolResult(success=False, error=f"PDF not found: {pdf_path}")

        has_selector = any(
            inputs.get(k) not in (None, "")
            for k in ("lesson", "lesson_number", "lesson_title", "unit_id")
        )
        if not has_selector:
            return ToolResult(
                success=False,
                error=(
                    "Provide lesson, lesson_number, lesson_title, or unit_id "
                    "to select which lesson to extract"
                ),
            )

        start = time.time()
        try:
            result = ingest_textbook_pdf(
                pdf_path,
                grade=inputs.get("grade"),
                subject=inputs.get("subject"),
                lesson=inputs.get("lesson"),
                lesson_number=inputs.get("lesson_number"),
                lesson_title=inputs.get("lesson_title"),
                unit_id=inputs.get("unit_id"),
                extractor=inputs.get("extractor", "pymupdf"),
                component_catalog=inputs.get("component_catalog"),
                chunk_strategy=inputs.get("chunk_strategy"),
                use_embeddings=inputs.get("use_embeddings"),
                embedding_backend=inputs.get("embedding_backend", "hashing"),
            )
            artifact = result.artifact
            validate_artifact("textbook_lesson", artifact)
        except Exception as exc:
            return ToolResult(
                success=False,
                error=str(exc),
                duration_seconds=round(time.time() - start, 2),
            )

        artifacts_written: list[str] = []
        output_path = inputs.get("output_path")
        if not output_path:
            stem = pdf_path.stem.replace(" ", "_")[:60]
            lid = artifact["lesson"]["id"]
            output_path = str(pdf_path.with_name(f"{stem}__{lid}.textbook_lesson.json"))

        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(artifact, indent=2, ensure_ascii=False), encoding="utf-8")
        artifacts_written.append(str(out))

        if inputs.get("structure_output_path"):
            sp = Path(inputs["structure_output_path"])
            sp.parent.mkdir(parents=True, exist_ok=True)
            sp.write_text(
                json.dumps(artifact.get("textbook_structure", {}), indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            artifacts_written.append(str(sp))

        if inputs.get("analysis_output_path"):
            ap = Path(inputs["analysis_output_path"])
            ap.parent.mkdir(parents=True, exist_ok=True)
            ap.write_text(
                json.dumps(artifact.get("analysis") or result.analysis.to_dict(), indent=2),
                encoding="utf-8",
            )
            artifacts_written.append(str(ap))

        elapsed = round(time.time() - start, 2)
        component_summary = [
            {
                "id": c["id"],
                "label": c["label"],
                "pages": c["pages"],
                "extraction_confidence": c["extraction_confidence"],
                "char_count": len(c.get("raw_text") or ""),
            }
            for c in artifact["components"]
        ]
        analysis = artifact.get("analysis") or {}

        return ToolResult(
            success=True,
            data={
                "output": str(out),
                "pipeline": [
                    "extract",
                    "analyze",
                    "chunk",
                    "embed_if_needed",
                    "structure",
                    "select",
                ],
                "analysis": {
                    "has_toc_signal": analysis.get("has_toc_signal"),
                    "unit_naming": analysis.get("unit_naming"),
                    "recommended_chunk_strategy": analysis.get(
                        "recommended_chunk_strategy"
                    ),
                    "recommended_use_embeddings": analysis.get(
                        "recommended_use_embeddings"
                    ),
                    "confidence": analysis.get("confidence"),
                },
                "chunk_count": len(artifact.get("chunks") or []),
                "embeddings_used": result.embeddings_used,
                "lesson": artifact["lesson"],
                "component_count": len(artifact["components"]),
                "components": component_summary,
                "page_count": artifact["source"]["page_count"],
                "lesson_page_start": artifact["lesson"]["page_start"],
                "lesson_page_end": artifact["lesson"]["page_end"],
                "extraction_confidence": artifact["extraction_confidence"],
                "warnings": artifact.get("warnings", []),
                "file_hash": artifact["source"]["file_hash"],
                "extractor": artifact["source"]["extractor"],
                "notes": result.notes,
            },
            artifacts=artifacts_written,
            duration_seconds=elapsed,
        )
