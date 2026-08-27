"""Build the textbook_lesson artifact dict from extraction + selection."""

from __future__ import annotations

from typing import Any, Optional

from lib.textbook_pdf.analyze import PdfFormatAnalysis
from lib.textbook_pdf.chunking import TextChunk
from lib.textbook_pdf.extractor import PdfDocument
from lib.textbook_pdf.structure import DetectedLesson, TextbookStructure


def build_textbook_lesson_artifact(
    document: PdfDocument,
    structure: TextbookStructure,
    lesson: DetectedLesson,
    *,
    selection: Optional[dict] = None,
    grade: Optional[str] = None,
    subject: Optional[str] = None,
    analysis: Optional[PdfFormatAnalysis] = None,
    chunks: Optional[list[TextChunk]] = None,
    embeddings_used: bool = False,
    visual_data: Optional[dict] = None,
    pipeline_notes: Optional[list[str]] = None,
) -> dict[str, Any]:
    """Assemble a schema-compatible textbook_lesson artifact."""
    warnings = list(structure.warnings)
    pdf_path = str(document.path)

    lesson_pages = [
        p
        for p in document.pages
        if lesson.page_start <= p.page_number <= lesson.page_end
    ]

    for page in lesson_pages:
        for w in page.warnings:
            warnings.append(f"page {page.page_number}: {w}")
        if page.text_extraction_confidence < 0.4:
            warnings.append(
                f"page {page.page_number}: low text extraction confidence "
                f"({page.text_extraction_confidence:.2f}); content not fabricated"
            )

    components = []
    for comp in lesson.components:
        pages = list(range(comp.page_start, comp.page_end + 1))
        components.append(
            {
                "id": comp.id,
                "label": comp.label,
                "type": comp.type,
                "pages": pages,
                "raw_text": comp.raw_text,
                "elements": [],
                "extraction_confidence": comp.extraction_confidence,
                "source": {
                    "pdf_path": pdf_path,
                    "page_start": comp.page_start,
                    "page_end": comp.page_end,
                },
            }
        )
        if not comp.raw_text.strip():
            warnings.append(
                f"component {comp.id!r} has empty raw_text "
                f"(pages {comp.page_start}-{comp.page_end})"
            )

    pages_out = []
    for page in lesson_pages:
        page_dict = {
            "page_number": page.page_number,
            "char_count": page.char_count,
            "text_extraction_confidence": page.text_extraction_confidence,
            "is_image_heavy": page.is_image_heavy,
            "raw_text": page.raw_text,
            "page_image_ref": page.page_image_ref,
            "page_image_path": page.page_image_path,
            "warnings": list(page.warnings),
        }
        
        # Add visual inspection data if available for this page
        if visual_data and page.page_number in visual_data:
            page_dict["visual_inspection"] = visual_data[page.page_number]
        
        pages_out.append(page_dict)

    # Lesson-scoped chunks for traceability / later retrieval
    lesson_chunks = []
    if chunks:
        for ch in chunks:
            if ch.page_end < lesson.page_start or ch.page_start > lesson.page_end:
                continue
            lesson_chunks.append(
                {
                    "id": ch.id,
                    "kind": ch.kind,
                    "heading": ch.heading,
                    "page_start": ch.page_start,
                    "page_end": ch.page_end,
                    "char_count": ch.char_count,
                    "extraction_confidence": ch.extraction_confidence,
                    "text": ch.text,
                }
            )

    page_confs = [p["text_extraction_confidence"] for p in pages_out]
    avg_page = sum(page_confs) / len(page_confs) if page_confs else 0.0
    overall = round(min(1.0, (lesson.confidence + avg_page) / 2), 3)

    analysis_dict = (
        analysis.to_dict()
        if analysis is not None
        else structure.analysis
    )

    notes = list(document.notes)
    if pipeline_notes:
        notes.extend(pipeline_notes)

    artifact: dict[str, Any] = {
        "version": "1.0",
        "source": {
            "pdf_path": pdf_path,
            "file_hash": document.file_hash,
            "page_count": document.page_count,
            "grade": grade or structure.grade,
            "subject": subject or structure.subject,
            "volume": structure.volume,
            "book_title": structure.book_title,
            "extractor": document.extractor_id,
            "extraction_notes": notes,
        },
        "analysis": analysis_dict,
        "lesson": {
            "id": lesson.id,
            "lesson_number": lesson.lesson_number,
            "title": lesson.title,
            "page_start": lesson.page_start,
            "page_end": lesson.page_end,
            "unit_id": lesson.unit_id,
            "selection": selection
            or {"by": "lesson_number", "query": str(lesson.lesson_number or "")},
        },
        "components": components,
        "chunks": lesson_chunks,
        "pages": pages_out,
        "warnings": warnings,
        "extraction_confidence": overall,
        "textbook_structure": {
            "toc_page": structure.toc_page,
            "chunk_strategy": structure.chunk_strategy,
            "embeddings_used": embeddings_used or structure.embeddings_used,
            "effective_catalog": structure.effective_catalog[:40],
            "lessons": [
                {
                    "id": L.id,
                    "lesson_number": L.lesson_number,
                    "title": L.title,
                    "page_start": L.page_start,
                    "page_end": L.page_end,
                    "unit_id": L.unit_id,
                    "detection_source": L.detection_source,
                    "confidence": L.confidence,
                }
                for L in structure.lessons
            ],
        },
        "metadata": {
            "pdf_metadata": document.metadata,
            "detection_source": lesson.detection_source,
            "embeddings_used": embeddings_used or structure.embeddings_used,
            "visual_inspection_enabled": visual_data is not None,
            "visual_inspection_page_count": len(visual_data) if visual_data else 0,
            "pipeline": [
                "extract",
                "analyze",
                "chunk",
                "embed_if_needed",
                "structure",
                "select",
                "visual_inspection" if visual_data else None,
            ],
        },
    }
    return artifact
