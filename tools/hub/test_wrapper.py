"""Run: uvx --with flask --with waitress --with python-frontmatter --with fsrs==6.3.2 pytest -q tools/hub/test_wrapper.py

Exam wrapper: saved after a marked paper, read back by the paper page, and passed to the tutor's student profile."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import hub  # noqa: E402
import learner_profile  # noqa: E402

client = hub.app.test_client()


def test_wrapper_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    monkeypatch.setattr(hub, "WRAPPERS", tmp_path / "Progress" / "wrappers.jsonl")
    (tmp_path / "Progress").mkdir()
    d = tmp_path / "Papers" / "Mathematics A"
    d.mkdir(parents=True)
    (d / "Quiz 1.md").write_text("---\nmodule: Mathematics A\nstatus: marked\nscore: 62\n---\nx", encoding="utf-8")
    path = "Papers/Mathematics A/Quiz 1.md"
    assert client.get("/api/paper/wrapper", query_string={"path": path}).get_json() == {}
    r = client.post("/api/paper/wrapper", json={"path": path, "prepare": "re-read notes", "lost": "proof steps",
                                                "change": "do two timed proofs a day"}).get_json()
    assert r["score"] == 62 and r["module"] == "Mathematics A"
    assert client.get("/api/paper/wrapper", query_string={"path": path}).get_json()["change"] == "do two timed proofs a day"
    prof = learner_profile.profile(tmp_path, "Mathematics A")
    assert "do two timed proofs a day" in prof and "Quiz 1 (62%)" in prof
