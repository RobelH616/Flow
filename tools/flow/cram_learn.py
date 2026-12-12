"""Cram-Learn: Learn's teaching loop, driven by an exam-deadline plan (most exam marks per minute first).

One planner across every module with an exam coming (cram.json `real_exam`, else `exam`):
  weight     share of the exam per topic: the blueprint's strands (cram_flow.weights) smoothed with the lecturers'
             own questions in the bank (Dirichlet: prior = strand share with the strength of PRIOR_PAPERS papers,
             plus counts of `origin: lecturer` items per topic, kept inside each strand so IFP's 16/9 split holds);
             archetypes seen in 2+ papers (.hub/flow/archetypes/<module>.json, when present) count x1.5.
  minutes    ideas x IDEA_MIN (x1.3 if the bank says it's hard, cleared ideas at half), x my measured pace ratio
             (EWMA over finished topics, per module).
  score      weight x exam questions x (0.85 - predicted at exam) / minutes x 1/days to the exam; a prerequisite
             inherits the best score of what depends on it; topics come out best first, prerequisites before them.
  capacity   75% of the day's hours (hours / hours_by_date), less a warm-up and one buffer block, until each
             module's switch point (no new learning after it); ~2/3 of each day goes to the nearer exam.
  triage     when the topics don't fit: the lowest scores go shallow (only the ideas a bank question tests, counted
             as SHALLOW_VALUE of the weight), then are skipped; any topic worth >= 5% keeps at least a shallow pass.
Pure functions over the vault's records; the plan is stored in Progress/flow/cramlearn.json.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import re
import sys
import threading
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import cram  # noqa: E402
import mock_design  # noqa: E402
from learner import bank, events, model  # noqa: E402

from . import cards, cram_flow, ideas  # noqa: E402

STATE = "Progress/flow/cramlearn.json"
TARGET = cram_flow.TARGET
IDEA_MIN = 2.5            # minutes per idea, first pass (teach + check + the occasional re-teach)
HARD_X = 1.3
PRIOR_PAPERS = 1.5
ARCH_X = 1.5
PLAN_SHARE = 0.75         # plan only this much of the stated hours (planning fallacy)
BLOCK_MIN = 25
BREAK_MIN = 5
WARMUP_MIN = 10
NEAR_SHARE = 2 / 3
SHALLOW_VALUE = 0.45
MUST_WEIGHT = 0.05
EWMA = 0.3
DAY_START = 4             # the srs day starts at 04:00
DEFAULT_SWITCH = {        # last day of new learning per module (student's prompt, 2026-12-11); cram.json overrides
    "Mathematics A": "2026-12-15",
    "Imperative and Functional Programming": "2026-12-16",
}
_lock = threading.RLock()


# ---------------------------------------------------------------- settings and state
def settings(vault: Path) -> dict:
    s = cram.load_settings(vault)
    cl = s.get("cramlearn") or {}
    return {"all": s, "switch": DEFAULT_SWITCH | (cl.get("switch") or {}),
            "plan_share": cl.get("plan_share", PLAN_SHARE), "block_min": cl.get("block_min", BLOCK_MIN),
            "night_before_stop": cl.get("night_before_stop", "21:30")}


def load(vault: Path) -> dict:
    try:
        return json.loads((vault / STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"version": 1, "ratio": {}, "topics": {}, "plan": None}


def save(vault: Path, st: dict):
    f = vault / STATE
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)


def study_day(now: dt.datetime) -> dt.date:
    return (now - dt.timedelta(hours=DAY_START)).date()


def exam_modules(vault: Path, today: dt.date) -> list[dict]:
    """Modules with an exam still to come: [{module, exam, switch}] nearest exam first."""
    s = settings(vault)
    out = []
    for m, ms in s["all"]["modules"].items():
        d = ms.get("real_exam") or ms.get("exam")
        if not d or ms.get("enabled") is False:
            continue
        ex = dt.date.fromisoformat(d)
        if ex < today or ex < dt.date.today():   # an exam already sat (by the calendar, even before 04:00)
            continue
        sw = s["switch"].get(m)
        sw = dt.date.fromisoformat(sw) if sw else ex - dt.timedelta(days=1)
        out.append({"module": m, "exam": ex, "switch": min(sw, ex - dt.timedelta(days=1))})
    return sorted(out, key=lambda x: x["exam"])


def hours_on(vault: Path, day: dt.date) -> float:
    s = settings(vault)["all"]
    if day.isoformat() in (s.get("days_off") or []):
        return 0.0
    return float((s.get("hours_by_date") or {}).get(day.isoformat(), s.get("hours", 9)))


# ---------------------------------------------------------------- weights
def _archetype_boost(vault: Path, module: str) -> dict[str, float]:
    """Topic -> x1.5 when it carries an archetype seen in 2+ lecturer papers (cache written by `archetypes`)."""
    try:
        a = json.loads((vault / ".hub" / "flow" / "archetypes" / f"{cards.slug(module)}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: dict[str, float] = {}
    for arch in a.get("archetypes", []):
        if len(set(arch.get("papers", []))) >= 2:
            for t in arch.get("topics", []):
                out[t] = ARCH_X
    return out


def weights(vault: Path, module: str, entries: list[dict], items: list[dict]) -> dict[str, float]:
    """Exam share per topic (sums to 1 over the module's topics)."""
    bp = mock_design.blueprint(vault, module)
    names = [e["topic"] for e in entries]
    lect = {e["topic"]: e.get("lecture", "") for e in entries}
    strands = bp.get("strands") or [{"questions": bp.get("questions", 1), "lectures": ".*"}]
    total = sum(int(s["questions"]) for s in strands) or 1
    lec_items = [i for i in items if i.get("origin") == "lecturer"]
    papers = len({str(i.get("paper") or i.get("source", {}).get("file", "")) for i in lec_items}) or 1
    boost = _archetype_boost(vault, module)
    out: dict[str, float] = {}
    for s in strands:
        pat = re.compile(str(s.get("lectures", ".*")))
        mine = [n for n in names if pat.search(lect[n] or "")] or (names if s.get("lectures", ".*") == ".*" else [])
        if not mine:
            continue
        q = int(s["questions"])
        counts = {n: sum(1 for i in lec_items if n in i.get("concepts", [])) / papers for n in mine}
        alpha = {n: (PRIOR_PAPERS * q / len(mine) + PRIOR_PAPERS * counts[n] * q / max(1, sum(counts.values()) or 1)
                     if sum(counts.values()) else PRIOR_PAPERS * q / len(mine)) for n in mine}
        alpha = {n: a * boost.get(n, 1.0) for n, a in alpha.items()}
        z = sum(alpha.values()) or 1
        for n in mine:
            out[n] = out.get(n, 0) + (q / total) * alpha[n] / z
    if not out:
        return {n: 1 / max(1, len(names)) for n in names}
    z = sum(out.values())
    return {n: out.get(n, 0) / z for n in names}


# ---------------------------------------------------------------- minutes and depth
def tested_ideas(entry: dict, items: list[dict]) -> list[str]:
    """Ideas a bank question on this topic actually tests (lecturer questions first in the bank's own match)."""
    out = []
    pool = [i for i in items if entry["topic"] in i.get("concepts", [])]
    for idea in entry["ideas"]:
        if any(cards._overlap(idea, " ".join([i["stem"], i.get("explain", ""), *i.get("options", {}).values()])) > 0
               for i in pool):
            out.append(idea["id"])
    return out


def shallow_ideas(entry: dict, items: list[dict]) -> list[str]:
    t = tested_ideas(entry, items)
    if len(t) >= 2:
        return t
    # nothing (or one) tested: the first ideas in teaching order, about 40% of the topic, at least 2
    n = max(2, math.ceil(0.4 * len(entry["ideas"])))
    return list(dict.fromkeys(t + [i["id"] for i in entry["ideas"][:n]]))[:max(n, len(t))]


def minutes_for(entry: dict, items: list[dict], cleared: set[str], ratio: float = 1.0, only: list[str] | None = None) -> float:
    pool = [i for i in items if entry["topic"] in i.get("concepts", [])]
    hard = bool(pool) and sum(i.get("difficulty", 2) for i in pool) / len(pool) >= 2.5
    m = 0.0
    for idea in entry["ideas"]:
        if only is not None and idea["id"] not in only:
            continue
        m += IDEA_MIN * (0.5 if idea["id"] in cleared else 1.0)
    return round(max(2.0, m * (HARD_X if hard else 1.0) * ratio), 1)


# ---------------------------------------------------------------- capacity
def capacity(vault: Path, mods: list[dict], now: dt.datetime) -> dict[str, list[tuple[dt.date, float]]]:
    """Per module: [(day, minutes of new learning)] from today to its switch point, after the planning share,
    the warm-up and one buffer block per day; ~2/3 of a shared day to the nearer exam."""
    s = settings(vault)
    today = study_day(now)
    out: dict[str, list] = {m["module"]: [] for m in mods}
    last = max((m["switch"] for m in mods), default=today)
    d = today
    while d <= last:
        h = hours_on(vault, d)
        mins = h * 60 * s["plan_share"] - WARMUP_MIN - s["block_min"]
        if d == today:   # today: only what's left before bedtime / end of day
            end = s["all"].get("end_of_day", 23.5)
            left = (dt.datetime.combine(d, dt.time()) + dt.timedelta(hours=end) - now).total_seconds() / 60
            if now.hour < DAY_START:
                left = 0
            mins = min(mins, max(0.0, left * s["plan_share"] - s["block_min"]))
        mins = max(0.0, mins)
        live = [m for m in mods if d <= m["switch"]]
        if live:
            if len(live) == 1:
                out[live[0]["module"]].append((d, mins))
            else:
                near = live[0]
                out[near["module"]].append((d, mins * NEAR_SHARE))
                rest = live[1:]
                for m in rest:
                    out[m["module"]].append((d, mins * (1 - NEAR_SHARE) / len(rest)))
        d += dt.timedelta(days=1)
    return out


# ---------------------------------------------------------------- the plan
def _order(scored: list[dict], prereqs: dict[str, list[str]]) -> list[dict]:
    """Best score first, every topic's (planned) prerequisites placed before it."""
    by = {t["topic"]: t for t in scored}
    done, out = set(), []

    def place(n, seen=()):
        if n in done or n not in by or n in seen:
            return
        for p in prereqs.get(n, []):
            place(p, seen + (n,))
        done.add(n)
        out.append(by[n])
    for t in sorted(scored, key=lambda x: -x["score"]):
        place(t["topic"])
    return out


def _sequence_key(seq: list[str] | None, lecture: str) -> int:
    for k, pat in enumerate(seq or []):
        if re.search(pat, lecture or ""):
            return k
    return len(seq or [])


def module_topics(vault: Path, mod: dict, now: dt.datetime, mdl: dict, learn_state: dict, ratio: float,
                  st_topics: dict) -> list[dict]:
    """Every not-yet-learned topic of one module, scored, in plan order."""
    module = mod["module"]
    entries = ideas.module_ideas(vault, module)
    items = bank.load(vault, module)
    w = weights(vault, module, entries, items)
    bp = mock_design.blueprint(vault, module)
    exq = int(bp.get("questions") or 25)
    today = study_day(now)
    days = max(1, (mod["exam"] - today).days)
    ms = (learn_state.get("modules") or {}).get(module) or {}
    rows = []
    for e in entries:
        ts = (ms.get("topics") or {}).get(e["topic"]) or {}
        if ts.get("cleared") or not e["ideas"]:
            continue
        cleared = {i for i, s in (ts.get("ideas") or {}).items() if s.get("cleared")}
        t = mdl["topics"].get(e["topic"]) or {}
        r = cram_flow.at_exam(t, days) if t else 0.0
        if r >= TARGET and t.get("known") is not None:
            continue
        mins = minutes_for(e, items, cleared, ratio)
        score = w[e["topic"]] * exq * max(0.02, TARGET - r) / mins / days
        rows.append({"module": module, "topic": e["topic"], "lecture": e["lecture"], "note": e["note"],
                     "weight": round(w[e["topic"]], 4), "at_exam": round(r, 2), "minutes": mins,
                     "full_minutes": mins, "score": score, "depth": "full", "ideas": len(e["ideas"]),
                     "cleared_ideas": len(cleared), "prereqs": [p for p in e.get("prereqs", [])],
                     "started": bool(ts.get("ideas")), "_entry": e, "_items": items})
    names = {r["topic"] for r in rows}
    for _ in range(3):   # a prerequisite inherits the best score of what depends on it
        best = {r["topic"]: r["score"] for r in rows}
        for r in rows:
            for p in r["prereqs"]:
                if p in names and best[p] < r["score"]:
                    next(x for x in rows if x["topic"] == p)["score"] = r["score"]
    ordered = _order(rows, {r["topic"]: [p for p in r["prereqs"] if p in names] for r in rows})
    seq = cram.load_settings(vault)["modules"].get(module, {}).get("sequence")
    if seq:   # e.g. IFP: all Haskell (^F) first, then all C (^C); stable inside each part
        ordered = sorted(ordered, key=lambda r: _sequence_key(seq, r["lecture"]))
    return ordered


def triage(rows: list[dict], cap: float) -> tuple[list[dict], list[dict]]:
    """Fit the topics into `cap` minutes: lowest scores go shallow, then are skipped (>= 5% stays at least shallow)."""
    def total():
        return sum(r["minutes"] for r in rows if r["depth"] != "skip")
    by_score = sorted(rows, key=lambda r: r["score"])
    for r in by_score:
        if total() <= cap:
            break
        if r["depth"] == "full" and not r["started"]:
            only = shallow_ideas(r["_entry"], r["_items"])
            if len(only) < len(r["_entry"]["ideas"]):
                r["depth"], r["only"] = "shallow", only
                r["minutes"] = round(r["full_minutes"] * len(only) / len(r["_entry"]["ideas"]), 1)
    for r in by_score:
        if total() <= cap:
            break
        if r["weight"] < MUST_WEIGHT and not r["started"]:
            r["depth"] = "skip"
    return [r for r in rows if r["depth"] != "skip"], [r for r in rows if r["depth"] == "skip"]


def _blocks(day_rows: dict, block_min: int) -> list[dict]:
    """One day's topics as 25-minute blocks, switching module every 2-3 blocks (2 near : 1 other)."""
    queues = {m: [dict(r) for r in rs] for m, rs in day_rows.items() if rs}
    mods = list(queues)
    out, k = [], 0
    pattern = [0, 0, 1] if len(mods) > 1 else [0]
    while any(queues.values()):
        m = mods[pattern[k % len(pattern)] % len(mods)]
        if not queues[m]:
            m = next(x for x in mods if queues[x])
        k += 1
        left = block_min
        while left > 0.5 and queues[m]:
            r = queues[m][0]
            take = min(left, r["left"])
            out.append({"module": m, "topic": r["topic"], "depth": r["depth"], "minutes": round(take, 1),
                        "why": r["why"]})
            r["left"] -= take
            left -= take
            if r["left"] <= 0.5:
                queues[m].pop(0)
    # merge consecutive pieces of the same topic
    merged = []
    for b in out:
        if merged and merged[-1]["topic"] == b["topic"] and merged[-1]["module"] == b["module"]:
            merged[-1]["minutes"] = round(merged[-1]["minutes"] + b["minutes"], 1)
        else:
            merged.append(b)
    return merged


def build(vault: Path, now: dt.datetime | None = None, modules: list[str] | None = None,
          learn_state: dict | None = None) -> dict:
    """The whole plan from today to the last switch point, plus today's blocks. Stored in cramlearn.json."""
    from . import session
    now = now or dt.datetime.now()
    today = study_day(now)
    st = load(vault)
    learn_state = learn_state if learn_state is not None else session.load(vault)
    mods = [m for m in exam_modules(vault, today) if not modules or m["module"] in modules]
    ev = events.load(vault)
    mdl = model.build(vault, ev, today)
    caps = capacity(vault, [m for m in mods if today <= m["switch"]], now)
    s = settings(vault)
    per_mod, exams = {}, []
    warnings = []
    spare: dict[str, float] = {}   # minutes a nearer exam didn't need, per day: they go to the next module
    for m in mods:
        module = m["module"]
        all_rows = module_topics(vault, m, now, mdl, learn_state, (st.get("ratio") or {}).get(module, 1.0), st.get("topics", {}))
        learning = today <= m["switch"]
        cap = sum(x for _, x in caps.get(module, [])) if learning else 0.0
        rows, skipped = triage(all_rows, cap) if learning else ([], all_rows)
        # fill the days in plan order
        days = [(d, x + spare.pop(d.isoformat(), 0.0)) for d, x in caps.get(module, [])]
        if learning:
            cap = sum(x for _, x in days)
            rows, skipped = triage(all_rows, cap)
        di, used = 0, 0.0
        filled: dict[str, float] = {}
        for r in rows:
            r["why"] = (f"{round(100 * r['weight'])}% of the exam, predicted {round(100 * r['at_exam'])}% at the exam"
                        + (", shallow: only the ideas questions test" if r["depth"] == "shallow" else ""))
            while di < len(days) and (days[di][1] < 5 or (used + r["minutes"] > days[di][1] + 0.01 and used > 0)):
                di, used = di + 1, 0.0   # a day with no time left, or full: the next day
            if di >= len(days):
                r["day"] = None
                continue
            r["day"] = days[di][0].isoformat()
            used += r["minutes"]
            filled[r["day"]] = filled.get(r["day"], 0.0) + r["minutes"]
        for d, x in days:
            left = x - filled.get(d.isoformat(), 0.0)
            if left > 1:
                spare[d.isoformat()] = spare.get(d.isoformat(), 0.0) + left
        overflow = [r for r in rows if r.get("day") is None]
        skipped += overflow
        rows = [r for r in rows if r.get("day")]
        # exam-ready now and projected
        entries = ideas.module_ideas(vault, module)
        w = weights(vault, module, entries, bank.load(vault, module))
        days_to = max(1, (m["exam"] - today).days)
        now_ready = sum(w[e["topic"]] * (cram_flow.at_exam(mdl["topics"].get(e["topic"]) or {}, days_to)) for e in entries)
        gain = sum(r["weight"] * max(0.0, TARGET * (SHALLOW_VALUE if r["depth"] == "shallow" else 1) - r["at_exam"]) for r in rows)
        if module.startswith("Imperative") and (cram.load_settings(vault)["modules"].get(module, {}).get("sequence")):
            c_min = sum(r["minutes"] for r in rows if re.search(r"^C", r["lecture"] or ""))
            tot = sum(r["minutes"] for r in rows) or 1
            c_left = sum(r["full_minutes"] for r in all_rows if re.search(r"^C", r["lecture"] or ""))
            if c_left and c_min / tot < 9 / 25:
                warnings.append(f"IFP: Haskell first leaves C {round(100 * c_min / tot)}% of the time, under its 9/25 "
                                f"share of the exam.")
        shallow = [r["topic"] for r in rows if r["depth"] == "shallow"]
        skip_q = sum(r["weight"] for r in skipped) * int(mock_design.blueprint(vault, module).get("questions") or 25)
        exams.append({"module": module, "exam": m["exam"].isoformat(), "switch": m["switch"].isoformat(),
                      "learning": learning, "ready": round(100 * now_ready), "projected": round(100 * min(1.0, now_ready + gain)),
                      "shallow": shallow, "skipped": [r["topic"] for r in skipped], "skipped_questions": round(skip_q, 1),
                      "topics_left": len(rows), "minutes_left": round(sum(r["minutes"] for r in rows)),
                      "capacity": round(cap)})
        per_mod[module] = rows
    # today's blocks
    today_rows = {mod: [r | {"left": r["minutes"]} for r in rows if r["day"] == today.isoformat()] for mod, rows in per_mod.items()}
    blocks = _blocks(today_rows, s["block_min"])
    clean = lambda r: {k: v for k, v in r.items() if not k.startswith("_")}   # noqa: E731
    days_view: dict[str, list] = {}
    for mod, rows in per_mod.items():
        for r in rows:
            days_view.setdefault(r["day"], []).append({"module": mod, "topic": r["topic"], "depth": r["depth"],
                                                       "minutes": r["minutes"]})
    plan = {"built": now.isoformat(timespec="minutes"), "day": today.isoformat(), "exams": exams,
            "queue": [clean(r) for mod in per_mod for r in per_mod[mod]], "today": blocks,
            "days": dict(sorted(days_view.items())), "warnings": warnings,
            "summary": summary_lines(exams)}
    plan["queue"].sort(key=lambda r: r["day"])   # stable: plan order (prerequisites first) inside each day
    with _lock:
        st = load(vault)
        st["plan"] = plan
        save(vault, st)
    return plan


def summary_lines(exams: list[dict]) -> list[str]:
    out = []
    for e in exams:
        if not e["learning"]:
            out.append(f"{e['module']}: new learning has stopped; drill and the mock from here.")
            continue
        line = f"On track to secure ~{e['projected']}% of {e['module']}."
        if e["shallow"]:
            line += f" Shallow: {', '.join(e['shallow'][:4])}{'…' if len(e['shallow']) > 4 else ''}."
        if e["skipped"]:
            line += f" Skipped: {', '.join(e['skipped'][:3])}{'…' if len(e['skipped']) > 3 else ''} (≈{e['skipped_questions']:g} questions)."
        out.append(line)
    return out


def current(vault: Path, now: dt.datetime | None = None, modules: list[str] | None = None, rebuild: bool = False) -> dict:
    """Today's plan, rebuilt when it's from an earlier study day (or asked)."""
    now = now or dt.datetime.now()
    p = load(vault).get("plan")
    if rebuild or not p or p.get("day") != study_day(now).isoformat():
        p = build(vault, now, modules)
    return p


def next_topic(plan: dict, learn_state: dict, modules: list[str] | None = None) -> dict | None:
    """The first planned topic that isn't cleared yet: today's blocks in order, then the rest of the queue."""
    q = {(r["module"], r["topic"]): r for r in plan.get("queue", [])}
    order = [q[(b["module"], b["topic"])] for b in plan.get("today", []) if (b["module"], b["topic"]) in q]
    for r in order + plan.get("queue", []):
        if modules and r["module"] not in modules:
            continue
        ts = ((learn_state.get("modules") or {}).get(r["module"]) or {}).get("topics", {}).get(r["topic"]) or {}
        if not ts.get("cleared"):
            return r
    return None


def depth_for(vault: Path, module: str, topic: str) -> tuple[str, list[str] | None]:
    for r in (load(vault).get("plan") or {}).get("queue", []):
        if r["module"] == module and r["topic"] == topic:
            return r["depth"], r.get("only")
    return "full", None


def record_pace(vault: Path, module: str, topic: str, estimated: float, actual: float):
    """After a topic: my actual/estimated ratio for the module (EWMA), applied to everything left."""
    if estimated <= 0 or actual <= 0:
        return
    with _lock:
        st = load(vault)
        r = (st.setdefault("ratio", {})).get(module, 1.0)
        x = max(0.4, min(3.0, actual / estimated))
        st["ratio"][module] = round((1 - EWMA) * r + EWMA * x, 3)
        st.setdefault("topics", {})[f"{module}|{topic}"] = {"estimated": estimated, "actual": round(actual, 1),
                                                            "done": dt.datetime.now().isoformat(timespec="minutes")}
        save(vault, st)


# ---------------------------------------------------------------- packs ahead of time
_prefetch_lock = threading.Lock()
_prefetch_state = {"queue": [], "thread": None}


def prefetch_list(plan: dict, now: dt.datetime | None = None) -> list[tuple[str, str]]:
    """Today's planned topics, then tomorrow's first three, in plan order."""
    now = now or dt.datetime.now()
    today = study_day(now).isoformat()
    tomorrow = (study_day(now) + dt.timedelta(days=1)).isoformat()
    q = plan.get("queue", [])
    out = [(r["module"], r["topic"]) for r in q if r.get("day") == today]
    out += [(r["module"], r["topic"]) for r in q if r.get("day") == tomorrow][:3]
    if not out:
        out = [(r["module"], r["topic"]) for r in q[:3]]
    return list(dict.fromkeys(out))


def lessons_ready(vault: Path, plan: dict, now: dt.datetime | None = None) -> dict:
    want = prefetch_list(plan, now)
    ready = 0
    for module, topic in want:
        e = ideas.topic_entry(vault, module, topic)
        p = cards.load_pack(vault, module, topic, e["hash"]) if e else None
        if p and p.get("version", 1) >= cards.PACK_VERSION:
            ready += 1
    return {"ready": ready, "of": len(want)}


def prefetch(vault: Path, plan: dict, now: dt.datetime | None = None) -> int:
    """Queue packs for today's topics and tomorrow's first three; made one at a time in the background."""
    if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("FLOW_NO_GENERATE"):
        return 0
    want = prefetch_list(plan, now)
    with _prefetch_lock:
        _prefetch_state["queue"] = want

        def work():
            import time
            while True:
                with _prefetch_lock:
                    if not _prefetch_state["queue"]:
                        _prefetch_state["thread"] = None
                        return
                    module, topic = _prefetch_state["queue"].pop(0)
                e = ideas.topic_entry(vault, module, topic)
                if not e:
                    continue
                if cards.ensure_pack(vault, module, e) == "making":
                    t = cards._running.get(f"{module}|{topic}")
                    while t and t.is_alive():
                        time.sleep(2)
        t = _prefetch_state.get("thread")
        if not (t and t.is_alive()):
            t = threading.Thread(target=work, daemon=True)
            _prefetch_state["thread"] = t
            t.start()
    return len(want)


def unverified_topics(vault: Path, plan: dict) -> list[dict]:
    """Planned topics with no checks at all (no bank items and no verified pack checks): offer the generate button."""
    out = []
    for module, topic in prefetch_list(plan):
        e = ideas.topic_entry(vault, module, topic)
        if not e:
            continue
        has_bank = any(topic in i.get("concepts", []) for i in bank.load(vault, module))
        p = cards.load_pack(vault, module, topic, e["hash"])
        has_pack = bool(p) and any(i.get("verified") and (i.get("checks") or i.get("typed")) for i in p.get("ideas", {}).values())
        if not has_bank and p and not has_pack:
            out.append({"module": module, "topic": topic})
    return out
