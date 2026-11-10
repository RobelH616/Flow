"""Run: uvx --with flask --with waitress --with python-frontmatter --with fsrs==6.3.2 pytest -q tools/hub/test_drill_hub.py

Drill: questions come from the verified bank without their answers, an answer is marked instantly, logged, and
moves the learner model; the placement test only asks about topics with no evidence."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import hub  # noqa: E402
from learner import bank  # noqa: E402

client = hub.app.test_client()
PAGE = "A set is an unordered collection of distinct elements."


def item(stem, concept):
    return {"stem": stem, "options": {"A": "one", "B": "two", "C": "three", "D": "four"}, "answer": "B", "explain": "Because.",
            "concepts": [concept], "difficulty": 2, "traps": {"C": {"misconception": "sets-are-ordered", "why": "thinks order matters"}},
            "source": {"file": "07.pdf", "page": 3, "quote": PAGE}, "verification": {"solves": [{"by": "blind", "answer": "B"}]}}


def test_drill_flow(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    hub._model_cache.clear()
    hub._concept_cache.clear()
    c = tmp_path / "Modules" / "Maths" / "Concepts"
    c.mkdir(parents=True)
    for name in ("Sets", "Relations"):
        (c / f"{name}.md").write_text("---\nmodule: Maths\nprereqs:\nmastery:\ncode:\ntested: 0\nlast_tested:\ntags: [concept, mastery/untested]\n---\n"
                                      f"# {name}\n\n## Gaps\n-\n", encoding="utf-8")
    out = bank.admit(tmp_path, "Maths", [item("A question about sets and their elements?", "Sets"),
                                         item("A question about relations and their pairs?", "Relations")],
                     {"Sets", "Relations"}, lambda f, p: PAGE)
    assert len(out["admitted"]) == 2

    st = client.get("/api/drill/status").get_json()["modules"]
    assert st == [{"module": "Maths", "questions": 2, "covered": 2, "topics": 2, "untested": 2}]
    qs = client.post("/api/drill/start", json={"module": "Maths", "mode": "diagnostic"}).get_json()["questions"]
    assert len(qs) == 2 and all(set(q) == {"id", "stem", "options", "module"} for q in qs)        # no answers sent

    sets = next(q for q in qs if "sets" in q["stem"])
    r = client.post("/api/drill/answer", json={"module": "Maths", "id": sets["id"], "choice": "C", "confidence": "sure", "seconds": 9, "mode": "diagnostic"}).get_json()
    assert r["correct"] is False and r["answer"] == "B" and r["diagnosis"] == "thinks order matters" and r["estimate"] < 50
    rows = [json.loads(x) for x in (tmp_path / "Progress" / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    assert rows[0]["source"] == "diagnostic" and rows[0]["concepts"] == ["Sets"]
    assert json.loads((tmp_path / "Progress" / "mistakes.json").read_text(encoding="utf-8"))[0]["misconception"] == "sets-are-ordered"

    again = client.post("/api/drill/start", json={"module": "Maths", "mode": "diagnostic"}).get_json()["questions"]
    assert [q["id"] for q in again] == [q["id"] for q in qs if q["id"] != sets["id"]]             # Sets is no longer untested
    drill = client.post("/api/drill/start", json={"module": "Maths", "mode": "drill", "n": 5}).get_json()["questions"]
    assert sets["id"] not in [q["id"] for q in drill]                                             # not the same question twice in a day
    c = next(x for x in client.get("/api/concepts").get_json() if x["name"] == "Sets")
    assert c["est"] == r["estimate"] and c["evidence_days"] == 1
    assert client.post("/api/drill/start", json={"module": "Nope"}).status_code == 404
    assert client.post("/api/drill/answer", json={"module": "Maths", "id": "nope", "choice": "A"}).status_code == 404

    # the learn path: Sets has one wrong unaided answer (started); a topic's gate serves only that topic's questions
    p = client.get("/api/path?module=Maths").get_json()
    by = {t["name"]: t for t in p["topics"]}
    assert p["total"] == 2 and p["cleared"] == 0 and by["Sets"]["state"] == "started" and by["Relations"]["state"] == "new"
    assert "2 more questions" in by["Sets"]["need"] and p["next"] in ("Relations", "Sets") and p["preparing"] == []
    gate = client.post("/api/drill/start", json={"module": "Maths", "topic": "Relations", "n": 3}).get_json()["questions"]
    assert len(gate) == 1 and "relations" in gate[0]["stem"]
    assert client.post("/api/drill/start", json={"module": "Maths", "topic": "Sets", "n": 3}).get_json()["questions"] == []   # answered today
    assert client.get("/api/path?module=Nope").status_code == 404
    assert client.post("/api/path/prepare", json={"module": "Maths", "topics": []}).status_code == 400


def test_mixed_drill_session_and_lecture_ticked_when_its_topics_clear(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    monkeypatch.setattr(hub, "record", lambda *a, **k: None)
    monkeypatch.setattr(hub, "start_job", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Claude job when the bank can serve the session")))
    hub._model_cache.clear()
    hub._concept_cache.clear()
    names = {"A": ["Sets"], "B": ["Git"]}
    for mod, ts in names.items():
        c = tmp_path / "Modules" / mod / "Concepts"
        c.mkdir(parents=True)
        (tmp_path / "Modules" / mod / "Lectures").mkdir()
        for name in ts:
            (c / f"{name}.md").write_text("---\nmodule: x\nlecture: \"[[L1 " + mod + "]]\"\nprereqs:\nmastery:\ncode:\ntested: 0\nlast_tested:\ntags: [concept, mastery/untested]\n---\n"
                                          f"# {name}\n\n## Gaps\n-\n", encoding="utf-8")
        (tmp_path / "Modules" / mod / "Lectures" / f"L1 {mod}.md").write_text(f"---\nmodule: {mod}\norder: \"01\"\n---\n## Concepts covered\n- [[{ts[0]}]]\n", encoding="utf-8")
        qs = [item(f"{k} {mod} {ts[0]}?", ts[0]) for k in ("Define precisely what it means", "Which example below breaks the rule", "Compute the result step by step")]
        assert len(bank.admit(tmp_path, mod, qs, {"Sets", "Git"}, lambda f, p: PAGE)["admitted"]) == 3

    mixed = client.post("/api/drill/start", json={"module": "", "n": 4}).get_json()["questions"]
    assert len(mixed) == 4 and {q["module"] for q in mixed} == {"A", "B"}
    assert hub.bank_ready() and client.get("/api/session").get_json()["drill"] is True

    lec = tmp_path / "Modules" / "A" / "Lectures" / "L1 A.md"
    for q in [q for q in client.post("/api/drill/start", json={"module": "A", "topic": "Sets", "n": 3}).get_json()["questions"]][:2]:
        client.post("/api/drill/answer", json={"module": "A", "id": q["id"], "choice": "B"})
    assert "studied:" not in lec.read_text(encoding="utf-8")                       # two right answers: the gate is still shut
    left = [q for q in bank.load(tmp_path, "A") if not bank.history(hub.results.load(tmp_path), "A").get(q["id"])]
    client.post("/api/drill/answer", json={"module": "A", "id": left[0]["id"], "choice": "B"})
    assert "studied:" in lec.read_text(encoding="utf-8")                           # every testable topic of the lecture is cleared
    sched = {m["module"]: m for m in client.get("/api/schedule").get_json()["modules"]}
    assert sched["A"]["path"]["cleared"] == 1 and sched["A"]["path"]["total"] == 1
    assert client.get("/api/path?module=A").get_json()["sheets"] == {}       # no worksheet files in this vault
