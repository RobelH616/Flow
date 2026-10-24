import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ask_course  # noqa: E402
import course_index  # noqa: E402


def test_quote_survives_pdf_line_breaks_and_ligatures():
    page = "The carry-out is discarded; this is signiﬁcant be-\ncause the result is   correct."
    assert ask_course.squash("this is significant because the result is correct") in ask_course.squash(page)


def test_invented_quote_is_not_matched():
    page = "Overflow occurs if both inputs have the same sign and the result differs."
    assert ask_course.squash("overflow occurs whenever the carry-out is 1") not in ask_course.squash(page)


def test_terms_drop_question_filler():
    assert course_index.terms("According to the lecture, what is a Karnaugh map?") == ["karnaugh", "map"]


def test_search_returns_pages_from_index():
    if not course_index.DB.exists():
        return
    hits = course_index.search("Computer Architecture", "Karnaugh map Gray code", 3, hybrid=False)
    assert hits and all(h["path"].startswith("Modules/Computer Architecture/") for h in hits)
