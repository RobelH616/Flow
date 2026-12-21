"""The lecture loop (term time): attend -> prime -> close out -> relearn -> interleaved review -> weekly quiz -> mocks.

State: Progress/flow/loop.json
  relearn   {idea_id: {module, topic, label, cleared, steps: [{from, to, done}], handed}}
  closeout  {"<module>|<lecture>": {date, done, ideas: {idea_id: right}}}
  prime     {"<module>|<lecture>": {date, n}}
  quizzes   {"<module>|<iso week>": {date, n, right}}
Attended is `attended: <date>` in the lecture note (Studied stays as it was: `studied:`).

- Prime: 3-5 questions on the next lecture's released material, logged `--check placement` (source flow-prime,
  zero weight: never a mistake, never against mastery).
- Close-out: the lecture's ideas to criterion (3 right answers, each a different question, for definitions / rules /
  methods; 2 for the rest), blocked by topic; the note opens first while the idea's estimate is under 50%.
- Relearn: one right answer on a fresh question around day 2-3, 7 and 14-21 after close-out, then the idea goes to
  FSRS (idea_srs) for good. A miss keeps the step and brings it back tomorrow. Relearns show up in Review.
- Weekly quiz: 15-20 timed questions, ~60% this week / 40% earlier, confidence taps.
- Mocks: a timed mock in teaching weeks 6, 10 and 12 of each unit's term (weeks from the lecture notes).
All questions are served by Practice's card engine (practice.start_loop), so marking and recording are shared.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
import threading
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

STATE = "Progress/flow/loop.json"
RELEARN = ((2, 3), (7, 7), (14, 21))   # day windows after close-out
CRITERION = {"critical": 3, "other": 2}
PRIME_N = (3, 5)
QUIZ_N = 18
QUIZ_THIS_WEEK = 0.6
MOCK_WEEKS = (6, 10, 12)
_lock = threading.RLock()


def today() -> dt.date:
    from . import practice
    return practice.today()


# ---------------------------------------------------------------- state
def load(vault: Path) -> dict:
    try:
        st = json.loads((vault / STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st = {}
    for k in ("relearn", "closeout", "prime", "quizzes"):
        st.setdefault(k, {})
    return st


def save(vault: Path, st: dict) -> None:
    f = vault / STATE
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)


# ---------------------------------------------------------------- attended
def set_attended(vault: Path, note: Path, done: bool = True) -> str:
    """Tick (or untick) a lecture as attended: `attended: <date>` in its note's frontmatter (Studied is separate)."""
    raw = note.read_text(encoding="utf-8")
    fm = re.match(r"---\r?\n(.*?)\r?\n---", raw, re.S)
    if not fm:
        raise ValueError("That lecture note has no frontmatter.")
    nl = "\r\n" if "\r\n" in raw else "\n"
    lines = [x for x in fm.group(1).splitlines() if not x.startswith("attended:")]
    d = today().isoformat()
    if done:
        lines.append(f"attended: {d}")
    note.write_text(raw[:fm.start(1)] + nl.join(lines) + raw[fm.end(1):], encoding="utf-8", newline="")
    return d if done else ""


# ---------------------------------------------------------------- a lecture's ideas
def criterion(idea: dict) -> int:
    from . import lecture
    return CRITERION["critical"] if lecture.core_rank(idea) <= 1 else CRITERION["other"]


def lecture_ideas(vault: Path, module: str, lec: str) -> list[dict]:
    """The lecture's teachable ideas in note order, grouped by topic: {id, topic, label, need}."""
    from . import ideas, lecture
    out, topics = [], []
    for e in ideas.module_ideas(vault, module):
        if e.get("lecture") == lec and e["topic"] not in topics:
            topics.append(e["topic"])
    for t in topics:
        entry = ideas.topic_entry(vault, module, t) or {}
        for i in entry.get("ideas", []):
            if lecture.junk(i) or str(i.get("nonexam")).lower() == "true":
                continue
            out.append({"id": i["id"], "topic": t, "label": i.get("label", ""), "need": criterion(i)})
    return out


# ---------------------------------------------------------------- relearn (pure scheduling)
def relearn_plan(cleared: dt.date) -> list[dict]:
    return [{"from": (cleared + dt.timedelta(days=a)).isoformat(), "to": (cleared + dt.timedelta(days=b)).isoformat(),
             "done": ""} for a, b in RELEARN]


def add_relearn(st: dict, idea: dict, module: str, cleared: dt.date) -> None:
    """Start an idea's relearns (once: a close-out repeated later doesn't restart a running schedule)."""
    if idea["id"] in st["relearn"]:
        return
    st["relearn"][idea["id"]] = {"module": module, "topic": idea["topic"], "label": idea.get("label", "")[:160],
                                 "cleared": cleared.isoformat(), "steps": relearn_plan(cleared), "handed": False}


def _step(r: dict) -> dict | None:
    return next((s for s in r["steps"] if not s["done"]), None)


def relearn_due(st: dict, day: dt.date, module: str = "") -> list[dict]:
    """Ideas whose next relearn step has opened (overdue ones too, oldest first)."""
    out = []
    for iid, r in st["relearn"].items():
        if r.get("handed") or (module and r["module"] != module):
            continue
        s = _step(r)
        if s and s["from"] <= day.isoformat():
            out.append({"idea": iid, "module": r["module"], "topic": r["topic"], "label": r.get("label", ""),
                        "step": r["steps"].index(s) + 1, "late": s["to"] < day.isoformat()})
    return sorted(out, key=lambda x: (not x["late"], x["step"]))


def relearn_result(st: dict, iid: str, correct: bool, day: dt.date) -> str:
    """'next' (step done), 'handed' (last step done: FSRS from now), 'again' (missed: back tomorrow), '' (not in it)."""
    r = st["relearn"].get(iid)
    s = r and _step(r)
    if not s:
        return ""
    if not correct:   # the same step again tomorrow (its window stretches if it has to)
        nxt = (day + dt.timedelta(days=1)).isoformat()
        s["from"], s["to"] = nxt, max(s["to"], nxt)
        return "again"
    s["done"] = day.isoformat()
    if _step(r):
        return "next"
    r["handed"] = True
    return "handed"


def in_relearn(st: dict) -> set[str]:
    """Ideas still in their relearn days: FSRS reviews wait until they're handed over."""
    return {iid for iid, r in st["relearn"].items() if not r.get("handed")}


# ---------------------------------------------------------------- confusable pairs (Review)
def confusables(vault: Path) -> dict[str, set[str]]:
    """Topic -> topics it is easily confused with, from concept notes' `confusable_with:` (both directions)."""
    out: dict[str, set[str]] = {}
    for p in vault.glob("Modules/*/Concepts/**/*.md"):
        head = p.read_text(encoding="utf-8", errors="replace")[:3000]
        m = re.search(r"^confusable_with:(.*?)(?=^\w[\w-]*:|^---)", head, re.M | re.S)
        if not m:
            continue
        for o in re.findall(r"\[\[([^\]|#]+)", m.group(1)) or [x.strip(" -\"'[]") for x in re.split(r"[,\n]", m.group(1)) if x.strip(" -\"'[]")]:
            out.setdefault(p.stem, set()).add(o)
            out.setdefault(o, set()).add(p.stem)
    return out


def pair_confusables(items: list[dict], pairs: dict[str, set[str]], topic_of=lambda x: x.get("topic", "")) -> list[dict]:
    """Reorder an interleaved queue so an item's confusable partner (if queued) comes straight after it."""
    rest, out = list(items), []
    while rest:
        x = rest.pop(0)
        out.append(x)
        mates = pairs.get(topic_of(x), set())
        j = next((k for k, y in enumerate(rest) if topic_of(y) in mates), None)
        if j is not None:
            out.append(rest.pop(j))
    return out


# ---------------------------------------------------------------- what's on (for Today)
def _lectures(vault: Path, module: str) -> dict[str, dict]:
    from . import practice
    return practice.lectures(vault, module)


def term_week(vault: Path, module: str) -> int | None:
    """The unit's current term week: the latest week among its lectures that are released (notes exist only for
    released weeks) in the latest term that has any."""
    lec = _lectures(vault, module)
    terms = sorted({m["term"] for m in lec.values() if m.get("week")})
    if not terms:
        return None
    cur = terms[-1]
    return max(m["week"] for m in lec.values() if m.get("week") and m["term"] == cur)


def closeouts_due(vault: Path, module: str, st: dict | None = None) -> list[dict]:
    """Lectures attended (or given, by date) and not yet closed out: newest first."""
    st = st or load(vault)
    d = today().isoformat()
    out = []
    for name, m in _lectures(vault, module).items():
        key = f"{module}|{name}"
        if st["closeout"].get(key, {}).get("done"):
            continue
        if m.get("attended") and str(m["attended"])[:10] <= d:
            out.append({"module": module, "lecture": name, "attended": str(m["attended"])[:10]})
    return sorted(out, key=lambda x: x["attended"], reverse=True)


def prime_next(vault: Path, module: str, st: dict | None = None) -> dict | None:
    """The next lecture to prime: in the unit's latest released week (an upcoming lecture, not an old one left
    unticked), not attended or studied yet, not primed (first in teaching order)."""
    st = st or load(vault)
    from . import practice
    fin = practice.FINISHED_DEFAULT.get(module, "")
    w = term_week(vault, module)
    lec = _lectures(vault, module)
    cur = sorted({m["term"] for m in lec.values() if m.get("week")})[-1:] or [""]
    for name, m in lec.items():
        if fin == "all" or (fin and m.get("term") == fin):
            continue
        if w is None or m.get("week") != w or m.get("term") != cur[0]:
            continue
        if m.get("attended") or m.get("studied") or f"{module}|{name}" in st["prime"]:
            continue
        return {"module": module, "lecture": name, "week": m.get("week")}
    return None


def mock_due(vault: Path, module: str) -> bool:
    w = term_week(vault, module)
    if w not in MOCK_WEEKS:
        return False
    import results
    wk = today().isocalendar()[:2]
    return not any(r.get("module") == module and r.get("source") == "mock"
                   and dt.date.fromisoformat(r["date"][:10]).isocalendar()[:2] == wk for r in results.load(vault))


def quiz_done_this_week(st: dict, module: str) -> bool:
    y, w, _ = today().isocalendar()
    return f"{module}|{y}-W{w:02d}" in st["quizzes"]


# ---------------------------------------------------------------- blocks (served by Practice)
CLOSEOUT_Q = 36   # ~25 min at ~40 s a question: the rest of the lecture's ideas wait for the next close-out block


def closeout_queue(vault: Path, module: str, lec: str) -> list[dict]:
    """One ref per idea to start; more are inserted until each idea reaches its criterion (practice.loop_after).
    Definitions / rules / methods first; ideas already closed out are skipped; capped at ~25 minutes of questions."""
    from learner import events, model
    try:
        mdl = model.build(vault, events.load(vault))
    except Exception:
        mdl = {}
    out = []
    done = load(vault)["closeout"].get(f"{module}|{lec}", {}).get("ideas", {})
    todo = [i for i in lecture_ideas(vault, module, lec) if i["id"] not in done]
    todo.sort(key=lambda i: -i["need"])      # stable: note order within each group
    budget, picked = CLOSEOUT_Q, []
    for i in todo:
        if budget < i["need"]:
            break
        picked.append(i)
        budget -= i["need"]
    order = {i["id"]: k for k, i in enumerate(todo)}
    for i in sorted(picked, key=lambda i: (i["topic"] != picked[0]["topic"], order[i["id"]])):
        est = ((mdl.get("topics", mdl) or {}).get(i["topic"]) or {}).get("now") if isinstance(mdl, dict) else None
        out.append({"src": "idea", "module": module, "topic": i["topic"], "idea": i["id"], "need": i["need"],
                    "key": f"i:{i['id']}", "seen": False, "notes_first": est is None or est < 0.5})
    if out:   # it starts with a skim of the lecture note (the drawer opens on the first card)
        out[0]["notes_first"] = True
    return out


def relearn_queue(vault: Path, module: str, st: dict | None = None) -> list[dict]:
    st = st or load(vault)
    return [{"src": "idea", "module": d["module"], "topic": d["topic"], "idea": d["idea"], "key": f"r:{d['idea']}",
             "seen": True, "relearn": True} for d in relearn_due(st, today(), module)]


def prime_queue(vault: Path, module: str, lec: str, rng) -> list[dict]:
    """3-5 questions on the next lecture's topics: verified bank questions and live templates on them first, then
    the topic's typed checks. Nothing is asked from a lecture that isn't released (its note wouldn't exist)."""
    from . import practice
    ts = sorted({i["topic"] for i in lecture_ideas(vault, module, lec)})
    if not ts:
        return []
    p = practice.pool(vault, module, ts, "all", practice.load(vault))
    q = practice._interleave(p, PRIME_N[1], rng)
    return q if len(q) >= PRIME_N[0] else q


def quiz_queue(vault: Path, module: str, rng, n: int = QUIZ_N) -> list[dict]:
    """~60% this week's topics, ~40% earlier ones (cumulative), interleaved."""
    from . import practice
    w = term_week(vault, module)
    rows = practice.topic_rows(vault, module)
    this = [r["topic"] for r in rows if r.get("week") == w]
    earlier = [r["topic"] for r in rows if r.get("week") is not None and w is not None and r["week"] < w]
    st = practice.load(vault)
    a = practice._interleave(practice.pool(vault, module, this, "all", st), round(n * QUIZ_THIS_WEEK), rng)
    b = practice._interleave(practice.pool(vault, module, earlier, "all", st), n - len(a), rng)
    out, i, j = [], 0, 0
    while i < len(a) or j < len(b):   # mix them: 3 this week, 2 earlier
        out += a[i:i + 3]
        out += b[j:j + 2]
        i, j = i + 3, j + 2
    return out


def start(vault: Path, kind: str, module: str, lecture: str = "", rng=None) -> dict:
    """Start a loop block in Practice. kind: closeout | relearn | prime | quiz."""
    from . import practice
    rng = rng or practice.RNG
    if kind == "closeout":
        q = closeout_queue(vault, module, lecture)
        return practice.start_loop(vault, module, "closeout", q, "tutor", "closeout", {"lecture": lecture},
                                   why="This lecture has no ideas to check yet (its note isn't split into ideas).")
    if kind == "relearn":
        return practice.start_loop(vault, module, "relearn", relearn_queue(vault, module), "tutor", "relearn", {},
                                   why="No relearns due today.")
    if kind == "prime":
        q = prime_queue(vault, module, lecture, rng)
        with _lock:
            st = load(vault)
            st["prime"][f"{module}|{lecture}"] = {"date": today().isoformat(), "n": len(q)}
            save(vault, st)
        return practice.start_loop(vault, module, "prime", q, "tutor", "prime", {"lecture": lecture},
                                   why="No questions on the next lecture's topics yet: the per-lecture job writes them "
                                       "when its slides come in.")
    if kind == "quiz":
        q = quiz_queue(vault, module, rng)
        y, w, _ = today().isocalendar()
        return practice.start_loop(vault, module, "quiz", q, "timed", "quiz", {"week": f"{y}-W{w:02d}"},
                                   why="Not enough questions on this unit's topics yet for a quiz.")
    raise ValueError(kind)


def after_answer(vault: Path, b: dict, ref: dict, card: dict, correct: bool) -> dict:
    """Called by Practice after each answer in a loop block. Returns {insert: [refs], note: str}."""
    kind = b.get("kind")
    out: dict = {"insert": [], "note": ""}
    if kind == "closeout" and ref.get("src") == "idea":
        prog = b.setdefault("progress", {})
        iid = ref["idea"]
        got = prog.get(iid, 0) + (1 if correct else 0)
        prog[iid] = got
        stems = b.setdefault("stems", {}).setdefault(iid, [])
        stems.append(((card.get("public") or {}).get("stem") or card.get("prompt") or "")[:300])
        if got >= ref.get("need", 2):
            with _lock:
                st = load(vault)
                add_relearn(st, {"id": iid, "topic": ref["topic"], "label": ""}, ref["module"], today())
                st["closeout"].setdefault(f"{b['module']}|{b['meta'].get('lecture', '')}", {"date": today().isoformat(),
                                                                                         "ideas": {}})["ideas"][iid] = got
                save(vault, st)
            out["note"] = "Idea closed out: it comes back for a relearn in 2-3 days."
        else:   # another, different question on the same idea a few cards later
            out["insert"].append(ref | {"key": f"i:{iid}:{len(stems)}", "avoid": stems[-1], "notes_first": False,
                                        "at_gap": 2 if correct else 3})
            out["note"] = f"{got}/{ref.get('need', 2)} on this idea."
    elif kind == "relearn" and ref.get("relearn"):
        with _lock:
            st = load(vault)
            res = relearn_result(st, ref["idea"], correct, today())
            save(vault, st)
        if res == "handed":
            from . import idea_srs
            idea_srs.Ideas(vault).review({"id": ref["idea"], "topic": ref["topic"], "module": ref["module"], "label": ""},
                                         "good", f"relearn-done-{ref['idea']}-{today()}", logged=True)
            out["note"] = "Relearned three times: it's on the long-term review schedule now."
        elif res == "next":
            out["note"] = "Relearned: the next one is in a few days."
        elif res == "again":
            out["note"] = "Missed: this idea comes back tomorrow, and its flashcards are due."
    return out


def finish(vault: Path, b: dict) -> None:
    """Close-out done when every idea reached its criterion; quiz recorded for the week."""
    with _lock:
        st = load(vault)
        if b.get("kind") == "closeout":
            key = f"{b['module']}|{b['meta'].get('lecture', '')}"
            rec = st["closeout"].setdefault(key, {"date": today().isoformat(), "ideas": {}})
            left = [i for i in lecture_ideas(vault, b["module"], b["meta"].get("lecture", "")) if i["id"] not in rec["ideas"]]
            rec["done"] = not left
            rec["left"] = len(left)
        elif b.get("kind") == "quiz":
            st["quizzes"][f"{b['module']}|{b['meta'].get('week', '')}"] = {
                "date": today().isoformat(), "n": len(b["done"]), "right": sum(1 for d in b["done"] if d["correct"])}
        save(vault, st)
