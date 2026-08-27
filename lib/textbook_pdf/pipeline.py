"""Orchestrated textbook PDF ingest pipeline.

Canonical Phase-1 flow (format-agnostic):

    PDF
      → extract pages
      → analyze format          (ALWAYS first decision input)
      → chunk                   (strategy from analysis)
      → embed chunks if needed  (analysis recommendation or force flag)
      → detect structure
      → select lesson
      → textbook_lesson artifact

Do not skip analysis. Different books use different layouts; structure
detection must adapt to the analysis profile.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from lib.textbook_pdf.analyze import PdfFormatAnalysis, analyze_pdf_format
from lib.textbook_pdf.artifact import build_textbook_lesson_artifact
from lib.textbook_pdf.chunking import TextChunk, build_chunks
from lib.textbook_pdf.embeddings import ChunkEmbeddingIndex, build_chunk_index
from lib.textbook_pdf.extractor import PdfDocument, get_extractor
from lib.textbook_pdf.select import select_lesson
from lib.textbook_pdf.structure import DetectedLesson, TextbookStructure, detect_textbook_structure
from lib.textbook_pdf.visual_inspection import inspect_visual_pages


@dataclass
class IngestResult:
    document: PdfDocument
    analysis: PdfFormatAnalysis
    chunks: list[TextChunk]
    embedding_index: Optional[ChunkEmbeddingIndex]
    structure: TextbookStructure
    lesson: DetectedLesson
    selection: dict
    artifact: dict[str, Any]
    embeddings_used: bool = False
    visual_data: Optional[dict] = None
    notes: list[str] = field(default_factory=list)


def ingest_textbook_pdf(
    pdf_path: str | Path,
    *,
    grade: Optional[str] = None,
    subject: Optional[str] = None,
    lesson: Optional[str] = None,
    lesson_number: Optional[int] = None,
    lesson_title: Optional[str] = None,
    unit_id: Optional[str] = None,
    extractor: str = "pymupdf",
    component_catalog: Optional[list[str]] = None,
    chunk_strategy: Optional[str] = None,
    use_embeddings: Optional[bool] = None,
    embedding_backend: str = "hashing",
    enable_visual_inspection: bool = True,
    force_visual_inspection: bool = False,
    vlm_backend: str = "gpt4o",
    visual_budget_limit: Optional[int] = None,
    visual_cache_dir: Optional[Path] = None,
) -> IngestResult:
    """Run the full analyze → chunk → (embed) → structure → select pipeline."""
    notes: list[str] = []

    # 1) Extract
    document = get_extractor(extractor).extract(Path(pdf_path))

    # 2) Analyze format BEFORE structure (mandatory)
    analysis = analyze_pdf_format(document)
    notes.append(
        f"Format analysis: toc={analysis.has_toc_signal}, "
        f"unit_naming={analysis.unit_naming}, "
        f"chunk={analysis.recommended_chunk_strategy}, "
        f"embeddings_recommended={analysis.recommended_use_embeddings}"
    )

    # 3) Chunk using analysis recommendation (unless overridden)
    strategy = chunk_strategy or analysis.recommended_chunk_strategy
    chunks = build_chunks(document, analysis, strategy=strategy)
    notes.append(f"Built {len(chunks)} chunks with strategy={strategy!r}")

    # 4) Embeddings if needed
    should_embed = (
        analysis.recommended_use_embeddings
        if use_embeddings is None
        else bool(use_embeddings)
    )
    embedding_index: Optional[ChunkEmbeddingIndex] = None
    embeddings_used = False
    if should_embed:
        embedding_index = build_chunk_index(chunks, backend=embedding_backend)
        embeddings_used = embedding_index.vectors.size > 0
        notes.append(
            f"Embeddings backend={embedding_index.backend} "
            f"vectors={embedding_index.vectors.shape[0]}x{embedding_index.dim} "
            f"reasons={analysis.embedding_reasons}"
        )
    else:
        notes.append("Embeddings skipped (not recommended for this PDF profile)")

    # 5) Structure detection (consumes analysis + chunks + optional embeddings)
    structure = detect_textbook_structure(
        document,
        grade=grade,
        subject=subject,
        component_catalog=component_catalog,
        analysis=analysis,
        chunks=chunks,
        embedding_index=embedding_index,
    )

    # 6) Select lesson
    selected, selection = select_lesson(
        structure,
        lesson_number=lesson_number,
        lesson_title=lesson_title,
        unit_id=unit_id,
        query=lesson,
        chunks=chunks,
        embedding_index=embedding_index,
    )

    # 6.5) Selective VLM inspection for visual content (diagrams, tables, etc.)
    visual_data: Optional[dict] = None
    if enable_visual_inspection:
        should_inspect = (
            force_visual_inspection
            or getattr(analysis, "recommended_visual_inspection", False)
            or _should_inspect_lesson(selected, analysis)
        )
        
        if should_inspect:
            visual_data = inspect_visual_pages(
                document=document,
                structure=structure,
                selected_lesson=selected,
                vlm_backend=vlm_backend,
                budget_limit=visual_budget_limit,
                cache_dir=visual_cache_dir,
            )
            
            if visual_data:
                notes.append(
                    f"Visual inspection: {len(visual_data)} pages inspected "
                    f"(backend={vlm_backend})"
                )

    # 7) Artifact
    artifact = build_textbook_lesson_artifact(
        document,
        structure,
        selected,
        selection=selection,
        grade=grade,
        subject=subject,
        analysis=analysis,
        chunks=chunks,
        embeddings_used=embeddings_used,
        visual_data=visual_data,
        pipeline_notes=notes,
    )

    return IngestResult(
        document=document,
        analysis=analysis,
        chunks=chunks,
        embedding_index=embedding_index,
        structure=structure,
        lesson=selected,
        selection=selection,
        artifact=artifact,
        embeddings_used=embeddings_used,
        visual_data=visual_data,
        notes=notes,
    )


def _should_inspect_lesson(lesson: DetectedLesson, analysis: PdfFormatAnalysis) -> bool:
    """Determine if lesson needs visual inspection.
    
    Args:
        lesson: Selected lesson
        analysis: PDF format analysis
    
    Returns:
        True if visual inspection recommended
    """
    # Check if lesson has visual-heavy components
    components = lesson.components or []
    visual_components = {"diagram", "table", "map", "timeline", "illustration", "chart", "graph"}

    for component in components:
        ctype = str(getattr(component, "type", "") or "").lower()
        if ctype in visual_components:
            return True

    if getattr(analysis, "image_heavy_ratio", 0) >= 0.4:
        return True

    return False
