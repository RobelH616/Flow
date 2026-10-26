"""Run: uvx --with flask --with waitress --with python-frontmatter --with fsrs==6.3.2 pytest -q tools/hub/test_mock_hub.py

Mock exams: a ready mock starts instantly (clock recorded, next one prepared), submits mark instantly, and a mock
can't be marked twice (first attempts only)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import hub  # noqa: E402

client = hub.app.test_client()


def test_mock_start_submit_and_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    jobs = []
    monkeypatch.setattr(hub, "start_job", lambda *a, **k: jobs.append(a) or "job1")
    monkeypatch.setattr(hub.HISTORY, "checkpoint", lambda *a: None)
    c = tmp_path / "Modules" / "Software Tools" / "Concepts"
    c.mkdir(parents=True)
    (c / "Git Basics.md").write_text("---\nmastery:\ntested: 0\ntags: [concept, mastery/untested]\n---\n# Git\n\n## Gaps\n-\n", encoding="utf-8")
    (tmp_path / "Progress").mkdir()
    d = tmp_path / "Papers" / "Software Tools"
    (d / ".schemes").mkdir(parents=True)
    (d / "2026-10-27 Mock 1.md").write_text("---\nmodule: Software Tools\ntype: mock\nstatus: ready\ntime_limit: 60 min\ngenerated: 2026-10-27\n---\n"
                                            "Q1\n<!-- answer:Q1 -->\n\n<!-- /answer -->\n", encoding="utf-8")
    (d / ".schemes" / "2026-10-27 Mock 1 - key.json").write_text(json.dumps(
        {"scoring": {"abstain_letter": "E", "penalty_if_confirmed": 1}, "questions": {"Q1": {"answer": "B", "concepts": ["Git Basics"]}}}), encoding="utf-8")

    ms = {m["module"]: m for m in client.get("/api/mocks").get_json()}
    assert ms["Software Tools"]["ready"]["name"] == "2026-10-27 Mock 1"
    r = client.post("/api/mock/start", json={"module": "Software Tools"}).get_json()
    assert r["path"] == "Papers/Software Tools/2026-10-27 Mock 1.md"
    text = (d / "2026-10-27 Mock 1.md").read_text(encoding="utf-8")
    assert "status: in progress" in text and "started:" in text

    client.post("/api/paper/answers", json={"path": r["path"], "answers": {"Q1": "B"}, "meta": {"parts": {"Q1": {"confidence": "sure"}}}})
    out = client.post("/api/mock/submit", json={"path": r["path"]}).get_json()
    assert (out["got"], out["total"], out["pct"]) == (1, 1, 100)
    assert client.post("/api/mock/submit", json={"path": r["path"]}).status_code == 409
    assert client.post("/api/mock/start", json={"module": "Imperative and Functional Programming"}).status_code == 400
