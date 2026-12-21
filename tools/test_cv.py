"""Phase 8: the tailored CV (tools/cv.py) only uses evidence and never invents or inflates (the gate)."""
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import cv  # noqa: E402


def vault(tmp_path):
    (tmp_path / "Progress").mkdir()
    rows = [{"at": "2026-11-02 10:00", "kind": "tutor", "text": "Talked with the tutor about: recursion"},
            {"at": "2026-11-03 10:00", "kind": "paper", "text": "Marked paper: 5/6 over 6 parts (Computer Architecture)"},
            {"at": "2026-11-04 10:00", "kind": "roadmap", "text": "Add: read a book"},
            {"at": "2026-11-05 10:00", "kind": "reading", "text": "Read 40 pages of Learn You a Haskell"}]
    (tmp_path / "Progress" / "journal.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    p = tmp_path / "Projects" / "micrograd"
    p.mkdir(parents=True)
    (p / "README.md").write_text("---\nlanguage: python\n---\n# Build micrograd\n\n## Milestones\n- [x] Value class with backprop\n- [x] MLP trains on moons\n- [ ] Write-up\n")
    m = tmp_path / "Modules" / "Software Tools"
    m.mkdir(parents=True)
    (m / "_Overview.md").write_text("---\ncode: COMS10012\n---\n")
    return tmp_path


def test_evidence_is_what_they_did_not_claude_or_plans(tmp_path):
    ev = cv.evidence(vault(tmp_path))
    texts = " | ".join(e["text"] for e in ev)
    assert "tutor" not in texts and "Add: read a book" not in texts
    assert "Marked paper: 5/6" in texts and "2 milestones done" in texts and "Software Tools (COMS10012)" in texts


def test_gate_drops_invented_numbers_claims_and_uncited_lines():
    ev = [{"id": "e1", "text": "Project 'Build micrograd' (python): 2 milestones done: Value class with backprop", "skills": ["python"]},
          {"id": "e2", "text": "Read 40 pages of Learn You a Haskell", "skills": []}]
    draft = {"summary": {"text": "First-year student who builds things from scratch.", "evidence": ["e1"]},
             "sections": [{"title": "Projects", "bullets": [
                 {"text": "Built an autograd engine in Python with backprop (2 milestones)", "evidence": ["e1"]},
                 {"text": "Built an autograd engine used by 500 students", "evidence": ["e1"]},
                 {"text": "Led a team building micrograd", "evidence": ["e1"]},
                 {"text": "Expert in Haskell", "evidence": ["e2"]},
                 {"text": "Interned at a bank", "evidence": []}]}],
             "skills": [{"name": "Python", "evidence": ["e1"]}, {"name": "Rust", "evidence": ["e1"]}]}
    g = cv.gate(draft, ev, "")
    kept = [b["text"] for s in g["sections"] for b in s["bullets"]]
    assert kept == ["Built an autograd engine in Python with backprop (2 milestones)"]
    why = {d["text"]: d["why"] for d in g["dropped"]}
    assert "500" in why["Built an autograd engine used by 500 students"][0]
    assert any("led" in w for w in why["Led a team building micrograd"])
    assert any("expert" in w for w in why["Expert in Haskell"])
    assert why["Interned at a bank"] == ["cites no evidence"]
    assert [k["name"] for k in g["skills"]] == ["Python"] and "Skill: Rust" in why


def test_make_copies_the_profile_never_fills_it_and_shows_the_evidence(tmp_path):
    v = vault(tmp_path)
    seen = {}

    def caller(system, prompt, schema):
        seen["prompt"] = prompt
        ids = [l.split()[0] for l in prompt.split("Evidence (id [kind date] what they did):\n")[1].splitlines()]
        return {"summary": {"text": "Student building ML projects from scratch.", "evidence": ids[:1]},
                "sections": [{"title": "Projects", "bullets": [{"text": "Built micrograd in Python: Value class with backprop", "evidence": ids},
                                                               {"text": "Won a hackathon", "evidence": ids[:1]}]}],
                "skills": [{"name": "Python", "evidence": ids}]}
    r = cv.make(v, "ML engineering internship", "ML intern", caller=caller, today=dt.date(2027, 1, 5))
    prof = (v / "Careers" / "CV profile.md").read_text(encoding="utf-8")
    assert "## Name\n\n## Contact" in prof                               # created blank, never filled in
    text = (v / r["path"]).read_text(encoding="utf-8")
    assert "Built micrograd in Python" in text and "Won a hackathon" not in text.split("## Left out")[0]
    assert "## Evidence behind each line" in text and "## Left out" in text and r["dropped"] == 1
    assert "(your name: add it in Careers/CV profile.md)" in text and not r["profile_filled"]
    assert "tutor" not in seen["prompt"]
