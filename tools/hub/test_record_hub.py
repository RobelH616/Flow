"""The record of everything (journal + portfolio), changing the plan by command (roadmap, timetable, deadlines,
lectures studied), book notes (annotations, flags, recommended chapters), code folders as repos, and catch-up
sessions in Today's plan."""
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hub  # noqa: E402
import coding  # noqa: E402
import journal  # noqa: E402
import library  # noqa: E402
import planner  # noqa: E402
import roadmap  # noqa: E402
import timetable  # noqa: E402

client = hub.app.test_client()


def vault(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    monkeypatch.setattr(hub, "index_library", lambda: None)
    (tmp_path / "Progress").mkdir()
    (tmp_path / "Progress" / "Roadmap.md").write_text(
        "---\nterms: []\n---\n# R\n\n## Term-by-term plan\n\n### Year 1, autumn\n- [ ] Build micrograd\n\n"
        "### Year 1, spring\n- [ ] Start *Mathematics for Machine Learning* chapters 2–3\n\n## Reading list\n\n### Books\n- [ ] Book one\n",
        encoding="utf-8")
    return tmp_path


def test_journal_lines_grow_by_key_and_feed_the_portfolio(tmp_path, monkeypatch):
    v = vault(tmp_path, monkeypatch)
    journal.log(v, "reading", "Read MML: pages 10-12 of 400", "Library/Notes/MML.md", key="read-mml")
    journal.log(v, "reading", "Read MML: pages 10-30 of 400", "Library/Notes/MML.md", key="read-mml")
    journal.log(v, "coding", "Solved Two Sum (LeetCode)", "Coding/leetcode/two-sum/notes.md", ("dsa",))
    day = (v / "Journal" / f"{dt.date.today()}.md").read_text(encoding="utf-8")
    assert day.count("Read MML") == 1 and "pages 10-30" in day and "#skill/dsa" in day and "[[Library/Notes/MML|MML]]" in day
    assert len(journal.load(v)) == 2
    p = journal.write_portfolio(v)
    assert "## Skills" in p and "Solved Two Sum" in p and "## Month by month" in p and "Reading" in p


def test_roadmap_changes_by_task_text_keep_everything_else(tmp_path, monkeypatch):
    v = vault(tmp_path, monkeypatch)
    rm = v / "Progress" / "Roadmap.md"
    roadmap.add(rm, "Read Learn You a Haskell chapters 1-6 (Y1 autumn)", after="Build micrograd")
    roadmap.add(rm, "Kaggle project", section="Term", sub="Year 1, spring")
    roadmap.move(rm, "Book one", section="Term", sub="Year 1, autumn")
    roadmap.tick(rm, "learn you a haskell")
    ts = roadmap.tasks(rm.read_text(encoding="utf-8"))
    assert [t["text"] for t in ts if t["h3"] == "Year 1, autumn"] == ["Build micrograd", "Read Learn You a Haskell chapters 1-6 (Y1 autumn)", "Book one"]
    assert next(t for t in ts if "Haskell" in t["text"])["done"]
    assert [t["text"] for t in ts if t["h3"] == "Year 1, spring"][-1] == "Kaggle project"
    try:
        roadmap.find(ts, "o")
        raise AssertionError("an ambiguous name must not match")
    except ValueError:
        pass


def test_timetable_and_deadlines(tmp_path, monkeypatch):
    v = vault(tmp_path, monkeypatch)
    w = client.get("/api/timetable").get_json()
    assert any(b["what"] == "Maths A lecture" and b["day"] == "Mon" for b in w["blocks"])   # seeded from the unit site
    w = client.post("/api/timetable", json={"day": "Mon", "time": "16-18", "what": "IFP pointers"}).get_json()
    assert any(b["time"] == "16:00-18:00" and not b["uni"] for b in w["blocks"]) and "IFP pointers" in w["changes"][-1]
    assert client.post("/api/timetable", json={"day": "Mon", "time": "nope", "what": "x"}).status_code == 400
    w = client.post("/api/timetable", json={"day": "Mon", "time": "16:00-18:00", "remove": True}).get_json()
    assert not any(b["time"] == "16:00-18:00" for b in w["blocks"])
    m = v / "Modules" / "Software Tools"
    m.mkdir(parents=True)
    (m / "_Overview.md").write_text("---\ncode: COMS10012\n---\n# ST\n", encoding="utf-8")
    timetable.add_deadline(v, "Software Tools", "TB1 test", "2026-12-10", "50%")
    assert hub.modules()[0]["deadlines"][0]["name"] == "TB1 test"
    assert "Timetable: removed Mon 16:00-18:00" in (v / "Journal" / f"{dt.date.today()}.md").read_text(encoding="utf-8")


def test_book_note_annotations_flags_and_roadmap_chapters(tmp_path, monkeypatch):
    v = vault(tmp_path, monkeypatch)
    b = library.add(v, "mml-book.pdf", b"%PDF-1.4", "Mathematics for Machine Learning")
    n = client.get("/api/library/note?file=mml-book.pdf").get_json()
    assert [r["chapter"] for r in n["recommended"]] == ["2", "3"] and n["note"] == "Library/Notes/Mathematics for Machine Learning.md"
    n = client.post("/api/library/annotate", json={"file": b["file"], "page": 12, "text": "basis = independent + spanning"}).get_json()
    assert n["annotations"][0]["page"] == 12
    n = client.post("/api/library/annotate", json={"file": b["file"], "page": 12, "at": n["annotations"][0]["at"], "remove": True}).get_json()
    assert n["annotations"] == []
    n = client.post("/api/library/flag", json={"file": b["file"], "page": 34, "chapter": "3 Analytic Geometry", "why": "for the exam"}).get_json()
    assert n["flags"][0]["chapter"] == "3 Analytic Geometry"
    client.post("/api/library/position", json={"file": b["file"], "page": 40, "pages": 400})
    assert "pages 40-40 of 400" in (v / n["note"]).read_text(encoding="utf-8")
    assert "Read Mathematics for Machine Learning: pages 40-40 of 400" in (v / "Journal" / f"{dt.date.today()}.md").read_text(encoding="utf-8")
    library.retitle(v, b["file"], "MML (Deisenroth, Faisal, Ong)")
    assert (v / "Library" / "Notes" / "MML (Deisenroth, Faisal, Ong).md").exists() and not (v / n["note"]).exists()
    rm = client.get("/api/roadmap").get_json()
    assert rm["tasks"][0]["books"] == []


def test_code_folders_are_repos_named_by_the_student(tmp_path, monkeypatch):
    v = vault(tmp_path, monkeypatch)
    f = client.post("/api/coding/folder", json={"name": "ML from Scratch", "description": "My experiments"}).get_json()
    assert f["slug"] == "ml-from-scratch" and coding.repo_name("ml-from-scratch") == "ml-from-scratch" and coding.repo_name("leetcode") == "leetcode-solutions"
    assert client.post("/api/coding/folder", json={"name": "leetcode"}).status_code == 400
    d = client.post("/api/coding/folder/project", json={"folder": f["slug"], "name": "Linear regression", "language": "python"}).get_json()["dir"]
    assert d == "Coding/ml-from-scratch/linear-regression"
    pj = client.get(f"/api/project?dir={d}").get_json()
    assert pj["kind"] == "folder" and pj["folder"]["title"] == "ML from Scratch"
    g = client.get(f"/api/project/git?dir={d}").get_json()
    assert g["repo_name"] == "ml-from-scratch" and "name=ml-from-scratch" in g["new_repo"]
    library.add(v, "udl.pdf", b"%PDF-1.4", "Understanding Deep Learning")
    d2 = client.post("/api/coding/folder/project", json={"book": "udl.pdf", "page": 57, "name": "p57 backprop"}).get_json()["dir"]
    assert d2.startswith("Coding/understanding-deep-learning/") and "book_page: 57" in (v / d2 / "README.md").read_text(encoding="utf-8")
    assert [x["slug"] for x in client.get("/api/coding/folders").get_json()] == ["ml-from-scratch", "understanding-deep-learning"]


def test_catch_up_lectures_come_first_in_todays_plan():
    lec = [{"module": "Computer Architecture", "name": "L04 Sequential Logic", "path": "Modules/CA/Lectures/L04.md", "week": 4, "date": "2026-10-12", "behind": 2},
           {"module": "Computer Architecture", "name": "L05 Verilog", "path": "Modules/CA/Lectures/L05.md", "week": 5, "date": "2026-10-19", "behind": 2},
           {"module": "Mathematics A", "name": "10 Relations", "path": "Modules/M/Lectures/10.md", "week": 5, "date": "2026-10-21", "behind": 1}]
    p = planner.build([], [], 0, [], set(), 120, set(), set(), dt.date(2026, 10, 27), catchup=lec)
    c = [s for s in p["sessions"] if s["kind"] == "catchup"]
    assert [s["title"] for s in c] == ["Catch up: L04 Sequential Logic", "Catch up: 10 Relations"]   # oldest first, one per module
    assert "week 4" in c[0]["why"] and c[0]["href"].startswith("#/note?path=")


def test_placing_books_starts_one_job_for_all_unplaced(tmp_path, monkeypatch):
    v = vault(tmp_path, monkeypatch)
    started = []
    monkeypatch.setattr(hub, "start_job", lambda title, prompt, **k: started.append((title, prompt)) or "j1")
    library.add(v, "a.pdf", b"%PDF", "A")
    library.add(v, "b.pdf", b"%PDF", "B")
    r = client.post("/api/library/place-all", json={}).get_json()
    assert r["count"] == 2 and len(started) == 1 and "library.py unplaced" in started[0][1]
    library.attach(v, "a.pdf", "Build micrograd")
    library.attach(v, "b.pdf", "Build micrograd")
    assert client.post("/api/library/place-all", json={}).get_json()["job"] is None
    assert json.loads((v / "Library" / "library.json").read_text(encoding="utf-8"))[0]["tasks"] == ["Build micrograd"]


def test_note_cache_sees_edits_and_hands_out_copies(tmp_path):
    n = tmp_path / "N.md"
    n.write_text("---\nmastery: 40\n---\nbody\n", encoding="utf-8")
    a = hub.load(n)
    a["mastery"] = 99                      # a caller changing its copy...
    assert hub.load(n)["mastery"] == 40    # ...doesn't change the cache
    n.write_text("---\nmastery: 75\n---\nbody, edited in Obsidian\n", encoding="utf-8")
    b = hub.load(n)
    assert b["mastery"] == 75 and "edited" in b.content   # an edit is seen straight away (size/mtime changed)


def test_drawing_on_a_book_page_is_kept_and_shown_in_obsidian(tmp_path, monkeypatch):
    v = vault(tmp_path, monkeypatch)
    b = library.add(v, "udl.pdf", b"%PDF-1.4", "Understanding Deep Learning")
    png = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
    stroke = {"tool": "pen", "color": "#dc2626", "w": 0.003, "pts": [[0.1, 0.2, 0.5], [0.15, 0.25, 0.6]]}
    r = client.post("/api/library/ink", json={"file": b["file"], "page": 12, "strokes": [stroke, {"tool": "hl", "pts": [[0.3, 0.3, 0.5]]}], "png": png}).get_json()
    assert r["pages"] == [12]
    ink = client.get("/api/library/ink?file=udl.pdf").get_json()
    assert ink["12"][0]["color"] == "#dc2626" and ink["12"][1]["tool"] == "hl"
    note = (v / r["note"]).read_text(encoding="utf-8")
    assert "## Drawings\n- p. 12 · " in note and "![[Understanding Deep Learning p12.png]]" in note
    assert (v / "Library" / "Notes" / "attachments" / "Understanding Deep Learning p12.png").exists()
    assert note.index("## Drawings") < note.index("## Mentor chats")
    assert "Drew on Understanding Deep Learning p. 12" in (v / "Journal" / f"{dt.date.today()}.md").read_text(encoding="utf-8")
    client.post("/api/library/ink", json={"file": b["file"], "page": 12, "strokes": []})   # cleared: gone everywhere
    assert client.get("/api/library/ink?file=udl.pdf").get_json() == {}
    assert "p12.png" not in (v / r["note"]).read_text(encoding="utf-8")
    assert client.post("/api/library/ink", json={"file": "nope.pdf", "page": 1, "strokes": []}).status_code == 404


def test_voice_transcribe_check_and_teachback(tmp_path, monkeypatch):
    import io
    v = vault(tmp_path, monkeypatch)
    heard = []
    monkeypatch.setattr(hub, "transcribe_audio", lambda p, hint="", verbatim=False, best=False: heard.append((p.exists(), hint)) or {"text": "overflow is when the sign flips", "seconds": 3.0})
    r = client.post("/api/voice/transcribe", data={"audio": (io.BytesIO(b"fake"), "recording.webm"), "hint": "Overflow"},
                    content_type="multipart/form-data").get_json()
    assert r["text"].startswith("overflow") and r["audio"] == "" and heard == [(True, "Overflow || ")]   # topic, then course vocabulary
    assert not list((v / ".hub" / "audio").iterdir())                 # a spoken answer isn't kept
    r = client.post("/api/voice/transcribe", data={"audio": (io.BytesIO(b"fake"), "recording.webm"), "keep": "1", "label": "teach-back Overflow"},
                    content_type="multipart/form-data").get_json()
    assert r["audio"].startswith("Recordings/") and (v / r["audio"]).exists()   # a teach-back recording is, for Obsidian
    assert client.post("/api/voice/transcribe", data={"audio": (io.BytesIO(b"x"), "evil.exe")}, content_type="multipart/form-data").status_code == 400
    monkeypatch.setattr(hub, "check_spoken", lambda q, a, said: {"verdict": "partly", "grade": "hard", "feedback": "Say what happens to the carry.", "missing": "carry out of the MSB"})
    k = client.post("/api/srs/check-spoken", json={"q": "What is overflow?", "a": "...", "said": "  sign flips  "}).get_json()
    assert k["grade"] == "hard" and k["verdict"] == "partly"
    assert client.post("/api/srs/check-spoken", json={"q": "q", "a": "a", "said": " "}).status_code == 400
    jobs = {}
    monkeypatch.setattr(hub, "start_job", lambda title, prompt, **kw: jobs.update(kw) or "j1")
    monkeypatch.setitem(hub.JOBS, "j1", {})
    monkeypatch.setattr(hub, "upcoming_deadlines", lambda m: [])
    monkeypatch.setattr(hub, "modules", lambda: [])
    client.post("/api/chat", json={"message": "Overflow is...", "mode": "teachback", "note_teachback": "Overflow"})
    note = jobs["extra"]["note"]
    assert note == "Teach-backs/Overflow.md" and "[[Overflow]]" in (v / note).read_text(encoding="utf-8")
    hub.append_chat_transcript({"note": note, "result": "Accuracy 7/10...", "user_message": "Overflow is when...", "chat_file": "c"})
    t = (v / note).read_text(encoding="utf-8")
    assert "Overflow is when..." in t and "**Feedback:** Accuracy 7/10" in t
    day = (v / "Journal" / f"{dt.date.today()}.md").read_text(encoding="utf-8")
    assert "Taught Overflow out loud" in day and "#skill/explaining" in day
    assert "teachback" in hub.TUTOR_MODES


def test_careers_interview_and_online_tests(tmp_path, monkeypatch):
    import careers
    v = vault(tmp_path, monkeypatch)
    m = careers.metrics("Um so I led the team, like, you know, we built it and uh it worked", 30, limit=120)
    assert m["fillers"] == {"um": 1, "uh": 1, "like": 1, "you know": 1} and m["used_time"] == 25 and m["wpm"] == 32 and m["pace"] == "too slow"
    qs = client.get("/api/careers/questions").get_json()
    assert len(qs) == len(careers.QUESTIONS) and all(q["assessing"] for q in qs)
    (v / "Careers").mkdir()
    (v / "Careers" / "Tailored questions.md").write_text("# T\n\n## X (2026-10-27)\n- [motivation] Why X? — knowledge of X\n", encoding="utf-8")
    assert client.get("/api/careers/questions").get_json()[0] == {"category": "motivation", "question": "Why X?", "assessing": "knowledge of X", "tailored": True}
    t = {"title": "Numerical 1", "kind": "numerical", "minutes": 10, "questions": [
        {"question": "2+2?", "options": ["3", "4"], "answer": "4", "explanation": "sum"},
        {"question": "10% of 50?", "data": "| a |\n|---|\n| 50 |", "options": ["5", "10"], "answer": "5", "explanation": "0.1 x 50"}]}
    assert careers.check(t) == [] and careers.check({**t, "questions": [{**t["questions"][0], "answer": "7"}]})
    (v / "Careers" / "Tests").mkdir()
    (v / "Careers" / "Tests" / "n1.json").write_text(json.dumps(t), encoding="utf-8")
    pub = client.get("/api/careers/test?path=Careers/Tests/n1.json").get_json()
    assert "answer" not in json.dumps(pub) and "explanation" not in json.dumps(pub) and pub["questions"][1]["data"]
    r = client.post("/api/careers/test/submit", json={"path": "Careers/Tests/n1.json", "answers": ["4", "10"], "seconds": 75}).get_json()
    assert r["score"] == 50 and not r["review"][1]["right"] and "**5**" in (v / r["note"]).read_text(encoding="utf-8")
    assert client.get("/api/careers/tests").get_json()[0]["best"] == 50
    assert "Numerical reasoning test: 50%" in (v / "Journal" / f"{dt.date.today()}.md").read_text(encoding="utf-8")
    assert client.get("/api/careers/test?path=Progress/Roadmap.md").status_code == 404
    jobs = {}
    monkeypatch.setattr(hub, "start_job", lambda title, prompt, **kw: jobs.update(kw, prompt=prompt) or "j1")
    monkeypatch.setitem(hub.JOBS, "j1", {})
    monkeypatch.setattr(hub, "upcoming_deadlines", lambda m: [])
    monkeypatch.setattr(hub, "modules", lambda: [])
    client.post("/api/chat", json={"message": "Question: Tell me about yourself...", "mode": "interview", "note_interview": "Tell me about yourself."})
    note = jobs["extra"]["note"]
    assert note.startswith("Careers/Interview practice/") and note.endswith("Tell me about yourself.md")
    hub.append_chat_transcript({"note": note, "result": "Structure 3/5...", "user_message": "Question: ...", "chat_file": "c"})
    assert "**Feedback:** Structure 3/5" in (v / note).read_text(encoding="utf-8")
    r = client.post("/api/careers/oa", json={"kind": "verbal", "n": 10, "minutes": 12}).get_json()
    assert r["path"].endswith("Verbal reasoning.json") and '"True", "False", "Cannot say"' in jobs["prompt"]
    assert client.post("/api/careers/oa", json={"kind": "nope"}).status_code == 400
    assert "interview" in hub.TUTOR_MODES


def test_cancel_stops_a_job_and_saves_nothing(tmp_path, monkeypatch):
    vault(tmp_path, monkeypatch)
    saved = []
    monkeypatch.setattr(hub, "append_chat_transcript", lambda job: saved.append(job))
    monkeypatch.setattr(hub.HISTORY, "checkpoint", lambda msg: None)
    monkeypatch.setattr(hub.HISTORY, "changed", lambda a, b: [])
    job = {"id": "jx", "title": "oops", "kind": "chat", "status": "running", "started": 1, "pid": None, "result": "",
           "log": [], "on_done": "append_chat_transcript", "ended_ok": True}
    monkeypatch.setitem(hub.JOBS, "jx", job)
    assert client.post("/api/job/jx/cancel", json={}).get_json()["ok"]
    hub.finish(job)
    assert job["status"] == "cancelled" and saved == []           # no transcript, no journal line
    assert client.post("/api/job/jx/cancel", json={}).get_json() == {"ok": False, "status": "cancelled"}
    assert hub.model_for({"kind": "chat"}) == "sonnet" and hub.model_for({"kind": "paper_full"}) == "opus"


def test_deeper_answer_switch_uses_opus(tmp_path, monkeypatch):
    vault(tmp_path, monkeypatch)
    jobs = []
    monkeypatch.setattr(hub, "start_job", lambda title, prompt, **kw: jobs.append(kw) or "j1")
    monkeypatch.setitem(hub.JOBS, "j1", {})
    monkeypatch.setattr(hub, "upcoming_deadlines", lambda m: [])
    monkeypatch.setattr(hub, "modules", lambda: [])
    client.post("/api/chat", json={"message": "prove it", "deep": True})
    client.post("/api/chat", json={"message": "quick one"})
    assert jobs[0]["extra"]["deep"] is True and jobs[1]["extra"]["deep"] is False
    assert hub.model_for({"kind": "chat", "deep": True}) == "opus" and hub.model_for({"kind": "chat"}) == "sonnet"
    monkeypatch.setitem(hub.JOBS, "p1", {"id": "p1", "context": "chat:x", "session_id": "s", "deep": True})
    client.post("/api/job/p1/followup", json={"question": "why?"})
    assert jobs[-1]["extra"]["deep"] is True        # a follow-up on a deeper answer stays deep
