"""The Schedule page (where each module should be up to, studied ticks in Obsidian) and the book reader's position."""
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hub  # noqa: E402
import library  # noqa: E402
import schedule  # noqa: E402

client = hub.app.test_client()


def test_term_calendar_matches_the_unit_schedules():
    assert schedule.teaching_week(dt.date(2026, 9, 21)) == 1 and schedule.teaching_week(dt.date(2026, 10, 27)) == 6
    assert schedule.week_start(7) == dt.date(2026, 11, 2)
    # Maths A: the materials page's dates (session 10 = Wed 21 Oct), then weeks 7-11 after reading week
    assert schedule.maths_session(1) == (1, dt.date(2026, 9, 21)) and schedule.maths_session(10) == (5, dt.date(2026, 10, 21))
    assert schedule.maths_session(11) == (7, dt.date(2026, 11, 2)) and schedule.maths_session(12) == (7, dt.date(2026, 11, 4))


def test_software_tools_weeks_come_from_the_repo_schedule(tmp_path):
    r = tmp_path / "README.md"
    r.write_text("## TB1 Schedule\n\n| Week | Topic |\n|---|---|\n| 5 | [Git](./05-git/) |\n| 6 | Reading Week |\n"
                 "| 7 | [Testing](./06-testing/) |\n\n## TB2 Schedule\n\n| 1 | [Protocols](./11-protocols/) |\n", encoding="utf-8")
    assert schedule.st_weeks(r) == {5: ("TB1", 5), 6: ("TB1", 7), 11: ("TB2", 1)}


def test_status_counts_dates_then_weeks_and_never_next_term():
    ls = [{"week": 4, "released": ""}, {"week": 5, "released": "2026-10-19"}, {"week": 7, "released": ""},
          {"week": 1, "released": "", "term": "TB2"}]
    s = schedule.status(ls, dt.date(2026, 10, 27))
    assert s["week"] == 6 and s["reading_week"] and s["upto"] == 1 and s["next"] == 2
    assert schedule.status(ls, dt.date(2026, 11, 2))["upto"] == 2           # week 7 has started


def lecture(v: Path, module: str, name: str, **fm) -> Path:
    p = v / "Modules" / module / "Lectures" / f"{name}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("---\n" + "".join(f"{k}: {x}\n" for k, x in fm.items()) + f"---\n# {name}\n", encoding="utf-8")
    return p


def test_schedule_api_and_studied_ticks_live_in_the_lecture_notes(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    m = "Computer Architecture"
    (tmp_path / "Modules" / m).mkdir(parents=True)
    (tmp_path / "Modules" / m / "_Overview.md").write_text("---\ncode: X\n---\n", encoding="utf-8")
    a = lecture(tmp_path, m, "L01 Logic", week=1, term="TB1", order='"01"')
    lecture(tmp_path, m, "L02 Numbers", week=2, term="TB1", order='"02"')
    lecture(tmp_path, m, "L30 Far Future", week=30, term="TB1", order='"30"')
    s = client.get("/api/schedule").get_json()
    mod = s["modules"][0]
    assert mod["upto"] == 1 and mod["next"] == 2 and mod["behind"] == [0, 1] and mod["mine"] == -1
    assert mod["lectures"][0]["date"] == "2026-09-21" and len(s["weeks"]) == schedule.TB1_WEEKS
    assert next(w for w in s["weeks"] if w["week"] == 6)["reading"]
    assert client.post("/api/lecture/studied", json={"path": f"Modules/{m}/Lectures/L01 Logic.md", "done": True}).get_json()["ok"]
    assert f"studied: {dt.date.today()}" in a.read_text(encoding="utf-8")
    mod = client.get("/api/schedule").get_json()["modules"][0]
    assert mod["behind"] == [1] and mod["mine"] == 0
    client.post("/api/lecture/studied", json={"path": f"Modules/{m}/Lectures/L01 Logic.md", "done": False})
    assert "studied:" not in a.read_text(encoding="utf-8") and a.read_text(encoding="utf-8").startswith("---\nweek: 1")
    assert client.post("/api/lecture/studied", json={"path": f"Modules/{m}/_Overview.md"}).status_code == 400


def test_reader_remembers_the_page_and_writes_reading_progress(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    monkeypatch.setattr(hub, "index_library", lambda: None)
    library.add(tmp_path, "Deep Learning.pdf", b"%PDF-1.4 test", "Understanding Deep Learning")
    b = client.post("/api/library/position", json={"file": "Deep Learning.pdf", "page": 42, "pages": 500}).get_json()
    assert b["page"] == 42 and b["pages"] == 500
    assert next(x for x in client.get("/api/library").get_json() if x["file"] == "Deep Learning.pdf")["page"] == 42
    assert "**Understanding Deep Learning**: page 42 of 500 (8%)" in (tmp_path / "Progress" / "Reading.md").read_text(encoding="utf-8")
    assert client.post("/api/library/position", json={"file": "nope.pdf", "page": 1, "pages": 1}).status_code == 404
