"""Run: uvx pytest -q tools/hub/test_history.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from history import History  # noqa: E402


def test_undo_restores_changes_and_removes_created_files(tmp_path):
    note = tmp_path / "Modules" / "CA" / "Concepts" / "Sets.md"
    note.parent.mkdir(parents=True)
    note.write_text("original", encoding="utf-8")
    h = History(tmp_path)
    before = h.checkpoint("before")
    note.write_text("changed by the job", encoding="utf-8")
    made = tmp_path / "Papers" / "CA" / "Quiz.md"
    made.parent.mkdir(parents=True)
    made.write_text("new paper", encoding="utf-8")
    after = h.checkpoint("after")
    assert set(h.changed(before, after)) == {"Modules/CA/Concepts/Sets.md", "Papers/CA/Quiz.md"}
    r = h.undo(before, after, "test")
    assert note.read_text(encoding="utf-8") == "original"
    assert not made.exists()
    assert sorted(r["restored"]) == ["Modules/CA/Concepts/Sets.md", "Papers/CA/Quiz.md"]


def test_undo_keeps_files_the_student_edited_afterwards(tmp_path):
    note = tmp_path / "Sets.md"
    note.write_text("v1", encoding="utf-8")
    h = History(tmp_path)
    before = h.checkpoint("before")
    note.write_text("v2 by job", encoding="utf-8")
    after = h.checkpoint("after")
    note.write_text("v3 the student's own edit", encoding="utf-8")
    r = h.undo(before, after, "test")
    assert r["skipped"] == ["Sets.md"]
    assert note.read_text(encoding="utf-8") == "v3 the student's own edit"


def test_large_binaries_are_not_versioned(tmp_path):
    src = tmp_path / "Modules" / "CA" / "Sources" / "lec.pdf"
    src.parent.mkdir(parents=True)
    src.write_bytes(b"%PDF-1.4 big")
    h = History(tmp_path)
    assert "lec.pdf" not in h._git("ls-files")
