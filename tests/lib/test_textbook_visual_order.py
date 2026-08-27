"""Unit titles must follow visual page order, not PDF text-frame order."""

from __future__ import annotations

from lib.textbook_pdf.extractor import NormalizedPage, TextLine, sort_lines_visual, text_from_lines
from lib.textbook_pdf.structure import _detect_components_in_range


def test_sort_lines_visual_heading_before_body():
    lines = [
        TextLine(text="Hopes & Dreams", y0=220, x0=230),
        TextLine(text="I want to", y0=280, x0=55),
        TextLine(text="Warm Up", y0=171, x0=124),
        TextLine(text="21", y0=753, x0=550),
        TextLine(text="Rockland- Class 4 - English (Volume - 2)", y0=766, x0=168),
    ]
    ordered = [ln.text for ln in sort_lines_visual(lines)]
    assert ordered[0] == "Warm Up"
    assert "Hopes & Dreams" in ordered
    assert ordered.index("Warm Up") < ordered.index("Hopes & Dreams")
    assert ordered.index("Hopes & Dreams") < ordered.index("I want to")


def test_same_row_is_left_to_right():
    lines = [
        TextLine(text="I will", y0=282.8, x0=343.3),
        TextLine(text="I want to", y0=282.8, x0=55.3),
    ]
    ordered = [ln.text for ln in sort_lines_visual(lines)]
    assert ordered == ["I want to", "I will"]


def test_footer_placed_unit_title_does_not_steal_next_page():
    """Simulate PyMuPDF stream order: body first, unit title last on the page."""
    p21 = NormalizedPage(
        page_number=21,
        raw_text="Hopes & Dreams\nI want to\nWarm Up\n21",
        char_count=40,
        text_extraction_confidence=0.95,
        is_image_heavy=False,
        cleaned_text=text_from_lines(
            sort_lines_visual(
                [
                    TextLine(text="Warm Up", y0=171, x0=124),
                    TextLine(text="Hopes & Dreams", y0=220, x0=230),
                    TextLine(text="I want to", y0=280, x0=55),
                ]
            )
        ),
        lines=sort_lines_visual(
            [
                TextLine(text="Warm Up", y0=171, x0=124),
                TextLine(text="Hopes & Dreams", y0=220, x0=230),
                TextLine(text="I want to", y0=280, x0=55),
            ]
        ),
        height=810,
        width=630,
    )
    p22 = NormalizedPage(
        page_number=22,
        raw_text="Read and Enjoy :\nIt is common for every one of us",
        char_count=50,
        text_extraction_confidence=0.95,
        is_image_heavy=False,
        cleaned_text="Read and Enjoy :\nIt is common for every one of us",
        lines=sort_lines_visual(
            [
                TextLine(text="Read and Enjoy :", y0=53, x0=53),
                TextLine(text="It is common for every one of us", y0=80, x0=53),
            ]
        ),
        height=810,
        width=630,
    )
    comps = _detect_components_in_range(
        [p21, p22],
        21,
        22,
        ["Warm Up", "Read and Enjoy"],
    )
    by_id = {c.id: c for c in comps}
    assert "Hopes & Dreams" in by_id["warm_up"].raw_text
    assert "I want to" in by_id["warm_up"].raw_text
    assert "It is common" not in by_id["warm_up"].raw_text
    assert "It is common" in by_id["read_and_enjoy"].raw_text
    assert "Hopes & Dreams" not in by_id["read_and_enjoy"].raw_text
