"""Practice mode (term-time qbank): many DISTINCT verified questions, one card at a time, spaced over days.

A block = module + topics (this week / weak / due / everything so far / a list) + N (10/20/40) + mode (tutor: feedback
after each; timed: exam pace, feedback at the end) + filter (unused | incorrect | marked | low-confidence | due | all).

Where questions come from, mixed so the student learns the topic, not one question style:
  bank       verified MCQs (learner/bank.py; exam-style, always mixed in when the topic has any)
  tpl        computed templates (flow/templates; unlimited fresh variants, (template id, seed) only)
  check      the topic's verified typed checks (cards.checks_for: cloze, maths, Boolean, SQL, traces...; instant marking)
Rules:
  - a confidence tap (sure / unsure / guess) is required before the answer is revealed;
  - feedback can't be skipped and explains every option; every ~5th tutor-mode MCQ asks "why is option X wrong?";
  - an item is never served again within NO_REPEAT_DAYS; retests always use a fresh variant or a different question;
  - a confident wrong answer -> mistakes.add (record.py), a fresh retest 3-5 cards later and again the next day;
  - answers after opening Ask are "-ask" (prompted); an item answered before is "-seen" (prompted): neither is proof;
  - finished units (Maths A, IFP, Software Tools TB1) are hidden unless "show finished units" is on.
State: Progress/flow/practice.json. Every answer is written by record.py, never here.
"""
from __future__ import annotations

import datetime as dt
import json
import random
import re
import sys
import threading
import time
import uuid
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from learner import bank  # noqa: E402

from . import answers, cards, ideas, record, templates  # noqa: E402
from . import parsons as parsons_store

STATE = "Progress/flow/practice.json"
NO_REPEAT_DAYS = 7
SIZES = (10, 20, 40)
SCOPES = ("week", "weak", "due", "all")
FILTERS = ("unused", "incorrect", "marked", "low-confidence", "due", "all")
FINISHED_DEFAULT = {"Mathematics A": "all", "Imperative and Functional Programming": "all", "Software Tools": "TB1"}
WHY_EVERY = 5                     # tutor mode: every 5th MCQ asks "why is option X wrong?"
RETEST_GAP = (3, 5)               # a confident miss comes back (fresh) this many cards later, and again next day
INSTANT = {"cloze", "maths", "boolean", "truthtable", "sql", "parsons", "trace", "output", "mcq"}
WEAK_BELOW = 0.6

_lock = threading.RLock()
PENDING: dict[str, dict] = {}     # card_id -> served card with its hidden key (memory only)
RNG = random.Random()


# ---------------------------------------------------------------- state
def _file(vault: Path) -> Path:
    return vault / STATE


def load(vault: Path) -> dict:
    try:
        st = json.loads(_file(vault).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st = {}
    st.setdefault("served", {})        # item key -> last date answered (YYYY-MM-DD)
    st.setdefault("marked", [])        # item keys flagged with Mark (templates: "tpl:<tid>")
    st.setdefault("answers", [])       # one row per practice answer (stats; the evidence itself is in results.jsonl)
    st.setdefault("later", [])         # next-day retests: {due, module, topic, tid?, misconception, mistake, avoid}
    st.setdefault("sessions", [])
    st.setdefault("show_finished", False)
    st.setdefault("finished", dict(FINISHED_DEFAULT))
    return st


def save(vault: Path, st: dict):
    f = _file(vault)
    f.parent.mkdir(parents=True, exist_ok=True)
    st["answers"] = st["answers"][-5000:]
    st["sessions"] = st["sessions"][-300:]
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)


def today() -> dt.date:
    import os
    fake = os.environ.get("FLOW_NOW")
    return dt.datetime.fromisoformat(fake).date() if fake else dt.date.today()


# ---------------------------------------------------------------- units, lectures, topics
def _front(text: str) -> dict:
    m = re.match(r"---\n(.*?)\n---", text.replace("\r\n", "\n"), re.S)
    out = {}
    for line in (m.group(1) if m else "").splitlines():
        k, _, v = line.partition(":")
        if k.strip() and v.strip():
            out[k.strip()] = v.strip().strip('"')
    return out


def lectures(vault: Path, module: str) -> dict[str, dict]:
    """{lecture title: {week, term, studied, attended}} from the lecture notes' frontmatter."""
    out = {}
    d = vault / "Modules" / module / "Lectures"
    for f in sorted(d.glob("*.md")) if d.exists() else []:
        fm = _front(f.read_text(encoding="utf-8", errors="replace")[:3000])
        try:
            week = int(fm.get("week", ""))
        except ValueError:
            week = None
        out[f.stem] = {"week": week, "term": fm.get("term", "TB1"), "studied": fm.get("studied", ""),
                       "attended": fm.get("attended", "")}
    return out


def finished(vault: Path, st: dict | None = None) -> dict:
    return (st or load(vault))["finished"]


def topic_rows(vault: Path, module: str, st: dict | None = None, show_finished: bool | None = None) -> list[dict]:
    """[{topic, lecture, week, term}] in teaching order, finished parts left out unless shown."""
    st = st or load(vault)
    show = st["show_finished"] if show_finished is None else show_finished
    fin = st["finished"].get(module, "")
    lec = lectures(vault, module)
    out, seen = [], set()
    for e in ideas.module_ideas(vault, module):
        if e["topic"] in seen:
            continue
        meta = lec.get(e["lecture"], {})
        term = meta.get("term", "TB1")
        if not show and (fin == "all" or (fin and fin == term)):
            continue
        seen.add(e["topic"])
        out.append({"topic": e["topic"], "lecture": e["lecture"], "week": meta.get("week"), "term": term})
    return out


def modules(vault: Path) -> list[str]:
    d = vault / "Modules"
    return sorted(p.name for p in d.iterdir() if p.is_dir() and (p / "Concepts").exists()) if d.exists() else []


def active_modules(vault: Path, st: dict | None = None) -> list[dict]:
    st = st or load(vault)
    out = []
    for m in modules(vault):
        fin = st["finished"].get(m, "")
        rows = topic_rows(vault, m, st, show_finished=True)
        live = [r for r in rows if not (fin == "all" or (fin and fin == r["term"]))]
        if live or st["show_finished"]:
            out.append({"name": m, "finished": fin == "all" or not live, "topics": len(live if not st["show_finished"] else rows)})
    return out


def _model(vault: Path) -> dict:
    from learner import events, model
    return model.build(vault, events.load(vault), today())


def _open_mistakes(vault: Path, module: str) -> list[dict]:
    import mistakes
    return [m for m in mistakes.load(vault) if m.get("module") == module and m.get("status") != "fixed"]


def scope_topics(vault: Path, module: str, scope: str, topics: list[str] | None = None, mdl: dict | None = None,
                 st: dict | None = None) -> list[str]:
    rows = topic_rows(vault, module, st)
    names = [r["topic"] for r in rows]
    if topics:
        return [t for t in names if t in set(topics)]
    if scope == "all":
        return names
    if scope == "week":
        weeks = [r["week"] for r in rows if r["week"] is not None]
        if not weeks:
            return names[-8:]
        import schedule
        now = schedule.released_week(today())
        cur = max([w for w in weeks if w <= now] or [max(weeks)])
        return [r["topic"] for r in rows if r["week"] == cur]
    mdl = mdl or _model(vault)
    T = mdl["topics"]
    if scope == "weak":
        weak = {m["concept"] for m in _open_mistakes(vault, module) if m.get("concept")}
        return [t for t in names if t in weak or (T.get(t, {}).get("now") is not None and T[t]["now"] < WEAK_BELOW)]
    if scope == "due":
        import mistakes
        d = today().isoformat()
        due_m = {m["concept"] for m in _open_mistakes(vault, module) if mistakes.retest_due(m, today())}
        return [t for t in names if t in due_m or T.get(t, {}).get("fading")
                or (T.get(t, {}).get("now") is not None and (T[t].get("due") or "9") <= d)]
    return names


# ---------------------------------------------------------------- the pool of items for a block
def _recent(st: dict, key: str, now: dt.date) -> bool:
    d = st["served"].get(key)
    return bool(d) and (now - dt.date.fromisoformat(d)).days < NO_REPEAT_DAYS


def _bank_hist(vault: Path, module: str) -> dict[str, list[dict]]:
    import results
    return bank.history(results.load(vault), module)


def _last_practice(st: dict) -> dict[str, dict]:
    out = {}
    for a in st["answers"]:
        out[a["key"]] = a
        if a.get("tid"):
            out["tpl:" + a["tid"]] = a
    return out


_CHECKS: dict[tuple, tuple] = {}


def _typed_checks(vault: Path, module: str, topic: str) -> list[dict]:
    """The topic's instantly-marked checks (no written answers: those need AI marking, kept for Learn).
    Cached per note version and pack file (scanning every idea's checks took ~0.4 s a topic)."""
    entry = ideas.topic_entry(vault, module, topic)
    pf = cards.pack_file(vault, module, topic)
    stamp = ((entry or {}).get("hash"), pf.stat().st_mtime if pf.exists() else 0)
    hit = _CHECKS.get((str(vault), module, topic))
    if hit and hit[0] == stamp:
        return [dict(r) for r in hit[1]]
    out = []
    has_pack = pf.exists()
    for idea in (entry or {}).get("ideas", []):
        if not has_pack and not cards.trace_card(idea):   # typed checks come from the verified pack or traces only
            continue
        try:
            cs = cards.checks_for(vault, module, entry, idea, [])
        except Exception:
            continue
        for c in cs:
            if c["type"] in INSTANT and c.get("from") != "explain" and c["type"] != "mcq":
                out.append({"src": "check", "module": module, "topic": topic, "idea": idea["id"], "ckey": c["key"],
                            "key": f"c:{module}:{c['key']}"})
    _CHECKS[(str(vault), module, topic)] = (stamp, out)
    return [dict(r) for r in out]


def _worksheet_map(vault: Path, module: str) -> dict:
    """Worksheet questions mapped to ideas by the per-lecture pipeline (.hub/flow/worksheets/<module>.json)."""
    try:
        return json.loads((vault / ".hub" / "flow" / "worksheets" / f"{module}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _worksheet_refs(vault: Path, module: str, topic: str) -> list[dict]:
    return [{"src": "ws", "module": module, "topic": topic, "sheet": sid, "n": q["n"], "idea": q.get("idea", ""),
             "key": f"w:{module}:{sid}:{q['n']}"}
            for sid, sh in _worksheet_map(vault, module).items() for q in sh.get("questions", []) if q.get("topic") == topic]


def pool(vault: Path, module: str, topics: list[str], filt: str, st: dict) -> dict[str, list[dict]]:
    """{topic: [item refs]} that pass the filter and the 7-day rule. Templates are refs without a seed (a fresh one
    is drawn when served), so they're always 'unused'."""
    now = today()
    items = bank.load(vault, module)
    hist = _bank_hist(vault, module)
    last = _last_practice(st)
    marked = set(st["marked"])
    mdl_due = set(scope_topics(vault, module, "due", st=st)) if filt == "due" else set()
    out: dict[str, list[dict]] = {}
    for t in topics:
        refs = []
        for i in items:
            if t not in i.get("concepts", []) or i.get("reserved"):   # reserved: kept unseen for a mock
                continue
            k = f"b:{module}:{i['id']}"
            if _recent(st, k, now):
                continue
            h = hist.get(i["id"], [])
            lp = last.get(k)
            if not _passes(filt, k, bool(h) or bool(lp), (h[-1]["marks"] < h[-1]["of"]) if h else (lp and not lp["correct"]),
                           (lp or (h[-1] if h else {})).get("confidence", ""), marked, t in mdl_due):
                continue
            refs.append({"src": "bank", "module": module, "topic": t, "qid": i["id"], "key": k,
                         "origin": i.get("origin", ""), "seen": bool(h) or bool(lp)})
        for m in templates.live(vault, module, t):
            tid = m.META["id"]
            lp = last.get("tpl:" + tid)
            if filt in ("incorrect", "low-confidence", "marked") and not _passes(
                    filt, "tpl:" + tid, bool(lp), lp and not lp["correct"], (lp or {}).get("confidence", ""), marked, False):
                continue
            if filt == "due" and t not in mdl_due:
                continue
            refs.append({"src": "tpl", "module": module, "topic": t, "tid": tid, "skill": m.META.get("skill", ""),
                         "key": "tpl:" + tid, "seen": False})
        for w in _worksheet_refs(vault, module, t):
            lp = last.get(w["key"])
            if _recent(st, w["key"], now) or not _passes(filt, w["key"], bool(lp), lp and not lp["correct"],
                                                         (lp or {}).get("confidence", ""), marked, t in mdl_due):
                continue
            refs.append(w | {"seen": bool(lp)})
        for c in parsons_store.for_topic(vault, module, t):
            k = f"p:{module}:{c['id']}"
            lp = last.get(k)
            if _recent(st, k, now) or not _passes(filt, k, bool(lp), lp and not lp["correct"],
                                                  (lp or {}).get("confidence", ""), marked, t in mdl_due):
                continue
            refs.append({"src": "parsons", "module": module, "topic": t, "pid": c["id"], "key": k, "seen": bool(lp)})
        if filt in ("unused", "all", "due"):
            for c in _typed_checks(vault, module, t):
                if _recent(st, c["key"], now) or (filt == "unused" and c["key"] in last):
                    continue
                if filt == "due" and t not in mdl_due:
                    continue
                refs.append(c | {"seen": c["key"] in last})
        if refs:
            out[t] = refs
    return out


def _passes(filt: str, key: str, answered: bool, wrong: bool, conf: str, marked: set, due: bool) -> bool:
    if filt == "all":
        return True
    if filt == "unused":
        return not answered
    if filt == "incorrect":
        return bool(wrong)
    if filt == "marked":
        return key in marked
    if filt == "low-confidence":
        return answered and conf in ("guess", "unsure")
    if filt == "due":
        return due
    return True


def _interleave(by_topic: dict[str, list[dict]], n: int, rng: random.Random) -> list[dict]:
    """Round-robin across topics; within a topic alternate bank and computed items (exam style always mixed in);
    templates may appear more than once in a block (each serve is a fresh seed), bank/check items once."""
    queues = {}
    for t, refs in by_topic.items():
        b = [r for r in refs if r["src"] == "bank"]
        b.sort(key=lambda r: (r["seen"], r.get("origin") != "lecturer", rng.random()))
        o = [r for r in refs if r["src"] != "bank"]
        rng.shuffle(o)
        mixed = []
        while b or o:
            if b:
                mixed.append(b.pop(0))
            if o:
                mixed.append(o.pop(0))
        queues[t] = mixed
    tpls = {t: [r for r in refs if r["src"] == "tpl"] for t, refs in by_topic.items()}
    out, order = [], list(queues)
    rng.shuffle(order)
    while len(out) < n and any(queues.values()):
        for t in order:
            if queues[t] and len(out) < n:
                out.append(queues[t].pop(0))
    rounds = 0
    while len(out) < n and any(tpls.values()) and rounds < n:   # top up with more fresh template variants
        for t in order:
            if tpls[t] and len(out) < n:
                out.append(dict(rng.choice(tpls[t])))
        rounds += 1
    return out


# ---------------------------------------------------------------- blocks
def setup(vault: Path) -> dict:
    st = load(vault)
    mods = active_modules(vault, st)
    return {"modules": mods, "scopes": SCOPES, "filters": FILTERS, "sizes": SIZES, "show_finished": st["show_finished"],
            "finished": st["finished"], "block": _block_head(st.get("block"))}


def set_show_finished(vault: Path, on: bool) -> dict:
    with _lock:
        st = load(vault)
        st["show_finished"] = bool(on)
        save(vault, st)
    return setup(vault)


def preview(vault: Path, module: str, scope: str, topics: list[str] | None, filt: str) -> dict:
    """How many questions a block with these settings could draw (for the builder's counts)."""
    st = load(vault)
    ts = scope_topics(vault, module, scope, topics, st=st)
    p = pool(vault, module, ts, filt, st)
    n_b = sum(1 for refs in p.values() for r in refs if r["src"] == "bank")
    n_t = sum(1 for refs in p.values() for r in refs if r["src"] == "tpl")
    n_c = sum(1 for refs in p.values() for r in refs if r["src"] == "check")
    return {"topics": ts, "with_questions": list(p), "bank": n_b, "templates": n_t, "checks": n_c,
            "unlimited": n_t > 0}


def start(vault: Path, module: str, scope: str = "week", n: int = 20, mode: str = "tutor", filt: str = "unused",
          topics: list[str] | None = None, rng: random.Random | None = None) -> dict:
    rng = rng or RNG
    n = n if n in SIZES else 20
    mode = mode if mode in ("tutor", "timed") else "tutor"
    filt = filt if filt in FILTERS else "unused"
    with _lock:
        st = load(vault)
        ts = scope_topics(vault, module, scope, topics, st=st)
        p = pool(vault, module, ts, filt, st)
        later = [x for x in st["later"] if x["module"] == module and x["due"] <= today().isoformat()]
        queue = [{"src": "retest", **x} for x in later[: max(1, n // 4)]]
        queue += _interleave(p, n - len(queue), rng)
        if not queue:
            return {"kind": "practice-empty", "topics": ts, "why": _empty_why(vault, module, ts, filt)}
        st["later"] = [x for x in st["later"] if x not in later[: max(1, n // 4)]]
        st["block"] = {"id": uuid.uuid4().hex[:8], "module": module, "scope": scope, "topics": ts, "n": len(queue),
                       "mode": mode, "filter": filt, "queue": queue, "i": 0, "done": [], "inserted": [], "mcqs": 0,
                       "started": time.time(), "notes_s": 0.0, "question_s": 0.0, "why_due": False}
        save(vault, st)
    return next_card(vault)


def start_check(vault: Path, module: str, topic: str, n: int = 3, idea: str = "", rng: random.Random | None = None) -> dict:
    """A lesson's check (flow/lesson_dsl `check` action): a short ordinary Practice block on that topic, unused
    questions first (then any), the idea's own typed checks first when it has some. Recorded like any Practice answer."""
    rng = rng or RNG
    n = max(1, min(10, int(n or 3)))
    with _lock:
        st = load(vault)
        p = pool(vault, module, [topic], "unused", st) or pool(vault, module, [topic], "all", st)
        refs = list(p.get(topic, []))
        rng.shuffle(refs)
        refs.sort(key=lambda r: 0 if idea and r.get("idea") == idea else 1)
        queue = refs[:n]
        if not queue:
            return {"kind": "practice-empty", "topics": [topic], "why": _empty_why(vault, module, [topic], "all")}
        st["block"] = {"id": uuid.uuid4().hex[:8], "module": module, "scope": "lesson", "topics": [topic], "n": len(queue),
                       "mode": "tutor", "filter": "unused", "queue": queue, "i": 0, "done": [], "inserted": [], "mcqs": 0,
                       "started": time.time(), "notes_s": 0.0, "question_s": 0.0, "why_due": False}
        save(vault, st)
    return next_card(vault)


WRITTEN_MAX = 3   # written answers per loop block (each costs an AI marking)
LOOP_LABEL = {"closeout": "Close-out", "relearn": "Relearn", "prime": "Prime", "quiz": "Weekly quiz"}


def start_loop(vault: Path, module: str, kind: str, queue: list[dict], mode: str, record_mode: str, meta: dict,
               why: str = "") -> dict:
    """A lecture-loop block (flow/loop.py) served by this engine: its own queue, record mode and after-answer rules."""
    if not queue:
        return {"kind": "practice-empty", "topics": [], "why": why or "Nothing to ask yet."}
    with _lock:
        st = load(vault)
        topics = list(dict.fromkeys(r.get("topic", "") for r in queue))
        st["block"] = {"id": uuid.uuid4().hex[:8], "module": module, "scope": kind, "topics": topics, "n": len(queue),
                       "mode": mode, "filter": "all", "queue": queue, "i": 0, "done": [], "inserted": [], "mcqs": 0,
                       "started": time.time(), "notes_s": 0.0, "question_s": 0.0, "why_due": False,
                       "kind": kind, "record_mode": record_mode, "meta": meta}
        save(vault, st)
    return next_card(vault)


def _empty_why(vault: Path, module: str, ts: list[str], filt: str) -> str:
    if not ts:
        return "No topics in that scope yet."
    have = {c for i in bank.load(vault, module) for c in i.get("concepts", [])} | {
        m.META["topic"] for m in templates.live(vault, module)}
    if not have & set(ts):
        return (f"No verified questions yet for these {len(ts)} topics. They come from the per-lecture job "
                "(bank questions and computed templates); try 'everything so far' meanwhile.")
    if filt != "unused":
        return f"Nothing matches the '{filt}' filter on these topics. Try 'unused' or 'all'."
    return ("Every question on these topics was answered in the last 7 days, and they have no computed templates yet. "
            "New verified questions come from the per-lecture job (or Write verified questions).")


def _block_head(b: dict | None) -> dict | None:
    if not b:
        return None
    return {k: b[k] for k in ("id", "module", "scope", "topics", "n", "mode", "filter", "i")} | {"answered": len(b["done"])}


def stop(vault: Path) -> dict:
    with _lock:
        st = load(vault)
        b = st.pop("block", None)
        if b:
            if b.get("kind"):
                from . import loop
                loop.finish(vault, b)
            _close_session(st, b)
        save(vault, st)
    return summary_of(b) if b else {"kind": "practice-setup"}


def _close_session(st: dict, b: dict):
    st["sessions"].append({"id": b["id"], "module": b["module"], "mode": b["mode"], "date": today().isoformat(),
                           "n": len(b["done"]), "right": sum(1 for d in b["done"] if d["correct"]),
                           "notes_s": round(b["notes_s"]), "question_s": round(b["question_s"])})


# ---------------------------------------------------------------- serving
def _serve(card: dict, b: dict, ref: dict) -> dict:
    cid = uuid.uuid4().hex[:12]
    old = time.time() - 7200
    for k in [k for k, v in PENDING.items() if v.get("served", 0) < old]:
        PENDING.pop(k, None)
    PENDING[cid] = card | {"ref": ref, "block": b["id"], "served": time.time()}
    head = {"i": b["i"], "n": b["n"] + len(b["inserted"]), "mode": b["mode"], "module": b["module"],
            "loop": b.get("kind", ""), "loop_label": LOOP_LABEL.get(b.get("kind", ""), "")}
    shown = {k: v for k, v in cards.public(card).items() if k not in ("tq", "pq", "retest_of")}
    return shown | {"card_id": cid, "kind": "practice-q", "engine": "practice", "practice": head,
                                 "marked": ref.get("mark_key", ref["key"]) in set(load_marked_cache(b)),
                                 "note_href": _note_href(b["module"], card.get("topic", ""), card.get("idea", ""))}


def load_marked_cache(b: dict) -> list[str]:
    return b.get("_marked", [])


def _note_href(module: str, topic: str, idea: str) -> str:
    from urllib.parse import quote
    return f"#/flow?module={quote(module)}&topic={quote(topic)}&view=read" + (f"&idea={quote(idea)}" if idea else "")


def _fresh_seed(st: dict, tid: str, rng: random.Random) -> int:
    for _ in range(50):
        s = rng.randrange(1, 2 ** 31)
        if f"t:{tid}:{s}" not in st["served"]:
            return s
    return rng.randrange(1, 2 ** 31)


def _card_for(vault: Path, ref: dict, st: dict, rng: random.Random) -> dict | None:
    src = ref["src"]
    if src == "bank":
        it = next((i for i in bank.load(vault, ref["module"]) if i["id"] == ref["qid"]), None)
        if not it:
            return None
        c = cards.mcq_card(it, {"id": "", "topic": ref["topic"]}) | {"label": "Exam-style" if it.get("origin") == "lecturer" else "Bank"}
        return c
    if src == "tpl":
        seed = ref.get("seed") or _fresh_seed(st, ref["tid"], rng)
        try:
            q = templates.variant(ref["tid"], seed)
        except Exception:
            return None
        ref["seed"] = seed
        ref["key"] = q["id"]
        ref["mark_key"] = "tpl:" + ref["tid"]
        if q["type"] == "mcq":
            return {"type": "mcq", "topic": q["topic"], "public": templates.public(q), "tq": q, "label": "Computed"}
        return {"type": "maths", "prompt": q["stem"], "topic": q["topic"], "tq": q, "label": "Computed", "nomaths": True}
    if src == "idea":   # lecture loop: a question on one idea, never the one just asked
        from . import review
        b = st.get("block") or {}
        c = None
        for _ in range(4):   # written answers need AI marking: prefer instantly marked ones, at most WRITTEN_MAX a block
            c = review._fresh_check(vault, ref["module"], ref["topic"], avoid_stem=ref.get("avoid", ""), idea_id=ref["idea"])
            if not c or c["type"] != "written":
                break
        if not c:
            return None
        if c["type"] == "written":
            if b.get("written", 0) >= WRITTEN_MAX:
                return None
            b["written"] = b.get("written", 0) + 1
        return c | {"idea": ref["idea"], "topic": ref["topic"], "label": LOOP_LABEL.get(ref.get("loop_kind", ""), "Check"),
                    "notes_first": bool(ref.get("notes_first"))}
    if src == "ws":
        from . import worksheets
        sh = _worksheet_map(vault, ref["module"]).get(ref["sheet"])
        q = next((x for x in worksheets.questions(vault, sh) if x["n"] == ref["n"]), None) if sh else None
        if not q:
            return None
        return {"type": "worksheet", "prompt": f"**{sh['name']}, question {q['n']}**\n\n{q['text']}", "solution": q["solution"],
                "topic": ref["topic"], "idea": ref.get("idea", ""), "label": "Worksheet", "stars": q.get("stars", 0),
                "has_solution": bool(q["solution"].strip())}
    if src == "parsons":
        c = parsons_store.get(vault, ref["module"], ref["pid"])
        return c and (parsons_store.public(c) | {"topic": c["topic"], "pq": c, "label": "Parsons"})
    if src == "check":
        entry = ideas.topic_entry(vault, ref["module"], ref["topic"])
        idea = next((i for i in (entry or {}).get("ideas", []) if i["id"] == ref["idea"]), None)
        if not idea:
            return None
        c = next((x for x in cards.checks_for(vault, ref["module"], entry, idea, []) if x["key"] == ref["ckey"]), None)
        return c and (c | {"label": "Check"})
    if src == "retest":
        return _retest_card(vault, ref, st, rng)
    return None


def _retest_card(vault: Path, ref: dict, st: dict, rng: random.Random) -> dict | None:
    """A fresh question on what was missed: the same template with a new seed, else an unseen bank question on the
    topic (one that targets the same misconception first), else another typed check on the topic."""
    now = today()
    if ref.get("tid"):
        r = {"src": "tpl", "tid": ref["tid"], "module": ref["module"], "topic": ref["topic"], "key": "tpl:" + ref["tid"]}
        c = _card_for(vault, r, st, rng)
        if c:
            ref.update(seed=r["seed"], key=r["key"], served_src="tpl", tid=ref["tid"])
            return c | {"label": "Retest (new variant)", "retest_of": ref.get("mistake", "")}
    items = [i for i in bank.load(vault, ref["module"]) if ref["topic"] in i.get("concepts", [])
             and f"b:{ref['module']}:{i['id']}" not in (ref.get("avoid"), ) and not _recent(st, f"b:{ref['module']}:{i['id']}", now)]
    mis = ref.get("misconception", "")
    items.sort(key=lambda i: (not any((t or {}).get("misconception") == mis for t in (i.get("traps") or {}).values()), rng.random()))
    if items:
        i = items[0]
        ref.update(qid=i["id"], key=f"b:{ref['module']}:{i['id']}", served_src="bank")
        return cards.mcq_card(i, {"id": "", "topic": ref["topic"]}) | {"label": "Retest (different question)",
                                                                        "retest_of": ref.get("mistake", "")}
    for t in templates.live(vault, ref["module"], ref["topic"]):
        r = {"src": "tpl", "tid": t.META["id"], "module": ref["module"], "topic": ref["topic"], "key": "tpl:" + t.META["id"]}
        c = _card_for(vault, r, st, rng)
        if c:
            ref.update(seed=r["seed"], key=r["key"], served_src="tpl", tid=r["tid"])
            return c | {"label": "Retest (new variant)", "retest_of": ref.get("mistake", "")}
    for c in _typed_checks(vault, ref["module"], ref["topic"]):
        if c["key"] != ref.get("avoid") and not _recent(st, c["key"], now):
            card = _card_for(vault, c, st, rng)
            if card:
                ref.update(idea=c["idea"], ckey=c["ckey"], key=c["key"], served_src="check")
                return card | {"label": "Retest (different question)", "retest_of": ref.get("mistake", "")}
    return None


def next_card(vault: Path, rng: random.Random | None = None) -> dict:
    rng = rng or RNG
    with _lock:
        st = load(vault)
        b = st.get("block")
        if not b:
            return {"kind": "practice-setup", **setup(vault)}
        b["_marked"] = st["marked"]
        if b.get("why"):   # a pending "why is option X wrong?" follow-up comes straight after the feedback
            w = b.pop("why")
            save(vault, st)
            cid = uuid.uuid4().hex[:12]
            PENDING[cid] = {"type": "why", "block": b["id"], "served": time.time(), **w}
            return {"kind": "practice-why", "engine": "practice", "card_id": cid, "letter": w["letter"],
                    "option": w["option"], "stem": w["stem"], "topic": w["topic"],
                    "practice": {"i": b["i"], "n": b["n"] + len(b["inserted"]), "mode": b["mode"], "module": b["module"]}}
        # a due in-block retest (fresh variant) jumps the queue
        due = next((x for x in b["inserted"] if x["at"] <= len(b["done"]) and not x.get("served")), None)
        tries = 0
        while True:
            if due:
                ref = due
                due["served"] = True
            elif b["i"] < len(b["queue"]):
                ref = b["queue"][b["i"]]
                b["i"] += 1
            elif (left := next((x for x in b["inserted"] if not x.get("served")), None)):
                ref = left     # the queue ran out first: retests / close-out repeats still waiting come now
                left["served"] = True
            else:
                out = finish(vault, st, b)
                return out
            card = _card_for(vault, ref, st, rng)
            tries += 1
            if card and (card["type"] in ("mcq", "worksheet", "parsons") or card.get("tq") or cards.answerable(card)):
                break
            due = None
            if tries > 60:
                return finish(vault, st, b)
        save(vault, st)
        return _serve(card, b, ref)


def finish(vault: Path, st: dict, b: dict) -> dict:
    if b.get("kind"):
        from . import loop
        loop.finish(vault, b)
    _close_session(st, b)
    st.pop("block", None)
    save(vault, st)
    return summary_of(b)


def summary_of(b: dict) -> dict:
    done = b["done"]
    right = sum(1 for d in done if d["correct"])
    out = {"kind": "practice-done", "engine": "practice", "mode": b["mode"], "module": b["module"], "n": len(done),
           "scope": b.get("scope", ""),
           "loop": b.get("kind", ""), "loop_label": LOOP_LABEL.get(b.get("kind", ""), ""),
           "right": right, "pct": round(100 * right / len(done)) if done else None,
           "notes_s": round(b.get("notes_s", 0)), "question_s": round(b.get("question_s", 0)),
           "confident_wrong": [d for d in done if not d["correct"] and d.get("confidence") == "sure"]}
    if b["mode"] == "timed":   # exam pace: every feedback is held to the end, and shown in full here
        out["review"] = [d.get("feedback") for d in done if d.get("feedback")]
    return out


# ---------------------------------------------------------------- answering
def answer(vault: Path, card_id: str, given, seconds: float | None = None, confidence: str = "", asked: bool = False,
           notes_s: float = 0.0, rng: random.Random | None = None) -> dict:
    rng = rng or RNG
    with _lock:
        p = PENDING.get(card_id)
        if not p or p.get("answered"):
            return {"error": "That card has expired: here's the current one.", "next": next_card(vault, rng)}
        if p["type"] == "why":
            return _answer_why(vault, card_id, p, given, rng)
        if confidence not in ("sure", "unsure", "guess"):
            return {"error": "Tap how sure you are first (sure / unsure / guess).", "need": "confidence"}
        p["answered"] = True
        st = load(vault)
        b = st.get("block")
        if not b or b["id"] != p["block"]:
            PENDING.pop(card_id, None)
            return {"error": "That block has ended.", "next": next_card(vault, rng)}
    ref = p["ref"]
    seen = bool(ref.get("seen"))
    timed = b["mode"] == "timed"
    mode = "practice-timed" if timed else "practice"
    if seen:
        mode += "-seen"
    if b.get("record_mode"):   # a lecture-loop block records as itself (flow-closeout, flow-relearn, ...)
        mode = b["record_mode"]
    prime = b.get("kind") == "prime"   # placement: no mistakes, no retests
    retest_of = p.get("retest_of", "")
    retest_session = ref.get("src") == "retest" and ref.get("in_block", False)
    if p["type"] == "worksheet":   # self-marked after Show answer: right 2, partly 1, wrong 0
        self_ = (given or {}).get("self", "") if isinstance(given, dict) else str(given or "")
        sc = {"right": 2, "partial": 1, "wrong": 0}.get(self_)
        if sc is None or not p.get("revealed"):
            with _lock:
                p["answered"] = False
            return {"error": "Show the answer, then mark yourself: right, partly or wrong.", "need": "self"}
        g = {"score": sc, "of": 2, "feedback": "", "missing": "", "misconception": ""}
        rr = record.written(vault, b["module"], p | {"type": "whiteboard"}, "(worksheet, self-marked)", g, "worksheet",
                            asked, confidence, seconds, retest_of, retest_session=retest_session, self_marked=True,
                            add_mistake=not prime)
        correct = sc == 2
        fb = {"correct": correct, "score": sc, "of": 2, "expected": "", "feedback": "Self-marked.",
              "mistake": (rr["mistake"] or {}).get("id", "")}
    elif p.get("pq"):
        c = p["pq"]
        given_l = given if isinstance(given, list) else str(given or "").split("\n")
        res = parsons_store.mark(c, given_l)
        correct = bool(res["correct"])
        rr = record.parsons(vault, c, given_l, res, asked, confidence, seconds, retest_of, retest_session)
        used = res.get("used_broken") or []
        fb = {"correct": correct, "score": 2 if correct else 0, "of": 2,
              "expected": f"\n\n```{c['lang']}\n" + "\n".join(c["order"]) + "\n```",
              "feedback": res["why"], "missing": "", "misconception": used[0]["misconception"].replace("_", "-") if used else "",
              "mistake": (rr["mistake"] or {}).get("id", ""), "lang": c["lang"]}
    elif p.get("tq"):
        q = p["tq"]
        correct = templates.mark(q, given)
        r = record.template(vault, q, given, correct, mode, asked, confidence, seconds, retest_of, retest_session,
                            add_mistake=not prime)
        fb = r["feedback"] | {"mistake": (r["mistake"] or {}).get("id", "")}
    elif p["type"] == "mcq":
        r = record.mcq(vault, b["module"], p["qid"], given, mode, asked, confidence, seconds, retest_of,
                       retest_session=retest_session, add_mistake=not prime)
        correct = r["correct"]
        fb = _bank_feedback(vault, b["module"], p["qid"], r, given)
    else:
        g = answers.grade(p, given) or {"score": 0, "of": 2, "feedback": "Couldn't mark this automatically.", "missing": "",
                                         "misconception": ""}
        correct = g["score"] == g["of"]
        rr = record.written(vault, b["module"], p, given, g, mode, asked, confidence, seconds, retest_of,
                            retest_session=retest_session, add_mistake=not prime)
        fb = {"correct": correct, "score": g["score"], "of": g["of"], "expected": answers.expected_text(p) or p.get("expected", ""),
              "feedback": g.get("feedback", ""), "missing": g.get("missing", ""),
              "mistake": (rr["mistake"] or {}).get("id", "")}
    fb["topic"] = p.get("topic", "")
    fb["stem"] = ((p.get("public") or {}).get("stem") or p.get("prompt") or "")[:300]
    fb["confidence"] = confidence
    fb["note_href"] = _note_href(b["module"], p.get("topic", ""), p.get("idea", ""))
    with _lock:
        st = load(vault)
        b = st.get("block")
        if not b or b["id"] != p["block"]:
            PENDING.pop(card_id, None)
            return {"feedback": fb, "next": next_card(vault, rng)}
        day = today().isoformat()
        st["served"][ref["key"]] = day
        row = {"key": ref["key"], "tid": ref.get("tid", "") if (ref.get("src") == "tpl" or ref.get("served_src") == "tpl") else "",
               "module": b["module"], "topic": p.get("topic", ""), "date": day, "correct": bool(correct),
               "confidence": confidence, "seen": seen, "asked": bool(asked), "mode": b["mode"], "seconds": seconds}
        st["answers"].append(row)
        b["question_s"] += float(seconds or 0)
        b["notes_s"] += float(notes_s or 0)
        b["done"].append(row | {"feedback": fb if timed else None})
        if p["type"] == "mcq":
            b["mcqs"] += 1
        if b.get("kind"):
            from . import loop
            la = loop.after_answer(vault, b, ref, p, bool(correct))
            for x in la["insert"]:
                gap = x.pop("at_gap", 2)
                x = {k: v for k, v in x.items() if k not in ("served", "at")}   # a new question, not the one just served
                b["inserted"].append(x | {"at": len(b["done"]) + gap, "loop_kind": b["kind"]})
            if la["note"]:
                fb["loop_note"] = la["note"]
        if not correct and confidence == "sure" and b.get("kind") in (None, "closeout", "quiz"):   # hypercorrection: a confident error comes back fresh, twice
            gap = rng.randint(*RETEST_GAP)
            base = {"module": b["module"], "topic": p.get("topic", ""), "tid": row["tid"],
                    "misconception": fb.get("misconception", ""), "mistake": fb.get("mistake", ""), "avoid": ref["key"]}
            b["inserted"].append({"src": "retest", "at": len(b["done"]) + gap, "in_block": True, "key": "", **base})
            st["later"].append(base | {"due": (today() + dt.timedelta(days=1)).isoformat()})
            fb["retest"] = f"This comes back as a new question in {gap} cards, and again tomorrow."
        if not correct and not prime:
            fb["open_notes"] = True     # the note opens by itself after a miss
            _flashcards_due(vault, b["module"], p.get("topic", ""))
        if (not timed and not b.get("kind") and p["type"] == "mcq" and b["mcqs"] % WHY_EVERY == 0 and fb.get("options")):
            w = _why_prompt(p, fb, rng)
            if w:
                b["why"] = w
        save(vault, st)
        PENDING.pop(card_id, None)
    if timed:
        return {"feedback": {"held": True, "correct": None}, "next": next_card(vault, rng)}
    return {"feedback": fb, "next": next_card(vault, rng)}


def reveal(vault: Path, card_id: str, confidence: str) -> dict:
    """A worksheet question's solution, after the confidence tap (then the student marks themself)."""
    p = PENDING.get(card_id)
    if not p or p.get("type") != "worksheet":
        return {"error": "No worksheet question here."}
    if confidence not in ("sure", "unsure", "guess"):
        return {"error": "Tap how sure you are first (sure / unsure / guess).", "need": "confidence"}
    p["revealed"] = True
    return {"solution": p.get("solution") or "(This worksheet has no solutions file yet: compare with the lecture note.)"}


def _flashcards_due(vault: Path, module: str, topic: str):
    """A wrong answer makes the topic's existing Q::A flashcards due now (no new cards; proposals.py gates those)."""
    try:
        sys.path.insert(0, str(TOOLS / "hub"))
        import srs
        deck = srs.Deck(vault)
        if hasattr(deck, "due_now"):
            deck.due_now(topic)
    except Exception:
        pass


def _bank_feedback(vault: Path, module: str, qid: str, r: dict, given="") -> dict:
    """Why the key is right AND why each other option is wrong (from the item's traps; a trap the bank doesn't
    describe says so instead of inventing a reason)."""
    it = next((i for i in bank.load(vault, module) if i["id"] == qid), {})
    traps = it.get("traps") or {}
    why = {}
    for L, txt in (it.get("options") or {}).items():
        if L == it.get("answer"):
            continue
        t = traps.get(L) or {}
        why[L] = t.get("why") or "Not the answer: compare it with the explanation of the key above."
    return {"correct": r["correct"], "answer": r["answer"], "explain": r["explain"], "diagnosis": r.get("diagnosis", ""),
            "source": r.get("source", {}), "relapse": r.get("relapse", False), "mistake": r.get("mistake", ""),
            "options": it.get("options", {}), "why_wrong": why,
            "misconception": "" if r["correct"] else (traps.get(str(given).strip().upper()[:1]) or {}).get("misconception", "")}


def _why_prompt(p: dict, fb: dict, rng: random.Random) -> dict | None:
    wrong = [L for L in (fb.get("options") or {}) if L != fb.get("answer") and (fb.get("why_wrong") or {}).get(L)
             and not str(fb["why_wrong"][L]).startswith("Not the answer")]
    if not wrong:
        return None
    L = rng.choice(wrong)
    return {"letter": L, "option": fb["options"][L], "stem": fb.get("stem", ""), "topic": fb.get("topic", ""),
            "expected": fb["why_wrong"][L], "module": p.get("module", "")}


def _answer_why(vault: Path, card_id: str, p: dict, given, rng: random.Random) -> dict:
    """'Why is option X wrong?': one line, marked cheaply (one quick vote; self-check when AI marking is paused).
    Asked after the feedback was shown, so it's prompted evidence (flow-practice-why), never proof."""
    p["answered"] = True
    from . import grade, spend
    card = {"type": "written", "prompt": f"Why is option {p['letter']} ({p['option']}) wrong? Question: {p['stem']}",
            "expected": p["expected"], "key_points": [], "topic": p["topic"]}
    text = str(given or "").strip()
    fb = {"why": True, "expected": p["expected"]}
    if not text:
        fb |= {"correct": False, "feedback": "Skipped."}
    elif spend.capped(vault):
        fb |= {"correct": None, "self_check": True, "feedback": "AI marking is paused: compare yours with the reason."}
    else:
        try:
            g = grade.grade_fast(card, text)
            ok = g["score"] == g["of"]
            st = load(vault)
            mod = (st.get("block") or {}).get("module", "")
            record.written(vault, mod, card, text, g, "practice-why", add_mistake=False)
            fb |= {"correct": ok, "feedback": g.get("feedback", "")}
        except Exception as e:
            fb |= {"correct": None, "self_check": True, "feedback": f"Couldn't mark it ({str(e)[:80]}): compare with the reason."}
    PENDING.pop(card_id, None)
    return {"feedback": fb, "next": next_card(vault, rng)}


# ---------------------------------------------------------------- flags, notes time, stats
def toggle_mark(vault: Path, card_id: str = "", key: str = "") -> dict:
    with _lock:
        p = PENDING.get(card_id) or {}
        ref = p.get("ref") or {}
        k = key or ref.get("mark_key") or ref.get("key")
        if not k:
            return {"error": "Nothing to mark."}
        st = load(vault)
        on = k not in st["marked"]
        st["marked"] = [x for x in st["marked"] if x != k] + ([k] if on else [])
        save(vault, st)
    return {"marked": on, "key": k}


def notes_time(vault: Path, seconds: float) -> dict:
    with _lock:
        st = load(vault)
        b = st.get("block")
        if b:
            b["notes_s"] += max(0.0, float(seconds or 0))
            save(vault, st)
    return {"ok": True}


def stats(vault: Path, module: str, days: int = 7) -> dict:
    """Per topic over the last `days`: answered, accuracy on NEW items/variants vs SEEN ones, and a pattern-matching
    flag when seen accuracy is high but new accuracy is low (recognising questions, not knowing the topic)."""
    st = load(vault)
    since = (today() - dt.timedelta(days=days - 1)).isoformat()
    rows = [a for a in st["answers"] if a["module"] == module and a["date"] >= since and not a.get("asked")]
    out = {}
    for a in rows:
        t = out.setdefault(a["topic"], {"topic": a["topic"], "answered": 0, "new_n": 0, "new_right": 0, "seen_n": 0, "seen_right": 0})
        t["answered"] += 1
        k = "seen" if a["seen"] else "new"
        t[k + "_n"] += 1
        t[k + "_right"] += 1 if a["correct"] else 0
    for t in out.values():
        t["new_acc"] = round(100 * t["new_right"] / t["new_n"]) if t["new_n"] else None
        t["seen_acc"] = round(100 * t["seen_right"] / t["seen_n"]) if t["seen_n"] else None
        t["pattern_matching"] = bool(t["seen_n"] >= 3 and t["new_n"] >= 3 and t["seen_acc"] >= 80 and t["new_acc"] <= 50)
    sess = [s for s in st["sessions"] if s["module"] == module and s["date"] >= since]
    return {"module": module, "days": days, "answered": len(rows), "topics": sorted(out.values(), key=lambda t: -t["answered"]),
            "notes_s": sum(s["notes_s"] for s in sess), "question_s": sum(s["question_s"] for s in sess)}
