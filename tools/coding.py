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

# Which of the student's own concept notes each pattern exercises (matched on note names in Modules/*/Concepts, so new
# notes are picked up automatically). Careful with false friends: "heap" in the C notes means heap memory.
PATTERN_TOPICS = {
    "Arrays & Hashing": [r"\barray", r"\bhash"], "Two Pointers": [r"\barray", r"edge cases in loops"],
    "Sliding Window": [r"\barray", r"for loops"], "Stack": [r"(?<!abstraction )\bstack\b", r"reverse polish"],
    "Binary Search": [r"binary search"], "Linked List": [r"linked list", r"pointer-to-pointer", r"malloc", r"dynamically allocating"],
    "Trees": [r"\btree", r"recursive data"], "Tries": [r"\btree"], "Heap / Priority Queue": [r"\bsort"],
    "Backtracking": [r"recurs"], "Graphs": [r"\bgraph", r"\brelations?\b"], "Advanced Graphs": [r"\bgraph", r"orders\b"],
    "1-D Dynamic Programming": [r"recurs", r"\bfold"], "2-D Dynamic Programming": [r"recurs", r"\barray"],
    "Greedy": [r"\bsort"], "Intervals": [r"\bsort", r"orders\b"], "Math & Geometry": [r"integer", r"\bfunction composition"],
    "Bit Manipulation": [r"\bbit", r"two's complement", r"integer representation", r"hexadecimal"],
    "SQL (Database)": [r"\bsql\b", r"database", r"relational"], "Shell": [r"(?<!secure )\bshell", r"pipeline", r"\bgrep", r"\bsed\b", r"regular expression"],
}
# LeetCode accepts these course languages per pattern (it has no Haskell: use Codeforces, CSES, Exercism, AoC for that)
def pattern_langs(name: str) -> list[str]:
    return ["sql"] if name.startswith("SQL") else ["bash"] if name == "Shell" else ["python", "c"]


# The other sites, each its own track. `items` ([label, url]) makes each level/day tickable; `problem_url` turns a
# problem id into its page (for "Solve here" workspaces); `langs` are the course languages the site accepts.
ANY = ["python", "c", "haskell", "sql", "bash"]
SITES = [
    {"id": "codeforces", "name": "Codeforces", "url": "https://codeforces.com/problemset", "sync": True, "langs": ["python", "c", "haskell"],
     "id_hint": "e.g. 1700A", "problem_url": "https://codeforces.com/problemset/problem/{contest}/{index}", "submit": "https://codeforces.com/problemset/submit",
     "why": "Timed contests and rated problems: the best measure of raw problem-solving speed. Start with Div. 3/4 contests. Accepts Haskell."},
    {"id": "exercism", "name": "Exercism", "url": "https://exercism.org/tracks", "for": "C, Haskell, Python, Bash", "langs": ["python", "c", "haskell", "bash"],
     "id_hint": "track/exercise, e.g. haskell/leap", "problem_url": "https://exercism.org/tracks/{track}/exercises/{exercise}",
     "why": "Free exercises in exactly your course languages (C and Haskell tracks) with human mentoring. Best match to IFP.",
     "links": [["C track", "https://exercism.org/tracks/c"], ["Haskell track", "https://exercism.org/tracks/haskell"], ["Bash track", "https://exercism.org/tracks/bash"], ["Python track", "https://exercism.org/tracks/python"]]},
    {"id": "cses", "name": "CSES Problem Set", "url": "https://cses.fi/problemset/", "for": "algorithms", "langs": ["python", "c", "haskell"],
     "id_hint": "task number, e.g. 1068", "problem_url": "https://cses.fi/problemset/task/{id}",
     "why": "300 classic algorithm problems in a clean order (sorting, DP, graphs, trees). The step after LeetCode."},
    {"id": "codingame", "name": "CodinGame", "url": "https://www.codingame.com/training", "for": "bots & puzzles", "langs": ["python", "c", "haskell", "bash"],
     "id_hint": "puzzle name, e.g. the-descent", "problem_url": "https://www.codingame.com/training/easy/{id}",
     "why": "Puzzles and multiplayer bot arenas: refine a bot daily against others (a gentle way into search, heuristics and RL).",
     "links": [["Puzzles", "https://www.codingame.com/training"], ["Bot arenas", "https://www.codingame.com/multiplayer/bot-programming"]]},
    {"id": "euler", "name": "Project Euler", "url": "https://projecteuler.net/archives", "for": "Mathematics A", "langs": ANY,
     "id_hint": "problem number, e.g. 12", "problem_url": "https://projecteuler.net/problem={id}", "answer": True,
     "why": "Maths-heavy programming problems: number theory, combinatorics, the habit of proving before coding."},
    {"id": "aoc", "name": "Advent of Code", "url": "https://adventofcode.com/", "for": "any language", "langs": ANY,
     "id_hint": "year-day, e.g. 2024-5", "problem_url": "https://adventofcode.com/{year}/day/{day}", "answer": True,
     "why": "Puzzles every December (12 days from 2025, 25 before). Try them in Haskell or C to make the course languages stick.",
     "items": [[f"2025 day {n}", f"https://adventofcode.com/2025/day/{n}"] for n in range(1, 13)]
              + [[f"2024 day {n}", f"https://adventofcode.com/2024/day/{n}"] for n in range(1, 26)]},
    {"id": "bandit", "name": "OverTheWire: Bandit", "url": "https://overthewire.org/wargames/bandit/", "for": "Software Tools", "langs": ["bash"],
     "why": "A shell game over SSH: each level teaches a Unix tool (find, grep, pipes, permissions, ssh, git). Perfect for Software Tools.",
     "items": [[f"Level {n} → {n + 1}", f"https://overthewire.org/wargames/bandit/bandit{n + 1}.html"] for n in range(0, 34)]},
    {"id": "sqlbolt", "name": "SQLBolt", "url": "https://sqlbolt.com/", "for": "Software Tools", "langs": ["sql"],
     "why": "Interactive SQL lessons from SELECT to joins and aggregates, in the browser.",
     "items": [[name.replace("_", " ").capitalize(), f"https://sqlbolt.com/lesson/{name}"] for name in (
         "select_queries_introduction", "select_queries_with_constraints", "select_queries_with_constraints_pt_2",
         "filtering_sorting_query_results", "select_queries_review", "select_queries_with_joins", "select_queries_with_outer_joins",
         "select_queries_with_nulls", "select_queries_with_expressions", "select_queries_with_aggregates",
         "select_queries_with_aggregates_pt_2", "select_queries_order_of_execution", "inserting_rows", "updating_rows",
         "deleting_rows", "creating_tables", "altering_tables", "dropping_tables")]},
    {"id": "deepml", "name": "Deep-ML", "url": "https://www.deep-ml.com/problems", "for": "AI/ML roadmap", "langs": ["python"],
     "id_hint": "problem number, e.g. 1", "problem_url": "https://www.deep-ml.com/problems/{id}",
     "why": "Implement ML from scratch in NumPy (linear algebra, gradients, attention). Directly feeds the master's roadmap."},
    {"id": "kaggle", "name": "Kaggle", "url": "https://www.kaggle.com/competitions", "for": "AI/ML roadmap", "langs": ["python"],
     "id_hint": "competition, e.g. titanic", "problem_url": "https://www.kaggle.com/competitions/{id}",
     "why": "Playground and community competitions with rolling leaderboards: predictive data science end to end (Project 2).",
     "links": [["Competitions", "https://www.kaggle.com/competitions"], ["Learn", "https://www.kaggle.com/learn"]]},
    {"id": "huggingface", "name": "Hugging Face", "url": "https://huggingface.co/spaces", "for": "AI/ML roadmap", "langs": ["python"],
     "id_hint": "model or space, e.g. you/my-space", "problem_url": "https://huggingface.co/{id}",
     "why": "The model hub and Spaces: fine-tune and evaluate open models, deploy demos, and use the free courses (Project 5).",
     "links": [["Spaces", "https://huggingface.co/spaces"], ["Models", "https://huggingface.co/models"], ["Courses", "https://huggingface.co/learn"]]},
    {"id": "drivendata", "name": "DrivenData", "url": "https://www.drivendata.org/competitions/", "for": "AI/ML roadmap", "langs": ["python"],
     "id_hint": "competition slug", "problem_url": "https://www.drivendata.org/competitions/{id}/",
     "why": "Applied data science competitions on health, development and conservation: real data, real stakes."},
    {"id": "numerai", "name": "Numerai", "url": "https://numer.ai/tournament", "for": "AI/ML roadmap", "langs": ["python"],
     "id_hint": "round or model name", "problem_url": "https://numer.ai/tournament",
     "why": "A weekly ML tournament on obfuscated data: practice model building and honest validation (participating is free; staking is optional and not needed).",
     "links": [["Tournament", "https://numer.ai/tournament"], ["Docs", "https://docs.numer.ai/"]]},
]
SITE = {x["id"]: x for x in SITES} | {"leetcode": {"id": "leetcode", "name": "LeetCode", "url": "https://leetcode.com/problemset/",
                                                   "langs": ["python", "c", "sql", "bash"], "problem_url": "https://leetcode.com/problems/{id}/"}}


def problem_url(site: str, pid: str) -> str:
    """The page for a problem id on a site (Codeforces 1700A, Exercism haskell/leap, Advent of Code 2024-5, …)."""
    s = SITE.get(site, {})
    tpl, pid = s.get("problem_url", ""), pid.strip()
    if not tpl:
        return s.get("url", "")
    if "{contest}" in tpl and (m := re.fullmatch(r"(\d+)\s*([A-Za-z]\d?)", pid)):
        return tpl.format(contest=m[1], index=m[2].upper())
    if "{track}" in tpl and (m := re.fullmatch(r"([\w-]+)/([\w-]+)", pid)):
        return tpl.format(track=m[1], exercise=m[2])
    if "{year}" in tpl and (m := re.fullmatch(r"(\d{4})\D+(\d{1,2})", pid)):
        return tpl.format(year=m[1], day=int(m[2]))
    return tpl.format(id=pid) if "{id}" in tpl else s.get("url", "")


# What a problem id looks like on each site, and how to read it out of a pasted link
ID_FORMS = {
    "leetcode": [r"leetcode\.com/problems/([a-z0-9-]+)", r"^([a-z0-9]+(?:-[a-z0-9]+)*)$"],
    "codeforces": [r"problemset/problem/(\d+)/([A-Za-z]\d?)", r"contest/(\d+)/problem/([A-Za-z]\d?)", r"^(\d+)\s*([A-Za-z]\d?)$"],
    "exercism": [r"tracks/([\w-]+)/exercises/([\w-]+)", r"^([\w-]+)/([\w-]+)$"],
    "cses": [r"task/(\d+)", r"^(\d+)$"], "euler": [r"problem=(\d+)", r"^(\d+)$"], "deepml": [r"problems/(\d+)", r"^(\d+)$"],
    "aoc": [r"(\d{4})/day/(\d+)", r"^(\d{4})\D+(\d{1,2})$"],
    "kaggle": [r"competitions/([\w-]+)", r"^([\w-]+)$"], "drivendata": [r"competitions/([\w-]+)", r"^([\w-]+)$"],
    "huggingface": [r"huggingface\.co/((?:spaces/|datasets/)?[\w.-]+/[\w.-]+)", r"^([\w.-]+/[\w.-]+)$"],
    "codingame": [r"codingame\.com/(?:training/\w+|ide/puzzle|multiplayer/[\w-]+/[\w-]+)/([\w-]+)", r"^([\w-]+)$"],
}
JOIN = {"codeforces": "", "exercism": "/", "aoc": "-"}


def parse_problem(site: str, text: str) -> str | None:
    """A problem id from what the student typed or pasted (an id or the problem's link); None if it isn't one."""
    text = text.strip()
    if site not in ID_FORMS:
        return text or None
    for rx in ID_FORMS[site]:
        if m := re.search(rx, text):
            parts = [g for g in m.groups() if g]
            return JOIN.get(site, "").join([parts[0], parts[1].upper()] if site == "codeforces" else parts)
    return None


def _cached(vault: Path, name: str, url: str, days: int = 7):
    f = vault / ".hub" / name
    if f.exists() and time.time() - f.stat().st_mtime < days * 86400:
        return json.loads(f.read_text(encoding="utf-8"))
    req = urllib.request.Request(url, headers={"User-Agent": UA["User-Agent"]})
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read().decode("utf-8")
    data = json.loads(raw) if raw.lstrip().startswith(("{", "[")) else raw
    f.parent.mkdir(exist_ok=True)
    f.write_text(json.dumps(data), encoding="utf-8")
    return data


def suggest(vault: Path, site: str, language: str = "python") -> dict:
    """A problem the student hasn't done yet on this site, in their language where the site cares. It starts easy and
    steps up as they solve problems cleanly (practice_log.level: one step per 3 solves with at most 1 hint)."""
    import random
    import practice_log
    lv = practice_log.level(vault, site)
    d = load(vault)
    done = set(d["solved"].get(site, {})) | {w["id"] for w in workspaces(vault) if w["site"] == site}
    if site == "codeforces":
        ps = _cached(vault, "cf_problems.json", "https://codeforces.com/api/problemset.problems")["result"]["problems"]
        r = min(800 + 100 * lv, 2400)
        easy = [p for p in ps if p.get("rating") in (r, r + 100) and f"{p['contestId']}{p['index']}" not in done]
        p = random.choice(easy[:400])
        return {"id": f"{p['contestId']}{p['index']}", "title": f"{p['name']} ({p['rating']})", "tags": p.get("tags", [])}
    if site == "exercism":
        track = language if language in ("python", "c", "haskell", "bash") else "python"
        ex = _cached(vault, f"exercism_{track}.json", f"https://raw.githubusercontent.com/exercism/{track}/main/config.json")["exercises"]["practice"]
        todo = [e for e in sorted(ex, key=lambda e: e.get("difficulty", 9)) if f"{track}/{e['slug']}" not in done and not e.get("status") == "deprecated"]
        e = next((e for e in todo if e.get("difficulty", 1) >= 1 + 2 * lv), todo[0])
        return {"id": f"{track}/{e['slug']}", "title": e.get("name") or e["slug"].replace("-", " ").title()}
    if site == "cses":
        html = _cached(vault, "cses.json", "https://cses.fi/problemset/")
        tasks = re.findall(r'href="/problemset/task/(\d+)">([^<]+)', html)
        tid, title = next((t, n) for t, n in tasks if t not in done)
        return {"id": tid, "title": title}
    if site == "euler":
        n = next(i for i in range(1, 1000) if str(i) not in done)
        return {"id": str(n), "title": f"Project Euler {n}"}
    if site == "aoc":
        day = next(lbl for lbl, _ in SITE["aoc"]["items"] if lbl not in d["solved"].get("aoc", {}) and lbl.replace(" day ", "-") not in done)
        return {"id": day.replace(" day ", "-"), "title": f"Advent of Code {day}"}
    if site == "deepml":
        n = next(i for i in range(1, 500) if str(i) not in done)
        return {"id": str(n), "title": f"Deep-ML {n}"}
    raise ValueError(f"No suggestions for {SITE.get(site, {}).get('name', site)}: pick one on the site and paste its link.")


def concept_links(vault: Path, pattern: str, k: int = 4) -> list[dict]:
    """The student's concept notes this pattern exercises, best matches first."""
    pats = [re.compile(x, re.I) for x in PATTERN_TOPICS.get(pattern, [])]
    if not pats:
        return []
    hits = []
    for n in (vault / "Modules").glob("*/Concepts/*.md"):
        score = sum(bool(x.search(n.stem)) for x in pats)
        if score:
            hits.append((-score, len(n.stem), {"name": n.stem, "module": n.parent.parent.name, "path": n.relative_to(vault).as_posix()}))
    return [h[2] for h in sorted(hits, key=lambda h: h[:2])[:k]]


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
        out.append({"pattern": name, "module": module, "problems": qs, "langs": pattern_langs(name), "topics": concept_links(vault, name)})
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
STARTERS = {   # main file, extra file, run command, main body, extra body
    "python": ("solution.py", "test_solution.py", "python3 -m pytest -q",
               "# {title}: {url}\n# Write your solution here (paste the function signature from the site).\n\n",
               "from solution import *\n\n\n# Your own test cases: think of edge cases before you submit.\ndef test_example():\n    pass\n"),
    "c": ("solution.c", None, "gcc -Wall -std=c11 -o solution solution.c -lm && ./solution",
          "// {title}: {url}\n#include <stdio.h>\n\nint main(void) {{\n    // test your function on the examples here\n    return 0;\n}}\n", None),
    "haskell": ("Solution.hs", None, "runghc Solution.hs",
                "-- {title}: {url}\nmodule Main where\n\nmain :: IO ()\nmain = do\n  -- test your function on the examples here\n  return ()\n", None),
    "sql": ("solution.sql", "schema.sql", "cat schema.sql solution.sql | sqlite3 -header -column",
            "-- {title}: {url}\n-- Your query. Recreate the problem's tables with a few test rows in schema.sql.\n\n",
            "-- CREATE TABLE ... ; INSERT INTO ... VALUES ...;  (the example tables from the problem)\n"),
    "bash": ("solution.sh", "file.txt", "bash solution.sh",
             "#!/bin/bash\n# {title}: {url}\n# LeetCode's shell problems read file.txt; put the example input there.\n\n", ""),
}
MAIN_FILES = [v[0] for v in STARTERS.values()]
SITE_LABEL = lambda site: SITE.get(site, {}).get("name") or folder_meta(Path(__file__).resolve().parents[1], site).get("title") or site  # noqa: E731


def _pattern_of(slug: str) -> str:
    return next((name for name, _, slugs in PATTERNS if slug in slugs), "")


# a problem's tags (Codeforces tags, CSES sections…) → the pattern whose course topics it exercises
TAG_PATTERNS = [(r"greedy|sorting", "Greedy"), (r"binary search", "Binary Search"), (r"\bdp\b|dynamic programming", "1-D Dynamic Programming"),
                (r"shortest path|dijkstra", "Advanced Graphs"), (r"graph|dfs|bfs", "Graphs"), (r"tree", "Trees"),
                (r"bit", "Bit Manipulation"), (r"math|number theory|geometry|combinatorics", "Math & Geometry"),
                (r"two pointers", "Two Pointers"), (r"string|hashing", "Arrays & Hashing"), (r"recurs|backtrack|brute", "Backtracking"),
                (r"sql|database", "SQL (Database)"), (r"shell|bash", "Shell")]


def patterns_of(site: str, pid: str, tags=()) -> list[str]:
    if site == "leetcode" and _pattern_of(pid):
        return [_pattern_of(pid)]
    text = " ".join(tags).lower()
    return list(dict.fromkeys(name for rx, name in TAG_PATTERNS if re.search(rx, text)))[:3]


def workspace_dir(vault: Path, site: str, pid: str) -> Path:
    site = re.sub(r"[^a-z0-9-]", "", site.lower()) or "other"
    return vault / "Coding" / site / (re.sub(r"-+", "-", re.sub(r"[^a-z0-9-]", "-", pid.lower())).strip("-") or "problem")


def workspace(vault: Path, site: str, pid: str, title: str, url: str = "", language: str = "python", tags=()) -> Path:
    """A folder to solve one problem in the hub's editor (sandboxed runs, your own tests, an AI coach), linked in
    Obsidian to the course topics it exercises."""
    d = workspace_dir(vault, site, pid)
    site = d.parent.name
    if (d / "README.md").exists():
        return d
    language = language if language in STARTERS else "python"
    url = url or problem_url(site, pid)
    main, extra, run, body, ebody = STARTERS[language]
    pats = patterns_of(site, pid, tags)
    pattern = ", ".join(pats)
    topics = list({t["path"]: t for p in pats for t in concept_links(vault, p)}.values())[:4]
    links = " · ".join("[[" + t["name"] + "]]" for t in topics)
    paths = ", ".join(json.dumps(t["path"]) for t in topics)
    d.mkdir(parents=True, exist_ok=True)
    (d / "README.md").write_text(
        f"---\ntitle: \"{title.replace(chr(34), chr(39))}\"\nsite: {site}\nproblem: \"{pid}\"\nurl: \"{url}\"\nlanguage: {language}\n"
        f"run_cmd: \"{run}\"\nstatus: attempting\npattern: \"{pattern}\"\ntopics: [{paths}]\n"
        f"created: {dt.date.today()}\ntags: [coding-practice, {site}]\n---\n# {title}\n\n"
        f"[Open the problem on {SITE_LABEL(site)}]({url}): read it there, and submit there so your profile updates.\n"
        + (f"\nPattern: **{pattern}**. Course topics: {links}\n" if topics else "")
        + "\n## Approach\n_Before coding: the idea in one sentence, then time and space complexity._\n\n## What I learned\n", encoding="utf-8")
    (d / main).write_text(body.format(title=title, url=url), encoding="utf-8")
    if extra:
        (d / extra).write_text(ebody, encoding="utf-8")
    import practice_log   # the problem's Obsidian note: lessons, timeline, coach (kept out of GitHub)
    practice_log.ensure(vault, d)
    return d


def solution_file(d: Path) -> Path | None:
    return next((d / f for f in MAIN_FILES if (d / f).exists()), None)


def _meta(readme: Path) -> dict:
    text = readme.read_text(encoding="utf-8")
    m = re.match(r"---\n(.*?)\n---", text.replace("\r\n", "\n"), re.S)
    out = {}
    for line in (m[1].splitlines() if m else []):
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip().strip('"')
    return out


def workspaces(vault: Path) -> list[dict]:
    """Every practice workspace with its status, for the tracker (newest activity first)."""
    solved = load(vault)["solved"]
    out = []
    for rd in (vault / "Coding").glob("*/*/README.md"):
        d, m = rd.parent, _meta(rd)
        site, pid = m.get("site", d.parent.name), m.get("problem", d.name)
        files = [f for f in d.rglob("*") if f.is_file() and ".git" not in f.parts]
        runs = (d / ".runs.log").read_text(encoding="utf-8").splitlines() if (d / ".runs.log").exists() else []
        accepted = m.get("status") == "accepted" or pid in solved.get(site, {})
        out.append({"dir": d.relative_to(vault).as_posix(), "site": site, "site_name": SITE_LABEL(site), "id": pid,
                    "title": m.get("title", d.name), "url": m.get("url", ""), "language": m.get("language", ""),
                    "status": "accepted" if accepted else ("attempting" if runs or len(files) > 4 else "new"),
                    "runs": len(runs), "last_ok": bool(runs) and " exit 0 " in runs[-1],
                    "updated": max((f.stat().st_mtime for f in files), default=rd.stat().st_mtime),
                    "submit": SITE.get(site, {}).get("submit") or m.get("url", ""), "answer": bool(SITE.get(site, {}).get("answer"))})
    return sorted(out, key=lambda w: -w["updated"])


def _add_practice_line(note: Path, line: str) -> None:
    """Append a line under `## Practice problems` in a concept note (created at the end if missing)."""
    raw = note.read_text(encoding="utf-8")
    eol = "\r\n" if "\r\n" in raw else "\n"
    text = raw.replace("\r\n", "\n")
    key = line.split("]]")[0]
    if key in text:
        return
    if "\n## Practice problems\n" in text:
        a = text.index("\n## Practice problems\n") + len("\n## Practice problems\n")
        nxt = text.find("\n## ", a)
        nxt = len(text) if nxt < 0 else nxt
        text = text[:nxt].rstrip("\n") + "\n" + line + "\n" + text[nxt:]
    else:
        text = text.rstrip("\n") + "\n\n## Practice problems\n" + line + "\n"
    note.write_text(text.replace("\n", eol), encoding="utf-8", newline="")


def accept(vault: Path, d: Path) -> dict:
    """The student says the site accepted their solution: mark it solved (XP), and link it from the concept notes it
    exercises, so Obsidian shows which real problems back each topic."""
    rd = d / "README.md"
    m = _meta(rd)
    raw = rd.read_text(encoding="utf-8")
    raw = re.sub(r"^status: .*$", "status: accepted", raw, count=1, flags=re.M)
    if not re.search(r"^accepted: ", raw, re.M):
        raw = re.sub(r"^status: accepted$", f"status: accepted\naccepted: {dt.date.today()}", raw, count=1, flags=re.M)
    rd.write_text(raw, encoding="utf-8")
    site, pid, title = m.get("site", d.parent.name), m.get("problem", d.name), m.get("title", d.name)
    mark(vault, site, pid, True, title)
    rel = d.relative_to(vault).as_posix()
    linked = []
    topics = re.findall(r'"([^"]+\.md)"', m.get("topics", ""))
    if not topics and site == "leetcode":   # workspaces made before topic links existed
        topics = [t["path"] for t in concept_links(vault, _pattern_of(pid))]
    for t in topics:
        note = vault / t
        if note.exists():
            _add_practice_line(note, f"- {dt.date.today()} [[{rel}/README|{title}]] ({SITE_LABEL(site)}, {m.get('language', '')})")
            linked.append(Path(t).stem)
    return {"ok": True, "linked": linked}


def repo_name(site: str) -> str:
    """Each practice site is its own GitHub repository (leetcode-solutions, …); a folder the student named is a
    repository with that name."""
    return f"{site}-solutions" if site in SITE else site


def repo_description(site: str) -> str:
    if site not in SITE:
        m = folder_meta(Path(__file__).resolve().parents[1], site)
        return m.get("description") or f"{m.get('title', site)}: written while studying Computer Science at the University of Bristol"
    return f"My {SITE_LABEL(site)} solutions, written while studying Computer Science at the University of Bristol"


# ---------------------------------------------------------------- folders the student names (each its own GitHub repo)
FOLDER_META = ".folder.json"


def folder_slug(name: str) -> str:
    s = re.sub(r"-+", "-", re.sub(r"[^a-z0-9-]", "-", name.lower())).strip("-")[:60]
    if not s:
        raise ValueError("Give the folder a name.")
    if s in SITE:
        raise ValueError(f"'{s}' is a practice site's folder already; pick another name.")
    return s


def folder_meta(vault: Path, slug: str) -> dict:
    f = vault / "Coding" / slug / FOLDER_META
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def make_folder(vault: Path, name: str, description: str = "", book: str = "") -> dict:
    """A folder for the student's own code (book exercises, experiments…): Coding/<slug>/, a GitHub repo of that name."""
    slug = folder_slug(name)
    d = vault / "Coding" / slug
    if not (d / FOLDER_META).exists():
        d.mkdir(parents=True, exist_ok=True)
        (d / FOLDER_META).write_text(json.dumps({"title": name.strip(), "description": description.strip(), "book": book,
                                                 "created": str(dt.date.today())}, indent=1), encoding="utf-8")
    return folder_meta(vault, slug) | {"slug": slug}


def folders(vault: Path) -> list[dict]:
    ws = workspaces(vault)
    return [folder_meta(vault, f.parent.name) | {"slug": f.parent.name, "repo": repo_name(f.parent.name),
                                                 "projects": sum(w["site"] == f.parent.name for w in ws)}
            for f in sorted((vault / "Coding").glob(f"*/{FOLDER_META}"))]


def folder_project(vault: Path, folder: str, name: str, language: str = "python", book: str = "", page: int = 0) -> Path:
    """A project inside a folder: same editor, sandboxed runs, mentor and Obsidian note as practice problems."""
    if not (vault / "Coding" / folder / FOLDER_META).exists():
        raise ValueError("No such folder.")
    pid = re.sub(r"-+", "-", re.sub(r"[^a-z0-9-]", "-", name.lower())).strip("-")[:60] or "project"
    d = workspace(vault, folder, pid, name.strip() or pid, "", language)
    if book:   # code from a book: the README says where in the book, so the mentor can read that page
        rd = d / "README.md"
        raw = rd.read_text(encoding="utf-8")
        if "from_book:" not in raw:
            rd.write_text(raw.replace("\ntags: [", f"\nfrom_book: \"{book}\"\nbook_page: {int(page)}\ntags: [", 1)
                          + f"\nFrom the book **{book}**, page {int(page)} ([[Library/{book}]]).\n", encoding="utf-8")
    return d


def adopt_nested_repos(vault: Path, site: str) -> list[str]:
    """Before Coding/<site>/ becomes one repository: a workspace that was published on its own (older hub) would nest.
    Ones never pushed (no remote) join the site's repo; their old .git is moved to .hub/old-gitdirs/ (kept, not
    deleted). Ones with a remote stay separate and are left out of the site's repo."""
    import shutil
    import subprocess
    kept = []
    root = vault / "Coding" / site
    gi = root / ".gitignore"
    for g in root.glob("*/.git"):
        d = g.parent
        rel = d.relative_to(root).as_posix()
        remote = subprocess.run(["git", "remote"], cwd=d, capture_output=True, text=True).stdout.strip()
        if remote:
            kept.append(rel)
            lines = gi.read_text(encoding="utf-8").splitlines() if gi.exists() else []
            if f"/{rel}/" not in lines:
                gi.write_text("\n".join(lines + [f"/{rel}/"]) + "\n", encoding="utf-8")
        else:
            dest = vault / ".hub" / "old-gitdirs" / f"{site}__{rel}"
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(g), str(dest))
    # the vault's own .gitignore had one line per published workspace; "/Coding/<site>/" now covers this site's
    vg = vault / ".gitignore"
    if vg.exists():
        lines = vg.read_text(encoding="utf-8").splitlines()
        vg.write_text("\n".join(x for x in lines if not x.startswith(f"/Coding/{site}/") or x == f"/Coding/{site}/") + "\n", encoding="utf-8")
    return kept


def write_repo_readme(vault: Path, site: str) -> None:
    """Coding/<site>/README.md: the front page of that site's solutions repository on GitHub."""
    ws = [w for w in workspaces(vault) if w["site"] == site]
    if site not in SITE:   # a folder of the student's own projects
        m = folder_meta(vault, site)
        rows = [f"| [{w['title']}]({w['dir'].split('/')[-1]}/) | {w['language']} |" for w in sorted(ws, key=lambda w: w["title"])]
        (vault / "Coding" / site / "README.md").write_text(
            f"# {m.get('title', site)}\n\n{repo_description(site)}\n\n| Project | Language |\n| --- | --- |\n" + "\n".join(rows) + "\n",
            encoding="utf-8")
        return
    rows = [f"| [{w['title']}]({w['url']}) | {w['language']} | {'✅ accepted' if w['status'] == 'accepted' else w['status']} | [code]({w['dir'].split('/')[-1]}/) |"
            for w in sorted(ws, key=lambda w: w["title"])]
    done = sum(w["status"] == "accepted" for w in ws)
    (vault / "Coding" / site / "README.md").write_text(
        f"# {SITE_LABEL(site)} solutions\n\n{repo_description(site)}. {done} accepted of {len(ws)} attempted.\n\n"
        "| Problem | Language | Status | Code |\n| --- | --- | --- | --- |\n" + "\n".join(rows) + "\n", encoding="utf-8")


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
            ws = vault / "Coding" / "leetcode" / slug / "README.md"
            lines.append(f"- {dt.date.fromtimestamp(v['at'])} [{v.get('title') or slug}](https://leetcode.com/problems/{slug}/)"
                         + (f" · {by_pattern[slug]}" if slug in by_pattern else "")
                         + (f" · [[Coding/leetcode/{slug}/README|my solution]]" if ws.exists() else ""))
    others = {k: v for k, v in d["solved"].items() if k != "leetcode" and v}
    for site, items in others.items():
        lines += ["", f"## {SITE_LABEL(site)}: {len(items)} done"]
        for pid, v in sorted(items.items(), key=lambda kv: -kv[1]["at"])[:20]:
            lines.append(f"- {dt.date.fromtimestamp(v['at'])} {v.get('title') or pid}")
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
