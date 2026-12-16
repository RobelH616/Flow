"""Learn mode: walk every idea of a topic in order, teach -> check, with mastery gating.

Per topic (Progress/flow/learn.json):
  - start: an optional 3-question test-out (asked cold). All right = every idea cleared, straight to the boss round.
  - each idea: a teach card, then a check card. Right moves on; wrong names the misconception, re-teaches it from
    another angle (<= 3 lines) and brings back a DIFFERENT question on that idea 3-5 cards later.
  - an idea is cleared after 2 right in a row, or 1 when right first time and fast. Adaptive: when recent accuracy is
    under 75% it always takes 2; over 85%, a first-time right clears even if slow (target 75-85% success).
  - a topic is cleared when every idea is cleared AND a mixed boss round (3-5 questions, one idea each, interleaved,
    asked cold) scores >= 80%. Boss answers are drill-weight evidence, so they can open learner/path.py's gate.
Written answers are graded in the background (grade.py, ~5-20 s); the next card is served at once and the mark
arrives when it's ready, so there's no waiting between cards.
"""
from __future__ import annotations

import datetime as dt
import json
import random
import sys
import threading
import time
import uuid
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from learner import bank  # noqa: E402

from . import answers, cards, cram_flow, cram_learn, grade, ideas, record, review  # noqa: E402

STATE = "Progress/flow/learn.json"
FAST = {"mcq": 25, "written": 60}          # seconds: right AND this quick on the first try clears an idea at once
LOW, HIGH = 0.75, 0.85                       # target success band
BOSS_PASS, BOSS_MIN, BOSS_MAX = 0.8, 3, 5
REASK = (3, 5)                               # a wrong idea comes back this many cards later
TESTOUT_N = 3

_lock = threading.RLock()
PENDING: dict[str, dict] = {}                # card_id -> the served card (with its hidden answer), in memory only
RESULTS: dict[str, dict] = {}                # card_id -> feedback for answers graded in the background
GRADER = None                                # tests swap in a fake grader (callable(card, answer) -> grade dict)
RNG = random.Random()


# ---------------------------------------------------------------- state
def _file(vault: Path) -> Path:
    return vault / STATE


def load(vault: Path) -> dict:
    try:
        return json.loads(_file(vault).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"version": 1, "modules": {}}


def save(vault: Path, st: dict):
    f = _file(vault)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)


def _mod(st: dict, module: str) -> dict:
    return st["modules"].setdefault(module, {"topic": None, "topics": {}, "recent": [], "combo": 0, "best_combo": 0})


def _topic(ms: dict, topic: str) -> dict:
    return ms["topics"].setdefault(topic, {"ideas": {}, "testout": None, "testout_qs": [], "boss": None,
                                           "boss_best": None, "cleared": None, "requeue": []})


def _idea(ts: dict, iid: str) -> dict:
    return ts["ideas"].setdefault(iid, {"taught": False, "streak": 0, "right": 0, "wrong": 0, "cleared": False,
                                        "asked": []})


def _accuracy(ms: dict) -> float | None:
    r = ms["recent"][-8:]
    return sum(r) / len(r) if len(r) >= 4 else None


# ---------------------------------------------------------------- reading
def topics(vault: Path, module: str) -> list[dict]:
    return ideas.module_ideas(vault, module)


def _taught_ideas(entry: dict, ts: dict | None) -> list[dict]:
    """The ideas this topic teaches: all of them, or for a shallow Cram-Learn topic only ts['only']."""
    only = (ts or {}).get("only")
    if (ts or {}).get("depth") == "shallow" and only:
        return [i for i in entry["ideas"] if i["id"] in only]
    return entry["ideas"]


def coverage(entry: dict, ts: dict | None) -> list[dict]:
    out = []
    keep = {i["id"] for i in _taught_ideas(entry, ts)}
    for i in entry["ideas"]:
        s = (ts or {}).get("ideas", {}).get(i["id"], {})
        state = "done" if s.get("cleared") else ("doing" if s.get("taught") or s.get("asked") else
                                                 ("todo" if i["id"] in keep else "skipped"))
        out.append({"id": i["id"], "label": i["label"], "state": state})
    return out


def overview(vault: Path, module: str) -> dict:
    with _lock:
        st = load(vault)
    ms = st["modules"].get(module) or {"topic": None, "topics": {}, "recent": [], "combo": 0, "best_combo": 0}
    tl = topics(vault, module)
    cur = _current(ms, tl)
    rows = []
    for e in tl:
        ts = ms["topics"].get(e["topic"])
        cov = coverage(e, ts)
        rows.append({"topic": e["topic"], "lecture": e["lecture"], "note": e["note"], "ideas": len(cov),
                     "done": sum(1 for c in cov if c["state"] == "done"), "cleared": bool(ts and ts.get("cleared")),
                     "boss_best": ts.get("boss_best") if ts else None})
    entry = next((e for e in tl if e["topic"] == cur), None)
    acc = _accuracy(ms)
    return {"module": module, "topic": cur, "topics": rows, "combo": ms["combo"], "best_combo": ms["best_combo"],
            "accuracy": round(100 * acc) if acc is not None else None,
            "coverage": coverage(entry, ms["topics"].get(cur)) if entry else []}


def _current(ms: dict, tl: list[dict]) -> str | None:
    names = [e["topic"] for e in tl]
    if ms.get("topic") in names and not (ms["topics"].get(ms["topic"]) or {}).get("cleared"):
        return ms["topic"]
    return next((n for n in names if not (ms["topics"].get(n) or {}).get("cleared")), names[0] if names else None)


# ---------------------------------------------------------------- serving cards
def _serve(card: dict, module: str, mode: str, extra: dict | None = None) -> dict:
    cid = uuid.uuid4().hex[:12]
    old = time.time() - 7200   # cards served over 2 h ago and never answered: dropped (they'd only grow)
    for k in [k for k, v in PENDING.items() if v.get("served", time.time()) < old and not v.get("grading")]:
        PENDING.pop(k, None)
        RESULTS.pop(k, None)
    PENDING[cid] = card | {"module": module, "mode": mode, "served": time.time()} | (extra or {})
    return cards.public(card) | {"card_id": cid, "mode": mode} | {k: v for k, v in (extra or {}).items() if k in ("boss_i", "boss_n", "testout_i")}


def _grading(module: str, topic: str) -> set[str]:
    """Ideas with an answer still being graded (don't ask them again until the mark is in)."""
    return {p["idea"] for p in PENDING.values() if p.get("module") == module and p.get("topic") == topic and p.get("grading")}


def _pick_check(vault: Path, module: str, entry: dict, idea: dict, s: dict, items: list[dict], avoid_last: bool,
                ts: dict | None = None) -> dict | None:
    pool = cards.checks_for(vault, module, entry, idea, items)
    if not pool:
        return None
    last = s["asked"][-1] if s["asked"] else None
    # a bank question can match several ideas: one already asked anywhere in this topic comes last
    in_topic = {k for x in (ts or {}).get("ideas", {}).values() for k in x.get("asked", [])}
    fresh = [c for c in pool if c["key"] not in in_topic] or [c for c in pool if c["key"] not in s["asked"]]
    if fresh:
        return fresh[0]
    others = [c for c in pool if c["key"] != last] if avoid_last else pool
    if not others:
        return pool[0]
    # all asked before: the one asked longest ago
    return min(others, key=lambda c: s["asked"].index(c["key"]) if c["key"] in s["asked"] else -1)


def next_card(vault: Path, module: str, topic: str | None = None) -> dict:
    with _lock:
        st = load(vault)
        ms = _mod(st, module)
        tl = topics(vault, module)
        if not tl:
            return {"kind": "empty", "text": f"No topics found for {module}."}
        names = [e["topic"] for e in tl]
        cur = topic if topic in names else _current(ms, tl)   # a topic picked by hand opens even if it's cleared
        ms["topic"] = cur
        idx = next(k for k, e in enumerate(tl) if e["topic"] == cur)
        entry = tl[idx]
        for e in tl[idx: idx + 2]:   # this topic's cards and the next topic's, made ahead in the background
            cards.ensure_pack(vault, module, e)
        items = bank.load(vault, module)
        card = _choose(vault, module, ms, entry, tl, items)
        save(vault, st)
        return card


def _choose(vault: Path, module: str, ms: dict, entry: dict, tl: list[dict], items: list[dict]) -> dict:
    topic = entry["topic"]
    ts = _topic(ms, topic)
    by_id = {i["id"]: i for i in entry["ideas"]}
    head = {"topic": topic, "lecture": entry["lecture"], "note": entry["note"], "coverage": coverage(entry, ts),
            "bank": sum(1 for i in items if topic in i.get("concepts", []))}
    if ts.get("cramlearn"):
        head["cl"] = True
        head["depth"] = ts.get("depth", "full")
    if ts["cleared"]:
        nxt = next((e["topic"] for e in tl if not (ms["topics"].get(e["topic"]) or {}).get("cleared")), None)
        return head | {"kind": "cleared", "next_topic": nxt, "boss_best": ts.get("boss_best")}
    touched = any(s.get("taught") or s.get("asked") for s in ts["ideas"].values())
    if ts.get("cramlearn") and not touched and ts.get("anchor") is None:   # one exam-style question to guess first
        ts["anchor"] = _anchor(vault, module, entry, items) or {}
        if ts["anchor"]:
            return head | {"kind": "anchor", "anchor": {k: v for k, v in ts["anchor"].items() if k not in ("answer", "explain")}}
    if ts.get("cramlearn") and ts.get("anchor") and "guess" not in ts["anchor"] and not touched:
        return head | {"kind": "anchor", "anchor": {k: v for k, v in ts["anchor"].items() if k not in ("answer", "explain")}}
    if ts["testout"] is None and not touched and len(entry["ideas"]) >= 2:
        return head | {"kind": "offer-testout", "n": TESTOUT_N, "ideas": len(entry["ideas"])}
    if ts["testout"] == "taking":
        k = len(ts["testout_qs"])
        if k < len(ts.get("testout_plan", [])):
            idea = by_id.get(ts["testout_plan"][k])
            if idea:
                s = _idea(ts, idea["id"])
                c = _pick_check(vault, module, entry, idea, s, items, False, ts)
                if c:
                    s["asked"].append(c["key"])
                    ts["testout_qs"].append({"idea": idea["id"], "right": None})
                    return head | {"kind": "check"} | _serve(c, module, "testout", {"testout_i": k + 1})
        if any(q["right"] is None for q in ts["testout_qs"]):
            return head | {"kind": "wait", "text": "Marking your test-out answers…"}
        _finish_testout(ts, entry)
        return _choose(vault, module, ms, entry, tl, items)
    if ts.get("boss") and not ts["boss"].get("done"):   # a boss round under way carries on
        return _boss_card(vault, module, ms, ts, entry, tl, items, head)
    _tick(ts)
    busy = _grading(module, topic)
    for r in list(ts["requeue"]):   # wrong ideas coming back with a different question
        if r["after"] <= 0 and r["idea"] in by_id and r["idea"] not in busy:
            s = _idea(ts, r["idea"])
            c = _pick_check(vault, module, entry, by_id[r["idea"]], s, items, True, ts)
            ts["requeue"].remove(r)
            if c:
                s["asked"].append(c["key"])
                return head | {"kind": "check", "reask": True} | _serve(c, module, "learn", {"retest_of": r.get("mistake", "")})
    for idea in _taught_ideas(entry, ts):
        s = _idea(ts, idea["id"])
        if s["cleared"] or idea["id"] in busy:
            continue
        if not s["taught"]:
            t = cards.teach_card(vault, module, entry, idea)
            return head | {"kind": "teach"} | _serve(t, module, "learn")
        c = _pick_check(vault, module, entry, idea, s, items, False, ts)
        if not c:   # nothing to ask about this idea: teaching it is all there is
            s["cleared"] = True
            continue
        s["asked"].append(c["key"])
        return head | {"kind": "check"} | _serve(c, module, "learn")
    if busy or any(r["idea"] in by_id for r in ts["requeue"]):
        if busy:   # everything left is being marked: a quick recall of an idea already cleared, rather than a wait
            for idea in entry["ideas"]:
                s = _idea(ts, idea["id"])
                if s["cleared"] and idea["id"] not in busy and s.get("recalled") != len(s["asked"]):
                    c = _pick_check(vault, module, entry, idea, s, items, True, ts)
                    if c:
                        s["asked"].append(c["key"])
                        s["recalled"] = len(s["asked"])
                        return head | {"kind": "check", "recall": True} | _serve(c, module, "learn")
            for idea in entry["ideas"]:   # or another question on an idea whose mark is still out
                s = _idea(ts, idea["id"])
                if not s["cleared"] and idea["id"] in busy and len(s["asked"]) < 3:
                    pool = [c for c in cards.checks_for(vault, module, entry, idea, items) if c["key"] not in s["asked"]]
                    if pool:
                        s["asked"].append(pool[0]["key"])
                        return head | {"kind": "check"} | _serve(pool[0], module, "learn")
            return head | {"kind": "wait", "text": "Marking your last answer…"}
        for r in ts["requeue"]:   # only re-asks left: bring them forward
            r["after"] = 0
        return _choose(vault, module, ms, entry, tl, items)
    if ts.get("cramlearn") and not ts.get("stitched") and not ts.get("boss"):   # the topic as a whole, before the boss
        c = _stitch_card(vault, module, entry, ts)
        if c:
            ts["stitched"] = "asked"
            return head | {"kind": "check", "stitch": True} | _serve(c, module, "learn")
        ts["stitched"] = "none"
    return _boss_card(vault, module, ms, ts, entry, tl, items, head)


def _anchor(vault: Path, module: str, entry: dict, items: list[dict]) -> dict | None:
    """The pack's predict question for the topic's first taught idea, else a non-lecturer bank question on the topic
    (unseen lecturer questions are kept for drill and mocks, as bank.pick reserves them)."""
    p = cards.load_pack(vault, module, entry["topic"], entry["hash"]) or {}
    for idea in entry["ideas"]:
        c = (p.get("ideas") or {}).get(idea["id"]) or {}
        if c.get("verified") and c.get("predict"):
            return {"type": "written", "question": c["predict"]["question"], "answer": c["predict"].get("answer", ""),
                    "tag": c.get("tag", "")}
    pool = [i for i in items if entry["topic"] in i.get("concepts", []) and i.get("origin") != "lecturer"]
    if pool:
        it = pool[0]
        pub = bank.public(it)
        return {"type": "mcq", "question": pub["stem"], "options": pub["options"], "qid": it["id"],
                "answer": f"{it['answer']}: {it['options'].get(it['answer'], '')}", "explain": it.get("explain", "")}
    return None


def anchor_guess(vault: Path, module: str, topic: str, guess: str) -> dict:
    """The guess before a topic (not marked, not evidence), then the topic's first card."""
    with _lock:
        st = load(vault)
        ts = _topic(_mod(st, module), topic)
        if ts.get("anchor") is not None:
            ts["anchor"]["guess"] = (guess or "")[:500]
        save(vault, st)
    return next_card(vault, module, topic)


def _stitch_card(vault: Path, module: str, entry: dict, ts: dict) -> dict | None:
    """'In 3-5 lines, explain <topic> as a whole', marked against the verified pack's points + the note's bullets."""
    p = cards.load_pack(vault, module, entry["topic"], entry["hash"]) or {}
    points = []
    for idea in _taught_ideas(entry, ts):
        c = (p.get("ideas") or {}).get(idea["id"]) or {}
        points.append((c.get("teach") or [idea["label"]])[0] if c.get("verified") else idea["label"])
    points = [x for x in points if x][:8]
    if len(points) < 2:
        return None
    return {"type": "written", "prompt": f"In 3–5 lines, explain {entry['topic']} as a whole: the key ideas and how they fit together.",
            "expected": "\n".join(f"- {x}" for x in points), "key_points": points, "from": "stitch", "stitch": True,
            "idea": "__stitch__", "topic": entry["topic"], "key": f"stitch:{entry['topic']}"}


def _tick(ts: dict):
    for r in ts["requeue"]:
        r["after"] -= 1


# ---------------------------------------------------------------- test-out
def testout(vault: Path, module: str, topic: str, take: bool) -> dict:
    with _lock:
        st = load(vault)
        ms = _mod(st, module)
        entry = ideas.topic_entry(vault, module, topic)
        if not entry:
            return {"error": "no such topic"}
        ts = _topic(ms, topic)
        if take:
            items = bank.load(vault, module)
            # hardest available check on 3 different ideas, spread over the topic
            scored = []
            for k, idea in enumerate(entry["ideas"]):
                pool = cards.checks_for(vault, module, entry, idea, items)
                if pool:
                    best = max(pool, key=lambda c: (c["type"] == "mcq", c.get("difficulty", 2)))
                    scored.append((best.get("difficulty", 2), k, idea["id"]))
            pick = sorted(scored, key=lambda x: (-x[0], x[1]))[:TESTOUT_N]
            ts["testout_plan"] = [iid for _, _, iid in sorted(pick, key=lambda x: x[1])]
            ts["testout"] = "taking" if ts["testout_plan"] else "skipped"
            ts["testout_qs"] = []
        else:
            ts["testout"] = "skipped"
        ms["topic"] = topic
        save(vault, st)
    return next_card(vault, module)


def _finish_testout(ts: dict, entry: dict):
    qs = ts["testout_qs"]
    if qs and all(q["right"] for q in qs) and len(qs) >= min(TESTOUT_N, len(entry["ideas"])):
        ts["testout"] = "passed"
        for i in entry["ideas"]:
            s = _idea(ts, i["id"])
            s["cleared"] = s["taught"] = True
    else:
        ts["testout"] = "failed"


# ---------------------------------------------------------------- boss round
def _boss_card(vault, module, ms, ts, entry, tl, items, head) -> dict:
    b = ts["boss"]
    if not b or (b.get("done") and b.get("score", 0) < BOSS_PASS):
        taught_ideas = _taught_ideas(entry, ts)
        n = max(BOSS_MIN, min(BOSS_MAX, len(taught_ideas)))
        order = taught_ideas[:]
        RNG.shuffle(order)   # interleaved: not in teaching order
        plan = []
        for idea in order:
            s = _idea(ts, idea["id"])
            mcqs = [c for c in cards.checks_for(vault, module, entry, idea, items) if c["type"] == "mcq"]
            c = next((m for m in mcqs if m["key"] not in s["asked"]), None) or _pick_check(vault, module, entry, idea, s, items, True, ts)
            if c:
                plan.append({"idea": idea["id"], "card": c})
            if len(plan) >= n:
                break
        if not plan:   # nothing to ask at all: the topic is cleared on teaching alone
            ts["cleared"] = f"{dt.date.today()}"
            return _choose(vault, module, ms, entry, tl, items)
        b = ts["boss"] = {"plan": plan, "i": 0, "marks": [], "done": False}
    if b["i"] < len(b["plan"]):
        p = b["plan"][b["i"]]
        b["i"] += 1
        s = _idea(ts, p["idea"])
        s["asked"].append(p["card"]["key"])
        return head | {"kind": "check", "boss": True} | _serve(p["card"], module, "boss", {"boss_i": b["i"], "boss_n": len(b["plan"])})
    if len(b["marks"]) < len(b["plan"]):
        return head | {"kind": "wait", "text": "Marking your boss round…"}
    score = sum(b["marks"]) / len(b["marks"])
    b["done"], b["score"] = True, score
    ts["boss_best"] = max(ts.get("boss_best") or 0, round(100 * score))
    if score >= BOSS_PASS:
        ts["cleared"] = f"{dt.date.today()}"
        nxt = next((e["topic"] for e in tl if not (ms["topics"].get(e["topic"]) or {}).get("cleared")), None)
        out = head | {"kind": "cleared", "fresh": True, "score": round(100 * score), "next_topic": nxt,
                      "coverage": coverage(entry, ts)}
        if ts.get("cramlearn"):
            out |= _cl_cleared(vault, module, entry["topic"], ts)
        return out
    # missed ideas go back to learning; the boss round is set again once they're cleared
    missed = {p["idea"] for p, ok in zip(b["plan"], b["marks"]) if not ok}
    for iid in missed:
        s = _idea(ts, iid)
        s["cleared"], s["streak"] = False, 0
    ts["boss"] = None
    return head | {"kind": "boss-failed", "score": round(100 * score), "missed": len(missed), "coverage": coverage(entry, ts)}


# ---------------------------------------------------------------- answering
def taught(vault: Path, module: str, card_id: str) -> dict:
    """The student read a teach card (Continue)."""
    with _lock:
        p = PENDING.pop(card_id, None)
        if p and p["type"] == "teach":
            st = load(vault)
            s = _idea(_topic(_mod(st, module), p["topic"]), p["idea"])
            s["taught"] = True
            save(vault, st)
    return next_card(vault, module)


def answer(vault: Path, module: str, card_id: str, given: str, seconds: float | None = None, confidence: str = "",
           asked: bool = False, wait: bool = True) -> dict:
    """Mark (MCQ now, written in the background), record, update the gating, and return the next card with it."""
    with _lock:
        p = PENDING.get(card_id)
        if not p or p.get("grading") or p.get("answered"):
            nxt = review_next(vault, (p or {}).get("queue", module)) if module == "*" or (p or {}).get("mode") == "review" else next_card(vault, module)
            return {"error": "That card has expired: here's the current one.", "next": nxt}
        p["answered"] = True
    given = _save_drawing(vault, card_id, given)
    if p.get("engine") == "study":
        from . import study
        return study.answer(vault, card_id, p, given, seconds, confidence, asked, wait)
    if p["mode"] == "cram":
        return _cram_answer(vault, module, card_id, p, given, seconds, confidence, asked)
    if p["mode"] == "review":
        return _review_answer(vault, module, card_id, p, given, seconds, confidence, asked)
    if p["type"] == "mcq":
        r = record.mcq(vault, module, p["qid"], given, p["mode"], asked, confidence, seconds, p.get("retest_of", ""))
        fb = _apply(vault, module, p, r["correct"], seconds, asked,
                    {"correct": r["correct"], "answer": r["answer"], "explain": r["explain"], "diagnosis": r.get("diagnosis", ""),
                     "source": r.get("source", {}), "relapse": r.get("relapse", False), "mistake": r.get("mistake", "")})
        PENDING.pop(card_id, None)
        return {"feedback": fb, "next": next_card(vault, module)}
    if p["type"] != "mcq":
        with _lock:
            p["grading"] = True
        now = GRADER is not None or _instant(p, given)   # tests, or marked by computer: wait for the mark
        t = threading.Thread(target=_grade_bg, args=(vault, module, card_id, p, given, seconds, confidence, asked), daemon=True)
        t.start()
        if now:
            t.join()
            return {"feedback": RESULTS.get(card_id), "next": next_card(vault, module)}
        return {"feedback": {"status": "marking", "card_id": card_id}, "next": next_card(vault, module)}
    return {"error": f"Can't answer a {p['type']} card.", "next": next_card(vault, module)}


FAILED: dict = {}          # card_id -> what's needed to record it once it IS marked (by you: study.self_mark)
GRADER_PAUSED = {"until": 0.0}   # the grader hit a usage limit: the page says "AI marking paused (usage)"


def grader_paused() -> bool:
    return time.time() < GRADER_PAUSED["until"]


def _instant(p: dict, given) -> bool:
    """Typed answers a computer can mark (cloze, SQL, maths, ...) are marked now, not in the background.
    Code and terminal answers run in the sandbox (a second or two), so they go to the tray like written ones."""
    if p.get("type") in answers.SLOW:
        return False
    g = answers.grade(p, given)
    if g:
        p["_pre"] = g
    return bool(g)


def _mark(p: dict, given, fast: bool = False) -> dict:
    if isinstance(given, dict) and given.get("drawing"):
        return (GRADER(p, "(drawing)") if GRADER else grade.grade_drawing(p, given["drawing"]))
    return p.pop("_pre", None) or answers.grade(p, given) or (GRADER or (grade.grade_fast if fast else grade.grade_written))(p, given)


def _save_drawing(vault: Path, card_id: str, given):
    """A whiteboard answer arrives as a PNG data URL: keep it in .hub/flow/boards/ (not a note) and pass its path."""
    if not (isinstance(given, dict) and str(given.get("drawing", "")).startswith("data:image/png;base64,")):
        return given
    import base64
    f = vault / ".hub" / "flow" / "boards" / f"{dt.date.today()}-{card_id}.png"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(base64.b64decode(given["drawing"].split(",", 1)[1])[:8_000_000])
    return {"drawing": str(f)}


def _grade_bg(vault, module, card_id, p, given, seconds, confidence, asked):
    t0 = time.time()
    try:
        g = _mark(p, given)
    except Exception as e:
        with _lock:
            p.pop("grading", None)
            p.pop("answered", None)
            RESULTS[card_id] = {"status": "error", "error": f"Couldn't mark it just now ({str(e)[:120]}).",
                                "expected": p["expected"]}
            p["grading_failed"] = True
            PENDING.pop(card_id, None)
            _unblock(vault, module, p)
        return
    rec = record.written(vault, module, p, given, g, p["mode"], asked, confidence, seconds, p.get("retest_of", ""))
    correct = g["score"] == g["of"]
    fb = {"status": "done", "correct": correct, "score": g["score"], "of": g["of"], "expected": p["expected"],
          "feedback": g["feedback"], "missing": g["missing"], "evidence": g["evidence"],
          "diagnosis": g.get("misconception", ""), "abstain": g.get("abstain", False),
          "mistake": (rec["mistake"] or {}).get("id", ""), "relapse": (rec["mistake"] or {}).get("relapse", False),
          "marked_in": round(time.time() - t0, 1), "votes": g.get("votes", 0)}
    fb = _apply(vault, module, p, correct, seconds, asked, fb)
    with _lock:
        RESULTS[card_id] = fb
        PENDING.pop(card_id, None)


def _unblock(vault, module, p):
    """A grading failure: the answer is not counted either way, and the idea is asked again later."""
    st = load(vault)
    ts = _topic(_mod(st, module), p["topic"])
    if p["mode"] == "testout":
        for q in ts["testout_qs"]:
            if q["idea"] == p["idea"] and q["right"] is None:
                q["right"] = False
    elif p["mode"] == "boss" and ts.get("boss"):
        ts["boss"]["marks"].append(False)
    save(vault, st)


def _apply(vault: Path, module: str, p: dict, correct: bool, seconds, asked: bool, fb: dict) -> dict:
    """Update the idea, combo, accuracy and gating after a mark; add the re-teach to the feedback when wrong."""
    with _lock:
        st = load(vault)
        ms = _mod(st, module)
        ts = _topic(ms, p["topic"])
        if p.get("stitch"):
            ts["stitched"] = "right" if correct else "wrong"
            ms["recent"] = (ms["recent"] + [1 if correct else 0])[-20:]
            save(vault, st)
            return fb | {"combo": ms["combo"], "idea_cleared": False}
        s = _idea(ts, p["idea"])
        first = s["right"] + s["wrong"] == 0
        ms["recent"] = (ms["recent"] + [1 if correct else 0])[-20:]
        ms["combo"] = ms["combo"] + 1 if correct else 0
        ms["best_combo"] = max(ms["best_combo"], ms["combo"])
        acc = _accuracy(ms)
        if p["mode"] == "testout":
            for q in ts["testout_qs"]:
                if q["idea"] == p["idea"] and q["right"] is None:
                    q["right"] = correct
                    break
        if p["mode"] == "boss" and ts.get("boss"):
            ts["boss"]["marks"].append(bool(correct))
        if p["mode"] == "boss":   # the boss round decides at its end; mid-round marks don't re-open ideas
            s["right" if correct else "wrong"] += 1
        elif correct:
            s["right"] += 1
            s["streak"] += 1
            s["taught"] = True
            fast = seconds is not None and seconds <= FAST.get(p["type"], 45)
            quick_ok = (acc is None or acc >= LOW) and (fast or (acc is not None and acc > HIGH))
            if s["streak"] >= 2 or (first and quick_ok and not asked):
                s["cleared"] = True
        else:
            s["wrong"] += 1
            s["streak"] = 0
            s["cleared"] = False
            if p["mode"] == "learn":
                ts["requeue"].append({"idea": p["idea"], "after": RNG.randint(*REASK), "mistake": fb.get("mistake", "")})
        save(vault, st)
        fb = fb | {"combo": ms["combo"], "idea_cleared": s["cleared"]}
        try:
            review.sync_cleared(vault, st, module)
        except Exception as e:   # the schedule must never break Learn
            print("flow: idea schedule:", e)
    if not correct:
        entry = ideas.topic_entry(vault, module, p["topic"])
        idea = next((i for i in (entry or {}).get("ideas", []) if i["id"] == p["idea"]), None)
        if entry and idea:
            lines, tag = cards.reteach_lines(vault, module, entry, idea)
            fb |= {"reteach": lines, "reteach_tag": tag}
    return fb


def result(card_id: str) -> dict:
    with _lock:
        if card_id in RESULTS:
            return RESULTS[card_id]
        if card_id in PENDING and PENDING[card_id].get("grading"):
            return {"status": "marking"}
    return {"status": "unknown"}


def predict_answer(vault: Path, module: str, card_id: str) -> str:
    p = PENDING.get(card_id)
    if not p or p.get("type") != "teach":
        return ""
    entry = ideas.topic_entry(vault, module, p["topic"])
    return cards.predict_answer(vault, module, entry, p["idea"]) if entry else ""


# ---------------------------------------------------------------- Review mode
def review_start(vault: Path, module: str = "*") -> dict:
    return review.start(vault, module or "*")


_LAST_REVIEW: dict = {}


def review_next(vault: Path, module: str = "*") -> dict:
    module = module or "*"
    c = review.next_item(vault, module)
    for _ in range(3):   # never the same question twice in a row
        k = c and (c.get("qid") or c.get("question") or c.get("idea"))
        if not k or k != _LAST_REVIEW.get(module):
            break
        try:
            with (vault / ".hub" / "flow" / "repeat.log").open("a", encoding="utf-8") as fh:
                fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} WARNING review served the same question twice, moved on: {str(k)[:120]}\n")
        except OSError:
            pass
        c = review.next_item(vault, module)
    _LAST_REVIEW[module] = c and (c.get("qid") or c.get("question") or c.get("idea"))
    if c is None:
        return {"kind": "review-done", "summary": review.summary(module)}
    c = c | {"kind": "check"}
    return _serve(c, c["item_module"], "review", {"queue": module}) | {"summary": review.summary(module)}


def _review_answer(vault, module, card_id, p, given, seconds, confidence, asked):
    queue = p.get("queue", "*")
    m = p["item_module"]
    rk = p.get("review_kind")
    if p["type"] == "mcq":
        r = record.mcq(vault, m, p["qid"], given, "review", asked, confidence, seconds, p.get("retest_of", ""))
        fb = {"correct": r["correct"], "answer": r["answer"], "explain": r["explain"], "diagnosis": r.get("diagnosis", ""),
              "source": r.get("source", {}), "relapse": r.get("relapse", False), "mistake": r.get("mistake", "")}
        fb |= review.after(vault, queue, p, r["correct"], seconds, logged=True)
        PENDING.pop(card_id, None)
        return {"feedback": fb, "next": review_next(vault, queue)}

    def work():
        t0 = time.time()
        try:
            g = _mark(p, given)
        except Exception as e:
            with _lock:
                RESULTS[card_id] = {"status": "error", "error": f"Couldn't mark it just now ({str(e)[:120]}).",
                                    "expected": p["expected"]}
                PENDING.pop(card_id, None)
            return
        correct = g["score"] == g["of"]
        rec = {"mistake": None}
        if rk != "card":   # flashcards: Deck.review + card_miss in review.after, as on the Cards page
            rec = record.written(vault, m, p, given, g, "review", asked, confidence, seconds, p.get("retest_of", ""),
                                 log_row=rk != "idea")
        fb = {"status": "done", "correct": correct, "score": g["score"], "of": g["of"], "expected": p["expected"],
              "feedback": g["feedback"], "missing": g["missing"], "diagnosis": g.get("misconception", ""),
              "mistake": (rec["mistake"] or {}).get("id", ""), "marked_in": round(time.time() - t0, 1)}
        fb |= review.after(vault, queue, p, correct, seconds, logged=rk != "idea")
        with _lock:
            RESULTS[card_id] = fb
            PENDING.pop(card_id, None)

    with _lock:
        p["grading"] = True
    now = GRADER is not None or _instant(p, given)
    t = threading.Thread(target=work, daemon=True)
    t.start()
    if now:
        t.join()
        return {"feedback": RESULTS.get(card_id), "next": review_next(vault, queue)}
    return {"feedback": {"status": "marking", "card_id": card_id}, "next": review_next(vault, queue)}


# ---------------------------------------------------------------- Cram mode
CRAM: dict[str, dict] = {}   # module -> {"plan", "step", "q", "right", "done", "reteach": [...]}


def cram_start(vault: Path, module: str, minutes: int, bedtime: str = "") -> dict:
    plan = cram_flow.build(vault, module, minutes, bedtime)
    with _lock:
        CRAM[module] = {"plan": plan, "step": 0, "q": 0, "right": 0, "done": 0, "reteach": [], "t0": time.time()}
    return plan


def _cram_head(c: dict, step: dict | None) -> dict:
    p = c["plan"]
    left = max(0, p["budget"] - round((time.time() - c["t0"]) / 60))
    return {"cram": {"step": c["step"] + 1, "steps": len(p["steps"]), "done": c["done"], "right": c["right"],
                     "minutes_left": left, "pace": p["pace"], "exam": p["exam"],
                     "why": ({"topic": step.get("topic", ""), "at_exam": step.get("at_exam"), "weight": step.get("weight")}
                             if step else {})}}


def cram_next(vault: Path, module: str) -> dict:
    with _lock:
        c = CRAM.get(module)
    if not c:
        return {"kind": "cram-setup", "mode": "cram"}
    if c["reteach"]:   # a wrong answer: the re-teach card comes straight after it
        r = c["reteach"].pop(0)
        return {"kind": "cram-reteach", "mode": "cram", "topic": r["topic"], "lines": r["lines"], "tag": r["tag"]} | _cram_head(c, None)
    head = c["plan"]
    elapsed = (time.time() - c["t0"]) / 60
    if elapsed >= head["budget"] and head["budget"]:
        return _cram_done(vault, module, c, "time")
    items = {i["id"]: i for i in bank.load(vault, module)}
    while c["step"] < len(head["steps"]):
        step = head["steps"][c["step"]]
        if step.get("learn") and not step.get("taught"):
            step["taught"] = True
            entry = ideas.topic_entry(vault, module, step["topic"])
            if entry and entry["ideas"]:
                lines = [i["label"] for i in entry["ideas"]][:8]
                return {"kind": "cram-learn", "mode": "cram", "topic": step["topic"], "note": entry["note"],
                        "lines": lines} | _cram_head(c, step)
        qids = step.get("qids", [])
        if not qids and step["kind"] == "block" and "written" not in step:   # no bank questions: checks from the note
            entry = ideas.topic_entry(vault, module, step["topic"])
            step["written"] = []
            for idea in (entry or {}).get("ideas", [])[:6]:
                cs = [x for x in cards.checks_for(vault, module, entry, idea, []) if x["type"] == "written"]
                if cs:
                    step["written"].append(cs[0] | {"kind": "check"})
            step["written"] = step["written"][:2]
        if not qids and c["q"] < len(step.get("written", [])):
            card = step["written"][c["q"]]
            c["q"] += 1
            return _serve(card, module, "cram", {"cram_label": "Check"}) | {"cram_label": "Check"} | _cram_head(c, step)
        if c["q"] < len(qids):
            it = items.get(qids[c["q"]])
            c["q"] += 1
            if not it:
                continue
            card = cards.mcq_card(it, {"id": "", "topic": step.get("topic") or (it.get("concepts") or [""])[0]}) | {
                "kind": "check", "idea": "", "key": it["id"]}
            label = "Diagnostic" if step["kind"] == "diagnostic" else "Timed"
            return _serve(card, module, "cram", {"cram_label": label}) | {"cram_label": label} | _cram_head(c, step)
        c["step"] += 1
        c["q"] = 0
    return _cram_done(vault, module, c, "plan")


def _cram_done(vault, module, c, why):
    out = {"kind": "cram-done", "mode": "cram", "why": why, "right": c["right"], "done": c["done"],
           "where": cram_flow.where_to_look(vault, module) if mock_open_book(vault, module) else []}
    with _lock:
        CRAM.pop(module, None)
    return out


def mock_open_book(vault: Path, module: str) -> bool:
    return "open" in cram_flow.mock_design.blueprint(vault, module).get("book", "").lower()


def _cram_answer(vault, module, card_id, p, given, seconds, confidence, asked):
    if p["type"] != "mcq":
        return _cram_written(vault, module, card_id, p, given, seconds, confidence, asked)
    r = record.mcq(vault, module, p["qid"], given, "cram", asked, confidence, seconds)
    pace_s = (CRAM.get(module) or {}).get("plan", {}).get("pace")
    fb = {"correct": r["correct"], "answer": r["answer"], "explain": r["explain"], "diagnosis": r.get("diagnosis", ""),
          "source": r.get("source", {}), "mistake": r.get("mistake", ""),
          "over_pace": bool(pace_s and seconds and seconds > pace_s), "pace": pace_s}
    with _lock:
        c = CRAM.get(module)
        if c:
            c["done"] += 1
            c["right"] += 1 if r["correct"] else 0
    if c and not r["correct"]:
        entry = ideas.topic_entry(vault, module, p["topic"])
        if entry and entry["ideas"]:
            idea = max(entry["ideas"], key=lambda i: cards._overlap(i, (p.get("public") or {}).get("stem", "")))
            lines, tag = cards.reteach_lines(vault, module, entry, idea)
            c["reteach"].append({"topic": p["topic"], "lines": lines, "tag": tag})
    PENDING.pop(card_id, None)
    return {"feedback": fb, "next": cram_next(vault, module)}


def _cram_written(vault, module, card_id, p, given, seconds, confidence, asked):
    """A written check in Cram: marked in the background like Learn, logged as flow-cram; a miss queues a re-teach."""
    def work():
        try:
            g = _mark(p, given)
        except Exception as e:
            with _lock:
                RESULTS[card_id] = {"status": "error", "error": f"Couldn't mark it just now ({str(e)[:120]}).", "expected": p["expected"]}
                PENDING.pop(card_id, None)
            return
        rec = record.written(vault, module, p, given, g, "cram", asked, confidence, seconds)
        correct = g["score"] == g["of"]
        with _lock:
            c = CRAM.get(module)
            if c:
                c["done"] += 1
                c["right"] += 1 if correct else 0
            if c and not correct:
                entry = ideas.topic_entry(vault, module, p["topic"])
                idea = next((i for i in (entry or {}).get("ideas", []) if i["id"] == p.get("idea")), None)
                if entry and idea:
                    lines, tag = cards.reteach_lines(vault, module, entry, idea)
                    c["reteach"].append({"topic": p["topic"], "lines": lines, "tag": tag})
            RESULTS[card_id] = {"status": "done", "correct": correct, "score": g["score"], "of": g["of"],
                                "expected": p["expected"], "feedback": g["feedback"], "missing": g["missing"],
                                "diagnosis": g.get("misconception", ""), "mistake": (rec["mistake"] or {}).get("id", "")}
            PENDING.pop(card_id, None)

    with _lock:
        p["grading"] = True
    now = GRADER is not None or _instant(p, given)
    t = threading.Thread(target=work, daemon=True)
    t.start()
    if now:
        t.join()
        return {"feedback": RESULTS.get(card_id), "next": cram_next(vault, module)}
    return {"feedback": {"status": "marking", "card_id": card_id}, "next": cram_next(vault, module)}


def sql_preview(card_id: str, query: str) -> dict:
    """Run the student's query on the card's own tables (a try-out before answering; nothing is recorded)."""
    p = PENDING.get(card_id)
    if not p or p.get("type") != "sql":
        return {"ok": False, "error": "That card has expired."}
    return answers.run_sql(p["schema"], query, limit=20)


# ---------------------------------------------------------------- Cram-Learn: Learn's loop driven by the exam plan
CL: dict = {}   # the running Cram-Learn session: {t0, budget, modules}


def _cl_cleared(vault: Path, module: str, topic: str, ts: dict) -> dict:
    """A planned topic cleared: expected marks gained, exam-ready %, my pace for the estimates; replan behind it."""
    plan = (cram_learn.load(vault).get("plan") or {})
    row = next((r for r in plan.get("queue", []) if r["module"] == module and r["topic"] == topic), None)
    out: dict = {"cl_next": True}
    if ts.get("anchor"):
        out["anchor"] = ts["anchor"]
    if row:
        import mock_design
        q = int(mock_design.blueprint(vault, module).get("questions") or 25)
        factor = cram_learn.SHALLOW_VALUE if row["depth"] == "shallow" else 1.0
        gain_w = max(0.0, cram_learn.TARGET * factor - row["at_exam"]) * row["weight"]
        ex = next((e for e in plan.get("exams", []) if e["module"] == module), {})
        out |= {"marks_gained": round(gain_w * q, 2), "exam_ready": min(100, round(ex.get("ready", 0) + 100 * gain_w)),
                "exam_module": module}
        if ts.get("cl_started"):
            cram_learn.record_pace(vault, module, topic, row["full_minutes"] if factor == 1 else row["minutes"],
                                   (time.time() - ts["cl_started"]) / 60)

    def replan():
        try:
            cram_learn.build(vault, modules=CL.get("modules"))
        except Exception as e:   # the plan must never break Learn
            print("flow: cram-learn replan:", e)
    if not GRADER:
        threading.Thread(target=replan, daemon=True).start()
    return out


def _cl_open(vault: Path, row: dict):
    """Mark a planned topic as Cram-Learn (its depth and ideas) the first time it's opened."""
    with _lock:
        st = load(vault)
        ts = _topic(_mod(st, row["module"]), row["topic"])
        if not ts.get("cramlearn"):
            touched = any(x.get("taught") or x.get("asked") for x in ts["ideas"].values())
            ts["cramlearn"] = True
            ts["depth"] = row["depth"] if not touched else "full"
            if ts["depth"] == "shallow" and row.get("only"):
                ts["only"] = row["only"]
            ts["cl_started"] = time.time()
        _mod(st, row["module"])["topic"] = row["topic"]
        save(vault, st)


def cramlearn_status(vault: Path, modules: list[str] | None = None, rebuild: bool = False) -> dict:
    plan = cram_learn.current(vault, modules=modules, rebuild=rebuild)
    st = load(vault)
    row = cram_learn.next_topic(plan, st, modules)
    return {"plan": {k: plan.get(k) for k in ("day", "built", "exams", "today", "summary", "warnings")},
            "next": row and {k: row[k] for k in ("module", "topic", "depth", "minutes", "why")},
            "lessons": cram_learn.lessons_ready(vault, plan), "needs_questions": cram_learn.unverified_topics(vault, plan),
            "learning": any(e["learning"] for e in plan.get("exams", []))}


def cramlearn_start(vault: Path, modules: list[str] | None, minutes: int, bedtime: str = "") -> dict:
    """Replan from the real state (every start), queue the lessons, and open the plan's first topic."""
    plan = cram_learn.build(vault, modules=modules)
    cram_learn.prefetch(vault, plan)
    with _lock:
        CL.clear()
        CL.update({"t0": time.time(), "budget": cram_flow.minutes_left(minutes, bedtime), "modules": modules,
                   "bedtime": bedtime})
    return cramlearn_next(vault)


def cramlearn_next(vault: Path) -> dict:
    with _lock:
        c = dict(CL)
    if not c:
        return {"kind": "cram-setup", "mode": "cram"}
    if c["budget"] and (time.time() - c["t0"]) / 60 >= c["budget"]:
        return {"kind": "cl-done", "mode": "cram", "why": "time"}
    if not c["budget"]:
        return {"kind": "cl-done", "mode": "cram", "why": "bed"}
    plan = cram_learn.load(vault).get("plan") or cram_learn.build(vault, modules=c.get("modules"))
    row = cram_learn.next_topic(plan, load(vault), c.get("modules"))
    if not row:
        return {"kind": "cl-done", "mode": "cram", "why": "plan"}
    _cl_open(vault, row)
    card = next_card(vault, row["module"], row["topic"])
    return card | {"module": row["module"], "cl": True,
                   "cl_head": {"minutes": row["minutes"], "depth": row["depth"], "why": row["why"],
                               "left": max(0, c["budget"] - round((time.time() - c["t0"]) / 60))}}
