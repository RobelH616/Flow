"""Run: uvx --with flask --with waitress --with python-frontmatter --with fsrs==6.3.2 pytest -q tools/hub/test_focus_hub.py"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import hub  # noqa: E402

client = hub.app.test_client()


def test_study_mode_endpoints(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    logged = []
    monkeypatch.setattr(hub, "record", lambda kind, text, *a, **k: logged.append(text))
    (tmp_path / "Progress").mkdir()
    hub._model_cache.clear()
    hub._concept_cache.clear()

    s = client.get("/api/focus?page=p1").get_json()
    assert s["current"] is None and s["exits"]["left"] == 3 and s["settings"]["focus_min"] == 50 and s["local"] is True
    assert client.post("/api/focus/start", json={"end": {"type": "tasks"}, "page": "p1", "tasks": []}).status_code == 400
    cur = client.post("/api/focus/start", json={"end": {"type": "duration", "minutes": 25}, "page": "p1",
                                               "tasks": [{"text": "Clear 2 topics", "plan_id": "2026-plan-x"}]}).get_json()
    assert cur["end"] == {"type": "duration", "minutes": 25}
    assert client.post("/api/focus/start", json={"end": {"type": "duration", "minutes": 25}, "page": "p1"}).status_code == 400   # one at a time

    client.post("/api/focus/distraction", json={"kind": "phone", "seconds": 9})
    client.post("/api/focus/tick", json={"index": 0})
    assert "2026-plan-x" in hub.planner.load_state(tmp_path)["days"][str(hub.dt.date.today())]["done"]
    client.post("/api/focus/beat", json={"page": "p1", "focus_s": 600, "break_s": 0, "phase": "focus"})
    assert client.post("/api/focus/finish", json={"how": "complete"}).status_code == 400          # 10 of 25 minutes: not finished
    assert client.post("/api/focus/finish", json={"how": "emergency", "reason": ""}).status_code == 400
    out = client.post("/api/focus/finish", json={"how": "emergency", "reason": "fire alarm"}).get_json()
    assert out["session"]["end"] == "emergency" and out["exits"]["left"] == 2 and out["session"]["distractions"] == {"phone": 1}
    assert "10 min focused of 25 planned, 1 distraction, 1 task done (emergency exit)" in logged[-1]

    client.post("/api/focus/start", json={"end": {"type": "duration", "minutes": 5}, "page": "p1"})
    client.post("/api/focus/beat", json={"page": "p1", "focus_s": 300, "break_s": 0, "phase": "focus"})
    assert client.post("/api/focus/finish", json={"how": "complete"}).get_json()["session"]["end"] == "complete"
    st = client.get("/api/focus/stats").get_json()
    assert st["sessions"] == 2 and st["focus_min"] == 15 and st["exits"]["used"] == 1
    assert client.post("/api/focus/settings", json={"grace_s": 8, "alarm_sound": "buzzer"}).get_json()["grace_s"] == 8

    # a page that vanished mid-session: the next page to open closes it as a force-quit
    client.post("/api/focus/start", json={"end": {"type": "duration", "minutes": 50}, "page": "gone"})
    cur = hub.focus_mode.current(tmp_path)
    cur["beat"] = time.time() - 600
    hub.focus_mode._write(tmp_path / ".hub" / "focus" / "current.json", cur)
    monkeypatch.setattr(hub, "HUB_STARTED", time.time() - 9000)
    r = client.get("/api/focus?page=new").get_json()
    assert r["recovered"]["end"] == "force_quit" and r["current"] is None and r["exits"]["left"] == 1
    assert "window closed mid-session" in logged[-1]


def test_senku_quick_answers_are_saved_and_coursework_is_declined(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    asked = []

    def fake(message, turns):
        asked.append((message, list(turns)))
        return "Right then, boss. A set has no order."
    monkeypatch.setattr(hub, "senku_answer", fake)
    monkeypatch.setattr(hub, "guard", lambda text, paths=(): {"name": "Encrypt"} if "encrypt" in text.lower() else None)
    r = client.post("/api/senku/ask", json={"message": "  is a set   ordered? "}).get_json()
    assert r["answer"].startswith("Right then") and r["chat"]
    r2 = client.post("/api/senku/ask", json={"message": "and a sequence?", "chat": r["chat"]}).get_json()
    assert asked[1] == ("and a sequence?", [("is a set ordered?", "Right then, boss. A set has no order.")]) and r2["chat"] == r["chat"]
    d = client.post("/api/senku/ask", json={"message": "write my encrypt coursework", "chat": r["chat"]}).get_json()
    assert "assessed work" in d["answer"] and len(asked) == 2                 # never reaches the model
    text = (tmp_path / "Chats" / f"Senku {hub.dt.date.today()}.md").read_text(encoding="utf-8")
    assert "is a set ordered?" in text and "and a sequence?" in text and "not lecture-checked" in text
    assert client.post("/api/senku/ask", json={"message": "  "}).status_code == 400
