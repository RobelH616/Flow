"""Lecture files open in the book reader with their own notes (run: uvx pytest tools/test_library_course.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import library as L  # noqa: E402

F = "Modules/Computer Architecture/Sources/Lectures/lec-04-2_n.pdf"


def vault(tmp_path):
    (tmp_path / F).parent.mkdir(parents=True)
    (tmp_path / F).write_bytes(b"%PDF-1.4")
    lec = tmp_path / "Modules/Computer Architecture/Lectures"
    lec.mkdir(parents=True)
    (lec / "L04 Sequential Logic.md").write_text('---\nsource: "week 4 lectures: sources lec-04-1_s/_n, lec-04-2_s/_n"\n---\n'
                                                 "# L04\n\n## Questions I still have\n- mine\n", encoding="utf-8")
    (lec / "L05 Verilog.md").write_text('---\nsource: "lec-05-1_s/_n"\n---\n# L05\n', encoding="utf-8")
    return tmp_path


def test_lecture_file_notes_drawings_and_position(tmp_path):
    v = vault(tmp_path)
    assert L.is_course(F) and not L.is_course("book.pdf") and not L.is_course("Modules/X/Sources/../../secret.pdf")
    assert L.lectures_using(v, F) == ["L04 Sequential Logic"]
    n = L.annotate(v, F, 3, "the latch holds its value")
    note = v / "Modules/Computer Architecture/Annotations/lec-04-2_n.md"
    assert n["note"] == note.relative_to(v).as_posix() and n["annotations"][0]["text"] == "the latch holds its value"
    raw = note.read_text(encoding="utf-8")
    assert "[[L04 Sequential Logic]]" in raw and "## Recommended chapters" not in raw and "## Annotations" in raw
    lec = (v / "Modules/Computer Architecture/Lectures/L04 Sequential Logic.md").read_text(encoding="utf-8")
    assert lec.count("[[Modules/Computer Architecture/Annotations/lec-04-2_n|lec-04-2_n]]") == 1 and "- mine" in lec
    L.annotate(v, F, 4, "second")   # the lecture's link isn't added twice
    assert (v / "Modules/Computer Architecture/Lectures/L04 Sequential Logic.md").read_text(encoding="utf-8").count("My annotations") == 1
    b = L.set_position(v, F, 7, 20)
    assert b["page"] == 7 and L.book(v, F)["page"] == 7 and "pages 7-7 of 20" in note.read_text(encoding="utf-8")
    r = L.save_ink(v, F, 7, [{"tool": "pen", "pts": [[0.1, 0.2, 0.5], [0.3, 0.4, 0.5]]}], b"\x89PNG fake")
    assert r["pages"] == [7] and (v / "Modules/Computer Architecture/Annotations/Ink/lec-04-2_n.pdf.json").exists()
    assert "![[lec-04-2_n p7.png]]" in note.read_text(encoding="utf-8")
    try:
        L.book(v, "Modules/Computer Architecture/Sources/missing.pdf")
        assert False
    except KeyError:
        pass
