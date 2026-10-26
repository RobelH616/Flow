"""Run: uvx --with flask --with waitress --with python-frontmatter --with fsrs==6.3.2 pytest -q tools/hub/test_followup.py

A follow-up on feedback resumes the same Claude session, keeps the page context, and restates the no-spoilers rule."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import hub  # noqa: E402

client = hub.app.test_client()


def test_followup_resumes_the_feedback_session(monkeypatch):
    started = {}
    monkeypatch.setattr(hub, "start_job", lambda title, prompt, kind, context="", resume=None, **kw: started.update(
        title=title, prompt=prompt, kind=kind, context=context, resume=resume, **kw) or "new1")
    monkeypatch.setitem(hub.JOBS, "rev1", {"id": "rev1", "kind": "check", "context": "problem:Practice/X/001",
                                           "session_id": "sess-abc", "status": "done"})
    r = client.post("/api/job/rev1/followup", json={"question": "Why is line 6 wrong?"}).get_json()
    assert r == {"job": "new1"}
    assert started["resume"] == "sess-abc" and started["context"] == "problem:Practice/X/001"
    assert started["kind"] == "followup" and started["extra"]["parent"] == "rev1"
    assert "Why is line 6 wrong?" in started["prompt"] and "show solution" in started["prompt"]


def test_empty_or_unknown(monkeypatch):
    monkeypatch.setitem(hub.JOBS, "rev2", {"id": "rev2", "kind": "check", "session_id": "s"})
    assert client.post("/api/job/rev2/followup", json={"question": " "}).status_code == 400
    assert client.post("/api/job/nope/followup", json={"question": "x"}).status_code == 404
