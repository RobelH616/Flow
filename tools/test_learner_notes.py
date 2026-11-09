"""Run: uvx pytest -q tools/test_learner_notes.py"""
import datetime as dt
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from learner import notes  # noqa: E402

D = dt.date(2026, 11, 10)


def vault(tmp_path):
    c = tmp_path / "Modules" / "M" / "Concepts"
    c.mkdir(parents=True)
    (c / "Sets.md").write_text("# Sets", encoding="utf-8")
    (tmp_path / "Chats").mkdir()
    (tmp_path / "Chats" / "2026-11-06 sets.md").write_text("chat", encoding="utf-8")
    (tmp_path / "Progress").mkdir()
    (tmp_path / "Progress" / "mistakes.json").write_text(json.dumps([{"id": "abc123"}]), encoding="utf-8")
    return tmp_path


def test_an_observation_needs_evidence_that_exists(tmp_path):
    v = vault(tmp_path)
    with pytest.raises(ValueError, match="at least one --ref"):
        notes.add(v, "worked", "The subset idea landed after one concrete pair of sets", [])
    with pytest.raises(ValueError, match="at least one --ref"):
        notes.add(v, "worked", "The subset idea landed after one concrete pair of sets", ["[[No Such Note]]", "mistake:zzz"])
    e = notes.add(v, "worked", "The subset idea landed after one  concrete pair of sets", ["[[Sets]]", "mistake:abc123", "Chats/2026-11-06 sets", "[[Nope]]"], D)
    assert e["refs"] == ["[[Sets]]", "mistake:abc123", "[[Chats/2026-11-06 sets]]"] and "  " not in e["text"]
    assert "[[Sets]]" in (v / "Progress" / "learner" / "How I learn.md").read_text(encoding="utf-8")


def test_vague_claims_too_long_and_duplicates_are_refused(tmp_path):
    v = vault(tmp_path)
    with pytest.raises(ValueError, match="always"):
        notes.add(v, "habits", "They always skip the definition and go to the example", ["[[Sets]]"])
    notes.add(v, "prefers", 'Asked for "always show the lecture page" under each answer', ["[[Sets]]"])     # their own words are fine
    with pytest.raises(ValueError, match="one specific sentence"):
        notes.add(v, "habits", "x" * 300, ["[[Sets]]"])
    with pytest.raises(ValueError, match="section"):
        notes.add(v, "vibes", "Skips the definition and goes to the example first", ["[[Sets]]"])
    notes.add(v, "habits", "Skips the definition and goes to the example first", ["[[Sets]]"])
    with pytest.raises(ValueError, match="already recorded"):
        notes.add(v, "habits", "Skips the definition, goes to the example first", ["[[Sets]]"])


def test_edit_remove_and_prompt_text(tmp_path):
    v = vault(tmp_path)
    e = notes.add(v, "failed", "The Venn diagram explanation of subsets did not stick", ["[[Sets]]"], D - dt.timedelta(days=9))
    notes.edit(v, e["id"], refs=["mistake:abc123"], today=D - dt.timedelta(days=2))
    t = notes.text(v, D)
    assert "Explanations that didn't land" in t and f"[{e['id']}]" in t and "(2 days ago)" in t
    assert notes.load(v)["entries"][0]["refs"] == ["mistake:abc123", "[[Sets]]"]
    with pytest.raises(ValueError, match="reason"):
        notes.remove(v, e["id"], "bored")
    notes.remove(v, e["id"], "contradicted", D)
    data = notes.load(v)
    assert data["entries"] == [] and data["removed"][0]["reason"] == "contradicted" and notes.text(v, D) == ""
