"""Tests for tools/new_module.py + tools/modules.py (run: uvx pytest tools/test_new_module.py)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import modules  # noqa: E402
import new_module  # noqa: E402


def args(**kw):
    d = dict(name="Object-Oriented Programming and Algorithms", code="COMS10018", site="https://cs-uob.github.io/COMS10018/",
             year=1, tb=2, credits=20, language="java", week_pattern="", alias=["oop"], skill=["testing"])
    d.update(kw)
    return argparse.Namespace(**d)


def test_create_scaffolds_and_registers(tmp_path):
    out = new_module.create(args(), tmp_path, check_tools=False)
    m = tmp_path / "Modules" / "Object-Oriented Programming and Algorithms"
    ov = (m / "_Overview.md").read_text(encoding="utf-8")
    for line in ("code: COMS10018", "year: 1", "tb: 2", "credits: 20", "language: java", "deadlines: []", 'exam: ""'):
        assert line in ov
    assert "javac" in ov and all((m / d).is_dir() for d in ("Lectures", "Concepts", "Sources"))
    assert "status: pending" in (m / "Style guide.md").read_text(encoding="utf-8")
    reg = modules.load(tmp_path)["Object-Oriented Programming and Algorithms"]
    assert reg["tb"] == 2 and "oop" in reg["aliases"] and "coms10018" in reg["aliases"] and reg["skills"] == ["testing"]
    assert any("crawled" in line for line in out)


def test_create_refuses_existing_and_bad_code(tmp_path):
    new_module.create(args(), tmp_path, check_tools=False)
    for bad in (args(), args(name="X", code="oop")):
        try:
            new_module.create(bad, tmp_path, check_tools=False)
            assert False, "should refuse"
        except SystemExit:
            pass


def test_restyle_measures_lecture_code_and_fills_language(tmp_path):
    new_module.create(args(language=None), tmp_path, check_tools=False)
    m = tmp_path / "Modules" / "Object-Oriented Programming and Algorithms"
    code = m / "Sources" / "code"
    code.mkdir()
    for i in range(3):
        (code / f"Shape{i}.java").write_text(
            "// A shape.\npublic class Shape {\n    public int areaOf(int w) {\n        return w * w;\n    }\n}\n",
            encoding="utf-8")
    assert new_module.restyle("Object-Oriented Programming and Algorithms", tmp_path)
    g = (m / "Style guide.md").read_text(encoding="utf-8")
    assert "status: measured" in g and "**same line**" in g and "**4 spaces**" in g and "**camelCase**" in g
    assert "3 lecture java files" in g
    ov = (m / "_Overview.md").read_text(encoding="utf-8")
    assert "language: java" in ov and "javac" in ov
    assert modules.load(tmp_path)["Object-Oriented Programming and Algorithms"]["language"] == "java"


def test_restyle_leaves_hand_written_guide_alone(tmp_path):
    new_module.create(args(), tmp_path, check_tools=False)
    g = tmp_path / "Modules" / "Object-Oriented Programming and Algorithms" / "Style guide.md"
    g.write_text("# my own guide\n", encoding="utf-8")
    assert not new_module.restyle("Object-Oriented Programming and Algorithms", tmp_path)
    assert g.read_text(encoding="utf-8") == "# my own guide\n"


def test_week_of_never_guesses_from_lecture_numbers():
    assert modules.week_of({}, "Week 3 Inheritance") == 3
    assert modules.week_of({}, "W07 Testing") == 7
    assert modules.week_of({}, "L05 Generics") is None          # a lecture number is not a week
    assert modules.week_of({"week_pattern": r"L(\d+)"}, "L05 Generics") == 5
    assert modules.week_of({}, "Generics", "source: week-04/slides.pdf") == 4


def test_crawl_follows_site_pages_and_splits_login_files():
    pages = {
        "https://u.github.io/C/": '<a href="lectures.html">L</a> <a href="https://other.org/x.pdf">x</a>'
                                  '<a href="/C/elsewhere/y.pdf">y</a><a href="/other/page.html">p</a>',
        "https://u.github.io/C/lectures.html": '<a href="slides/week01.pdf">w1</a> <a href="code/Main.java">c</a>'
                                               ' https://www.ole.bris.ac.uk/bbcswebdav/courses/C_2026/content/notes/n1.pdf',
    }
    found = modules.crawl("https://u.github.io/C/", get=lambda u: pages[u].encode())
    assert found["public"] == ["https://other.org/x.pdf", "https://u.github.io/C/code/Main.java",
                               "https://u.github.io/C/elsewhere/y.pdf", "https://u.github.io/C/slides/week01.pdf"]
    assert found["login"] == ["https://www.ole.bris.ac.uk/bbcswebdav/courses/C_2026/content/notes/n1.pdf"]
    assert modules.dest_for("https://u.github.io/C/", found["public"][3]) == "slides/week01.pdf"
    assert modules.dest_for("https://u.github.io/C/", found["login"][0]) == "notes/n1.pdf"


def test_github_repo_detection():
    assert modules.github_repo("https://github.com/cs-uob/COMS10018") == "https://github.com/cs-uob/COMS10018.git"
    assert modules.github_repo("https://cs-uob.github.io/COMS10018/") is None


def test_sharepoint_share_links_are_normalised():
    page = '<a href="https://uob.sharepoint.com/:f:/r/teams/T/Class%20Materials/la/l1.pdf?d=x">a</a>'
    found = modules.crawl("https://u.github.io/C/", get=lambda u: page.encode())
    assert found["login"] == ["https://uob.sharepoint.com/teams/T/Class%20Materials/la/l1.pdf"]
