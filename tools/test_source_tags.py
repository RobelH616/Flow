"""Run: uvx pytest -q -p no:cacheprovider tools/test_source_tags.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import source_tags as st

PAGES = {("lec-03.pdf", 21): "Karnaugh Maps\nA K-map groups adjacent minterms; axes use Gray code order.",
         ("notes.md", 61): "## Pipes\nA pipe connects stdout of one command to stdin of the next."}


def lookup(file, page):
    name = Path(file).name.lower()
    if name.endswith(".md"):   # text files: the chunk that contains the line
        starts = [p for (f, p) in PAGES if f == name and p <= page]
        return PAGES[(name, max(starts))] if starts else None
    return PAGES.get((name, page))


def test_verified_course_tag_is_marked_and_keeps_a_real_heading():
    out, s = st.check("[course: lec-03.pdf p.21, Karnaugh maps] Axes use Gray code.", lookup, [["lec-03.pdf", 21]])
    assert out.startswith("[course ✓: lec-03.pdf p.21, Karnaugh maps]")
    assert (s["course"], s["verified"], s["unchecked"], s["missing"]) == (1, 1, 0, 0)


def test_real_page_not_quote_checked_is_cited_only_and_invented_heading_is_dropped():
    out, s = st.check("[course: lec-03.pdf p.21, Quine-McCluskey] text", lookup)
    assert out.startswith("[course: lec-03.pdf p.21] ")
    assert s["unchecked"] == 1 and s["verified"] == 0


def test_page_that_does_not_exist_is_no_longer_course_content():
    out, s = st.check("- [course: lec-03.pdf p.99] made up\n- [course: ghost.pdf p.1] also", lookup, [["lec-03.pdf", 21]])
    assert "[course" not in out and out.count("[generated: the cited source (") == 2
    assert s["missing"] == 2 and s["course"] == 0 and s["bad"] == ["lec-03.pdf p.99", "ghost.pdf p.1"]


def test_tag_without_a_page_cannot_be_checked_so_it_is_not_course():
    out, s = st.check("[course: the lecture notes] claim", lookup)
    assert out.startswith("[generated:") and s["missing"] == 1
    out, s = st.check("[course] claim", lookup)
    assert out.startswith("[generated:") and "no file and page given" in out


def test_several_sources_keep_the_real_ones_and_need_all_verified_for_the_tick():
    out, s = st.check("[course: lec-03.pdf p.21; ghost.pdf p.2; notes.md line 75, Pipes] x", lookup, [["lec-03.pdf", 21]])
    assert out.startswith("[course: lec-03.pdf p.21; notes.md line 75, Pipes] ")
    assert s["unchecked"] == 1 and s["bad"] == ["ghost.pdf p.2"]


def test_added_and_generated_are_counted_and_left_alone():
    text = "[added] background\n\n[generated] an example\n\nWhat is a K-map?"
    out, s = st.check(text, lookup)
    assert out == text and (s["added"], s["generated"], s["course"]) == (1, 1, 0)


def test_tags_inside_code_are_not_touched():
    text = "Write `[course: ghost.pdf p.1]` like this:\n```\n[course: ghost.pdf p.2]\n```"
    out, s = st.check(text, lookup)
    assert out == text and s["missing"] == 0


def test_file_name_matching_ignores_case_folders_and_formatting():
    out, s = st.check("[course: `Sources/LEC-03.pdf` p. 21] x", lookup, [["lec-03.pdf", 21]])
    assert out.startswith("[course ✓: ") and s["verified"] == 1


def test_verified_sources_are_read_from_ask_course_output():
    printed = ("VERIFIED (lecture files, 1/2 quotes checked word-for-word, 2026-11-15 10:00) · saved to [[x]]\n\nanswer\n\nSOURCES:\n"
               "[1] lec-03.pdf p.21: A K-map groups adjacent minterms\n[2] lec-04.pdf p.3 (quote NOT found, ignore it): nope\n"
               "[3] notes.md line 61: A pipe connects")
    assert st.verified_from(printed) == [["lec-03.pdf", 21], ["notes.md", 61]]


def test_checking_twice_changes_nothing_more():
    once, _ = st.check("[course: lec-03.pdf p.21] a\n[course: ghost.pdf p.1] b", lookup, [["lec-03.pdf", 21]])
    twice, _ = st.check(once, lookup, [["lec-03.pdf", 21]])
    assert once == twice


def test_badge_says_what_the_points_add_up_to():
    _, s = st.check("[course: lec-03.pdf p.21] a\n[added] b\n[course: ghost.pdf p.1] c", lookup, [["lec-03.pdf", 21]])
    assert st.badge(s) == "1 from your materials (quote-checked) · 1 AI-added · 1 AI-generated · 1 cited a page that doesn't exist (relabelled)"
