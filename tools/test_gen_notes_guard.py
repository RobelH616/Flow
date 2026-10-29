"""gen_notes never writes a lecture up twice, and a forced rewrite keeps the student's fields (uvx pytest tools/test_gen_notes_guard.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import gen_notes as g  # noqa: E402


def lec(d: Path, name: str, source: str):
    (d / "Lectures").mkdir(parents=True, exist_ok=True)
    (d / "Lectures" / f"{name}.md").write_text(f'---\nsource: "{source}"\ntags: [lecture]\n---\n# {name}\n', encoding="utf-8")


def test_already_written_by_file_name_stem_and_shorthand(tmp_path):
    lec(tmp_path, "09-functions Functions", "the source named '09-functions.pdf'")
    lec(tmp_path, "W01 Sysadmin", "sources '01-sysadmin slides' and '01-sysadmin lab'")
    lec(tmp_path, "L11 Harvard", "week 11 lectures: sources lec-11-1_s/_n and lec-11-2_s/_n")
    lec(tmp_path, "C01 Intro", "C programming lecture 1 (COMS10016_01.pdf)")
    assert g.already_written(tmp_path, "?", ["S/09-functions.pdf"]) == "09-functions Functions"
    assert g.already_written(tmp_path, "?", ["S/01-sysadmin slides.pdf"]) == "W01 Sysadmin"
    assert g.already_written(tmp_path, "?", ["S/lec-11-2_n.pdf"]) == "L11 Harvard"
    assert g.already_written(tmp_path, "?", ["S/COMS10016_01.pdf"]) == "C01 Intro"
    for new in ("S/11-new.pdf", "S/lec-12-1_n.pdf", "S/COMS10016_10.pdf", "S/COMS10016_1.pdf", "S/slides.pdf"):
        assert g.already_written(tmp_path, "?", [new]) == "", new
    assert g.already_written(tmp_path, "the source named '09-functions.pdf'", []) == "09-functions Functions"


def test_forced_rewrite_keeps_student_fields(tmp_path):
    p = tmp_path / "L.md"
    p.write_text('---\ntitle: "T"\ntags: [lecture]\nweek: 4\norder: "04-x"\nstudied: 2026-10-20\n---\n# L\n\n## Concepts covered\n'
                 '- [[Old A]]\n- [[Old B]]\n\n## Questions I still have\n- why X?\n', encoding="utf-8")
    new = '---\ntitle: "T2"\ntags: [lecture]\n---\n# L\n\n## Concepts covered\n- [[New C]]\n- [[Old A]]\n\n## Questions I still have\n-\n'
    out = g.keep_from_old(p, new, ["New C", "Old A"])
    assert "studied: 2026-10-20" in out and "week: 4" in out and 'order: "04-x"' in out and 'title: "T2"' in out
    assert "- [[Old A]]\n- [[Old B]]\n- [[New C]]\n" in out and "- why X?" in out
