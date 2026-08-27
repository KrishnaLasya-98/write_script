"""Tests for Phase 1 PDF textbook ingestion (analyze → chunk → structure).

Uses the Class 4 English Volume 2 reference PDF when available.
Override with env OPENMONTAGE_REFERENCE_PDF.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

pymupdf = pytest.importorskip("pymupdf")

from tools.analysis.pdf_ingest import PdfIngest
from tools.base_tool import ToolStatus, ToolTier
from tools.tool_registry import ToolRegistry
from schemas.artifacts import validate_artifact
from lib.textbook_pdf import (
    analyze_pdf_format,
    build_chunks,
    build_chunk_index,
    detect_textbook_structure,
    get_extractor,
    ingest_textbook_pdf,
    select_lesson,
)
from lib.textbook_pdf.catalogs import catalog_for_subject, resolve_component_catalog

DEFAULT_REFERENCE_PDF = Path(
    r"c:\Users\user\Downloads\RPS - ENGLISH - CLASS 4 - VOLUME - 2 (2026) PRINTFILE-c.pdf"
)


def _reference_pdf() -> Path:
    env = os.environ.get("OPENMONTAGE_REFERENCE_PDF")
    if env:
        return Path(env)
    return DEFAULT_REFERENCE_PDF


@pytest.fixture(scope="module")
def pdf_path() -> Path:
    path = _reference_pdf()
    if not path.is_file():
        pytest.skip(f"Reference PDF not found: {path}")
    return path


@pytest.fixture(scope="module")
def ingest(pdf_path: Path):
    return ingest_textbook_pdf(
        pdf_path,
        grade="4",
        subject="English",
        lesson="Lesson 12",
    )


def test_contract_and_registry():
    tool = PdfIngest()
    info = tool.get_info()
    assert info["name"] == "pdf_ingest"
    assert info["capability"] == "analysis"
    assert info["tier"] == ToolTier.ANALYZE.value
    assert tool.get_status() == ToolStatus.AVAILABLE
    assert "analyze_pdf_format" in tool.capabilities
    assert "chunk_textbook" in tool.capabilities

    registry = ToolRegistry()
    registry.discover()
    assert registry.get("pdf_ingest") is not None


def test_analyze_runs_before_structure(pdf_path):
    document = get_extractor("pymupdf").extract(pdf_path)
    analysis = analyze_pdf_format(document)
    assert analysis.page_count >= 60
    assert analysis.has_toc_signal is True
    assert analysis.unit_naming in {"lesson", "mixed"}
    assert analysis.recommended_chunk_strategy in {
        "page",
        "sliding",
        "heading_aware",
    }
    chunks = build_chunks(document, analysis)
    assert len(chunks) >= analysis.page_count
    structure = detect_textbook_structure(
        document,
        grade="4",
        subject="English",
        analysis=analysis,
        chunks=chunks,
    )
    assert structure.analysis is not None
    assert structure.toc_page is not None


def test_subject_catalogs_differ():
    eng = set(catalog_for_subject("English"))
    math = set(catalog_for_subject("Math"))
    assert "Grammar" in eng
    assert "Word Problems" in math or "Try These" in math
    merged = resolve_component_catalog(subject="EVS", discovered=["Observe"])
    assert any(x.lower() == "observe" for x in merged)


def test_pipeline_lesson_12(ingest):
    art = ingest.artifact
    validate_artifact("textbook_lesson", art)
    assert art["analysis"]["has_toc_signal"] is True
    assert art["metadata"]["pipeline"][0:3] == ["extract", "analyze", "chunk"]
    assert art["lesson"]["lesson_number"] == 12
    assert "secret tunnel" in art["lesson"]["title"].lower()
    assert "school" in art["lesson"]["title"].lower()
    assert art["lesson"]["page_start"] == 48
    assert art["lesson"]["page_end"] == 60
    assert len(art.get("chunks") or []) >= 1
    labels = {c["label"].lower() for c in art["components"]}
    for required in ["warm up", "read and enjoy", "glossary", "self assessment"]:
        assert required in labels


def test_pipeline_lesson_9_visual_unit_order(pdf_path):
    """Unit titles in this book are drawn above the body but emitted last in
    the PDF text stream. Ingest must follow visual order so Warm Up / Speaking
    / Grammar do not swallow the next page.
    """
    result = ingest_textbook_pdf(
        pdf_path, grade="4", subject="English", lesson_number=9
    )
    art = result.artifact
    assert art["lesson"]["lesson_number"] == 9
    assert "dream" in art["lesson"]["title"].lower()
    by_id = {c["id"]: c for c in art["components"]}
    warm = by_id["warm_up"]["raw_text"]
    enjoy = by_id["read_and_enjoy"]["raw_text"]
    speaking = by_id["speaking"]["raw_text"]
    grammar = by_id["grammar"]["raw_text"]
    listening = by_id["listening"]["raw_text"]
    life = by_id["life_skills"]["raw_text"]
    assess = by_id["self_assessment"]["raw_text"]
    assert "Hopes & Dreams" in warm
    assert "I want to" in warm
    assert "To serve my country" in enjoy
    assert "Instruct your sister" in speaking
    assert "The pirates walk" not in speaking
    assert "The pirates walk" in grammar
    assert "Listen to a passage" in listening
    assert "time management" in life.lower()
    assert "Now I can" in assess


def test_lessons_7_and_12(ingest):
    nums = {L["lesson_number"] for L in ingest.artifact["textbook_structure"]["lessons"]}
    assert 7 in nums and 12 in nums


def test_select_by_number_vs_title(pdf_path):
    # Full ingest once for structure, then dual select
    base = ingest_textbook_pdf(
        pdf_path, grade="4", subject="English", lesson_number=12
    )
    by_title, sel = select_lesson(
        base.structure,
        query="The Secret Tunnel Under the School",
        chunks=base.chunks,
        embedding_index=base.embedding_index,
    )
    assert by_title.lesson_number == 12
    assert by_title.page_start == base.lesson.page_start


def test_tool_writes_analysis(pdf_path, tmp_path):
    out = tmp_path / "lesson12.json"
    analysis_out = tmp_path / "analysis.json"
    result = PdfIngest().execute(
        {
            "pdf_path": str(pdf_path),
            "grade": "4",
            "subject": "English",
            "lesson": "Lesson 12",
            "output_path": str(out),
            "analysis_output_path": str(analysis_out),
            "use_embeddings": True,
            "embedding_backend": "hashing",
        }
    )
    assert result.success, result.error
    assert analysis_out.is_file()
    analysis = json.loads(analysis_out.read_text(encoding="utf-8"))
    assert "recommended_chunk_strategy" in analysis
    data = json.loads(out.read_text(encoding="utf-8"))
    validate_artifact("textbook_lesson", data)
    assert data["metadata"]["pipeline"][1] == "analyze"


def test_hashing_embeddings_index(pdf_path):
    document = get_extractor("pymupdf").extract(pdf_path)
    analysis = analyze_pdf_format(document)
    chunks = build_chunks(document, analysis, strategy="page")
    index = build_chunk_index(chunks[:30], backend="hashing")
    assert index.vectors.shape[0] > 0
    hits = index.search("Secret Tunnel Under the School", top_k=3)
    assert hits


def test_missing_pdf_errors(tmp_path):
    result = PdfIngest().execute(
        {"pdf_path": str(tmp_path / "missing.pdf"), "lesson": "12"}
    )
    assert result.success is False
    assert "not found" in (result.error or "").lower()


def test_does_not_fabricate_when_no_selector(pdf_path):
    result = PdfIngest().execute({"pdf_path": str(pdf_path)})
    assert result.success is False
    assert "lesson" in (result.error or "").lower()
