"""Cram plan: learn every released lecture before a per-module "learn by" date, then practise until its exam.

The student (2026-12-04): "I know nothing, I want to cram it all this week and just do practice questions next week."
So the plan has two phases per module:
  1. Learn: every TB1 lecture not yet ticked Studied, in teaching order, spread over the days up to `learn_by`
     (earliest exam first, but every module gets its fair share each day so none is left to the last minute).
  2. Practise: from the day after `learn_by` until the exam: timed drills, mocks/papers, mistake retests.

It is rebuilt from the vault every time (lectures ticked Studied, the learner model's weak topics), so a missed day or a
lecture that went badly just reshuffles what's left: nothing to maintain by hand. Settings live in Progress/cram.json
(hours per day, days off, per-module dates); the plan is written to Progress/Cram plan.md for Obsidian.

    python tools/cram.py            # print today's plan and whether each module is on track
    python tools/cram.py --write    # also rewrite Progress/Cram plan.md
"""
from __future__ import annotations

import datetime as dt
import json
import math
import sys
from pathlib import Path

VAULT = Path(__file__).resolve().parents[1]
SETTINGS = "Progress/cram.json"
NOTE = "Progress/Cram plan.md"

# Defaults chosen 2026-12-04 from the module overviews (see "Decisions" in the plan note). Dates the vault is unsure of
# take the EARLIER one, so the plan is never late: Maths A shows both 14 and 17 Dec, so 14 Dec until confirmed.
DEFAULTS = {
    "hours": 8,                 # study hours per day
    "min_per_concept": 8,       # first pass on one topic: read the note, Explain it if stuck
    "check_min": 10,            # quick check at the end of each lecture
    "days_off": [],             # ISO dates with no study
    "hours_by_date": {},        # ISO date -> hours, overriding `hours`
    "modules": {
        "Software Tools": {"exam": "2026-12-10", "learn_by": "2026-12-07", "format": "1 h open-book MCQ, 50% of the unit"},
        "Mathematics A": {"exam": "2026-12-14", "learn_by": "2026-12-11", "format": "2 h MCQ, no calculator, one A4 notes sheet",
                          "unsure": "the vault also says 17 Dec: check your exam timetable"},
        "Imperative and Functional Programming": {"exam": "2026-12-18", "learn_by": "2026-12-13", "format": "exam (format to confirm)"},
        "Computer Architecture": {"exam": None, "learn_by": "2026-12-13",
                                  "format": "exam in TB2; formative #2 on 11 Dec (0%)", "priority": "last"},
    },
}


def load_settings(vault: Path = VAULT) -> dict:
    s = json.loads(json.dumps(DEFAULTS))
    p = vault / SETTINGS
    if p.exists():
        try:
            mine = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            mine = {}
        for k, v in mine.items():
            if k == "modules":
                for m, mv in v.items():
                    s["modules"].setdefault(m, {}).update(mv)
            else:
                s[k] = v
    return s


def save_settings(changes: dict, vault: Path = VAULT) -> dict:
    p = vault / SETTINGS
    cur = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    for k, v in changes.items():
        if k == "modules":
            for m, mv in v.items():
                cur.setdefault("modules", {}).setdefault(m, {}).update(mv)
        else:
            cur[k] = v
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cur, indent=2), encoding="utf-8")
    return load_settings(vault)


def _d(s) -> dt.date | None:
    return dt.date.fromisoformat(str(s)[:10]) if s else None


def lecture_items(module: str, lectures: list[dict], cfg: dict) -> list[dict]:
    """The module's lectures still to learn, in order, each with an estimate: new topics × min_per_concept + check."""
    seen, out = set(), []
    for l in lectures:
        if l.get("term") == "TB2":
            continue
        new = [c for c in l.get("concepts", []) if c not in seen]
        seen.update(new)
        if l.get("studied"):
            continue
        out.append({"kind": "learn", "module": module, "lecture": l["name"], "path": l["path"], "topics": new,
                    "minutes": max(20, len(new) * cfg["min_per_concept"] + cfg["check_min"])})
    return out


PRACTICE = [("drill", "Timed drill: 20 exam-style questions, then read every explanation you got wrong"),
            ("mistakes", "Retest your open mistakes (one fresh question each)"),
            ("mock", "Mock exam under exam timing, marked with marks lost by reason")]


def plan(mods: dict[str, list[dict]], cfg: dict, today: dt.date, fixes: list[dict] | None = None) -> dict:
    """mods: module -> lectures (hub.lectures shape). fixes: [{module, topic, path}] weak topics already studied.
    Returns {days: [{date, cap, items, exams}], modules: {...summary}, total_left}."""
    mcfg = {m: c for m, c in cfg["modules"].items() if m in mods}
    queues = {m: lecture_items(m, mods[m], cfg) for m in mcfg}
    learn_by = {m: _d(c.get("learn_by")) or today for m, c in mcfg.items()}
    exam = {m: _d(c.get("exam")) for m, c in mcfg.items()}
    last = max([d for d in list(exam.values()) + list(learn_by.values()) if d] + [today])
    # earliest deadline first; "priority: last" modules after every module with an exam
    order = sorted(mcfg, key=lambda m: (mcfg[m].get("priority") == "last", exam[m] or dt.date.max, learn_by[m]))
    left = {m: sum(i["minutes"] for i in queues[m]) for m in mcfg}
    total_left = sum(left.values())
    days, finished, prac_n = [], {}, {m: 0 for m in mcfg}
    d = today
    while d <= last:
        cap = 0 if str(d) in cfg.get("days_off", []) else round(60 * float(cfg.get("hours_by_date", {}).get(str(d), cfg["hours"])))
        items, exams = [], [m for m in mcfg if exam[m] == d]
        if exams:   # the exam itself, getting there and back: 3 h fewer that day, and a short warm-up first
            cap = max(0, cap - 180)
            items += [{"kind": "practice", "module": m, "action": "drill", "minutes": 20,
                       "what": "Warm-up before the exam: 10 quick questions, no new material"} for m in exams]
        if d == today and fixes:   # topics that went badly: a short re-learn first, before new material
            for f in fixes[:4]:
                items.append({"kind": "fix", "module": f["module"], "topic": f["topic"], "path": f.get("path", ""), "minutes": 15})
        free = cap - sum(i["minutes"] for i in items)
        practising = [m for m in mcfg if exam[m] and learn_by[m] < d < exam[m]]
        learning_left = any(queues[m] for m in mcfg)
        # practice gets half the day while there's still learning to do, all of it once there isn't
        prac_min = (free // 2 if learning_left else free) if practising else 0
        learn_min = free - prac_min
        # learn: each module due its fair share (what's left ÷ days left before learn_by), earliest exam first,
        # then any spare time goes to the earliest deadline. Lectures are whole; one may run a little over.
        def take(m: str, budget: int) -> int:
            used = 0
            while queues[m] and budget - used > 0 and budget - used >= queues[m][0]["minutes"] * 0.5:
                it = queues[m].pop(0)
                late = d > learn_by[m]
                items.append({**it, "late": late})
                used += it["minutes"]
                left[m] -= it["minutes"]
                if not queues[m]:
                    finished[m] = str(d)
            return used
        remaining = learn_min
        for m in order:
            if not queues[m] or remaining <= 0:
                continue
            days_to = max(1, (learn_by[m] - d).days + 1)
            fair = math.ceil(left[m] / days_to) if d <= learn_by[m] else left[m]   # overdue: as much as possible
            remaining -= take(m, min(fair, remaining))
        for m in order:
            if remaining <= 0:
                break
            if queues[m]:
                remaining -= take(m, remaining)
        if practising and prac_min > 0:
            # the module with the nearest exam gets the bigger share; the day before an exam is all theirs
            practising.sort(key=lambda m: exam[m])
            eve = [m for m in practising if (exam[m] - d).days == 1]
            shares = {m: prac_min for m in eve[:1]} if eve else \
                {m: prac_min * w // sum(range(1, len(practising) + 1)) for m, w in zip(practising, range(len(practising), 0, -1))}
            for m, mins in shares.items():
                # one block of each kind: drills 40%, mistake retests 20%, a timed mock 40% (it needs ≥ 45 min)
                split = {"drill": .4, "mistakes": .2, "mock": .4} if mins >= 110 else {"drill": .7, "mistakes": .3}
                for kind, what in PRACTICE:
                    block = int(mins * split.get(kind, 0)) // 5 * 5
                    if block >= 15:
                        items.append({"kind": "practice", "module": m, "action": kind, "what": what, "minutes": block})
        for m in exams:
            items.insert(0, {"kind": "exam", "module": m, "what": f"{m} exam: {mcfg[m].get('format', '')}", "minutes": 0})
        days.append({"date": str(d), "cap": cap, "items": items, "exams": exams,
                     "planned": sum(i["minutes"] for i in items)})
        d += dt.timedelta(days=1)
    summary = {}
    for m in mcfg:
        all_items = lecture_items(m, mods[m], cfg)
        total = sum(1 for l in mods[m] if l.get("term") != "TB2")
        sched_by = sum(i["minutes"] for day in days if _d(day["date"]) <= learn_by[m]
                       for i in day["items"] if i["kind"] == "learn" and i["module"] == m)
        need = sum(i["minutes"] for i in all_items)
        summary[m] = {"exam": str(exam[m]) if exam[m] else None, "learn_by": str(learn_by[m]),
                      "days_to_exam": (exam[m] - today).days if exam[m] else None,
                      "lectures": total, "studied": total - len(all_items), "left_minutes": need,
                      "on_track": sched_by >= need, "finish": finished.get(m) if all_items else "done",
                      "unscheduled_minutes": left[m], "format": mcfg[m].get("format", ""), "unsure": mcfg[m].get("unsure", "")}
    return {"today": str(today), "days": days, "modules": summary, "order": order, "total_left": total_left,
            "hours": cfg["hours"]}


def fmt_min(n: int) -> str:
    h, m = divmod(int(n), 60)
    return f"{h} h {m:02d}" if h else f"{m} min"


def note(p: dict) -> str:
    """The plan as an Obsidian note: status per module, then each day as a checklist (lectures as [[links]])."""
    out = ["---", "tags: [cram]", f"updated: {dt.datetime.now():%Y-%m-%d %H:%M}", "---", "# Cram plan", "",
           "> [!info] Rebuilt by the Study Hub (`tools/cram.py`) every time you open the Cram page or tick a lecture.",
           "> Learn everything first, then practice only. Change hours, days off or dates on the hub's Cram page (saved in `Progress/cram.json`).", "",
           "## Where each module stands", "", "| Module | Exam | Learn by | Studied | Left | On track |", "|---|---|---|---|---|---|"]
    for m, s in p["modules"].items():
        out.append(f"| {m} | {s['exam'] or 'TB2'}{' ⚠️' if s['unsure'] else ''} | {s['learn_by']} | {s['studied']}/{s['lectures']} | "
                   f"{fmt_min(s['left_minutes'])} | {'✅' if s['on_track'] else '❌ finishes ' + str(s['finish'] or 'after the plan')} |")
    unsure = [f"- **{m}**: {s['unsure']}" for m, s in p["modules"].items() if s["unsure"]]
    if unsure:
        out += ["", "> [!warning] Dates to confirm", *["> " + u for u in unsure]]
    for day in p["days"]:
        d = dt.date.fromisoformat(day["date"])
        out += ["", f"## {d:%a %d %b}" + (" (today)" if day["date"] == p["today"] else "") + f" · {fmt_min(day['planned'])} of {fmt_min(day['cap'])}"]
        for i in day["items"]:
            if i["kind"] == "exam":
                out.append(f"- 🎯 **{i['what']}**")
            elif i["kind"] == "learn":
                out.append(f"- [ ] Learn [[{i['lecture']}]] ({i['module']}, {len(i['topics'])} topics, ~{fmt_min(i['minutes'])}){' ⚠️ past its learn-by date' if i.get('late') else ''}")
            elif i["kind"] == "fix":
                out.append(f"- [ ] Re-learn [[{i['topic']}]] ({i['module']}): it went badly, ~15 min")
            else:
                out.append(f"- [ ] Practise {i['module']}: {i['what']} (~{fmt_min(i['minutes'])})")
        if not day["items"]:
            out.append("- Rest day" if not day["cap"] else "- Nothing left to schedule: free time")
    return "\n".join(out) + "\n"


def read_lectures(module: str, vault: Path = VAULT) -> list[dict]:
    """Same shape and order as hub.lectures(), without the hub's dependencies (for the command line and tests)."""
    import re
    out = []
    for p in (vault / "Modules" / module / "Lectures").glob("*.md"):
        raw = p.read_text(encoding="utf-8", errors="replace")
        fm = re.match(r"---\r?\n(.*?)\r?\n---", raw, re.S)
        meta = dict(re.findall(r"^(\w+):\s*(.*?)\s*$", fm.group(1), re.M)) if fm else {}
        body = re.search(r"## Concepts covered\r?\n(.*?)(\r?\n## |\Z)", raw, re.S)
        out.append({"name": p.stem, "path": p.relative_to(vault).as_posix(), "term": meta.get("term", "TB1").strip('"') or "TB1",
                    "studied": meta.get("studied", "").strip('"'), "order": meta.get("order", "").strip('"') or "99-" + p.stem,
                    "concepts": re.findall(r"\[\[([^\]|#]+)", body.group(1)) if body else []})
    return sorted(out, key=lambda x: x["order"])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    cfg = load_settings()
    p = plan({m: read_lectures(m) for m in cfg["modules"] if (VAULT / "Modules" / m).exists()}, cfg, dt.date.today())
    print(note(p))
    if "--write" in sys.argv:
        (VAULT / NOTE).write_text(note(p), encoding="utf-8")
