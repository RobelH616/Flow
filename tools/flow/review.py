"""Review mode: one mixed queue, interleaved across modules (10-15 minutes a day).

What goes in, each asked in its own answer format with a different question from last time where there is one:
  card     FSRS-due flashcards (hub/srs.py, unchanged): asked as a written recall, marked by grade.py, then
           Deck.review with the grade from correctness + time; a miss is mistakes.card_miss, as on the Cards page.
           No results.jsonl row: flashcard reviews reach the learner model through their own log.
  idea     FSRS-due ideas (idea_srs.py): a check on the idea; a bank MCQ is logged (flow-review), a written answer
           only goes to the idea's own review log (so it isn't counted twice).
  mistake  open mistakes due a retest (mistakes.retest_due): a FRESH question on that topic, then mistakes.result.
  retest   unannounced retests (learner/level.retests): a fresh question on the topic, logged as check=retest.
Grade from correctness and time: wrong = again, slow-right = hard, fast-right = easy, else good (idea_srs.grade_for).
"""
from __future__ import annotations

import random
import sys
import threading
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS / "hub"))
import mistakes  # noqa: E402
from learner import bank, events, level, model  # noqa: E402

from . import cards, idea_srs, ideas  # noqa: E402

LIMIT = 30          # ~10-15 minutes
QUEUES: dict[str, dict] = {}   # module ("*" = all) -> {"items": [...], "i": int, "done": int, "right": int}
_lock = threading.RLock()
RNG = random.Random()
CLOCK = None        # tests: a callable returning "now" (UTC), passed to both schedulers


def _deck(vault: Path):
    import srs
    return srs.Deck(vault, now=CLOCK) if CLOCK else srs.Deck(vault)


def _ideas(vault: Path):
    return idea_srs.Ideas(vault, now=CLOCK) if CLOCK else idea_srs.Ideas(vault)


def _modules(vault: Path, module: str) -> list[str]:
    if module and module != "*":
        return [module]
    return sorted({p.parent.parent.name for p in vault.glob("Modules/*/Concepts/*.md")})


def _interleave(groups: list[list[dict]]) -> list[dict]:
    """Round-robin over the groups (kinds x modules), so nothing comes in a block."""
    out, groups = [], [g[:] for g in groups if g]
    while groups:
        for g in list(groups):
            out.append(g.pop(0))
            if not g:
                groups.remove(g)
    return out


def build(vault: Path, module: str = "*", limit: int = LIMIT) -> list[dict]:
    from . import session
    sync_cleared(vault, session.load(vault))
    from . import study, taught, triage
    mods = _modules(vault, module)
    st = study.load(vault)
    groups: list[list[dict]] = []
    fin: dict[str, set[str]] = {}
    names: dict[str, set[str]] = {}
    for m in mods:   # the one rule: only taught ideas; mixing across topics only from finished ones
        try:
            fin[m] = taught.finished_topics(vault, st, m)
            names[m] = {e["topic"] for e in triage.entries(vault, m)}
        except Exception:
            fin[m], names[m] = set(), set()
    has_taught = {(r["module"], r["topic"]) for r in st["ideas"].values() if taught.is_taught(r)}
    from . import loop
    lst = loop.load(vault)
    relearning = loop.in_relearn(lst)
    for m in mods:
        try:
            q = _deck(vault).queue(m)["cards"]
            groups.append([{"kind": "card", "module": m, "card": c} for c in q if c.get("status") != "new"
                           and not (c.get("concept") in names[m] and c.get("concept") not in fin[m])][:limit])
        except Exception:   # the flashcards must never stop Review from starting
            pass
        groups.append([{"kind": "idea", "module": m, "idea": d} for d in _ideas(vault).due(m)
                       if taught.is_taught(st["ideas"].get(d["idea"])) and d["idea"] not in relearning])
        # the lecture loop's relearns (day 2-3 / 7 / 14-21 after close-out) come first among the ideas
        groups.insert(0, [{"kind": "relearn", "module": m, "relearn": d} for d in loop.relearn_due(lst, loop.today(), m)])
        groups.append([{"kind": "mistake", "module": m, "mistake": x} for x in mistakes.load(vault)
                       if x.get("module") == m and x.get("status") != "fixed" and mistakes.retest_due(x)
                       and (m, x.get("concept")) in has_taught
                       and (not x.get("idea") or taught.is_taught(st["ideas"].get(x["idea"])))])
    try:
        ev = events.load(vault)
        mdl = model.build(vault, ev)
        lv = level.all_levels(vault, mdl, ev)
        for m in mods:
            groups.append([{"kind": "retest", "module": m, "topic": r["topic"]} for r in level.retests(mdl, lv, m, n=3)
                           if r["topic"] in fin.get(m, set())])
    except Exception:
        pass
    items = _interleave(groups)[:limit]
    try:   # confusable topics (concept notes' `confusable_with:`) placed next to each other
        pairs = loop.confusables(vault)
        if pairs:
            items = loop.pair_confusables(items, pairs, _topic_of)
    except Exception:
        pass
    return items


def _topic_of(it: dict) -> str:
    k = it.get("kind")
    return {"card": lambda: it["card"].get("concept", ""), "idea": lambda: it["idea"].get("topic", ""),
            "relearn": lambda: it["relearn"].get("topic", ""), "mistake": lambda: it["mistake"].get("concept", ""),
            "retest": lambda: it.get("topic", "")}.get(k, lambda: "")()


def start(vault: Path, module: str = "*") -> dict:
    with _lock:
        items = build(vault, module)
        QUEUES[module or "*"] = {"items": items, "i": 0, "done": 0, "right": 0}
        return summary(module)


def summary(module: str) -> dict:
    q = QUEUES.get(module or "*") or {"items": [], "i": 0, "done": 0, "right": 0}
    kinds: dict[str, int] = {}
    for it in q["items"]:
        kinds[it["kind"]] = kinds.get(it["kind"], 0) + 1
    return {"total": len(q["items"]), "left": len(q["items"]) - q["i"], "done": q["done"], "right": q["right"], "kinds": kinds}


def _entry_for(vault: Path, module: str, topic: str) -> dict | None:
    try:
        return ideas.topic_entry(vault, module, topic)
    except Exception:
        return None


def _fresh_check(vault: Path, module: str, topic: str, avoid_stem: str = "", idea_id: str = "", skip=None) -> dict | None:
    """A question on the topic (or one idea), bank first, never the exact one asked before."""
    items = bank.load(vault, module)
    entry = _entry_for(vault, module, topic)
    pool: list[dict] = []
    if entry:
        chosen = [i for i in entry["ideas"] if not idea_id or i["id"] == idea_id] or entry["ideas"]
        for idea in chosen:
            pool += cards.checks_for(vault, module, entry, idea, items)
    if not idea_id:   # bank questions on the topic that matched no idea still count for a topic retest
        have = {c.get("qid") for c in pool}
        pool = [cards.mcq_card(i, {"id": "", "topic": topic}) | {"key": i["id"]} for i in items
                if topic in i.get("concepts", []) and i["id"] not in have] + pool
    av = bank.plain(avoid_stem) if avoid_stem else ""
    pool = [c for c in pool if not av or bank.plain((c.get("public") or {}).get("stem") or c.get("prompt", "")) != av]
    if skip:   # Study: nothing already asked in this topic today
        pool = [c for c in pool if not skip(c)]
    if not pool:
        return None
    mcqs = [c for c in pool if c["type"] == "mcq"]
    return RNG.choice(mcqs[:4]) if mcqs else pool[0]


def card_for(vault: Path, it: dict) -> dict | None:
    """The card to show for a queue item, with what answering it must update."""
    m = it["module"]
    if it["kind"] == "card":
        c = it["card"]
        return {"type": "written", "prompt": c["q"], "expected": c.get("a", ""), "key_points": [c.get("a", "")],
                "topic": c.get("concept") or Path(c["path"]).stem, "idea": "", "from": "flashcard",
                "review_kind": "card", "srs_card": {k: c[k] for k in ("id", "q", "a", "path") if k in c}, "item_module": m}
    if it["kind"] == "idea":
        d = it["idea"]
        c = _fresh_check(vault, m, d["topic"], idea_id=d["idea"])
        if not c:
            return None
        return c | {"idea": d["idea"], "topic": d["topic"], "review_kind": "idea", "item_module": m,
                    "idea_meta": {"id": d["idea"], "topic": d["topic"], "module": m, "label": d.get("label", "")}}
    if it["kind"] == "mistake":
        x = it["mistake"]
        c = _fresh_check(vault, m, x["concept"], avoid_stem=x.get("question", ""))
        if not c:
            return None
        return c | {"topic": x["concept"], "review_kind": "mistake", "retest_of": x["id"], "item_module": m,
                    "why": x.get("summary", "")}
    if it["kind"] == "relearn":
        d = it["relearn"]
        c = _fresh_check(vault, m, d["topic"], idea_id=d["idea"])
        return (c | {"idea": d["idea"], "topic": d["topic"], "review_kind": "relearn", "item_module": m,
                     "relearn_step": d["step"]}) if c else None
    if it["kind"] == "retest":
        c = _fresh_check(vault, m, it["topic"])
        return (c | {"topic": it["topic"], "review_kind": "retest", "item_module": m}) if c else None
    return None


def next_item(vault: Path, module: str) -> dict | None:
    """The next card dict (hidden fields included), or None when the queue is done."""
    with _lock:
        q = QUEUES.get(module or "*")
        if q is None:
            start(vault, module)
            q = QUEUES[module or "*"]
        while q["i"] < len(q["items"]):
            it = q["items"][q["i"]]
            q["i"] += 1
            c = card_for(vault, it)
            if c:
                c.setdefault("idea", "")
                c["key"] = c.get("key") or c.get("qid") or c.get("prompt", "")[:40]
                return c
        return None


def after(vault: Path, module: str, p: dict, correct: bool, seconds, logged: bool) -> dict:
    """Update the schedule the item came from. Returns what to show (the FSRS grade it got)."""
    grade = idea_srs.grade_for(correct, seconds, p["type"])
    kind = p.get("review_kind")
    out = {"fsrs_grade": grade} if kind in ("card", "idea") else {"retest": kind == "mistake"}
    if kind == "card":
        d = _deck(vault)
        c = p["srs_card"]
        r = d.review(c, grade, f"flow-{p.get('served', 0)}-{c['id']}")
        if grade == "again" and not r.get("duplicate"):
            mistakes.card_miss(vault, c["path"], c["q"], c.get("a", ""))
        out["next_due"] = r.get("next", "")
    elif kind == "relearn":
        from . import loop
        lst = loop.load(vault)
        res = loop.relearn_result(lst, p["idea"], correct, loop.today())
        loop.save(vault, lst)
        if res == "handed":
            _ideas(vault).review({"id": p["idea"], "topic": p["topic"], "module": p.get("item_module", module), "label": ""},
                                 "good", f"relearn-done-{p['idea']}-{loop.today()}", logged=True)
        if not correct:   # a missed relearn sets the idea's flashcards due
            try:
                from . import practice
                practice._flashcards_due(vault, p.get("item_module", module), p["topic"])
            except Exception:
                pass
        out["relearn"] = res
    elif kind == "idea":
        r = _ideas(vault).review(p["idea_meta"], grade, f"flow-{p.get('served', 0)}-{p['idea_meta']['id']}", logged=logged)
        out["next_due"] = r.get("due", "")[:10]
        if p.get("engine") != "study":   # Study's own reviews update the stages in study._apply
            from . import study
            study.note_review(vault, p["idea_meta"]["id"], correct)
    with _lock:
        q = QUEUES.get(module or "*")
        if q:
            q["done"] += 1
            q["right"] += 1 if correct else 0
    return out


def sync_cleared(vault: Path, learn_state: dict, module: str = ""):
    """Every idea Learn has cleared (or tested out of) enters the idea schedule once, as a Good review."""
    sched = _ideas(vault)
    for m, ms in learn_state.get("modules", {}).items():
        if module and m != module:
            continue
        for topic, ts in ms.get("topics", {}).items():
            for iid, st in ts.get("ideas", {}).items():
                if st.get("cleared") and not sched.has(iid):
                    sched.review({"id": iid, "topic": topic, "module": m, "label": ""}, "good", f"cleared-{iid}", logged=True)

