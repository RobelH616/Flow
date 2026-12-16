"""Fast-pace triage: a per-topic idea budget by exam weight, so everything that can be examined fits the hours left.

  entries(vault, module)   the module's topic entries with `ideas` cut to the budget; the rest are `deferred_ideas`
                           (never silently dropped: the Topics drawer lists them and can bring one back)
  band(share, mean)        "top" (up to 8 ideas, explained) | "middle" (4) | "low" (1-2: the topic's gist and its key
                           example, recognition depth, no end-of-topic test)
  budget = cap by band (ideas already taught count against it); chosen first by what the exam is known to ask (bank questions, my open
  mistakes), then definitions, then examples. Ideas already taught or learned are always kept.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

CAPS = {"top": 8, "middle": 4, "low": 2}
TOP_X, MID_X = 1.2, 0.9   # a topic's expected questions against the module's mean per topic
# per module and strand (a lecture's name prefix: F = Haskell, C = C), the caps tuned so IFP fits ~20-22 h at 80 s/idea with
# Haskell : C near the exam's 16 : 9 weight. C is cut harder: a low-band C topic keeps ONE idea. Override in settings
# (study.caps = {"<module>": {"F": {...}, "C": {...}}}).
STRAND_CAPS = {"Imperative and Functional Programming": {"F": {"top": 10, "middle": 6, "low": 2}, "C": {"top": 6, "middle": 3, "low": 1}}}
# ideas to teach per strand (80 s each): 64% Haskell / 36% C by exam weight (16 : 9 MCQs), ~21 h in all. Within a strand the
# non-low topics share it in proportion to the questions the exam is expected to ask on them (cap = the band's cap).
STRAND_TARGET = {"Imperative and Functional Programming": {"F": 640, "C": 340}}
_memo: dict = {}


def caps_for(vault: Path, module: str, lecture: str) -> dict:
    from . import planner
    over = (planner.settings(vault)["study"].get("caps") or {}).get(module) or STRAND_CAPS.get(module)
    if not over:
        return CAPS
    return over.get((lecture or "")[:1].upper()) or CAPS


def band(q: float, mean: float) -> str:
    x = q / mean if mean else 1.0
    return "top" if x >= TOP_X else "middle" if x >= MID_X else "low"


def _prio(idea: dict, has_bank: bool, open_miss: bool) -> tuple:
    where = (idea.get("where") or "").lower() + " " + (idea.get("section") or "").lower()
    label = (idea.get("label") or "").lower()
    kind = 0
    if re.search(r"definition|is defined|is called|means|\bis a\b|\bis the\b", label) or "definition" in where:
        kind = 2
    if "examined" in where or "common mistake" in where or "mistake" in where:
        kind = max(kind, 2)
    if "example" in where or "e.g." in label or idea.get("where") in ("example", "step", "code"):
        kind = max(kind, 1)
    return (-(3 if open_miss else 0) - (3 if has_bank else 0), -kind)


_STUDY: dict = {}


def _study(vault: Path) -> dict:
    """study.json, parsed once per write (read-only here)."""
    f = vault / "Progress" / "flow" / "study.json"
    try:
        stt = f.stat()
        key = (str(f), stt.st_mtime_ns, stt.st_size)
    except OSError:
        return {}
    hit = _STUDY.get("v")
    if hit and hit[0] == key:
        return hit[1]
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    _STUDY["v"] = (key, d)
    return d


def _strand_plan(module: str, entries: list[dict], q: dict, means: dict, strand, sti: dict) -> dict[str, int]:
    """{topic: new ideas to teach} so each strand's total is its target: low-band topics take their fixed 1-2 (1 for C), the
    others share the rest in proportion to expected questions (at least the strand's low cap, at most the band cap)."""
    out = {}
    for k, target in STRAND_TARGET[module].items():
        grp = [e for e in entries if strand(e) == k]
        caps = STRAND_CAPS[module][k]
        done = lambda e: sum(1 for i in e["ideas"] if (sti.get(i["id"]) or {}).get("taught") or (sti.get(i["id"]) or {}).get("state") in ("taught", "learned", "retired"))
        fixed, var = 0, []
        for e in grp:
            b = band(q.get(e["topic"], 0.0), means[k])
            if b == "low":
                out[e["topic"]] = min(caps["low"], len(e["ideas"]))
                fixed += out[e["topic"]]
            else:
                var.append((e, b))
        room = max(target - fixed, len(var) * caps["low"])
        share = lambda e, b, x: min(caps[b], len(e["ideas"]), max(caps["low"], x * max(q.get(e["topic"], 0.0), 0.05)))
        lo, hi = 0.0, 10_000.0
        for _ in range(60):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if sum(share(e, b, mid) for e, b in var) < room else (lo, mid)
        raw = {e["topic"]: share(e, b, hi) for e, b in var}
        got = {t: int(v) for t, v in raw.items()}
        spare = round(sum(raw.values())) - sum(got.values())   # largest remainders take the rest, so the strand total hits its target
        for e, b in sorted(var, key=lambda eb: -(raw[eb[0]["topic"]] - got[eb[0]["topic"]])):
            if spare <= 0:
                break
            t = e["topic"]
            if got[t] < min(caps[b], len(e["ideas"])):
                got[t] += 1
                spare -= 1
        out.update(got)
    return out


def compute(vault: Path, module: str, entries: list[dict], q: dict[str, float], items: list[dict],
            sti: dict, open_ideas: set[str], st_topics: dict | None = None) -> list[dict]:
    from . import cards
    strand = lambda e: (e.get("lecture") or "")[:1].upper() if module in STRAND_CAPS else ""   # bands within a strand (Haskell / C)
    means = {}
    for k in {strand(e) for e in entries}:
        grp = [e for e in entries if strand(e) == k]
        means[k] = sum(q.get(e["topic"], 0.0) for e in grp) / len(grp) if grp else 0.0
    plan = _strand_plan(module, entries, q, means, strand, sti) if module in STRAND_TARGET else {}
    out = []
    for e in entries:
        mean = means[strand(e)]
        ids = e["ideas"]
        b = band(q.get(e["topic"], 0.0), mean)
        skimmed = {i["id"] for i in ids if (sti.get(i["id"]) or {}).get("taught_depth") == "skim"}   # skimmed ideas stay deferred
        done = [i for i in ids if i["id"] not in skimmed and ((sti.get(i["id"]) or {}).get("taught") or (sti.get(i["id"]) or {}).get("state") in ("taught", "learned", "retired"))]
        caps = caps_for(vault, module, e.get("lecture", ""))
        budget = plan[e["topic"]] if e["topic"] in plan else caps[b]   # the topic's TOTAL budget
        n_new = max(0 if done else 1, budget - len(done))   # ideas already taught count against it (it must not keep growing)
        rest = [i for i in ids if i not in done and i["id"] not in skimmed]
        if b == "low":
            n_new = min(n_new, caps["low"]) if not done else 0
        scored = sorted(rest, key=lambda i: (_prio(i, bool(cards.bank_for(items, e["topic"], i)), i["id"] in open_ideas), ids.index(i)))
        undeferred = set(((st_topics or {}).get(f"{module}|{e['topic']}") or {}).get("undefer", []))
        keep = {i["id"] for i in done} | {i["id"] for i in scored[:n_new]} | undeferred
        out.append(e | {"ideas": [i for i in ids if i["id"] in keep],
                        "deferred_ideas": [i for i in ids if i["id"] not in keep], "band": b, "all_ideas": len(ids)})
    return out


def entries(vault: Path, module: str) -> list[dict]:
    """The module's entries, budgeted (cached until the notes or study state change)."""
    from . import ideas, planner
    stamp = _plan_key(vault, module)
    key = (str(vault), module)
    hit = _memo.get(key)
    if hit and hit[0] == stamp:
        return hit[1]
    disk = _plan_file(vault, module)
    try:   # the plan saved by an earlier run (a hub restart): read, not rebuilt
        d = json.loads(disk.read_text(encoding="utf-8"))
        if d.get("key") == list(stamp):
            _memo[key] = (stamp, d["entries"])
            return d["entries"]
    except (OSError, ValueError, KeyError):
        pass
    out = _entries(vault, module)
    _memo[key] = (stamp, out)
    try:
        disk.parent.mkdir(parents=True, exist_ok=True)
        tmp = disk.with_suffix(".tmp")
        tmp.write_text(json.dumps({"key": list(stamp), "entries": out}, ensure_ascii=False), encoding="utf-8")
        tmp.replace(disk)
    except (OSError, TypeError, ValueError) as e:
        print("flow: lecture plan not saved:", e)
    return out


PLAN_V = 2   # bump when the planning logic changes


def _plan_file(vault: Path, module: str) -> Path:
    return vault / ".hub" / "flow" / "lecture_plans" / f"{module}.json"


def _plan_key(vault: Path, module: str) -> tuple:
    """What the lecture plan depends on: the notes, the settings (budgets, hours, pace), the worksheet picks, the study
    day, and what you changed in the Topics drawer (skip / bring back). NOT each answer: Enter never rebuilds it."""
    from . import ideas, planner
    def mt(f: Path) -> int:
        try:
            return f.stat().st_mtime_ns
        except OSError:
            return 0
    st = _study(vault)
    tops = sorted((k, sorted(v.get("undefer") or []), bool(v.get("skip"))) for k, v in (st.get("topics") or {}).items()
                  if k.startswith(module + "|") and (v.get("undefer") or v.get("skip")))
    import hashlib
    th = hashlib.sha1(json.dumps(tops).encode()).hexdigest()[:12]
    return (PLAN_V, list(ideas._stamp(vault, module)), mt(vault / "Progress" / "cram.json"),
            mt(Path(__file__).resolve().parent.parent / "config" / "worksheet_picks.json"),
            str(planner.study_day(planner.now())), th)


def _entries(vault: Path, module: str) -> list[dict]:
    from . import ideas, planner
    base = ideas.module_ideas(vault, module)
    from . import lecture
    lec_on = lecture.on(vault)
    if lec_on:   # lecture mode: duplicate notes and ideas of one lecture collapse to one
        base = lecture.merge(vault, module, base, _study(vault).get("ideas", {}))
    if not planner.settings(vault)["study"].get("triage", True) or planner.teach_pace(vault, module) != "fast":
        out = [e | {"deferred_ideas": [], "band": "top", "all_ideas": len(e["ideas"])} for e in base]
    else:
        from learner import bank
        st = _study(vault)
        try:
            import mistakes
            open_ideas = {m.get("idea") for m in mistakes.load(vault) if m.get("status") != "fixed" and not m.get("held")}
        except Exception:
            open_ideas = set()
        q = planner.q_exp(vault, module, base, bank.load(vault, module))
        out = compute(vault, module, base, q, bank.load(vault, module), st.get("ideas", {}), open_ideas, st.get("topics"))
        if lec_on:   # ... and the lecture's spoon-feed fits ~20 minutes
            out = lecture.trim(vault, module, out, dict(st.get("ideas", {})) | {"__topics": st.get("topics") or {}}, bank.load(vault, module), open_ideas)
    return out


def counts(vault: Path, module: str) -> dict:
    es = entries(vault, module)
    return {"before": sum(e["all_ideas"] for e in es), "after": sum(len(e["ideas"]) for e in es),
            "deferred": sum(len(e["deferred_ideas"]) for e in es)}
