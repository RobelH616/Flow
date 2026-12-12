"""Every problem on each practice site, grouped so the hub can show them as dropdowns (by difficulty, rating, section,
year…), with the student's status on each. Lists come from each site's public source and are cached weekly in .hub/:

    LeetCode      leetcode.com/api/problems/{all,database,shell}/       grouped by difficulty
    Codeforces    codeforces.com/api/problemset.problems                 grouped by rating
    CSES          cses.fi/problemset/ (the page)                         grouped by section
    Exercism      github.com/exercism/<track>/config.json                grouped by track (course languages)
    Project Euler projecteuler.net/minimal=problems;csv                  grouped in fifties
    Advent of Code (years and days; titles live behind each day's page)  grouped by year
    Deep-ML       github.com/Open-Deep-ML/DML-OpenProblem (questions/)   grouped in fifties
    CodinGame     codingame.com/services/Puzzle/*                        grouped by level

Ids match coding.parse_problem, so a problem picked here and one pasted as a link land in the same workspace.

    python tools/problem_lists.py codeforces     # print the groups
"""
from __future__ import annotations
import os

import csv
import io
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"}
LIST_SITES = ["leetcode", "codeforces", "cses", "exercism", "euler", "aoc", "deepml", "codingame"]
TRACKS = {"c": "C", "haskell": "Haskell", "python": "Python", "bash": "Bash"}


def _fetch(url: str, data: bytes | None = None, timeout: int = 60) -> str:
    h = dict(UA) | ({"Content-Type": "application/json"} if data else {})
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h), timeout=timeout) as r:
        return r.read().decode("utf-8")


def _cache(vault: Path, name: str, build, days: int = 7):
    f = vault / ".hub" / "lists" / f"{name}.json"
    if f.exists() and time.time() - f.stat().st_mtime < days * 86400:
        return json.loads(f.read_text(encoding="utf-8"))
    try:
        data = build()
    except Exception:
        if f.exists():   # offline or the site is down: last week's list is better than none
            return json.loads(f.read_text(encoding="utf-8"))
        raise
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(data), encoding="utf-8")
    return data


def _item(pid, title, url, meta="", tags=()):
    return {"id": str(pid), "title": title, "url": url, "meta": meta, "tags": list(tags)}


# ---------------------------------------------------------------- one builder per site: -> [{"key","name","langs","items"}]
def leetcode(vault: Path) -> list[dict]:
    def build():
        out = []
        for kind, langs in (("all", ["python", "c"]), ("database", ["sql"]), ("shell", ["bash"])):
            qs = json.loads(_fetch(f"https://leetcode.com/api/problems/{kind}/"))["stat_status_pairs"]
            by = {}
            for q in sorted(qs, key=lambda q: q["stat"]["frontend_question_id"]):
                s = q["stat"]
                d = {1: "Easy", 2: "Medium", 3: "Hard"}[q["difficulty"]["level"]]
                key = d if kind == "all" else ("SQL" if kind == "database" else "Shell")
                by.setdefault(key, []).append(_item(s["question__title_slug"], f"{s['frontend_question_id']}. {s['question__title']}",
                                                    f"https://leetcode.com/problems/{s['question__title_slug']}/",
                                                    d + (" · Premium" if q["paid_only"] else "")))
            out += [{"key": k, "name": k if kind == "all" else ("SQL (Database)" if kind == "database" else "Shell"), "langs": langs, "items": v} for k, v in by.items()]
        order = {"Easy": 0, "Medium": 1, "Hard": 2, "SQL": 3, "Shell": 4}
        return sorted(out, key=lambda g: order.get(g["key"], 9))
    return _cache(vault, "leetcode", build)


def codeforces(vault: Path) -> list[dict]:
    def build():
        ps = json.loads(_fetch("https://codeforces.com/api/problemset.problems"))["result"]["problems"]
        by = {}
        for p in ps:
            if "contestId" not in p:
                continue
            r = p.get("rating")
            key = str(r) if r else "unrated"
            pid = f"{p['contestId']}{p['index']}"
            by.setdefault(key, []).append(_item(pid, f"{pid}. {p['name']}", f"https://codeforces.com/problemset/problem/{p['contestId']}/{p['index']}",
                                                f"rating {r}" if r else "unrated", p.get("tags", [])))
        keys = sorted((k for k in by if k != "unrated"), key=int) + (["unrated"] if "unrated" in by else [])
        return [{"key": k, "name": f"Rating {k}" if k != "unrated" else "Unrated", "langs": ["python", "c", "haskell"],
                 "items": sorted(by[k], key=lambda i: (-int(re.match(r"\d+", i["id"])[0]), i["id"]))} for k in keys]
    return _cache(vault, "codeforces", build)


def cses(vault: Path) -> list[dict]:
    def build():
        html = _fetch("https://cses.fi/problemset/")
        out = []
        for part in re.split(r"<h2>", html)[1:]:
            name = re.match(r"([^<]+)</h2>", part)
            tasks = re.findall(r'href="/problemset/task/(\d+)">([^<]+)</a>', part)
            if name and tasks and name[1].strip() != "General":
                out.append({"key": name[1].strip(), "name": name[1].strip(), "langs": ["python", "c", "haskell"],
                            "items": [_item(t, title, f"https://cses.fi/problemset/task/{t}") for t, title in tasks]})
        return out
    return _cache(vault, "cses", build)


def exercism(vault: Path) -> list[dict]:
    def build():
        out = []
        for track, name in TRACKS.items():
            ex = json.loads(_fetch(f"https://raw.githubusercontent.com/exercism/{track}/main/config.json"))["exercises"]["practice"]
            ex = [e for e in ex if e.get("status") != "deprecated"]
            lvl = lambda d: "easy" if d <= 3 else "medium" if d <= 6 else "hard"  # noqa: E731
            out.append({"key": track, "name": f"{name} track", "langs": [track],
                        "items": [_item(f"{track}/{e['slug']}", e.get("name") or e["slug"].replace("-", " ").title(),
                                        f"https://exercism.org/tracks/{track}/exercises/{e['slug']}", lvl(e.get("difficulty", 5)))
                                  for e in sorted(ex, key=lambda e: e.get("difficulty", 5))]})
        return out
    return _cache(vault, "exercism", build)


def euler(vault: Path) -> list[dict]:
    def build():
        rows = list(csv.DictReader(io.StringIO(_fetch("https://projecteuler.net/minimal=problems;csv"))))
        items = [_item(r["ID"], f"{r['ID']}. {r['Title']}", f"https://projecteuler.net/problem={r['ID']}",
                       f"solved by {int(r['Solved By']):,}" if r.get("Solved By", "").isdigit() else "") for r in rows]
        return [{"key": str(i), "name": f"Problems {i + 1}–{min(i + 50, len(items))}", "langs": ["python", "c", "haskell", "sql", "bash"],
                 "items": items[i:i + 50]} for i in range(0, len(items), 50)]
    return _cache(vault, "euler", build, days=30)


def aoc(vault: Path) -> list[dict]:
    import datetime as dt
    today = dt.date.today()
    last = today.year if today.month == 12 else today.year - 1
    out = []
    for y in range(last, 2014, -1):
        days = 12 if y >= 2025 else 25
        if y == today.year and today.month == 12:
            days = min(days, today.day)
        out.append({"key": str(y), "name": str(y), "langs": ["python", "c", "haskell", "sql", "bash"],
                    "items": [_item(f"{y}-{d}", f"Day {d}", f"https://adventofcode.com/{y}/day/{d}", str(y)) for d in range(1, days + 1)]})
    return out


def deepml(vault: Path) -> list[dict]:
    def build():
        names = [x["name"] for x in json.loads(_fetch("https://api.github.com/repos/Open-Deep-ML/DML-OpenProblem/contents/questions"))]
        qs = sorted(((int(m[1]), m[2]) for n in names if (m := re.match(r"(\d+)_(.+)", n))), key=lambda q: q[0])
        items = [_item(n, f"{n}. {slug.replace('-', ' ').capitalize()}", f"https://www.deep-ml.com/problems/{n}") for n, slug in qs]
        return [{"key": str(i), "name": f"Problems {items[i]['id']}–{items[min(i + 49, len(items) - 1)]['id']}", "langs": ["python"],
                 "items": items[i:i + 50]} for i in range(0, len(items), 50)]
    return _cache(vault, "deepml", build)


def codingame(vault: Path) -> list[dict]:
    def build():
        ids = [p["id"] for p in json.loads(_fetch("https://www.codingame.com/services/Puzzle/findAllMinimalProgress", b"[null]"))]
        full = []
        for i in range(0, len(ids), 200):
            full += json.loads(_fetch("https://www.codingame.com/services/Puzzle/findProgressByIds", json.dumps([ids[i:i + 200], None, 2]).encode()))
        names = {"tutorial": "Tutorial", "easy": "Easy", "medium": "Medium", "hard": "Hard", "expert": "Very hard", "multi": "Bot arenas (multiplayer)",
                 "optim": "Optimisation"}
        by = {}
        for p in full:
            lv = p.get("level", "")
            key = "codegolf" if lv.startswith("codegolf") else lv
            if not p.get("prettyId"):
                continue
            by.setdefault(key, []).append(_item(p["prettyId"], p.get("title") or p["prettyId"], "https://www.codingame.com" + (p.get("detailsPageUrl") or f"/training/{lv}/{p['prettyId']}"),
                                                lv.replace("-", " "), [t for t in (p.get("topics") or []) if isinstance(t, str)][:4]))
        order = ["tutorial", "easy", "medium", "hard", "expert", "multi", "optim", "codegolf"]
        return [{"key": k, "name": names.get(k, "Code golf"), "langs": ["python", "c", "haskell", "bash"],
                 "items": sorted(by[k], key=lambda i: i["title"])} for k in order if k in by]
    return _cache(vault, "codingame", build)


BUILDERS = {"leetcode": leetcode, "codeforces": codeforces, "cses": cses, "exercism": exercism, "euler": euler, "aoc": aoc,
            "deepml": deepml, "codingame": codingame}


def groups(vault: Path, site: str) -> list[dict]:
    return BUILDERS[site](vault)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    for site in sys.argv[1:] or LIST_SITES:
        gs = groups(VAULT, site)
        print(f"{site}: {sum(len(g['items']) for g in gs)} problems in {len(gs)} groups: " + ", ".join(f"{g['name']} ({len(g['items'])})" for g in gs[:12]))
