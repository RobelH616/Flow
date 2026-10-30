"""Run: uvx --with flask --with waitress --with python-frontmatter --with fsrs==6.3.2 pytest -q tools/hub/test_explanations_hub.py

Explanations the tutor gives on a topic are saved to that topic (Saved/Explanations/<Topic>.md, linked from the
topic's note) and listed on its page; quizzes and unrelated chats are not."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import hub  # noqa: E402

client = hub.app.test_client()


def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    monkeypatch.setattr(hub, "record", lambda *a, **k: None)
    hub._concept_cache.clear()
    c = tmp_path / "Modules" / "Mathematics A" / "Concepts"
    c.mkdir(parents=True)
    for n in ("Sets", "Sets of Sets", "Truth Tables"):
        (c / f"{n}.md").write_text(f"---\ntested: 0\n---\n# {n}\n\nBody.\n\n## Gaps\n-\n\n## Flashcards\nQ::A\n", encoding="utf-8")
    return c


def job(msg, result, topic, mode="auto", chat="2026-10-28 1200 chat"):
    return {"user_message": msg, "result": result, "topic": topic, "mode": mode, "chat_file": chat, "started": time.time(), "note": None}


def test_topic_is_given_named_or_none(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    p = "Modules/Mathematics A/Concepts/Truth Tables.md"
    assert hub.topic_for("anything", p) == p
    assert hub.topic_for("explain sets of sets please") == "Modules/Mathematics A/Concepts/Sets of Sets.md"   # not "Sets"
    assert hub.topic_for("compare Sets and Truth Tables") == ""            # two topics: don't guess
    assert hub.topic_for("how was your day") == ""
    assert hub.topic_for("x", "Progress/log.md") == ""                     # only concept notes count


def test_explanation_saved_linked_and_listed(tmp_path, monkeypatch):
    c = setup(tmp_path, monkeypatch)
    p = "Modules/Mathematics A/Concepts/Truth Tables.md"
    hub.append_chat_transcript(job("Explain Truth Tables step by step", "A **truth table** lists...", p, "teach"))
    hub.append_chat_transcript(job("why does row 3 come out false?", "Because p is false...", p))
    hub.append_chat_transcript(job("quiz me", "Q1: ...", p, "exam"))           # a quiz isn't an explanation
    f = tmp_path / "Saved" / "Explanations" / "Truth Tables.md"
    text = f.read_text(encoding="utf-8")
    assert text.count("\n## ") == 2 and "· Teach me" in text and "Q1:" not in text
    note = (c / "Truth Tables.md").read_text(encoding="utf-8")
    assert note.count("[[Saved/Explanations/Truth Tables|My saved explanations]]") == 1
    assert note.index("## Explanations") < note.index("## Gaps") and "Q::A" in note
    r = client.get("/api/topic/explanations?path=" + p).get_json()
    assert [x["kind"] for x in r["items"]] == ["Explanation", "Teach me"]          # newest first
    assert r["items"][1]["question"] == "Explain Truth Tables step by step" and r["items"][1]["answer"].startswith("A **truth table**")
    assert "From the chat" not in r["items"][0]["answer"]


def test_follow_ups_keep_the_chats_topic(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    started = []
    def fake_start(*a, **k):
        started.append(k)
        jid = f"t{len(started)}"
        hub.JOBS[jid] = {"chat_id": k.get("chat_id"), "started": time.time(), **k["extra"]}
        return jid
    monkeypatch.setattr(hub, "start_job", fake_start)
    monkeypatch.setattr(hub, "guard", lambda m: None)
    monkeypatch.setattr(hub.learner_profile, "profile", lambda *a: "")
    monkeypatch.setattr(hub.vault_index, "context", lambda *a: "")
    monkeypatch.setattr(hub, "topic_history_for", lambda *a: "")
    p = "Modules/Mathematics A/Concepts/Sets.md"
    r = client.post("/api/chat", json={"message": "Explain it step by step", "mode": "teach", "topic": p}).get_json()
    assert started[-1]["extra"]["topic"] == p
    client.post("/api/chat", json={"message": "I still don't get the second step", "chat_id": r["chat_id"]})
    assert started[-1]["extra"]["topic"] == p
    for j in ("t1", "t2"):
        hub.JOBS.pop(j, None)


def test_follow_up_finds_topic_from_earlier_message(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    started = []
    monkeypatch.setattr(hub, "start_job", lambda *a, **k: started.append(k) or "x9")
    monkeypatch.setattr(hub, "guard", lambda m: None)
    monkeypatch.setattr(hub.learner_profile, "profile", lambda *a: "")
    monkeypatch.setattr(hub.vault_index, "context", lambda *a: "")
    monkeypatch.setattr(hub, "topic_history_for", lambda *a: "")
    hub.JOBS["old1"] = {"chat_id": "c1", "started": 1.0, "user_message": "Explain Truth Tables step by step", "chat_file": "f"}
    hub.JOBS["x9"] = {}
    client.post("/api/chat", json={"message": "explain it more in depth", "chat_id": "c1"})
    assert started[-1]["extra"]["topic"] == "Modules/Mathematics A/Concepts/Truth Tables.md"
    for j in ("old1", "x9"):
        hub.JOBS.pop(j, None)
