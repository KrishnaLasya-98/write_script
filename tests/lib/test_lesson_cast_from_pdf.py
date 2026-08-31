"""Cast/locations come from the uploaded lesson text, not a previous PDF."""

from lib.educational_chapter.characters import build_lesson_cast


def test_new_pdf_names_are_detected_without_hardcoded_ravi_list():
    lesson = {
        "lesson": {"id": "lesson_09", "title": "A New Story"},
        "components": [
            {
                "id": "read_and_enjoy",
                "raw_text": (
                    "Priya and Sameer never expected a rainy school day to change. "
                    "Priya whispered, “Should we go inside?” Sameer nodded. "
                    "Priya and Sameer walked into the bakery."
                ),
            }
        ],
    }
    cast = build_lesson_cast(lesson)
    ids = set(cast["characters"])
    assert "CHAR_PRIYA" in ids
    assert "CHAR_SAMEER" in ids
    assert "CHAR_RAVI" not in ids
    loc_blob = " ".join(cast["locations"]).lower()
    assert "BAKERY" in " ".join(cast["locations"])
    assert "TUNNEL" not in loc_blob
    assert "GANGES" not in loc_blob
    assert "HERMITAGE" not in loc_blob


def test_dreams_passage_creates_teacher_and_boy_from_story():
    lesson = {
        "lesson": {"id": "lesson_9", "title": "Dreams"},
        "components": [
            {
                "id": "read_and_enjoy",
                "raw_text": (
                    "Once a teacher asked a boy, “what’s your dream”? "
                    "The boy replied, “To serve my country, Sir.” "
                    "First of all, proper planning."
                ),
            }
        ],
    }
    cast = build_lesson_cast(lesson)
    ids = set(cast["characters"])
    assert "CHAR_TEACHER" in ids
    assert "CHAR_BOY" in ids
    assert "CHAR_RAVI" not in ids
    assert "CHAR_AMAR" not in ids
    assert "CHAR_HOST" not in ids
    assert cast["host_id"] == "CHAR_TEACHER"
    assert cast["characters"]["CHAR_TEACHER"]["seed"] != build_lesson_cast(
        {**lesson, "lesson": {"id": "lesson_99", "title": "Dreams"}}
    )["characters"]["CHAR_TEACHER"]["seed"]


def test_glory_of_life_still_finds_swami_from_this_text():
    lesson = {
        "lesson": {"id": "lesson_10", "title": "The Glory of Life"},
        "components": [
            {
                "id": "read_and_enjoy",
                "raw_text": (
                    "Once there lived a monk on the banks of the Ganges. "
                    "A devotee asked the Swami where God is."
                ),
            }
        ],
    }
    cast = build_lesson_cast(lesson)
    ids = set(cast["characters"])
    assert "CHAR_SWAMI" in ids
    assert "CHAR_DEVOTEE" in ids
    assert any("GANGES" in lid or "HERMITAGE" in lid for lid in cast["locations"])
    devotee = cast["characters"]["CHAR_DEVOTEE"]["canonical_description"].lower()
    assert "mustache" not in devotee
    assert "beard" not in devotee
    for char in cast["characters"].values():
        assert "locked cast" not in str(char.get("canonical_description") or "").lower()
