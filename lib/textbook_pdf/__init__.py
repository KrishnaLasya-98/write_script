"""Textbook PDF ingestion: analyze → chunk → embed(if needed) → structure.

Pipeline shape (Phase 1):

    PDF → extract → analyze format → chunk → optional embeddings
        → structure detector → select lesson → textbook_lesson

No teaching planner, script, TTS, or render logic lives here.
"""

from __future__ import annotations

from lib.textbook_pdf.analyze import PdfFormatAnalysis, analyze_pdf_format
from lib.textbook_pdf.artifact import build_textbook_lesson_artifact
from lib.textbook_pdf.chunking import TextChunk, build_chunks
from lib.textbook_pdf.embeddings import ChunkEmbeddingIndex, build_chunk_index
from lib.textbook_pdf.extractor import (
    BasePdfExtractor,
    NormalizedPage,
    PdfDocument,
    get_extractor,
)
from lib.textbook_pdf.pipeline import IngestResult, ingest_textbook_pdf
from lib.textbook_pdf.select import select_lesson
from lib.textbook_pdf.structure import (
    DetectedLesson,
    TextbookStructure,
    detect_textbook_structure,
)

__all__ = [
    "BasePdfExtractor",
    "ChunkEmbeddingIndex",
    "DetectedLesson",
    "IngestResult",
    "NormalizedPage",
    "PdfDocument",
    "PdfFormatAnalysis",
    "TextChunk",
    "TextbookStructure",
    "analyze_pdf_format",
    "build_chunk_index",
    "build_chunks",
    "build_textbook_lesson_artifact",
    "detect_textbook_structure",
    "get_extractor",
    "ingest_textbook_pdf",
    "select_lesson",
]
