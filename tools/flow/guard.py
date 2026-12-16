"""No topic can be skipped silently: invariants over Study's state, written to Progress/flow/violations.json.

  DONE_UNCHECKED     an idea counted as learned/retired with no passed check (carried-over Learn progress excepted)
  ZERO_IDEAS         a topic on the course path whose note gives no ideas (nothing could be taught)
  NOT_ON_PATH        a concept note in a module's Concepts folder that no lecture lists (never planned)
  UNCOVERED_AT_STOP  new learning has stopped for a module but some ideas were never taught (named, catch-up-able)

`python tools/flow/guard.py --all` runs it from the command line (exit 1 when anything is found).
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from learner import events, model, path  # noqa: E402

from . import ideas, planner  # noqa: E402

TAUGHT = ("taught", "pretested", "learned", "retired")


def course(vault: Path, module: str, mdl: dict | None = None) -> list[tuple[str, str]]:
    """The module's topics in course order as (topic, lecture)."""
    mdl = mdl or model.build(vault, events.load(vault), dt.date.today())
    return path.ordered(vault, module, mdl["topics"])


def invariants(vault: Path, st: dict | None = None, t: dt.datetime | None = None, write: bool = True) -> list[dict]:
    from . import study
    st = st if st is not None else study.load(vault)
    t = t or planner.now()
    out = []
    mods = planner.exam_modules(vault, t)   # exams already sat are left alone
    sti = st.get("ideas", {})
    for iid, r in sti.items():
        if r.get("module") in mods and r.get("state") in ("learned", "retired") and not r.get("checked") and not r.get("migrated") \
                and not r.get("nocheck"):   # nocheck: no question exists for it at all (the audit lists those)
            out.append({"code": "DONE_UNCHECKED", "module": r["module"], "topic": r["topic"], "iids": [iid],
                        "detail": "counted as learned without a passed check"})
    mdl = model.build(vault, events.load(vault), planner.study_day(t))
    for m in mods:
        skipped = {k.split("|", 1)[1] for k, v in (st.get("topics") or {}).items() if k.startswith(m + "|") and v.get("skip")}
        from . import triage
        entries = {e["topic"]: e for e in triage.entries(vault, m)}   # deferred (over-budget) ideas are not owed
        order = course(vault, m, mdl)
        on_path = {n for n, _ in order}
        for n, lec in order:
            if n in skipped:
                continue
            e = entries.get(n)
            if e is not None and not e["ideas"] and not e.get("skim_ids") and not e.get("merged_into"):   # skims are taught too
                out.append({"code": "ZERO_IDEAS", "module": m, "topic": n, "iids": [], "detail": f"{lec}: the note gave no ideas"})
        folder = vault / "Modules" / m / "Concepts"
        for p in sorted(folder.rglob("*.md")) if folder.exists() else []:
            if p.stem not in on_path and p.stem not in skipped:
                out.append({"code": "NOT_ON_PATH", "module": m, "topic": p.stem, "iids": [],
                            "detail": f"{p.relative_to(vault).as_posix()} is not listed by any lecture"})
        sn = planner.stop_new(vault, m)
        if sn and t >= sn:
            left: dict[str, list[str]] = {}
            for n in on_path - skipped:
                e = entries.get(n)
                for i in (e or {}).get("ideas", []):
                    if (sti.get(i["id"]) or {}).get("state") not in TAUGHT:
                        left.setdefault(n, []).append(i["id"])
            for n, ids in sorted(left.items()):
                out.append({"code": "UNCOVERED_AT_STOP", "module": m, "topic": n, "iids": ids,
                            "detail": f"{len(ids)} idea(s) never taught before new learning stopped"})
    if write:
        f = vault / "Progress" / "flow" / "violations.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"checked_at": t.isoformat(timespec="minutes"), "items": out}, ensure_ascii=False, indent=1),
                     encoding="utf-8")
    return out


def scan_legacy(vault: Path) -> list[dict]:
    """Old Learn progress (learn.json) that would count as done without evidence: test-out passed with no answers,
    an idea cleared with no right answer, a topic cleared with no ideas."""
    from . import session
    old = session.load(vault)
    out = []
    for m, ms in (old.get("modules") or {}).items():
        for topic, ts in (ms.get("topics") or {}).items():
            qs = ts.get("testout_qs") or []
            if ts.get("testout") == "passed" and not any(q.get("right") for q in qs if isinstance(q, dict)):
                out.append({"module": m, "topic": topic, "cause": "test-out passed with no right answers"})
            if ts.get("cleared") and not ts.get("ideas"):
                out.append({"module": m, "topic": topic, "cause": "topic cleared with no ideas"})
            for iid, s in (ts.get("ideas") or {}).items():
                if s.get("cleared") and not s.get("right") and not s.get("streak"):
                    out.append({"module": m, "topic": topic, "iid": iid, "cause": "idea cleared with no right answer"})
    return out


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--vault", default=str(TOOLS.parent))
    a = ap.parse_args()
    v = Path(a.vault)
    items = invariants(v)
    legacy = scan_legacy(v)
    for x in items:
        print(f"{x['code']:<18} {x['module']} / {x['topic']}: {x['detail']}")
    for x in legacy:
        print(f"LEGACY             {x['module']} / {x['topic']}: {x['cause']}")
    print(f"{len(items)} violation(s), {len(legacy)} legacy flag(s)")
    sys.exit(1 if items else 0)
