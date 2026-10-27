"""Coding practice beyond the course: LeetCode (every problem its own item, grouped by pattern), plus the other
sites worth the student's time (Codeforces, Exercism, OverTheWire, Advent of Code, Project Euler, ...), with
progress synced from their public profiles and a workspace per problem in Coding/<site>/<slug>/.

Linked accounts and solved problems live in Progress/coding.json (usernames only: every API used is public,
no passwords or tokens). A readable summary is written to Progress/Coding practice.md for Obsidian.

    python tools/coding.py sync            # pull solved problems from the linked profiles
    python tools/coding.py validate        # check the curated LeetCode slugs against LeetCode's problem list
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

VAULT = Path(__file__).resolve().parents[1]
DATA = "Progress/coding.json"
UA = {"User-Agent": "Mozilla/5.0 (StudyHub; personal study tracker)", "Content-Type": "application/json",
      "Referer": "https://leetcode.com"}

# The core interview/problem-solving patterns, in learning order (the NeetCode 150 grouping), each linked to
# the Bristol module that teaches the idea, so practice reinforces the course.
PATTERNS = [
    ("Arrays & Hashing", "Imperative and Functional Programming", ["contains-duplicate", "valid-anagram", "two-sum", "group-anagrams", "top-k-frequent-elements", "encode-and-decode-strings", "product-of-array-except-self", "valid-sudoku", "longest-consecutive-sequence"]),
    ("Two Pointers", "Imperative and Functional Programming", ["valid-palindrome", "two-sum-ii-input-array-is-sorted", "3sum", "container-with-most-water", "trapping-rain-water"]),
    ("Sliding Window", "Imperative and Functional Programming", ["best-time-to-buy-and-sell-stock", "longest-substring-without-repeating-characters", "longest-repeating-character-replacement", "permutation-in-string", "minimum-window-substring", "sliding-window-maximum"]),
    ("Stack", "Imperative and Functional Programming", ["valid-parentheses", "min-stack", "evaluate-reverse-polish-notation", "generate-parentheses", "daily-temperatures", "car-fleet", "largest-rectangle-in-histogram"]),
    ("Binary Search", "Imperative and Functional Programming", ["binary-search", "search-a-2d-matrix", "koko-eating-bananas", "find-minimum-in-rotated-sorted-array", "search-in-rotated-sorted-array", "time-based-key-value-store", "median-of-two-sorted-arrays"]),
    ("Linked List", "Imperative and Functional Programming", ["reverse-linked-list", "merge-two-sorted-lists", "linked-list-cycle", "reorder-list", "remove-nth-node-from-end-of-list", "copy-list-with-random-pointer", "add-two-numbers", "find-the-duplicate-number", "lru-cache", "merge-k-sorted-lists", "reverse-nodes-in-k-group"]),
    ("Trees", "Imperative and Functional Programming", ["invert-binary-tree", "maximum-depth-of-binary-tree", "diameter-of-binary-tree", "balanced-binary-tree", "same-tree", "subtree-of-another-tree", "lowest-common-ancestor-of-a-binary-search-tree", "binary-tree-level-order-traversal", "binary-tree-right-side-view", "count-good-nodes-in-binary-tree", "validate-binary-search-tree", "kth-smallest-element-in-a-bst", "construct-binary-tree-from-preorder-and-inorder-traversal", "binary-tree-maximum-path-sum", "serialize-and-deserialize-binary-tree"]),
    ("Tries", "Imperative and Functional Programming", ["implement-trie-prefix-tree", "design-add-and-search-words-data-structure", "word-search-ii"]),
    ("Heap / Priority Queue", "Imperative and Functional Programming", ["kth-largest-element-in-a-stream", "last-stone-weight", "k-closest-points-to-origin", "kth-largest-element-in-an-array", "task-scheduler", "design-twitter", "find-median-from-data-stream"]),
    ("Backtracking", "Imperative and Functional Programming", ["subsets", "combination-sum", "combination-sum-ii", "permutations", "subsets-ii", "word-search", "palindrome-partitioning", "letter-combinations-of-a-phone-number", "n-queens"]),
    ("Graphs", "Mathematics A", ["number-of-islands", "max-area-of-island", "clone-graph", "walls-and-gates", "rotting-oranges", "pacific-atlantic-water-flow", "surrounded-regions", "course-schedule", "course-schedule-ii", "graph-valid-tree", "number-of-connected-components-in-an-undirected-graph", "redundant-connection", "word-ladder"]),
    ("Advanced Graphs", "Mathematics A", ["network-delay-time", "reconstruct-itinerary", "min-cost-to-connect-all-points", "swim-in-rising-water", "alien-dictionary", "cheapest-flights-within-k-stops"]),
    ("1-D Dynamic Programming", "Imperative and Functional Programming", ["climbing-stairs", "min-cost-climbing-stairs", "house-robber", "house-robber-ii", "longest-palindromic-substring", "palindromic-substrings", "decode-ways", "coin-change", "maximum-product-subarray", "word-break", "longest-increasing-subsequence", "partition-equal-subset-sum"]),
    ("2-D Dynamic Programming", "Imperative and Functional Programming", ["unique-paths", "longest-common-subsequence", "best-time-to-buy-and-sell-stock-with-cooldown", "coin-change-ii", "target-sum", "interleaving-string", "longest-increasing-path-in-a-matrix", "distinct-subsequences", "edit-distance", "burst-balloons", "regular-expression-matching"]),
    ("Greedy", "Imperative and Functional Programming", ["maximum-subarray", "jump-game", "jump-game-ii", "gas-station", "hand-of-straights", "merge-triplets-to-form-target-triplet", "partition-labels", "valid-parenthesis-string"]),
    ("Intervals", "Imperative and Functional Programming", ["insert-interval", "merge-intervals", "non-overlapping-intervals", "meeting-rooms", "meeting-rooms-ii", "minimum-interval-to-include-each-query"]),
    ("Math & Geometry", "Mathematics A", ["rotate-image", "spiral-matrix", "set-matrix-zeroes", "happy-number", "plus-one", "powx-n", "multiply-strings", "detect-squares"]),
    ("Bit Manipulation", "Computer Architecture", ["single-number", "number-of-1-bits", "counting-bits", "reverse-bits", "missing-number", "sum-of-two-integers", "reverse-integer"]),
    ("SQL (Database)", "Software Tools", ["combine-two-tables", "second-highest-salary", "employees-earning-more-than-their-managers", "duplicate-emails", "customers-who-never-order", "delete-duplicate-emails", "rising-temperature", "department-highest-salary", "rank-scores", "consecutive-numbers"]),
    ("Shell", "Software Tools", ["word-frequency", "valid-phone-numbers", "transpose-file", "tenth-line"]),
]

# The other sites, each its own track. `items` ([label, url]) makes each level/day tickable; otherwise solved ones are logged.
SITES = [
    {"id": "codeforces", "name": "Codeforces", "url": "https://codeforces.com/problemset", "sync": True,
     "why": "Timed contests and rated problems: the best measure of raw problem-solving speed. Start with Div. 3/4 contests."},
    {"id": "exercism", "name": "Exercism", "url": "https://exercism.org/tracks", "for": "C, Haskell, Python, Bash",
     "why": "Free exercises in exactly your course languages (C and Haskell tracks) with human mentoring. Best match to IFP.",
     "links": [["C track", "https://exercism.org/tracks/c"], ["Haskell track", "https://exercism.org/tracks/haskell"], ["Bash track", "https://exercism.org/tracks/bash"], ["Python track", "https://exercism.org/tracks/python"]]},
    {"id": "bandit", "name": "OverTheWire: Bandit", "url": "https://overthewire.org/wargames/bandit/", "for": "Software Tools",
     "why": "A shell game over SSH: each level teaches a Unix tool (find, grep, pipes, permissions, ssh, git). Perfect for Software Tools.",
     "items": [[f"Level {n} → {n + 1}", f"https://overthewire.org/wargames/bandit/bandit{n + 1}.html"] for n in range(0, 34)]},
    {"id": "sqlbolt", "name": "SQLBolt", "url": "https://sqlbolt.com/", "for": "Software Tools",
     "why": "Interactive SQL lessons from SELECT to joins and aggregates, in the browser.",
     "items": [[name.replace("_", " ").capitalize(), f"https://sqlbolt.com/lesson/{name}"] for name in (
         "select_queries_introduction", "select_queries_with_constraints", "select_queries_with_constraints_pt_2",
         "filtering_sorting_query_results", "select_queries_review", "select_queries_with_joins", "select_queries_with_outer_joins",
         "select_queries_with_nulls", "select_queries_with_expressions", "select_queries_with_aggregates",
         "select_queries_with_aggregates_pt_2", "select_queries_order_of_execution", "inserting_rows", "updating_rows",
         "deleting_rows", "creating_tables", "altering_tables", "dropping_tables")]},
    {"id": "aoc", "name": "Advent of Code", "url": "https://adventofcode.com/", "for": "any language",
     "why": "Puzzles every December (12 days from 2025, 25 before). Try them in Haskell or C to make the course languages stick.",
     "items": [[f"2025 day {n}", f"https://adventofcode.com/2025/day/{n}"] for n in range(1, 13)]
              + [[f"2024 day {n}", f"https://adventofcode.com/2024/day/{n}"] for n in range(1, 26)]},
    {"id": "euler", "name": "Project Euler", "url": "https://projecteuler.net/archives", "for": "Mathematics A",
     "why": "Maths-heavy programming problems: number theory, combinatorics, proof-flavoured thinking."},
    {"id": "cses", "name": "CSES Problem Set", "url": "https://cses.fi/problemset/", "for": "algorithms",
     "why": "300 classic algorithm problems in a clean order (sorting, DP, graphs, trees). The step after LeetCode."},
    {"id": "deepml", "name": "Deep-ML", "url": "https://www.deep-ml.com/problems", "for": "AI/ML roadmap",
     "why": "Implement ML from scratch in NumPy (linear algebra, gradients, attention). Directly feeds the master's roadmap."},
    {"id": "kaggle", "name": "Kaggle Learn", "url": "https://www.kaggle.com/learn", "for": "AI/ML roadmap",
     "why": "Short free courses (pandas, ML, deep learning) with notebooks, then the competitions for Project 2."},
]


def path(vault: Path) -> Path:
    return vault / DATA


def load(vault: Path) -> dict:
    p = path(vault)
    d = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    d.setdefault("accounts", {"leetcode": "", "codeforces": "", "github": ""})
    d.setdefault("solved", {})      # site -> {id: {"at": unix, "source": "sync"|"manual", "title": ...}}
    d.setdefault("stats", {})       # site -> what the profile says (counts, rating, repos)
    d.setdefault("synced", {})      # site -> unix time of the last sync
    return d


def save(vault: Path, d: dict) -> None:
    p = path(vault)
    p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
    write_summary(vault, d)


def mark(vault: Path, site: str, pid: str, done: bool, title: str = "") -> dict:
    d = load(vault)
    s = d["solved"].setdefault(site, {})
    if done:
        s.setdefault(pid, {"at": int(time.time()), "source": "manual", "title": title or pid})
    else:
        s.pop(pid, None)
    save(vault, d)
    return d


def _get(url: str, data: dict | None = None, timeout: int = 20):
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data else None, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


# ---------------------------------------------------------------- LeetCode
def leetcode_all(vault: Path, max_age_days: int = 7) -> dict:
    """Every LeetCode problem (slug -> id, title, difficulty, paid), cached weekly in .hub/."""
    f = vault / ".hub" / "leetcode_all.json"
    if f.exists() and time.time() - f.stat().st_mtime < max_age_days * 86400:
        return json.loads(f.read_text(encoding="utf-8"))
    raw = _get("https://leetcode.com/api/problems/all/", timeout=60)
    out = {q["stat"]["question__title_slug"]: {"id": q["stat"]["frontend_question_id"], "title": q["stat"]["question__title"],
           "diff": {1: "Easy", 2: "Medium", 3: "Hard"}[q["difficulty"]["level"]], "paid": q["paid_only"]}
           for q in raw["stat_status_pairs"]}
    f.parent.mkdir(exist_ok=True)
    f.write_text(json.dumps(out), encoding="utf-8")
    return out


def catalog(vault: Path) -> list[dict]:
    """The curated LeetCode problems by pattern, with title/difficulty from LeetCode (slugs it doesn't know are dropped)."""
    try:
        allq = leetcode_all(vault)
    except Exception:
        allq = {}
    out = []
    for name, module, slugs in PATTERNS:
        qs = []
        for s in slugs:
            q = allq.get(s)
            if allq and not q:
                continue
            qs.append({"slug": s, "id": q["id"] if q else None, "title": q["title"] if q else s.replace("-", " ").title(),
                       "diff": q["diff"] if q else "", "paid": q["paid"] if q else False})
        out.append({"pattern": name, "module": module, "problems": qs})
    return out


def sync_leetcode(d: dict, user: str) -> None:
    q = ("query($u:String!){matchedUser(username:$u){username profile{ranking} submitStatsGlobal{acSubmissionNum{difficulty count}}}"
         " recentAcSubmissionList(username:$u,limit:20){title titleSlug timestamp}}")
    r = _get("https://leetcode.com/graphql", {"query": q, "variables": {"u": user}})["data"]
    if not r.get("matchedUser"):
        raise ValueError(f"LeetCode has no user called {user}")
    counts = {x["difficulty"]: x["count"] for x in r["matchedUser"]["submitStatsGlobal"]["acSubmissionNum"]}
    d["stats"]["leetcode"] = {"solved": counts.get("All", 0), "easy": counts.get("Easy", 0), "medium": counts.get("Medium", 0),
                              "hard": counts.get("Hard", 0), "ranking": r["matchedUser"]["profile"]["ranking"]}
    s = d["solved"].setdefault("leetcode", {})
    # LeetCode only shows the latest 20 accepted publicly, so solved problems build up across syncs
    for x in r["recentAcSubmissionList"] or []:
        s.setdefault(x["titleSlug"], {"at": int(x["timestamp"]), "source": "sync", "title": x["title"]})


def sync_codeforces(d: dict, handle: str) -> None:
    info = _get(f"https://codeforces.com/api/user.info?handles={handle}")
    if info.get("status") != "OK":
        raise ValueError(f"Codeforces has no user called {handle}")
    u = info["result"][0]
    st = _get(f"https://codeforces.com/api/user.status?handle={handle}&from=1&count=2000", timeout=40)["result"]
    s = d["solved"].setdefault("codeforces", {})
    for sub in st:
        if sub.get("verdict") == "OK" and "contestId" in sub["problem"]:
            p = sub["problem"]
            s.setdefault(f"{p['contestId']}{p['index']}", {"at": sub["creationTimeSeconds"], "source": "sync",
                         "title": p.get("name", ""), "rating": p.get("rating"),
                         "url": f"https://codeforces.com/problemset/problem/{p['contestId']}/{p['index']}"})
    d["stats"]["codeforces"] = {"rating": u.get("rating"), "max_rating": u.get("maxRating"), "rank": u.get("rank"),
                                "solved": len(s)}


def sync_github(d: dict, user: str) -> None:
    u = _get(f"https://api.github.com/users/{user}")
    repos = _get(f"https://api.github.com/users/{user}/repos?sort=pushed&per_page=30")
    ev = _get(f"https://api.github.com/users/{user}/events/public?per_page=100")
    pushes = {}
    for e in ev:
        if e["type"] == "PushEvent":
            day = e["created_at"][:10]
            pushes[day] = pushes.get(day, 0) + max(1, len(e["payload"].get("commits", [])))
    old = d["stats"].get("github", {}).get("push_days", {})
    d["stats"]["github"] = {"login": u["login"], "public_repos": u["public_repos"], "followers": u["followers"],
                            "avatar": u["avatar_url"], "url": u["html_url"],
                            "repos": [{"name": r["name"], "url": r["html_url"], "desc": r["description"] or "",
                                       "lang": r["language"] or "", "pushed": r["pushed_at"][:10], "stars": r["stargazers_count"]}
                                      for r in repos if not r["fork"]][:12],
                            "push_days": old | pushes}   # GitHub only shows ~90 days of events, so keep older days


def sync(vault: Path, only: str | None = None) -> dict:
    d = load(vault)
    errors = {}
    for site, fn in (("leetcode", sync_leetcode), ("codeforces", sync_codeforces), ("github", sync_github)):
        user = d["accounts"].get(site, "").strip()
        if not user or (only and only != site):
            continue
        d.setdefault("tried", {})[site] = int(time.time())
        try:
            fn(d, user)
            d["synced"][site] = int(time.time())
        except Exception as e:  # noqa: BLE001  (one site being down shouldn't stop the others)
            errors[site] = str(e)[:200]
    save(vault, d)
    return {"errors": errors, **d}


def set_accounts(vault: Path, accounts: dict) -> dict:
    d = load(vault)
    for k in ("leetcode", "codeforces", "github"):
        if k in accounts:
            v = str(accounts[k]).strip().lstrip("@")
            if v and not re.fullmatch(r"[A-Za-z0-9_.-]{1,40}", v):
                raise ValueError(f"That doesn't look like a {k} username.")
            d["accounts"][k] = v
    save(vault, d)
    return d


# ---------------------------------------------------------------- per-problem workspace (Coding/<site>/<slug>/)
STARTERS = {
    "python": ("solution.py", "test_solution.py", "python3 -m pytest -q",
               "# {title}: {url}\n# Write your solution here (paste the function signature from LeetCode).\n\n",
               "from solution import *\n\n\n# Your own test cases: think of edge cases before you submit.\ndef test_example():\n    pass\n"),
    "c": ("solution.c", None, "gcc -Wall -std=c11 -o solution solution.c && ./solution",
          "// {title}: {url}\n#include <stdio.h>\n\nint main(void) {{\n    // test your function on the examples here\n    return 0;\n}}\n", None),
    "haskell": ("Solution.hs", None, "runghc Solution.hs",
                "-- {title}: {url}\nmodule Main where\n\nmain :: IO ()\nmain = do\n  -- test your function on the examples here\n  return ()\n", None),
}


def workspace(vault: Path, site: str, pid: str, title: str, url: str, language: str = "python") -> Path:
    """A folder to solve one problem in the hub's editor (sandboxed runs, your own tests, AI review)."""
    site = re.sub(r"[^a-z0-9-]", "", site.lower()) or "other"
    slug = re.sub(r"[^a-z0-9-]", "", pid.lower()) or "problem"
    d = vault / "Coding" / site / slug
    if (d / "README.md").exists():
        return d
    main, test, run, body, tbody = STARTERS.get(language, STARTERS["python"])
    d.mkdir(parents=True, exist_ok=True)
    (d / "README.md").write_text(
        f"---\ntitle: \"{title.replace(chr(34), chr(39))}\"\nsite: {site}\nproblem: \"{pid}\"\nurl: \"{url}\"\nlanguage: {language}\n"
        f"run_cmd: \"{run}\"\nstatus: active\ncreated: {dt.date.today()}\ntags: [coding-practice]\n---\n# {title}\n\n"
        f"[Open the problem]({url}) (read it there; submit there too, so your profile and streak update).\n\n"
        f"## Approach\n_Before coding: the pattern, the idea in one sentence, time and space complexity._\n\n"
        f"## What I learned\n", encoding="utf-8")
    (d / main).write_text(body.format(title=title, url=url), encoding="utf-8")
    if test:
        (d / test).write_text(tbody, encoding="utf-8")
    (d / "notes.md").write_text(f"---\ntags: [coding-notes]\n---\n# {title}: notes\n", encoding="utf-8")
    return d


def write_summary(vault: Path, d: dict) -> None:
    """Progress/Coding practice.md: what's linked and solved, readable in Obsidian (and by the mentor)."""
    lines = ["---", "tags: [progress, coding]", f"updated: {dt.date.today()}", "---", "# Coding practice", "",
             "_Written by the hub from Progress/coding.json (LeetCode, Codeforces, GitHub and other sites)._", ""]
    st = d["stats"]
    if st.get("leetcode"):
        x = st["leetcode"]
        lines.append(f"- **LeetCode** ({d['accounts'].get('leetcode')}): {x['solved']} solved ({x['easy']} easy, {x['medium']} medium, {x['hard']} hard)")
    if st.get("codeforces"):
        x = st["codeforces"]
        lines.append(f"- **Codeforces** ({d['accounts'].get('codeforces')}): rating {x.get('rating') or 'unrated'}, {x['solved']} solved")
    if st.get("github"):
        x = st["github"]
        lines.append(f"- **GitHub** ([{x['login']}]({x['url']})): {x['public_repos']} public repos")
    by_pattern = {s: name for name, _, slugs in PATTERNS for s in slugs}
    lc = d["solved"].get("leetcode", {})
    if lc:
        lines += ["", "## LeetCode solved (latest first)"]
        for slug, v in sorted(lc.items(), key=lambda kv: -kv[1]["at"])[:60]:
            lines.append(f"- {dt.date.fromtimestamp(v['at'])} [{v.get('title') or slug}](https://leetcode.com/problems/{slug}/)"
                         + (f" · {by_pattern[slug]}" if slug in by_pattern else ""))
    others = {k: v for k, v in d["solved"].items() if k != "leetcode" and v}
    for site, items in others.items():
        lines += ["", f"## {site}: {len(items)} done"]
    vault.joinpath("Progress", "Coding practice.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    cmd = sys.argv[1] if len(sys.argv) > 1 else "sync"
    if cmd == "validate":
        allq = leetcode_all(VAULT, max_age_days=0)
        bad = [s for _, _, slugs in PATTERNS for s in slugs if s not in allq]
        print(f"{sum(len(s) for *_, s in PATTERNS)} curated, {len(bad)} unknown: {bad}")
    else:
        r = sync(VAULT)
        print(json.dumps({"errors": r["errors"], "stats": r["stats"]}, indent=1)[:2000])
