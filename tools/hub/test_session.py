"""Run: uvx --with flask --with waitress --with python-frontmatter --with fsrs==6.3.2 pytest -q tools/hub/test_session.py

The daily session reports due cards, starts preparing today's 5-question set once (not twice), and summarises today."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import hub  # noqa: E402

client = hub.app.test_client()


def test_session_prepares_the_set_once(monkeypatch):
    started = []

    def fake_start(title, prompt, kind, **k):
        started.append(kind)
        hub.JOBS["s1"] = {"id": "s1", "kind": kind, "status": "running", "started": 0}
        return "s1"
    monkeypatch.setattr(hub, "start_job", fake_start)
    monkeypatch.setattr(hub, "session_set", lambda: None)
    monkeypatch.setattr(hub, "bank_ready", lambda n=5: False)   # no verified bank: the set is written by a job
    try:
        a = client.get("/api/session").get_json()
        b = client.get("/api/session").get_json()
    finally:
        hub.JOBS.pop("s1", None)
    assert started == ["session_set"] and a["set_job"] == b["set_job"] == "s1"
    assert {"cards", "questions", "marks", "of", "test_runs", "topics"} <= set(a["today"])
    assert isinstance(a["cards_due"], int)
