"""Run: uvx --with flask --with waitress --with python-frontmatter --with fsrs==6.3.2 pytest -q tools/hub/test_guard_hub.py

The hub declines assessed-coursework requests itself (no Claude job starts) and lets ordinary study through."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import hub  # noqa: E402

client = hub.app.test_client()
ENC = {"name": "Encrypt", "weight": "30%", "due": "2026-11-26", "triggers": ["encrypt coursework", "key_schedule"],
       "globs": ["**/encrypt_*.v"], "practice": ["Latches and Flip-Flops"]}


def setup(monkeypatch, tmp_path):
    started = []
    monkeypatch.setattr(hub, "modules", lambda: [{"name": "Computer Architecture", "assessed": [ENC], "deadlines": []}])
    monkeypatch.setattr(hub, "start_job", lambda *a, **k: started.append(a) or "claude-job")
    monkeypatch.setattr(hub, "save_jobs", lambda: None)
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    return started


def test_chat_about_coursework_is_declined_without_claude(monkeypatch, tmp_path):
    started = setup(monkeypatch, tmp_path)
    r = client.post("/api/chat", json={"message": "help me finish my Encrypt coursework"}).get_json()
    j = hub.JOBS[r["job"]]
    assert not started and j["status"] == "done" and j["declined"] == "Encrypt"
    assert "can't help with assessed work" in j["result"]


def test_hint_on_a_folder_holding_coursework_files_is_declined(monkeypatch, tmp_path):
    started = setup(monkeypatch, tmp_path)
    d = tmp_path / "Practice" / "Computer Architecture" / "009-x"
    d.mkdir(parents=True)
    (d / "encrypt_iter.v").write_text("module encrypt_iter(); endmodule", encoding="utf-8")
    r = client.post("/api/action", json={"action": "hint", "dir": "Practice/Computer Architecture/009-x"}).get_json()
    assert not started and hub.JOBS[r["job"]]["declined"] == "Encrypt"


def test_ordinary_problem_request_goes_through(monkeypatch, tmp_path):
    started = setup(monkeypatch, tmp_path)
    monkeypatch.setattr(hub, "vault_context_for", lambda *a: "")
    r = client.post("/api/action", json={"action": "problem", "module": "Computer Architecture", "topic": "Latches and Flip-Flops"}).get_json()
    assert r["job"] == "claude-job" and started
