"""Study mode's planner: what to learn next by exam marks per minute. No stored state: rebuilt on every call
(memoised while the records it reads are unchanged).

  q_exp      expected exam questions per topic: blueprint strand questions split over the strand's topics
             (cram_flow.weights), blended 0.7/0.3 with the topic's share of the lecturers' own questions in the bank;
             strand totals stay fixed (IFP 16 ^F + 9 ^C).
  p_correct  chance of getting an idea right at the exam: FSRS retrievability at the exam for learned ideas, else
             the learner model carried forward (cram_flow.at_exam), never below 0.25 (MCQ guessing).
  eligible   the knowledge frontier: a topic opens when its prerequisite topics are learned (study.json) or the model
             has them at >= 0.6 now; with sequence ["^F","^C"] in strict mode C opens when Haskell is done.
  gain       marks/q x P_ex x (1 - p) / minutes x (1 + 0.15 x unlocks), P_ex = 1 - (1 - 1/ideas)^q_exp.
  today      today's budget (hours x plan_share, cut at bedtime) split over modules by their top-10 gains.
"""
from __future__ import annotations

import datetime as dt
import time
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

from . import cram_flow, ideas, triage  # noqa: E402

DEFAULTS = {"plan_share": 0.75, "block_min": 25, "review_every": 4, "warmup_min": 10, "break_min": 5,
            "timed_n": 10, "timed_max_min": 15, "band": [0.70, 0.75, 0.85, 0.90], "mock_window_h": 36,
            "bedtime": "23:30", "sequence_mode": "strict", "ewma_start": 3.0,
            "teach_pace": "fast", "unit": "lecture", "per_module": {}, "triage": True, "reserve": 0.10, "skim_s": 12,
            "fast": {"section_target": 4, "section_max": 5, "section_min": 3, "worked_first": ["step", "example", "code"],
                     "quiz_types": ["mcq", "cloze", "maths", "boolean", "truthtable", "trace"], "written_in_quiz": False,
                     "topic_test_max": 12, "dwell_cap_s": 12}}
MODULE_DEFAULTS = {   # the student's prompt, 2026-12-11; exam times are placeholders until confirmed
    "Mathematics A": {"stop_new": "2026-12-16T21:00", "exam_at": "2026-12-17T09:00"},   # the night before each exam
    "Imperative and Functional Programming": {"stop_new": "2026-12-17T21:00", "exam_at": "2026-12-18T09:00"},
}
GUESS = 0.25
LEARNED = ("learned", "retired")
DAY_START = 4
CLOCK = None   # tests: a callable returning a datetime
_memo: dict = {}
_lock = threading.RLock()


def now() -> dt.datetime:
    if CLOCK:
        return CLOCK()
    if os.environ.get("FLOW_NOW"):
        return dt.datetime.fromisoformat(os.environ["FLOW_NOW"])
    return dt.datetime.now()


def study_day(t: dt.datetime) -> dt.date:
    return (t - dt.timedelta(hours=DAY_START)).date()


# ---------------------------------------------------------------- settings
_SETTINGS: dict = {}


def settings(vault: Path) -> dict:
    """The settings, read once per change of cram.json (it was read ~12,000 times per card). Treat as read-only."""
    f = vault / "Progress" / "cram.json"
    try:
        stt = f.stat()
        key = (str(vault), stt.st_mtime_ns, stt.st_size, id(cram.load_settings))
    except OSError:
        key = (str(vault), 0, 0, id(cram.load_settings))
    hit = _SETTINGS.get(key)
    if hit is not None:
        return hit
    out = _settings(vault)
    if len(_SETTINGS) > 8:
        _SETTINGS.clear()
    _SETTINGS[key] = out
    return out


def _settings(vault: Path) -> dict:
    s = cram.load_settings(vault)
    st = DEFAULTS | (s.get("study") or {})
    mods = {}
    for m, ms in s["modules"].items():
        d = MODULE_DEFAULTS.get(m, {}) | {k: ms[k] for k in ("stop_new", "exam_at") if ms.get(k)}
        d["exam_confirmed"] = bool(ms.get("exam_at"))
        mods[m] = d
    return {"study": st, "modules": mods, "all": s}


def _ws_hours(vault: Path, m: str) -> dict:
    """Worksheet time, listed apart from the ideas: core (questions on taught ideas) and optional."""
    try:
        from . import study, triage
        key = ("ws_hours", str(vault), m, hash(tuple(i["id"] for e in triage.entries(vault, m) for i in e["ideas"])))   # core vs optional only moves with the kept ideas
        if key in _memo:
            return _memo[key]
        core = opt = 0.0
        for sh in study._ws_sheets(vault, m):
            c, o = study._ws_minutes(vault, m, sh)
            core, opt = core + c, opt + o
        out = {"ws_core_h": round(core / 60, 1), "ws_optional_h": round(opt / 60, 1)} if core + opt else {}
        _memo[key] = out
        return out
    except Exception as e:   # never break the plan for a sheet
        print("planner: worksheets:", e)
        return {}


def _skim_left(vault: Path, m: str) -> int:
    """Deferred ideas not yet skimmed or taught (state read once: this runs on every card)."""
    from . import study, triage
    try:
        sti = study.load(vault).get("ideas", {})
        return sum(1 for e in triage.entries(vault, m) for i in e.get("deferred_ideas", []) if not study._was_taught(sti.get(i["id"])))
    except Exception:
        return 0


def teach_pace(vault: Path, m: str = "") -> str:
    """"fast" (one idea per card, a quiz per section) or "full" (the idea, its chunks, a check each)."""
    st = settings(vault)["study"]
    return str((st.get("per_module") or {}).get(m) or st.get("teach_pace") or "fast")


def fast_cfg(vault: Path) -> dict:
    return DEFAULTS["fast"] | (settings(vault)["study"].get("fast") or {})


def exam_dt(vault: Path, m: str) -> dt.datetime | None:
    ms = settings(vault)["modules"].get(m, {})
    if ms.get("exam_at"):
        return dt.datetime.fromisoformat(ms["exam_at"])
    d = cram_flow.exam_date(vault, m)
    return dt.datetime.combine(d, dt.time(9, 0)) if d else None


def stop_new(vault: Path, m: str) -> dt.datetime | None:
    ms = settings(vault)["modules"].get(m, {})
    if str(ms.get("stop_new", "")).lower() == "off":   # Settings: new learning right up to the exam
        return None
    if ms.get("stop_new"):
        return dt.datetime.fromisoformat(ms["stop_new"])
    ex = exam_dt(vault, m)
    return (ex - dt.timedelta(hours=36)) if ex else None


def bedtime_dt(vault: Path, t: dt.datetime) -> dt.datetime:
    h, mi = (int(x) for x in str(settings(vault)["study"]["bedtime"]).split(":"))
    bed = dt.datetime.combine(study_day(t), dt.time(h, mi))
    if h < DAY_START:   # a bedtime after midnight belongs to the night after the study day
        bed += dt.timedelta(days=1)
    return bed


def exam_modules(vault: Path, t: dt.datetime) -> list[str]:
    s = cram.load_settings(vault)
    out = []
    for m, ms in s["modules"].items():
        if ms.get("enabled") is False:
            continue
        ex = exam_dt(vault, m)
        if ex and ex > t:
            out.append((ex, m))
    return [m for _, m in sorted(out)]


def hours_on(vault: Path, d: dt.date) -> float:
    s = cram.load_settings(vault)
    if d.isoformat() in (s.get("days_off") or []):
        return 0.0
    return float((s.get("hours_by_date") or {}).get(d.isoformat(), s.get("hours", 9)))


def relearn_days(vault: Path, m: str, today: dt.date) -> int:
    """Study days strictly between today and the exam."""
    ex = exam_dt(vault, m)
    if not ex:
        return 0
    return sum(1 for k in range(1, (ex.date() - today).days) if hours_on(vault, today + dt.timedelta(days=k)) > 0)


def depth(vault: Path, m: str, today: dt.date) -> str:
    return "full" if relearn_days(vault, m, today) >= 2 else "recognition"


# ---------------------------------------------------------------- exam weight
def q_exp(vault: Path, m: str, entries: list[dict], items: list[dict]) -> dict[str, float]:
    bp = mock_design.blueprint(vault, m)
    names = [e["topic"] for e in entries]
    lect = {e["topic"]: e.get("lecture", "") for e in entries}
    topics = {n: {"lecture": lect[n]} for n in names}
    w = cram_flow.weights(vault, m, topics)
    total = int(bp.get("questions") or 25)
    base = {n: w[n] * total for n in names}
    lec = [i for i in items if i.get("origin") == "lecturer"]
    if not lec:
        return base
    out = dict(base)
    for s in bp.get("strands") or []:
        pat = re.compile(str(s.get("lectures", ".*")))
        mine = [n for n in names if pat.search(lect[n] or "")]
        counts = {n: sum(1 for i in lec if n in i.get("concepts", [])) for n in mine}
        z = sum(counts.values())
        if not mine or not z:
            continue
        sq = sum(base[n] for n in mine)
        for n in mine:
            out[n] = 0.7 * base[n] + 0.3 * sq * counts[n] / z
    return out


# ---------------------------------------------------------------- the model of me
def _study_state(vault: Path) -> dict:
    try:
        return json.loads((vault / "Progress" / "flow" / "study.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _srs(vault: Path) -> dict:
    try:
        return json.loads((vault / "Progress" / "flow" / "idea_state.json").read_text(encoding="utf-8")).get("ideas", {})
    except (OSError, ValueError):
        return {}


def retrievability(fsrs_state: dict, when: dt.datetime) -> float | None:
    try:
        from fsrs import Card, Scheduler
        card = Card.from_dict(fsrs_state)
        w = when.replace(tzinfo=dt.timezone.utc) if when.tzinfo is None else when
        return float(Scheduler(enable_fuzzing=False).get_card_retrievability(card, w))
    except Exception:
        return None


def p_correct(iid: str, st_idea: dict | None, srs: dict, t_model: dict | None, days: int, ex: dt.datetime) -> float:
    if st_idea and st_idea.get("state") in LEARNED and iid in srs and srs[iid].get("fsrs"):
        r = retrievability(srs[iid]["fsrs"], ex)
        if r is not None:
            return max(GUESS, r)
    if t_model and t_model.get("known") is not None:
        return max(GUESS, cram_flow.at_exam(t_model, days))
    return GUESS


def _files_stamp(vault: Path) -> tuple:
    out = []
    for f in ("Progress/flow/study.json", "Progress/results.jsonl", "Progress/flow/idea_state.json", "Progress/cram.json",
              "Progress/mistakes.json"):
        try:
            out.append((vault / f).stat().st_mtime_ns)
        except OSError:
            out.append(0)
    return tuple(out)


# ---------------------------------------------------------------- the plan
def module_plan(vault: Path, m: str, t: dt.datetime, mdl: dict | None = None) -> dict:
    """Every idea of one module with p, gain and whether it's on the frontier."""
    key = ("mod", str(vault), m, study_day(t), t.hour, _files_stamp(vault))
    with _lock:
        if key in _memo:
            return _memo[key]
    st = _study_state(vault)
    sti = st.get("ideas", {})
    srs = _srs(vault)
    mdl = mdl or model.build(vault, events.load(vault), study_day(t))
    entries = triage.entries(vault, m)   # budgeted: deferred ideas are out of the plan (and listed in Topics)
    items = bank.load(vault, m)
    q = q_exp(vault, m, entries, items)
    ex = exam_dt(vault, m) or (t + dt.timedelta(days=7))
    days = max(0, (ex.date() - study_day(t)).days)
    ewma = (st.get("modules", {}).get(m) or {}).get("ewma_min") or settings(vault)["study"]["ewma_start"]
    skipped = {k.split("|", 1)[1] for k, v in (st.get("topics") or {}).items() if k.startswith(m + "|") and v.get("skip")}
    skipped |= obsidian_overrides(vault)["skip"]   # `skip: true` set on the concept note in Obsidian
    entries = [e for e in entries if e["topic"] not in skipped]   # skipped by you: out of the plan, listed in Topics
    names = {e["topic"] for e in entries}

    def topic_learned(e):
        if ((st.get("lectures") or {}).get(f"{m}|{e['lecture']}") or {}).get("quiz_done"):
            return True   # lecture mode: a lecture's quiz is what clears its topics for the next lecture
        if not e["ideas"] and e.get("deferred_ideas"):
            return True   # lecture mode: a note whose ideas are all skims has nothing to learn before the next one
        if all((sti.get(i["id"]) or {}).get("state") in LEARNED for i in e["ideas"]) and e["ideas"]:
            return True
        tm = mdl["topics"].get(e["topic"]) or {}
        return (tm.get("now") or 0) >= 0.6
    learned = {e["topic"]: topic_learned(e) for e in entries}
    seq = cram.load_settings(vault)["modules"].get(m, {}).get("sequence") or []
    strict = settings(vault)["study"]["sequence_mode"] == "strict"

    def seq_i(lec):
        for k, pat in enumerate(seq):
            if re.search(pat, lec or ""):
                return k
        return len(seq)
    open_upto = len(seq)
    if seq and strict:
        for k in range(len(seq)):
            left = any(seq_i(e["lecture"]) == k and any((sti.get(i["id"]) or {}).get("state") not in LEARNED for i in e["ideas"])
                       and not learned[e["topic"]] for e in entries)
            if left:
                open_upto = k
                break
    started = {e["lecture"] for e in entries if any((sti.get(i["id"]) or {}).get("state", "new") != "new" for i in e["ideas"])}
    rows = []
    for e in entries:
        tm = mdl["topics"].get(e["topic"]) or {}
        unlocks = len(tm.get("unlocks") or [])
        n = max(1, len(e["ideas"]))
        p_ex = 1 - (1 - 1 / n) ** max(0.0, q.get(e["topic"], 0.0))
        prereq_ok = e["lecture"] in started or all(learned.get(p, True) for p in e.get("prereqs", []) if p in names)   # a lecture you are in goes on topic by topic
        seq_ok = not (seq and strict) or seq_i(e["lecture"]) <= open_upto
        for i in e["ideas"]:
            s = sti.get(i["id"]) or {}
            p = p_correct(i["id"], s, srs, tm, days, ex)
            g = 1.0 * p_ex * (1 - p) / ewma * (1 + 0.15 * unlocks)
            rows.append({"iid": i["id"], "module": m, "topic": e["topic"], "lecture": e["lecture"], "label": i["label"],
                         "p": round(p, 3), "gain": g, "q": q.get(e["topic"], 0.0), "state": s.get("state", "new"),
                         "eligible": prereq_ok and seq_ok, "seq": seq_i(e["lecture"]) if seq else 0})
    out = {"module": m, "rows": rows, "q": q, "ewma": ewma, "exam": ex, "days": days, "seq": seq, "open_upto": open_upto,
           "entries": entries}
    with _lock:
        _memo.clear() if len(_memo) > 20 else None
        _memo[key] = out
    return out


def rank_ideas(vault: Path, m: str, t: dt.datetime | None = None) -> list[dict]:
    """Eligible ideas not yet learned, best gain first (teaching order breaks ties inside a topic)."""
    t = t or now()
    mp = module_plan(vault, m, t)
    order = {r["iid"]: k for k, r in enumerate(mp["rows"])}
    pool = [r for r in mp["rows"] if r["eligible"] and r["state"] not in LEARNED]
    # a topic is taught in its own order: rank topics by their best gain, then ideas in note order
    best: dict[str, float] = {}
    for r in pool:
        best[r["topic"]] = max(best.get(r["topic"], 0), r["gain"])
    ov = obsidian_overrides(vault)
    conf = ov["my_confidence"]   # your own guess orders topics nothing has tested yet (lower first)
    return sorted(pool, key=lambda r: (r["topic"] not in ov["focus"], -best[r["topic"]], conf.get(r["topic"], 50), order[r["iid"]]))


def obsidian_overrides(vault: Path) -> dict:
    """focus / skip / my_confidence set by hand on concept notes (tools/obsidian_sync.py), cached 30 s."""
    try:
        import obsidian_sync
        return obsidian_sync.overrides_cached(vault)
    except Exception:
        return {"focus": set(), "skip": set(), "my_confidence": {}}


def ready(mp: dict, cover: set[str] | None = None, depth_: str = "full") -> float:
    """Expected exam score %: sum over topics of q x mean p (p after learning for covered ideas)."""
    by: dict[str, list[float]] = {}
    for r in mp["rows"]:
        p = r["p"]
        if cover is not None and r["iid"] in cover:
            p = max(p, 0.85 if depth_ == "full" else 0.75)
        by.setdefault(r["topic"], []).append(p)
    tot = sum(mp["q"].get(t, 0) for t in by) or 1
    return 100 * sum(mp["q"].get(t, 0) * sum(ps) / len(ps) for t, ps in by.items()) / tot


def capacity(vault: Path, m: str, t: dt.datetime, share: float) -> float:
    """Minutes of new learning for module m from now to its stop-new time, at today's share."""
    sn = stop_new(vault, m)
    if not sn or t >= sn:
        return 0.0
    st = settings(vault)["study"]
    total, d = 0.0, study_day(t)
    mh = (cram.load_settings(vault).get("module_hours_by_date") or {}).get(m)
    while d <= sn.date():
        if mh is not None:   # the student's own hours for this module that day: real hours, no share and no haircut
            mins = float(mh.get(d.isoformat(), 0.0)) * 60
            if d == study_day(t):   # today: only what is left of the study day (it ends at DAY_START)
                end = dt.datetime.combine(d + dt.timedelta(days=1), dt.time(DAY_START))
                mins = min(mins, max(0.0, (end - t).total_seconds() / 60))
            if d == sn.date():
                mins = min(mins, max(0.0, (sn - max(t, dt.datetime.combine(d, dt.time(8)))).total_seconds() / 60))
            total += mins * (1 - float(st.get("reserve", 0.10)))   # ~10% stays free for mocks and the notes sheet
        else:
            mins = hours_on(vault, d) * 60 * st["plan_share"]
            if d == sn.date():
                mins = min(mins, max(0.0, (sn - max(t, dt.datetime.combine(d, dt.time(8)))).total_seconds() / 60 * st["plan_share"]))
            total += mins * share
        d += dt.timedelta(days=1)
    return total


STALE_S = 0   # the hub sets this: Enter uses the last day plan (same study day, at most this old) and refreshes it behind
_last: dict = {}
_refreshing: set = set()


def today(vault: Path, t: dt.datetime | None = None) -> dict:
    t = t or now()
    key = ("today", str(vault), t.replace(second=0, microsecond=0), _files_stamp(vault))
    with _lock:
        if key in _memo:
            return _memo[key]
        last = _last.get(str(vault))
    if STALE_S and last and study_day(last[0]) == study_day(t) and time.monotonic() - last[2] < STALE_S:
        _refresh(vault, t, key)   # never wait for the plan on a card: it is rebuilt in the background
        return last[1]
    return _store(vault, t, key, _today(vault, t))


def _store(vault: Path, t: dt.datetime, key: tuple, out: dict) -> dict:
    with _lock:
        for k in [k for k in _memo if k and k[0] == "today" and k[1] == str(vault)]:
            _memo.pop(k, None)
        _memo[key] = out
        _last[str(vault)] = (t, out, time.monotonic())
    return out


def _refresh(vault: Path, t: dt.datetime, key: tuple) -> None:
    import threading
    with _lock:
        if str(vault) in _refreshing:
            return
        _refreshing.add(str(vault))

    def run():
        try:
            _store(vault, t, key, _today(vault, t))
        except Exception as e:
            print("planner: background plan:", e)
        finally:
            with _lock:
                _refreshing.discard(str(vault))
    threading.Thread(target=run, daemon=True, name="flow-plan").start()


def _today(vault: Path, t: dt.datetime) -> dict:
    st = settings(vault)["study"]
    d = study_day(t)
    mods = exam_modules(vault, t)
    mdl = model.build(vault, events.load(vault), d)
    plans = {m: module_plan(vault, m, t, mdl) for m in mods}
    budget = cram_flow.minutes_left(int(hours_on(vault, d) * 60 * st["plan_share"]), "", t)
    bed = bedtime_dt(vault, t)   # shown only: the budget runs until you stop
    budget = max(0, budget)
    learning = [m for m in mods if (stop_new(vault, m) or t) > t]
    tops = {m: sum(sorted((r["gain"] for r in plans[m]["rows"] if r["state"] not in LEARNED), reverse=True)[:10]) for m in learning}
    z = sum(tops.values()) or 1
    share = {m: (tops[m] / z if learning else 0) for m in learning}
    ifp = "Imperative and Functional Programming"
    if ifp in share and len(share) > 1 and share[ifp] < 0.3:
        k = (1 - 0.3) / max(1e-9, 1 - share[ifp])
        share = {m: (0.3 if m == ifp else v * k) for m, v in share.items()}
    out = {"now": t.isoformat(timespec="minutes"), "day": d.isoformat(), "budget": budget, "bedtime": bed.isoformat(timespec="minutes"),
           "modules": {}, "warnings": [], "triage": []}
    for m in mods:
        mp = plans[m]
        sn = stop_new(vault, m)
        ex = mp["exam"]
        sh = share.get(m, 0.0)
        cap = capacity(vault, m, t, sh) if m in learning else 0.0
        dep = depth(vault, m, d)
        todo = sorted([r for r in mp["rows"] if r["state"] not in LEARNED], key=lambda r: -r["gain"])
        per = mp["ewma"] * (1 if dep == "full" else 0.67)
        if teach_pace(vault, m) == "fast":   # one idea ~80 s (the idea + example, its share of a quiz)
            per = settings(vault)["study"].get("fast_idea_s", 80) / 60
        n_fit = int(cap // per) if per else 0
        cover = {r["iid"] for r in todo[:n_fit]}
        topics_all = {}
        for r in todo:
            topics_all.setdefault(r["topic"], [0, 0])
            topics_all[r["topic"]][0] += 1
            topics_all[r["topic"]][1] += 1 if r["iid"] in cover else 0
        quick = [tp for tp, (n, c) in topics_all.items() if 0 < c < n]
        none = [tp for tp, (n, c) in topics_all.items() if c == 0]
        none_q = sum(mp["q"].get(tp, 0) for tp in none)
        mins_left = round(len(todo) * per)
        # not everything fits: the quick pass (the key chunks) on every idea; never several ideas on one card
        ws = _ws_hours(vault, m)   # worksheet time is listed apart, but it takes the same hours: core counts toward "needed"
        ws_min = ws.get("ws_core_h", 0.0) * 60
        skim_n = _skim_left(vault, m) if teach_pace(vault, m) == "fast" else 0
        skim_min = skim_n * float(st.get("skim_s", 12)) / 60
        need = (cap - ws_min - skim_min) / max(1, len(todo)) if m in learning else 0
        group = 1
        if m in learning and len(todo):
            # every topic is scheduled, always. Only when the hours are genuinely short does the depth drop to recognition
            # (lighter per idea); topics are never left out, so nothing is listed as "Not covered"
            if need < per:
                dep, per = "recognition", min(per, mp["ewma"] * 0.67)
            cover = {r["iid"] for r in todo}
            none, quick, none_q = [], [], 0.0
        out["modules"][m] = {
            "share": round(sh, 3), "minutes": round(budget * sh), "depth": dep, "stop_new": sn.isoformat(timespec="minutes") if sn else "",
            "past_stop": bool(sn and t >= sn), "exam": ex.isoformat(timespec="minutes"),
            "exam_confirmed": settings(vault)["modules"].get(m, {}).get("exam_confirmed", False),
            "days": mp["days"], "mock_window": (t >= sn) if sn else (ex - t).total_seconds() / 3600 <= st["mock_window_h"],
            "ready": round(ready(mp)), "projected": round(ready(mp, cover, dep)), "ideas_left": len(todo),
            "minutes_left": mins_left, "capacity": round(cap), "group": group, "need_min": round(need, 2),
            "fast_ideas": len(todo), "fast_hours": round(len(todo) * per / 60, 1), **ws,
            "needed_h": round((len(todo) * per + ws_min + skim_min) / 60, 1), "skim_ideas": skim_n, "skim_h": round(skim_min / 60, 1),
            "ideas_covered": len(todo) + skim_n, "ideas_total": sum(e["all_ideas"] for e in triage.entries(vault, m)), "capacity_h": round(cap / 60, 1),
            "fits_all": not none, "quick": quick, "not_covered": none,
            "not_covered_q": round(none_q, 1)}
        short = {"Mathematics A": "Maths A", ifp: "IFP"}.get(m, m)
        if False:
            pass
        elif m in learning and not none and dep == "recognition" and mins_left > cap:
            out["triage"].append(f"{short}: every idea fits at quick-pass pace (the key chunks, then a check); "
                                 f"more depth comes back on later days.")
        elif m in learning and mins_left > cap:
            line = f"On track for ~{round(ready(mp, cover, dep))}% of {short}."
            if quick:
                line += f" Quick pass: {', '.join(quick[:3])}{'…' if len(quick) > 3 else ''}."
            if none:
                line += f" Not covered: {', '.join(none[:3])}{'…' if len(none) > 3 else ''} (≈{none_q:.0f} questions)."
            out["triage"].append(line)
        elif m in learning:
            out["triage"].append(f"On track for ~{round(ready(mp, cover, dep))}% of {short}: everything fits before {sn:%a %d %b %H:%M}.")
        if not out["modules"][m]["exam_confirmed"]:
            out["warnings"].append(f"Confirm the {short} exam time ({ex:%a %d %b %H:%M} is a placeholder).")
        if mp["seq"] and settings(vault)["study"]["sequence_mode"] == "strict" and m in learning:
            first = [r for r in todo if r["seq"] == 0]
            rest = [r for r in todo if r["seq"] > 0]
            if rest and len(first) * per > cap - len(rest) * per:
                out["warnings"].append(f"C at risk: Haskell first needs ~{len(first) * per / 60:.0f} h of the "
                                       f"~{cap / 60:.0f} h before {sn:%a %H:%M}, leaving C less than it needs "
                                       f"(~{len(rest) * per / 60:.0f} h).")
    return out
