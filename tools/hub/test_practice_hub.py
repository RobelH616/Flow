"""Run: uvx --with flask --with waitress --with python-frontmatter --with fsrs==6.3.2 --with pypdf pytest -q tools/hub/test_practice_hub.py

Library uploads, LeetCode & co. tracking and workspaces, projects on git, chats saved into notes, XP/levels/streaks.
No network: profile syncs and LeetCode's problem list are faked."""
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import hub  # noqa: E402
import coding  # noqa: E402
import game  # noqa: E402
import gitpub  # noqa: E402
import practice_log  # noqa: E402
import topic_history  # noqa: E402

client = hub.app.test_client()


def vault(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    (tmp_path / ".hub").mkdir()
    (tmp_path / ".hub" / "leetcode_all.json").write_text(json.dumps(
        {"two-sum": {"id": 1, "title": "Two Sum", "diff": "Easy", "paid": False},
         "lru-cache": {"id": 146, "title": "LRU Cache", "diff": "Medium", "paid": False}}), encoding="utf-8")
    monkeypatch.setattr(hub, "index_library", lambda: None)
    return tmp_path


def test_library_upload_attach_and_serve(tmp_path, monkeypatch):
    v = vault(tmp_path, monkeypatch)
    import io
    r = client.post("/api/library/upload", data={"file": (io.BytesIO(b"%PDF-1.4 test"), "Deep Learning (Prince).pdf"), "task": "Read UDL"},
                    content_type="multipart/form-data").get_json()
    assert r["path"] == "Library/Deep Learning (Prince).pdf" and r["tasks"] == ["Read UDL"]
    again = client.post("/api/library/upload", data={"file": (io.BytesIO(b"x"), "Deep Learning (Prince).pdf")}, content_type="multipart/form-data").get_json()
    assert again["path"].endswith("(2).pdf")                       # never overwrites a book
    bad = client.post("/api/library/upload", data={"file": (io.BytesIO(b"x"), "run.exe")}, content_type="multipart/form-data")
    assert bad.status_code == 400
    assert client.post("/api/library/attach", json={"file": again["file"], "task": "Read UDL"}).get_json()["ok"]
    assert sum("Read UDL" in b["tasks"] for b in client.get("/api/library").get_json()) == 2
    assert client.get("/file/Library/Deep%20Learning%20(Prince).pdf").status_code == 200
    (v / "Notes").mkdir()
    (v / "Notes" / "x.pdf").write_bytes(b"x")
    assert client.get("/file/Notes/x.pdf").status_code == 404      # only course files and the library are served


def test_coding_mark_workspace_and_accounts(tmp_path, monkeypatch):
    v = vault(tmp_path, monkeypatch)
    monkeypatch.setattr(coding, "_get", lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    assert client.post("/api/coding/accounts", json={"leetcode": "bad name!"}).status_code == 400
    assert client.post("/api/coding/mark", json={"site": "leetcode", "id": "two-sum", "title": "Two Sum"}).get_json()["ok"]
    d = client.get("/api/coding?sync=0").get_json()
    assert "two-sum" in d["solved"]["leetcode"] and any(p["pattern"] == "Linked List" for p in d["patterns"])
    assert [q["slug"] for g in d["patterns"] for q in g["problems"]] == ["two-sum", "lru-cache"]   # unknown slugs dropped
    assert "Two Sum" in (v / "Progress" / "Coding practice.md").read_text(encoding="utf-8")
    assert client.get("/api/coding/search?q=146").get_json()[0]["slug"] == "lru-cache"
    ws = client.post("/api/coding/workspace", json={"site": "leetcode", "id": "two-sum", "title": "Two Sum",
                                                   "url": "https://leetcode.com/problems/two-sum/"}).get_json()["dir"]
    assert ws == "Coding/leetcode/two-sum"
    assert client.post("/api/coding/workspace", json={"site": "leetcode", "id": "https://leetcode.com/problems/two-sum/description/"}).get_json()["dir"] == ws
    for bad in ("easy python", "not-a-problem"):   # free text, or a slug LeetCode doesn't have
        assert client.post("/api/coding/workspace", json={"site": "leetcode", "id": bad}).status_code == 400
    pj = client.get(f"/api/project?dir={ws}").get_json()           # the project editor/runner works on it
    assert pj["kind"] == "practice" and {f["path"] for f in pj["files"]} >= {"solution.py", "test_solution.py"}
    r = coding.sync(v)                                               # offline: errors reported, nothing crashes
    assert r["errors"] == {}                                         # (no accounts linked → nothing to sync)


def test_sync_leetcode_and_github_parsing(tmp_path, monkeypatch):
    v = vault(tmp_path, monkeypatch)
    coding.set_accounts(v, {"leetcode": "me", "github": "me"})

    def fake(url, data=None, timeout=20):
        if "graphql" in url:
            return {"data": {"matchedUser": {"username": "me", "profile": {"ranking": 5},
                    "submitStatsGlobal": {"acSubmissionNum": [{"difficulty": "All", "count": 3}, {"difficulty": "Easy", "count": 3}]}},
                    "recentAcSubmissionList": [{"title": "Two Sum", "titleSlug": "two-sum", "timestamp": "1790000000"}]}}
        if url.endswith("/users/me"):
            return {"login": "me", "public_repos": 1, "followers": 0, "avatar_url": "", "html_url": "https://github.com/me"}
        if "/repos" in url:
            return [{"name": "micrograd", "html_url": "u", "description": None, "language": "Python", "pushed_at": "2026-10-27T10:00:00Z", "stargazers_count": 0, "fork": False}]
        return [{"type": "PushEvent", "created_at": "2026-10-27T10:00:00Z", "payload": {"commits": [1, 2]}}]
    monkeypatch.setattr(coding, "_get", fake)
    r = coding.sync(v)
    assert r["stats"]["leetcode"]["solved"] == 3 and "two-sum" in r["solved"]["leetcode"]
    assert r["stats"]["github"]["push_days"] == {"2026-10-27": 2} and r["stats"]["github"]["repos"][0]["name"] == "micrograd"


def test_project_on_git_without_nesting_in_the_vault(tmp_path, monkeypatch):
    v = vault(tmp_path, monkeypatch)
    subprocess.run(["git", "init", "-q"], cwd=v, check=True)
    d = client.post("/api/project/new", json={"title": "Micrograd"}).get_json()["dir"]
    st = client.get(f"/api/project/git?dir={d}").get_json()
    assert not st["repo"] and "github.com/new?name=micrograd" in st["new_repo"]
    st = client.post("/api/project/git/init", json={"dir": d}).get_json()
    assert st["repo"] and st["log"][0]["msg"] == "First commit"
    assert f"/{d}/" in (v / ".gitignore").read_text(encoding="utf-8")            # the vault's history leaves it alone
    tracked = subprocess.run(["git", "ls-files"], cwd=v / d, capture_output=True, text=True).stdout.split()
    assert "README.md" in tracked and "notes.md" not in tracked                   # mentor chats stay private
    client.post("/api/project/file", json={"dir": d, "path": "main.py", "content": "print(1)\n"})
    assert client.get(f"/api/project/git?dir={d}").get_json()["changes"]
    assert "print(1)" in client.get(f"/api/project/diff?dir={d}").get_json()["diff"]
    assert not client.post("/api/project/git/commit", json={"dir": d, "message": "Add main"}).get_json()["changes"]
    st = client.post("/api/project/git/connect", json={"dir": d, "user": "me", "repo": "micrograd"}).get_json()
    assert st["remote"] == "https://github.com/me/micrograd.git" and st["web"] == "https://github.com/me/micrograd"
    assert client.post("/api/project/git/connect", json={"dir": d, "user": "bad user", "repo": "x"}).status_code == 400


def test_roadmap_chat_is_saved_in_the_task_note(tmp_path, monkeypatch):
    vault(tmp_path, monkeypatch)
    jobs = {}
    def fake_start(title, prompt, **k):
        jobs["j"] = k
        hub.JOBS["j1"] = {"id": "j1"}
        return "j1"
    monkeypatch.setattr(hub, "start_job", fake_start)
    monkeypatch.setitem(hub.JOBS, "j1", {})
    monkeypatch.setattr(hub, "upcoming_deadlines", lambda m: [])
    monkeypatch.setattr(hub, "modules", lambda: [])
    r = client.post("/api/chat", json={"message": "How do I start?", "note_task": "Build micrograd (Karpathy)", "mode": "project"}).get_json()
    note = jobs["j"]["extra"]["note"]
    assert note == "Roadmap notes/Build micrograd.md" and (tmp_path / note).exists() and r["chat_id"]
    hub.append_chat_transcript({"note": note, "result": "Watch lecture 1 first.", "user_message": "How do I start?", "chat_file": "c"})
    text = (tmp_path / note).read_text(encoding="utf-8")
    assert "## Mentor chats" in text and "**Mentor:** Watch lecture 1 first." in text


def test_practice_coach_starts_from_obsidian_and_saves_there(tmp_path, monkeypatch):
    v = vault(tmp_path, monkeypatch)
    jobs = {}
    def fake_start(title, prompt, **k):
        jobs["prompt"], jobs["k"] = prompt, k
        return "j1"
    monkeypatch.setattr(hub, "start_job", fake_start)
    monkeypatch.setitem(hub.JOBS, "j1", {})
    monkeypatch.setattr(hub, "upcoming_deadlines", lambda m: [])
    monkeypatch.setattr(hub, "modules", lambda: [])
    d = client.post("/api/coding/workspace", json={"site": "leetcode", "id": "two-sum", "title": "Two Sum"}).get_json()["dir"]
    practice_log.lesson(v, v / d, "Returned indices in the wrong order", "bug")
    client.post("/api/chat", json={"message": "Give me a first hint, not the answer", "note": f"{d}/notes.md", "mode": "project"})
    assert jobs["k"]["extra"]["note"] == f"{d}/notes.md"
    p = jobs["prompt"]
    assert "This problem's Obsidian note" in p and "Returned indices in the wrong order" in p and "coding profile" in p
    assert f'practice_log.py lesson "{d}"' in p
    hub.append_chat_transcript({"note": f"{d}/notes.md", "result": "Think about what you need to remember as you scan.",
                                "user_message": "Give me a first hint, not the answer", "chat_file": "c"})
    notes = (v / d / "notes.md").read_text(encoding="utf-8")
    assert "· hint" in practice_log.section(notes, "Timeline")
    assert "**Coach:** Think about what you need to remember as you scan." in practice_log.section(notes, "Coach")
    assert next(s for s in practice_log.stats(v) if s["dir"] == d)["hints"] == 1


def test_xp_levels_streak_and_world_stage(tmp_path, monkeypatch):
    v = vault(tmp_path, monkeypatch)
    (v / "Progress").mkdir()
    today = dt.date.today()
    rows = [{"date": f"{today - dt.timedelta(days=k)} 10:00", "q": "Q1", "marks": 2, "of": 2} for k in range(3)]
    (v / "Progress" / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    coding.mark(v, "leetcode", "lru-cache", True, "LRU Cache")
    g = client.get("/api/game").get_json()
    assert g["xp"] == 3 * 20 + 40 and g["streak"] == 3 and g["today_done"]
    assert g["level"] == game.level_of(100) == 1 and g["stage_name"] == "Seed"
    assert game.level_of(game.xp_for_level(20)) == 20 and game.summary.__name__
    assert [s["name"] for s in g["stages"]][-1] == "Space age"
    assert game.streak({str(today - dt.timedelta(days=1))})[0] == 1      # yesterday's streak is alive until midnight
    assert game.streak({str(today - dt.timedelta(days=2))})[0] == 0


def test_practice_flow_end_to_end(tmp_path, monkeypatch):
    """Solve here → run in the sandbox → copy the code → accepted: XP, the tracker, and a link from the course topic in Obsidian."""
    v = vault(tmp_path, monkeypatch)
    note = v / "Modules" / "Imperative and Functional Programming" / "Concepts" / "Array Lists.md"
    note.parent.mkdir(parents=True)
    note.write_text("---\nmastery: 0\n---\n# Array Lists\n\nBody.\n", encoding="utf-8")
    pats = client.get("/api/coding?sync=0").get_json()["patterns"]
    arrays = next(p for p in pats if p["pattern"] == "Arrays & Hashing")
    assert arrays["topics"][0]["name"] == "Array Lists" and arrays["langs"] == ["python", "c"]
    assert next(p for p in pats if p["pattern"].startswith("SQL"))["langs"] == ["sql"]
    d = client.post("/api/coding/workspace", json={"site": "leetcode", "id": "two-sum", "title": "Two Sum", "language": "python"}).get_json()["dir"]
    readme = (v / d / "README.md").read_text(encoding="utf-8")
    assert "[[Array Lists]]" in readme and "https://leetcode.com/problems/two-sum/" in readme
    client.post("/api/project/file", json={"dir": d, "path": "solution.py", "content": "def two_sum(a, t):\n    return [0, 1]\n"})
    client.post("/api/project/file", json={"dir": d, "path": "test_solution.py", "content": "from solution import *\n\ndef test_it():\n    assert two_sum([2, 7], 9) == [0, 1]\n"})
    out = client.post("/api/project/run", json={"dir": d}).get_json()
    assert out["ok"] and "1 passed" in out["output"], out
    w = client.get("/api/coding?sync=0").get_json()["tracker"][0]
    assert w["status"] == "attempting" and w["last_ok"] and w["site_name"] == "LeetCode"
    assert "two_sum" in client.get(f"/api/coding/code?dir={d}").get_json()["content"]
    xp0 = client.get("/api/game").get_json()["xp"]
    r = client.post("/api/coding/accept", json={"dir": d}).get_json()
    assert r["linked"] == ["Array Lists"]
    assert "## Practice problems\n- " in note.read_text(encoding="utf-8") and "[[Coding/leetcode/two-sum/README|Two Sum]]" in note.read_text(encoding="utf-8")
    client.post("/api/coding/accept", json={"dir": d})                       # twice: still one line in the note
    assert note.read_text(encoding="utf-8").count("Coding/leetcode/two-sum") == 1
    assert client.get("/api/coding?sync=0").get_json()["tracker"][0]["status"] == "accepted"
    assert client.get("/api/game").get_json()["xp"] == xp0 + 20                # Two Sum is Easy
    # everything that happened is in the problem's Obsidian note, and the profile sums it up
    notes = (v / d / "notes.md").read_text(encoding="utf-8")
    assert 'aliases: ["Two Sum (LeetCode)"]' in notes and "[[Array Lists]]" in notes
    tl = practice_log.section(notes, "Timeline")
    assert "started (Solve here" in tl and "run ✓ · 1/1 tests" in tl and "accepted ✓ (1 runs, 0 hints" in tl
    assert "1 accepted" in (v / "Progress" / "Coding profile.md").read_text(encoding="utf-8")
    practice_log.lesson(v, v / d, "Didn't handle an empty list", "edge-case")
    practice_log.lesson(v, v / d, "Missed the single-element case", "edge-case")
    assert "[edge-case] Missed the single-element case _(seen 2× across problems)_" in (v / d / "notes.md").read_text(encoding="utf-8")
    prof = (v / "Progress" / "Coding profile.md").read_text(encoding="utf-8")
    assert "**edge-case** ×2" in prof and "list the edge cases" in prof and "[[Array Lists]] ×2" in prof
    o = client.get(f"/api/coding/note?dir={d}").get_json()
    assert o["runs"] == 1 and len(o["lessons"]) == 2 and "list the edge cases" in o["focus"][0]
    assert "coding lesson [edge-case] on Two Sum" in topic_history.history(["Array Lists"], v)
    assert "Missed the single-element case" in practice_log.context(v, v / d)
    # one repository per site, with an index of that site's problems
    subprocess.run(["git", "init", "-q"], cwd=v, check=True)
    g = client.get(f"/api/project/git?dir={d}").get_json()
    assert g["shared"] and g["repo_name"] == "leetcode-solutions" and "name=leetcode-solutions" in g["new_repo"]
    assert client.get("/api/coding/git").get_json()["sites"][0]["repo_name"] == "leetcode-solutions"
    assert client.post("/api/coding/git/init", json={"site": "leetcode"}).get_json()["repo"]
    assert "Two Sum" in (v / "Coding" / "leetcode" / "README.md").read_text(encoding="utf-8") and (v / "Coding" / "leetcode" / ".git").exists()
    assert "/Coding/leetcode/" in (v / ".gitignore").read_text(encoding="utf-8")
    assert "notes.md" in (v / "Coding" / "leetcode" / ".gitignore").read_text(encoding="utf-8")   # the Obsidian note stays private


def test_every_language_runs_in_the_sandbox(tmp_path, monkeypatch):
    v = vault(tmp_path, monkeypatch)
    progs = {"c": ("solution.c", '#include <stdio.h>\nint main(void) { printf("%d\\n", 6 * 7); return 0; }\n'),
             "haskell": ("Solution.hs", "main :: IO ()\nmain = print (6 * 7)\n"),
             "sql": ("solution.sql", "SELECT 6 * 7 AS answer;\n"),
             "bash": ("solution.sh", "echo $((6 * 7))\n")}
    for k, (lang, (f, code)) in enumerate(progs.items()):
        d = client.post("/api/coding/workspace", json={"site": "codeforces", "id": f"{1700 + k}A", "language": lang}).get_json()["dir"]
        assert d.startswith("Coding/codeforces/")
        client.post("/api/project/file", json={"dir": d, "path": f, "content": code})
        out = client.post("/api/project/run", json={"dir": d}).get_json()
        assert out["ok"] and "42" in out["output"], (lang, out)
    assert coding.problem_url("codeforces", "1700a") == "https://codeforces.com/problemset/problem/1700/A"
    assert coding.problem_url("aoc", "2024-5") == "https://adventofcode.com/2024/day/5"


def test_shared_repo_adopts_a_workspace_published_on_its_own(tmp_path, monkeypatch):
    v = vault(tmp_path, monkeypatch)
    subprocess.run(["git", "init", "-q"], cwd=v, check=True)
    d = client.post("/api/coding/workspace", json={"site": "leetcode", "id": "two-sum", "title": "Two Sum"}).get_json()["dir"]
    subprocess.run(["git", "init", "-q"], cwd=v / d, check=True)                 # the older per-workspace "Put on GitHub"
    (v / ".gitignore").write_text(f"*.pdf\n/{d}/\n", encoding="utf-8")
    assert client.post("/api/coding/git/init", json={"site": "leetcode"}).get_json()["repo"]
    assert not (v / d / ".git").exists() and list((v / ".hub" / "old-gitdirs").iterdir())   # moved, not deleted
    tracked = subprocess.run(["git", "ls-files"], cwd=v / "Coding" / "leetcode", capture_output=True, text=True).stdout
    assert "two-sum/solution.py" in tracked and "notes.md" not in tracked
    assert (v / ".gitignore").read_text(encoding="utf-8").splitlines() == ["*.pdf", "# published to GitHub as its own repo (tools/gitpub.py)", "/Coding/leetcode/"]


def test_solve_here_takes_a_link_or_an_id_and_suggests(tmp_path, monkeypatch):
    v = vault(tmp_path, monkeypatch)
    r = client.post("/api/coding/workspace", json={"site": "codeforces", "id": "easy python"})
    assert r.status_code == 400 and "paste the problem" in r.get_data(as_text=True)
    d = client.post("/api/coding/workspace", json={"site": "codeforces", "id": "https://codeforces.com/contest/1700/problem/a"}).get_json()["dir"]
    assert d == "Coding/codeforces/1700a" and "problemset/problem/1700/A" in (v / d / "README.md").read_text(encoding="utf-8")
    d = client.post("/api/coding/workspace", json={"site": "exercism", "id": "https://exercism.org/tracks/haskell/exercises/leap", "language": "haskell"}).get_json()["dir"]
    assert d == "Coding/exercism/haskell-leap" and (v / d / "Solution.hs").exists()
    monkeypatch.setattr(coding, "_cached", lambda vault, name, url, days=7: {"exercises": {"practice": [
        {"slug": "leap", "name": "Leap", "difficulty": 1}, {"slug": "two-fer", "name": "Two Fer", "difficulty": 1}]}})
    r = client.post("/api/coding/suggest", json={"site": "exercism", "language": "haskell"}).get_json()
    assert r["id"] == "haskell/two-fer" and r["dir"] == "Coding/exercism/haskell-two-fer"      # leap is already started
    r = client.post("/api/coding/suggest", json={"site": "euler"}).get_json()
    assert r["id"] == "1"
    assert client.post("/api/coding/suggest", json={"site": "numerai"}).status_code == 400


def test_site_problem_lists_with_status(tmp_path, monkeypatch):
    v = vault(tmp_path, monkeypatch)
    import problem_lists
    fake = [{"key": "800", "name": "Rating 800", "langs": ["python", "c", "haskell"], "items": [
        {"id": "1700A", "title": "1700A. Optimal Path", "url": "https://codeforces.com/problemset/problem/1700/A", "meta": "rating 800", "tags": ["greedy"]},
        {"id": "1701A", "title": "1701A. Grass Field", "url": "https://codeforces.com/problemset/problem/1701/A", "meta": "rating 800", "tags": ["implementation"]}]}]
    monkeypatch.setitem(problem_lists.BUILDERS, "codeforces", lambda vault: fake)
    coding.mark(v, "codeforces", "1701A", True, "Grass Field")
    client.post("/api/coding/workspace", json={"site": "codeforces", "id": "1700A", "title": "1700A. Optimal Path"})
    g = client.get("/api/coding/list?site=codeforces").get_json()
    assert g["total"] == 2 and g["groups"][0] == {"key": "800", "name": "Rating 800", "count": 2, "solved": 1, "started": 1}
    items = client.get("/api/coding/list?site=codeforces&group=800").get_json()["items"]
    assert items[0]["ws"]["dir"] == "Coding/codeforces/1700a" and items[1]["solved"]
    assert [i["id"] for i in client.get("/api/coding/list?site=codeforces&q=greedy").get_json()["items"]] == ["1700A"]
    assert client.get("/api/coding/list?site=codeforces&lang=sql").get_json()["groups"] == []    # Codeforces has no SQL
    assert client.get("/api/coding/list?site=numerai").status_code == 404
