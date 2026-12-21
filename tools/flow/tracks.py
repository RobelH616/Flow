"""Beyond-uni tracks (Phase 7): books, languages and coding sites, spoon-fed one unit at a time like lectures.

A track (Progress/tracks.json) is an ordered list of units and a weekly time target:
  book       a Library PDF: one unit per chapter (its bookmarks), else per 25 pages; done when the reader has passed
             the unit's last page (library.json) or it's ticked. Read in the hub's reader; "Code this" for code books.
  exercism   a language on Exercism: the track's own syllabus (its public config.json: concept exercises in order, then
             practice exercises by difficulty; metadata only). "Get it" runs the official CLI (`exercism download`)
             and opens the exercise in the hub's workspace (editor + sandbox + coach); "Submit" runs `exercism submit`.
             The CLI keeps its own token (the student runs `exercism configure --token ...` once): the hub never sees it.
  leetcode   the curated patterns (coding.PATTERNS): a unit is done after NEED_SOLVED of its problems are solved.
  codeforces a rating ladder (800, 900, ...): NEED_SOLVED solved at that rating.
Coding sites carry over: anything already solved (profile sync, Accepted in a workspace) counts. LeetCode and
Codeforces are never logged into or submitted to by the hub: "Copy & open" copies the workspace's code and opens
the problem page; the student submits there and presses Accepted. Problem statements are never fetched.
Practice works for tracks: a unit that names course topics (LeetCode patterns' concept notes, Exercism concepts
matching a concept note) offers a Practice block on them (bank, templates, Parsons as usual).
Time: a session (Start -> Stop) logs its minutes (capped at SESSION_CAP); the weekly target shrinks in the last
4 weeks before any current unit's exam (75% / 50% / 25% / 0% in the final week), and Today shows one block.
Passwords are never stored or asked for.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

STORE = "Progress/tracks.json"
KINDS = ("book", "exercism", "leetcode", "codeforces")
WEEKLY_MIN = 150
BLOCK_MIN = 25
SESSION_CAP = 90
NEED_SOLVED = 3
CHUNK_PAGES = 25
SHRINK = {4: 0.75, 3: 0.5, 2: 0.25, 1: 0.0}     # weeks to the nearest exam -> share of the weekly target
EXERCISM_SETUP = ("The Exercism CLI isn't installed. Install it from exercism.org/docs/using/solving-exercises/working-locally "
                  "(Windows: the installer; WSL: the Linux build), then run `exercism configure --token <your token>` once "
                  "(the token is on exercism.org/settings/api_cli; the hub never asks for it).")


# ---------------------------------------------------------------- store
def load(vault: Path) -> dict:
    try:
        d = json.loads((vault / STORE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d.setdefault("tracks", [])
    d.setdefault("log", [])
    d.setdefault("session", None)
    d.setdefault("weekly_min", WEEKLY_MIN)
    return d


def save(vault: Path, d: dict) -> None:
    f = vault / STORE
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:50]


def get(d: dict, tid: str) -> dict | None:
    return next((t for t in d["tracks"] if t["id"] == tid), None)


# ---------------------------------------------------------------- units per kind
def book_units(vault: Path, file: str) -> list[dict]:
    import library
    b = library.book(vault, file)
    pages = int(b.get("pages") or 0)
    starts: list[tuple[str, int]] = []
    try:
        from pypdf import PdfReader
        r = PdfReader(str(library.lib(vault) / file))
        pages = pages or len(r.pages)
        for it in r.outline or []:
            if isinstance(it, list):
                continue
            try:
                starts.append((str(it.title).strip(), r.get_destination_page_number(it) + 1))
            except Exception:
                pass
    except Exception:
        pass
    starts = [s for s in starts if s[1] >= 1]
    if len(starts) >= 2:
        out = []
        for i, (title, p) in enumerate(starts):
            end = (starts[i + 1][1] - 1) if i + 1 < len(starts) else (pages or p)
            out.append({"id": f"p{p}", "title": title, "from": p, "to": max(p, end)})
        return out
    pages = pages or CHUNK_PAGES
    return [{"id": f"p{a}", "title": f"Pages {a}-{min(pages, a + CHUNK_PAGES - 1)}", "from": a, "to": min(pages, a + CHUNK_PAGES - 1)}
            for a in range(1, pages + 1, CHUNK_PAGES)]


def exercism_units(vault: Path, lang: str, config=None) -> list[dict]:
    import coding
    cfg = config or coding._cached(vault, f"exercism_{lang}.json", f"https://raw.githubusercontent.com/exercism/{lang}/main/config.json")
    ex = cfg.get("exercises", {})
    concept = [e for e in ex.get("concept", []) if e.get("status") not in ("deprecated", "wip")]
    practice = sorted((e for e in ex.get("practice", []) if e.get("status") not in ("deprecated", "wip")),
                      key=lambda e: (e.get("difficulty", 9), e["slug"]))
    out = []
    for e in concept + practice:
        out.append({"id": e["slug"], "title": e.get("name") or e["slug"].replace("-", " ").title(),
                    "concepts": list(e.get("concepts") or e.get("practices") or []), "kind": "concept" if e in concept else "practice",
                    "difficulty": e.get("difficulty")})
    return out[:80]


def leetcode_units(vault: Path) -> list[dict]:
    import coding
    return [{"id": _slug(p["pattern"]), "title": p["pattern"], "problems": [q["slug"] for q in p["problems"] if not q.get("paid")],
             "topics": [t["name"] if isinstance(t, dict) else t for t in (p.get("topics") or [])][:4]}
            for p in coding.catalog(vault)]


def codeforces_units() -> list[dict]:
    return [{"id": f"r{r}", "title": f"Rating {r}", "rating": r} for r in range(800, 2100, 100)]


def add(vault: Path, kind: str, source: str = "", title: str = "", weekly_min: int | None = None, **inject) -> dict:
    if kind not in KINDS:
        raise ValueError(f"A track is one of: {', '.join(KINDS)}.")
    if kind == "book":
        import library
        b = library.book(vault, source)
        units, title = book_units(vault, source), title or b["title"]
    elif kind == "exercism":
        lang = _slug(source) or "python"
        units, title, source = exercism_units(vault, lang, inject.get("config")), title or f"{lang.title()} on Exercism", lang
    elif kind == "leetcode":
        units, title = inject.get("units") or leetcode_units(vault), title or "LeetCode patterns"
    else:
        units, title = codeforces_units(), title or "Codeforces rating ladder"
    if not units:
        raise ValueError("Couldn't find any units for that track.")
    d = load(vault)
    tid = _slug(f"{kind}-{source or title}")
    if get(d, tid):
        raise ValueError("That track is already on your list.")
    t = {"id": tid, "kind": kind, "source": source, "title": title, "units": units, "ticked": [],
         "created": dt.date.today().isoformat()}
    if weekly_min:
        t["weekly_min"] = int(weekly_min)
    d["tracks"].append(t)
    save(vault, d)
    return t


def remove(vault: Path, tid: str) -> None:
    d = load(vault)
    d["tracks"] = [t for t in d["tracks"] if t["id"] != tid]   # its time log stays (it's a record of what was done)
    save(vault, d)


# ---------------------------------------------------------------- progress (carries over from the coding sites)
def _solved(vault: Path) -> dict[str, set[str]]:
    import coding
    d = coding.load(vault)
    out = {s: set(v) for s, v in d["solved"].items()}
    try:
        for w in coding.workspaces(vault):
            if w.get("status") == "accepted":
                out.setdefault(w["site"], set()).add(w["id"])
    except Exception:
        pass
    return out


def _cf_ratings(vault: Path) -> dict[str, int]:
    """Problem id -> rating from the Codeforces list the Code page already caches (no network call here)."""
    try:
        ps = json.loads((vault / ".hub" / "cf_problems.json").read_text(encoding="utf-8"))["result"]["problems"]
        return {f"{p['contestId']}{p['index']}": p["rating"] for p in ps if p.get("rating")}
    except (OSError, ValueError, KeyError):
        return {}


def unit_done(vault: Path, t: dict, u: dict, solved: dict | None = None, books: dict | None = None) -> bool:
    if u["id"] in t.get("ticked", []):
        return True
    if t["kind"] == "book":
        if books is None:
            import library
            books = {b["file"]: b for b in library.load(vault)}
        return int((books.get(t["source"]) or {}).get("page") or 0) >= u["to"]
    solved = solved if solved is not None else _solved(vault)
    if t["kind"] == "exercism":
        return f"{t['source']}/{u['id']}" in solved.get("exercism", set())
    if t["kind"] == "leetcode":
        return len(set(u.get("problems", [])) & solved.get("leetcode", set())) >= min(NEED_SOLVED, len(u.get("problems", [])) or 1)
    if t["kind"] == "codeforces":
        ratings = _cf_ratings(vault)
        return len([p for p in solved.get("codeforces", set()) if ratings.get(p) == u["rating"]]) >= NEED_SOLVED
    return False


def status(vault: Path, t: dict) -> dict:
    solved = _solved(vault) if t["kind"] != "book" else None
    books = None
    if t["kind"] == "book":
        import library
        books = {b["file"]: b for b in library.load(vault)}
    done = [u["id"] for u in t["units"] if unit_done(vault, t, u, solved, books)]
    cur = next((u for u in t["units"] if u["id"] not in done), None)
    return {"done": len(done), "total": len(t["units"]), "current": cur, "done_ids": done}


def course_topics(vault: Path, names: list[str]) -> list[dict]:
    """Concept notes (in units still practised) that a unit's concepts/topics name: Practice works on them."""
    from . import practice
    st = practice.load(vault)
    out = []
    want = {_slug(n) for n in names if n}
    for m in practice.active_modules(vault, st | {"show_finished": False}):
        if m["finished"]:
            continue
        for r in practice.topic_rows(vault, m["name"], st):
            if _slug(r["topic"]) in want or any(w and w in _slug(r["topic"]) for w in want if len(w) > 4):
                out.append({"module": m["name"], "topic": r["topic"]})
    return out[:6]


def actions(vault: Path, t: dict, u: dict) -> list[dict]:
    """What the unit's card offers: each one does something (opens, copies, runs, marks)."""
    from urllib.parse import quote
    out = []
    if t["kind"] == "book":
        out.append({"label": f"Read pp. {u['from']}-{u['to']}", "href": f"#/read?file={quote(t['source'])}&page={u['from']}"})
        from flow import lesson_dsl
        lt = f"{t['source']}#{u['from']}-{u['to']}"
        if lesson_dsl.load(vault, "Library", lt):
            out.append({"label": "Watch it (lesson)", "lesson": {"module": "Library", "topic": lt}})
        else:
            out.append({"label": "Make a lesson (AI)", "api": "/api/tracks/lesson", "body": {"track": t["id"], "unit": u["id"]}})
        out.append({"label": "Done with this part", "api": "/api/tracks/tick", "body": {"track": t["id"], "unit": u["id"]}})
    elif t["kind"] == "exercism":
        out.append({"label": "Get it (Exercism CLI)", "api": "/api/tracks/exercism/get", "body": {"track": t["id"], "unit": u["id"]}})
        out.append({"label": "Submit (Exercism CLI)", "api": "/api/tracks/exercism/submit", "body": {"track": t["id"], "unit": u["id"]}})
        out.append({"label": "Open on Exercism", "url": f"https://exercism.org/tracks/{t['source']}/exercises/{u['id']}"})
    elif t["kind"] == "leetcode":
        for slug in u.get("problems", [])[:5]:
            out.append({"label": slug.replace("-", " ").title(), "site": "leetcode", "pid": slug,
                        "url": f"https://leetcode.com/problems/{slug}/"})
    elif t["kind"] == "codeforces":
        out.append({"label": f"Suggest one at {u['rating']}", "api": "/api/tracks/codeforces/suggest", "body": {"track": t["id"], "unit": u["id"]}})
    topics = course_topics(vault, list(u.get("concepts") or []) + list(u.get("topics") or []))
    if topics:
        out.append({"label": "Practice the course topics", "practice": {"module": topics[0]["module"], "scope": "all", "n": 10,
                                                                         "filter": "all", "topics": [x["topic"] for x in topics if x["module"] == topics[0]["module"]]}})
    return out


def make_lesson(vault: Path, track: str, unit: str) -> dict:
    """Start a lesson over a book unit's pages (flow/lesson_gen.build_book) in the background."""
    import threading
    from flow import lesson_gen
    t = next((x for x in load(vault)["tracks"] if x["id"] == track), None)
    if not t or t["kind"] != "book":
        raise ValueError("Lessons are made for book tracks only.")
    u = next((x for x in t.get("units", []) if x["id"] == unit), None)
    if not u:
        raise ValueError("No such part of the book.")
    from flow import spend
    if not spend.prefetch_ok(vault):
        raise ValueError("Today's AI budget is nearly used (80%+): lessons wait until tomorrow.")

    def run():
        try:
            lesson_gen.build_book(vault, t["source"], u["title"], int(u["from"]), int(min(u["to"], u["from"] + lesson_gen.MAX_PAGES - 1)))
        except Exception as e:   # noqa: BLE001
            lesson_gen._log(vault, {"module": "Library", "topic": t["source"], "error": str(e)[:300]})
    threading.Thread(target=run, daemon=True).start()
    return {"message": "Making the lesson (about a minute): Watch it appears on this part when it's ready."}


# ---------------------------------------------------------------- Exercism (official CLI only)
def exercism_cli(which=shutil.which, run=subprocess.run) -> list[str] | None:
    w = which("exercism")
    if w:
        return [w]
    try:
        r = run(["wsl", "-e", "sh", "-c", "command -v exercism"], capture_output=True, text=True, timeout=20)
        if r.returncode == 0 and r.stdout.strip():
            return ["wsl", "-e", r.stdout.strip()]
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def _win_path(p: str, cli: list[str], run=subprocess.run) -> Path:
    if cli[0] == "wsl" and p.startswith("/"):
        r = run(["wsl", "-e", "wslpath", "-w", p], capture_output=True, text=True, timeout=20)
        return Path(r.stdout.strip())
    return Path(p)


def exercism_get(vault: Path, tid: str, uid: str, cli=None, run=subprocess.run) -> dict:
    """Download with the official CLI, copy into the hub's workspace (Coding/exercism/<lang>-<slug>/), open there."""
    import coding
    d = load(vault)
    t = get(d, tid)
    u = next((x for x in (t or {}).get("units", []) if x["id"] == uid), None)
    if not t or not u:
        raise ValueError("No such unit.")
    cli = cli or exercism_cli()
    if not cli:
        raise RuntimeError(EXERCISM_SETUP)
    r = run(cli + ["download", f"--track={t['source']}", f"--exercise={uid}", "--force"], capture_output=True, text=True, timeout=180)
    lines = [x.strip() for x in (r.stdout or "").splitlines() if x.strip()]
    if r.returncode != 0 or not lines:
        raise RuntimeError(((r.stderr or r.stdout or "").strip() or "The Exercism CLI didn't download it.")[:300]
                           + (" (Run `exercism configure --token <your token>` once.)" if "token" in (r.stderr or "").lower() else ""))
    src = _win_path(lines[-1], cli, run)
    lang = {"python": "python", "c": "c", "haskell": "haskell", "bash": "bash"}.get(t["source"], "python")
    ws = coding.workspace(vault, "exercism", f"{t['source']}/{uid}", u["title"],
                          f"https://exercism.org/tracks/{t['source']}/exercises/{uid}", lang)
    for f in src.rglob("*"):
        if f.is_file() and ".exercism" not in f.parts:
            rel = f.relative_to(src)
            dest = ws / ("EXERCISM.md" if rel.as_posix() == "README.md" else rel)
            if not dest.exists() or rel.parts[0] == ".docs":
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dest)
    (ws / ".exercism-src").write_text(str(src), encoding="utf-8")
    return {"dir": ws.relative_to(vault).as_posix()}


def exercism_submit(vault: Path, tid: str, uid: str, cli=None, run=subprocess.run) -> dict:
    """Copy the solution files back into the CLI's exercise folder and run `exercism submit` on them."""
    import coding
    t = get(load(vault), tid)
    if not t:
        raise ValueError("No such track.")
    ws = coding.workspace_dir(vault, "exercism", f"{t['source']}/{uid}")
    try:
        src = Path((ws / ".exercism-src").read_text(encoding="utf-8").strip())
        files = json.loads((src / ".exercism" / "config.json").read_text(encoding="utf-8"))["files"]["solution"]
    except (OSError, ValueError, KeyError):
        raise RuntimeError("Press 'Get it' first (the exercise comes from the Exercism CLI).")
    cli = cli or exercism_cli()
    if not cli:
        raise RuntimeError(EXERCISM_SETUP)
    for f in files:
        if (ws / f).exists():
            (src / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ws / f, src / f)
    args = [str(src / f) for f in files]
    if cli[0] == "wsl":
        args = [run(["wsl", "-e", "wslpath", "-u", a], capture_output=True, text=True, timeout=20).stdout.strip() for a in args]
    r = run(cli + ["submit", *args], capture_output=True, text=True, timeout=180)
    if r.returncode != 0:
        raise RuntimeError(((r.stderr or r.stdout or "").strip() or "The Exercism CLI couldn't submit it.")[:300])
    return {"ok": True, "message": (r.stdout or "").strip()[-300:]}


# ---------------------------------------------------------------- time
def week_minutes(d: dict, today: dt.date, tid: str = "") -> int:
    wk = today.isocalendar()[:2]
    return sum(x["minutes"] for x in d["log"] if (not tid or x["track"] == tid)
               and dt.date.fromisoformat(x["date"]).isocalendar()[:2] == wk)


def next_exam(vault: Path, today: dt.date) -> dt.date | None:
    from . import mockseries, practice
    st = practice.load(vault)
    ds = [e for m in practice.active_modules(vault, st | {"show_finished": False}) if not m["finished"]
          and (e := mockseries.exam_date(vault, m["name"])) and e >= today]
    return min(ds) if ds else None


def target(vault: Path, d: dict, today: dt.date) -> dict:
    base = int(d.get("weekly_min") or WEEKLY_MIN)
    ex = next_exam(vault, today)
    weeks = ((ex - today).days // 7 + 1) if ex else None
    share = SHRINK.get(weeks, 1.0) if weeks is not None and weeks <= 4 else 1.0
    return {"minutes": int(round(base * share / 5) * 5), "base": base, "share": share, "exam": ex.isoformat() if ex else "",
            "why": (f"{int(share * 100)}% of your usual {base} min: exam on {ex:%a %d %b}" if share < 1 else "")}


def start_session(vault: Path, tid: str, uid: str = "") -> dict:
    d = load(vault)
    if not get(d, tid):
        raise ValueError("No such track.")
    d["session"] = {"track": tid, "unit": uid, "started": time.time()}
    save(vault, d)
    return d["session"]


def stop_session(vault: Path, now: float | None = None) -> dict:
    d = load(vault)
    s = d.get("session")
    if not s:
        return {"minutes": 0}
    mins = max(0, min(SESSION_CAP, round(((now or time.time()) - s["started"]) / 60)))
    if mins:
        d["log"].append({"date": dt.date.today().isoformat(), "track": s["track"], "unit": s.get("unit", ""), "minutes": mins})
    d["session"] = None
    save(vault, d)
    return {"minutes": mins}


def tick(vault: Path, tid: str, uid: str, on: bool = True) -> dict:
    d = load(vault)
    t = get(d, tid)
    if not t:
        raise ValueError("No such track.")
    ticked = set(t.get("ticked", []))
    (ticked.add if on else ticked.discard)(uid)
    t["ticked"] = [u["id"] for u in t["units"] if u["id"] in ticked]
    save(vault, d)
    return status(vault, t)


def overview(vault: Path, today: dt.date | None = None) -> dict:
    from . import loop
    today = today or loop.today()
    d = load(vault)
    out = []
    for t in d["tracks"]:
        s = status(vault, t)
        out.append({"id": t["id"], "kind": t["kind"], "title": t["title"], "done": s["done"], "total": s["total"],
                    "current": s["current"], "actions": actions(vault, t, s["current"]) if s["current"] else [],
                    "week_minutes": week_minutes(d, today, t["id"])})
    return {"tracks": out, "target": target(vault, d, today), "week_minutes": week_minutes(d, today), "session": d.get("session"),
            "exercism_cli": bool(exercism_cli()) if any(t["kind"] == "exercism" for t in d["tracks"]) else None}


# ---------------------------------------------------------------- Today
def today_blocks(vault: Path, today: dt.date, rows: list[dict]) -> list[dict]:
    d = load(vault)
    if not d["tracks"]:
        return []
    tg = target(vault, d, today)
    done = week_minutes(d, today)
    left = tg["minutes"] - done
    if left <= 0:
        return []
    # the track least worked on this week that still has a unit to do
    cands = [(week_minutes(d, today, t["id"]), i, t) for i, t in enumerate(d["tracks"])]
    for _, _, t in sorted(cands, key=lambda x: (x[0], x[1])):
        s = status(vault, t)
        if s["current"]:
            return [{"id": f"track|{t['id']}", "kind": "track", "module": "", "title": f"Beyond uni: {t['title']}",
                     "why": f"Next: {s['current']['title']} · {done}/{tg['minutes']} min this week" + (f" ({tg['why']})" if tg["why"] else ""),
                     "minutes": min(BLOCK_MIN, left), "progress": [done, tg["minutes"]],
                     "start": {"href": f"#/flow?view=tracks&track={t['id']}"}}]
    return []
