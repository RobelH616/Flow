"""Phase 7: Beyond-uni tracks (flow/tracks.py): units per kind, carry-over from the coding sites, the weekly target
shrinking before exams, sessions, Today's block, and Exercism through its official CLI only (faked here)."""
import datetime as dt
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import coding  # noqa: E402
from flow import tracks as TR  # noqa: E402
from test_flow_practice import M, make_vault, setup_function  # noqa: E402,F401

D = dt.date(2027, 2, 1)
CFG = {"exercises": {"concept": [{"slug": "lasagna", "name": "Lasagna", "concepts": ["basics"]},
                                 {"slug": "old", "status": "deprecated"}],
                     "practice": [{"slug": "two-fer", "difficulty": 2}, {"slug": "hello-world", "difficulty": 1},
                                  {"slug": "wip-one", "difficulty": 1, "status": "wip"}]}}


def v(tmp_path, monkeypatch):
    monkeypatch.setenv("FLOW_NOW", f"{D}T10:00")
    return make_vault(tmp_path)


def test_exercism_syllabus_order_and_no_duplicates(tmp_path, monkeypatch):
    vault = v(tmp_path, monkeypatch)
    t = TR.add(vault, "exercism", "Rust", config=CFG)
    assert [u["id"] for u in t["units"]] == ["lasagna", "hello-world", "two-fer"]   # concept first, then by difficulty
    assert t["source"] == "rust"
    try:
        TR.add(vault, "exercism", "rust", config=CFG)
        raise AssertionError("a duplicate track was added")
    except ValueError:
        pass


def test_book_units_by_pages_and_done_from_the_reader(tmp_path, monkeypatch):
    vault = v(tmp_path, monkeypatch)
    lib = vault / "Library"
    lib.mkdir()
    (lib / "library.json").write_text(json.dumps([{"file": "b.pdf", "title": "A Book", "pages": 60, "page": 30}]))
    t = TR.add(vault, "book", "b.pdf")
    assert [(u["from"], u["to"]) for u in t["units"]] == [(1, 25), (26, 50), (51, 60)]
    s = TR.status(vault, TR.get(TR.load(vault), t["id"]))
    assert s["done"] == 1 and s["current"]["from"] == 26
    acts = TR.actions(vault, t, s["current"])
    assert acts[0]["href"].startswith("#/read?file=b.pdf&page=26")


def test_coding_sites_carry_over_and_copy_open_never_submits(tmp_path, monkeypatch):
    vault = v(tmp_path, monkeypatch)
    units = [{"id": "two-pointers", "title": "Two pointers", "problems": ["a", "b", "c", "d"], "topics": []},
             {"id": "graphs", "title": "Graphs", "problems": ["x", "y"], "topics": []}]
    t = TR.add(vault, "leetcode", units=units)
    d = coding.load(vault)
    d["solved"]["leetcode"] = {k: {"at": 1, "source": "sync", "title": k} for k in "abc"}      # synced from the public profile before the track existed
    coding.save(vault, d)
    s = TR.status(vault, TR.get(TR.load(vault), t["id"]))
    assert s["done"] == 1 and s["current"]["id"] == "graphs"
    acts = TR.actions(vault, t, s["current"])
    assert all(a.get("url", "").startswith("https://leetcode.com/problems/") for a in acts if a.get("site"))
    assert not any("submit" in (a.get("api") or "") or "login" in json.dumps(a) for a in acts)


def test_weekly_target_shrinks_in_the_last_four_weeks(tmp_path, monkeypatch):
    vault = v(tmp_path, monkeypatch)
    ov = vault / "Modules" / M / "_Overview.md"
    d = TR.load(vault)
    assert TR.target(vault, d, D)["share"] == 1.0                       # no exam date: the full target
    ov.write_text("---\nexam: 2027-02-20\n---\n")                        # 19 days: 3rd week out
    tg = TR.target(vault, d, D)
    assert tg["share"] == 0.5 and tg["minutes"] == 75 and "exam" in tg["why"]
    ov.write_text("---\nexam: 2027-02-04\n---\n")                        # the final week: nothing
    assert TR.target(vault, d, D)["minutes"] == 0


def test_sessions_log_capped_minutes_and_today_picks_the_least_worked(tmp_path, monkeypatch):
    vault = v(tmp_path, monkeypatch)
    a = TR.add(vault, "exercism", "go", config=CFG)
    b = TR.add(vault, "exercism", "rust", config=CFG)
    TR.start_session(vault, a["id"])
    assert TR.stop_session(vault, now=time.time() + 4 * 3600)["minutes"] == TR.SESSION_CAP
    blocks = TR.today_blocks(vault, dt.date.today(), [])
    assert blocks[0]["title"].endswith(b["title"]) and blocks[0]["minutes"] == TR.BLOCK_MIN
    d = TR.load(vault)
    d["log"].append({"date": dt.date.today().isoformat(), "track": b["id"], "minutes": 200})
    TR.save(vault, d)
    assert TR.today_blocks(vault, dt.date.today(), []) == []            # this week's target is met


class FakeRun:
    def __init__(self, src):
        self.src, self.calls = src, []

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        out = str(self.src) + "\n" if "download" in cmd else "submitted\n"
        return subprocess.CompletedProcess(cmd, 0, out, "")


def test_exercism_get_and_submit_use_only_the_official_cli(tmp_path, monkeypatch):
    vault = v(tmp_path, monkeypatch)
    t = TR.add(vault, "exercism", "python", config=CFG)
    src = tmp_path / "exercism" / "python" / "hello-world"
    (src / ".exercism").mkdir(parents=True)
    (src / ".exercism" / "config.json").write_text(json.dumps({"files": {"solution": ["hello_world.py"], "test": ["hello_world_test.py"]}}))
    (src / "hello_world.py").write_text("def hello():\n    pass\n")
    (src / "hello_world_test.py").write_text("def test(): pass\n")
    (src / "README.md").write_text("# Hello World\n")
    run = FakeRun(src)
    r = TR.exercism_get(vault, t["id"], "hello-world", cli=["exercism"], run=run)
    ws = vault / r["dir"]
    assert (ws / "hello_world_test.py").exists() and (ws / "EXERCISM.md").exists()
    assert run.calls[0][:2] == ["exercism", "download"] and "--track=python" in run.calls[0]
    (ws / "hello_world.py").write_text("def hello():\n    return 'Hello, World!'\n")
    TR.exercism_submit(vault, t["id"], "hello-world", cli=["exercism"], run=run)
    assert run.calls[-1][:2] == ["exercism", "submit"] and run.calls[-1][2].endswith("hello_world.py")
    assert "Hello, World!" in (src / "hello_world.py").read_text()     # the edited solution went back for submit
    assert not any("token" in " ".join(c) for c in run.calls)


def test_no_cli_says_how_to_set_it_up(tmp_path, monkeypatch):
    vault = v(tmp_path, monkeypatch)
    t = TR.add(vault, "exercism", "python", config=CFG)
    monkeypatch.setattr(TR, "exercism_cli", lambda *a, **k: None)
    try:
        TR.exercism_get(vault, t["id"], "hello-world")
        raise AssertionError("expected the setup message")
    except RuntimeError as e:
        assert "exercism configure --token" in str(e) and "never asks" in str(e)
    assert TR.exercism_cli(which=lambda n: None, run=lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "")) is None
