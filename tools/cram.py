"""Cram plan: learn every released lecture of the exam modules, in parallel, then practise until each exam.

The student (2026-12-04): "I know nothing, I want to cram it all this week and just do practice questions next week",
then: "Learn ST, Maths A and IFP in parallel, weighted by exam date (about 45/30/25 until Wed 9), ST test Thu 10,
finish learning by Sun 13, practice 14-18 Dec, CA after December so ignore. IFP and Maths A exams 17/18 Dec,
treat them both as the 16th for safety." Dates confirmed the same day: Maths A 17 Dec, IFP 18 Dec
(the 16th stays as the be-exam-ready date).

How a day is filled (`plan`):
  - Each module gets a share of the day: the configured weights while a weights period covers the date (45/30/25
    until 9 Dec), otherwise in proportion to the learning it has left; once nothing is left to learn, the share of
    each module with an exam ahead (nearest exam weighted most).
  - Inside its share a module learns its next lectures in teaching order; once it has nothing left to learn, the
    share becomes practice for it (timed drill, mistake retests, a timed mock). Spare time goes to whoever is
    furthest behind its `learn_by` date.
  - `exam` is the date planned for (the safe one); `real_exam` the actual sitting. Practice continues until the
    real exam; the safe date is marked as "be exam-ready".
2026-12-05, the student: "you didn't do it based on what I've already done; be more ambitious: realistically finish
Software Tools in 3 days and the rest in a week; [what I've done] only needs to be in progress". So:
  - learn_by is Mon 7 Dec for Software Tools and Fri 11 Dec for Maths A and IFP, and a day's time is shared by how
    much each module still has to learn per day left before its learn_by (no fixed percentages any more);
  - work already done counts (`covered`): a topic you've had explained (Saved/Explanations), been tested on
    (results.jsonl) or opened in the hub (Progress/Topics seen.json) is covered. A lecture with some topics covered is
    "in progress": it comes first in its module and only its uncovered topics are timed. It is never ticked Studied
    for you: once all its topics are covered it shows as "finish: quick check, then Done".
It is rebuilt from the vault every time (lectures ticked Studied, weak topics from the learner model), so a missed day
or a lecture that went badly just reshuffles what's left. Settings: Progress/cram.json. Plan: Progress/Cram plan.md.

    python tools/cram.py            # print the plan
    python tools/cram.py --write    # also rewrite Progress/Cram plan.md
"""
from __future__ import annotations
import os

import datetime as dt
import json
import re
import sys
from pathlib import Path

VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
SETTINGS = "Progress/cram.json"
NOTE = "Progress/Cram plan.md"
ST, MA, IFP, CA = "Software Tools", "Mathematics A", "Imperative and Functional Programming", "Computer Architecture"

DEFAULTS = {
    "hours": 9,                 # study hours per day (9 from 2026-12-05: "be more ambitious"; ~56 h left to learn by Fri 11)
    "end_of_day": 23.5,         # today only gets the hours left before this (24 h clock)
    "min_per_concept": 8,       # first pass on one topic: read the note, Explain it inline if stuck
    "check_min": 10,            # quick check at the end of each lecture
    "days_off": [],             # ISO dates with no study
    "hours_by_date": {},        # ISO date -> hours, overriding `hours`
    "weights": [],              # [{"until": date, module: pct}] to force a split; empty = by learning left per day
    "modules": {
        ST: {"exam": "2026-12-10", "learn_by": "2026-12-07", "format": "TB1 in-class test: 1 h open-book MCQ, 50% of the unit"},
        MA: {"exam": "2026-12-16", "real_exam": "2026-12-17", "learn_by": "2026-12-11",
             "format": "2 h MCQ, no calculator, one double-sided A4 notes sheet"},   # 17 Dec confirmed by the student
        # 18 Dec confirmed; 25 MCQs, 16 Haskell + 9 C (student, 2026-12-04). "Do Haskell and C in parallel, everything
        # in parallel": the two halves are interleaved so both progress at the same rate and finish together
        IFP: {"exam": "2026-12-16", "real_exam": "2026-12-18", "learn_by": "2026-12-11", "parallel": ["^F", "^C"],
              "format": "MCQ: 25 questions (16 Haskell, 9 C), one A4 notes sheet"},
        CA: {"enabled": False, "exam": None, "learn_by": None, "format": "exam in TB2: left out of the December plan"},
    },
}


def _merge(base: dict, mine: dict) -> dict:
    for k, v in mine.items():
        if k == "modules":
            for m, mv in v.items():
                base["modules"].setdefault(m, {}).update(mv)
        else:
            base[k] = v
    return base


def load_settings(vault: Path = VAULT) -> dict:
    s = json.loads(json.dumps(DEFAULTS))
    p = vault / SETTINGS
    try:
        return _merge(s, json.loads(p.read_text(encoding="utf-8"))) if p.exists() else s
    except ValueError:
        return s


def save_settings(changes: dict, vault: Path = VAULT) -> dict:
    p = vault / SETTINGS
    cur = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"modules": {}}
    cur.setdefault("modules", {})
    _merge(cur, changes)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cur, indent=2), encoding="utf-8")
    return load_settings(vault)


def _d(s) -> dt.date | None:
    return dt.date.fromisoformat(str(s)[:10]) if s else None


def lecture_items(module: str, lectures: list[dict], cfg: dict, covered: set[str] | frozenset = frozenset()) -> list[dict]:
    """The module's lectures still to learn, in order, each with an estimate: uncovered topics × min_per_concept +
    check. Lectures with some topics already covered are marked in progress and timed on what's left."""
    seen, out = set(), []
    for l in lectures:
        if l.get("term") == "TB2":
            continue
        new = [c for c in l.get("concepts", []) if c not in seen]
        seen.update(new)
        if l.get("studied"):
            continue
        done = [c for c in new if c in covered]
        todo = [c for c in new if c not in covered]
        mins = len(todo) * cfg["min_per_concept"] + cfg["check_min"]
        out.append({"kind": "learn", "module": module, "lecture": l["name"], "path": l["path"], "topics": new,
                    "todo": todo, "done": done, "progress": round(len(done) / len(new), 2) if new else 0,
                    "status": "finish" if new and not todo else "in progress" if done else "new",
                    "minutes": max(15 if done else 20, mins)})
    return out


def _in_progress_first(items: list[dict]) -> list[dict]:
    """Lectures with every topic already covered (only the check and Done left) go first; everything else keeps
    teaching order, so a topic opened early in a later lecture doesn't pull that lecture ahead of what it needs."""
    return [i for i in items if i.get("status") == "finish"] + [i for i in items if i.get("status") != "finish"]


DONE = "Progress/Topics done.json"


def covered(vault: Path = VAULT) -> dict[str, dict]:
    """Topics the student has finished: {topic: {how: [...], last: date}}.
    2026-12-06, the student: "whenever I press continue it goes onto the next one when I haven't even finished the
    last one; I still haven't done anything, start from the beginning of Software Tools". So opening a topic or asking
    about it (an explanation) no longer counts. A topic is done when it is ticked Done on its page (Progress/Topics
    done.json: done) or it has a marked answer (results.jsonl: tested), and only after `fresh_start` in Progress/cram.json."""
    out: dict[str, dict] = {}
    since = str(load_settings(vault).get("fresh_start") or "")

    def add(t, how, when):
        if since and str(when or "") < since:
            return
        e = out.setdefault(t, {"how": [], "last": ""})
        if how not in e["how"]:
            e["how"].append(how)
        e["last"] = max(e["last"], str(when or "")[:10])
    try:
        for t, v in json.loads((vault / DONE).read_text(encoding="utf-8")).items():
            add(t, "done", v)
    except (OSError, ValueError):
        pass
    rf = vault / "Progress" / "results.jsonl"
    if rf.exists():   # 2026-12-07, the student: only a pass counts (2/3 right on its last 3 marked answers), not any answer
        marked: dict[str, list] = {}
        for line in rf.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if since and str(r.get("date") or "") < since:
                continue
            for c in r.get("concepts") or []:
                marked.setdefault(c, []).append(r)
        for c, rs in marked.items():
            last = sorted(rs, key=lambda r: str(r.get("date") or ""))[-3:]
            got = sum(float(r.get("marks") or 0) for r in last)
            of = sum(float(r.get("of") or 1) for r in last)
            if of and got / of >= 2 / 3 - 1e-9:
                add(c, "tested", last[-1].get("date"))
    return out


def mark_done(topic: str, done: bool = True, vault: Path = VAULT, when: dt.datetime | None = None) -> dict:
    """Tick (or untick) a topic Done for the cram plan."""
    f = vault / DONE
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if done:
        data[topic] = f"{(when or dt.datetime.now()):%Y-%m-%d %H:%M}"
    else:
        data.pop(topic, None)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(data, indent=1, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    return data


SEEN = "Progress/Topics seen.json"


def mark_seen(topic: str, vault: Path = VAULT, when: dt.datetime | None = None) -> dict:
    """Record that a topic page was opened (first/last time, how many times). Kept as a record only: since 2026-12-06
    opening a topic no longer counts as covering it."""
    f = vault / SEEN
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    now = f"{(when or dt.datetime.now()):%Y-%m-%d %H:%M}"
    e = data.setdefault(topic, {"first": now, "views": 0})
    e["last"], e["views"] = now, e.get("views", 0) + 1
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    tmp.replace(f)
    return e


def interleave(items: list[dict], patterns: list[str] | None) -> list[dict]:
    """Learn a module's strands in parallel (e.g. Haskell `^F` and C `^C`): each step takes the next lecture from the
    strand that is least far through (by minutes), so all strands advance at the same rate and finish together.
    Lectures matching no pattern form one more strand. Teaching order is kept within each strand."""
    if not patterns:
        return items
    strands = [[i for i in items if re.match(p, i["lecture"])] for p in patterns]
    strands.append([i for i in items if not any(re.match(p, i["lecture"]) for p in patterns)])
    strands = [x for x in strands if x]
    total = [sum(i["minutes"] for i in x) for x in strands]
    done, pos, out = [0] * len(strands), [0] * len(strands), []
    while any(pos[k] < len(strands[k]) for k in range(len(strands))):
        k = min((k for k in range(len(strands)) if pos[k] < len(strands[k])), key=lambda k: done[k] / total[k])
        it = strands[k][pos[k]]
        out.append(it)
        done[k] += it["minutes"]
        pos[k] += 1
    return out


def in_sequence(items: list[dict], patterns: list[str] | None) -> list[dict]:
    """Learn a module's strands one after another (student, 2026-12-09: "all of Haskell first, then all of C"):
    every lecture matching the first pattern, then the second, ...; anything matching none comes last."""
    if not patterns:
        return items
    out = []
    for p in patterns:
        out += [i for i in items if re.match(p, i["lecture"]) and i not in out]
    return out + [i for i in items if i not in out]


PRACTICE = [("drill", "Timed drill: exam-style questions, then read every explanation you got wrong"),
            ("mistakes", "Retest your open mistakes (one fresh question each)"),
            ("mock", "Timed mock exam, marked with marks lost by reason")]


def practice_blocks(module: str, mins: int) -> list[dict]:
    split = {"drill": .4, "mistakes": .2, "mock": .4} if mins >= 110 else {"drill": .7, "mistakes": .3}
    out = []
    for kind, what in PRACTICE:
        block = int(mins * split.get(kind, 0)) // 5 * 5
        if block >= 15:
            out.append({"kind": "practice", "module": module, "action": kind, "what": what, "minutes": block})
    return out


def day_cap(cfg: dict, d: dt.date, today: dt.date, now: dt.datetime | None) -> int:
    if str(d) in cfg.get("days_off", []):
        return 0
    cap = round(60 * float(cfg.get("hours_by_date", {}).get(str(d), cfg["hours"])))
    if d == today and now is not None:   # tonight: only what's left of the evening
        cap = min(cap, max(0, round((float(cfg.get("end_of_day", 23.5)) - now.hour - now.minute / 60) * 60)))
    return cap


def plan(mods: dict[str, list[dict]], cfg: dict, today: dt.date, fixes: list[dict] | None = None,
         now: dt.datetime | None = None, covered: set[str] | frozenset | dict = frozenset()) -> dict:
    """mods: module -> lectures (hub.lectures shape). fixes: [{module, topic, path}] weak topics already studied.
    Returns {days: [{date, cap, planned, items, exams}], modules: {summary}, total_left}."""
    mcfg = {m: c for m, c in cfg["modules"].items() if m in mods and c.get("enabled", True)}
    covered = set(covered)
    queues = {m: _in_progress_first((in_sequence(lecture_items(m, mods[m], cfg, covered), mcfg[m]["sequence"]) if mcfg[m].get("sequence") else interleave(lecture_items(m, mods[m], cfg, covered), mcfg[m].get("parallel")))) for m in mcfg}
    learn_by = {m: _d(c.get("learn_by")) or today for m, c in mcfg.items()}
    exam = {m: _d(c.get("exam")) for m, c in mcfg.items()}
    real = {m: _d(mcfg[m].get("real_exam")) or exam[m] for m in mcfg}
    left = {m: sum(i["minutes"] for i in queues[m]) for m in mcfg}
    total_left = sum(left.values())
    last = max([x for x in list(real.values()) + list(learn_by.values()) if x] + [today])
    days, finished = [], {}
    d = today
    while d <= last:
        cap = day_cap(cfg, d, today, now)
        items: list[dict] = []
        sitting = [m for m in mcfg if real[m] == d]
        safe = [m for m in mcfg if exam[m] == d and real[m] != d]
        if sitting:   # the exam itself, getting there and back: 3 h fewer that day, and a short warm-up first
            cap = max(0, cap - 180)
            for m in sitting:
                items += [{"kind": "exam", "module": m, "what": f"{m} exam: {mcfg[m].get('format', '')}", "minutes": 0},
                          {"kind": "practice", "module": m, "action": "drill", "minutes": 20,
                           "what": "Warm-up before the exam: 10 quick questions, no new material"}]
        for m in safe:
            items.append({"kind": "exam", "module": m, "safe": True, "minutes": 0,
                          "what": f"{m}: safety date, be exam-ready today (real exam {real[m]:%a %d %b})"})
        if d == today and fixes:   # topics that went badly: a short re-learn first, before anything new
            items += [{"kind": "fix", "module": f["module"], "topic": f["topic"], "path": f.get("path", ""), "minutes": 15}
                      for f in fixes[:4]]
        free = max(0, cap - sum(i["minutes"] for i in items))
        active = [m for m in mcfg if (queues[m] or (real[m] and d < real[m]))]
        learning = [m for m in active if queues[m]]
        wcfg = next((w for w in cfg.get("weights", []) if d <= _d(w["until"])), None)
        if wcfg and any(m in wcfg for m in active):
            weights = {m: float(wcfg.get(m, 0)) for m in active}
        elif learning:   # what each still has to learn per day left before its learn-by date
            weights = {m: float(left[m]) / max(1, (learn_by[m] - d).days + 1) for m in learning}
        else:   # all learnt: practice, the nearest (planned) exam weighted most, equal when they share a date
            dates = sorted({exam[m] or real[m] for m in active if real[m]})
            weights = {m: float(len(dates) - dates.index(exam[m] or real[m])) for m in active if real[m]}
        tot = sum(weights.values()) or 1
        share = {m: free * w / tot for m, w in weights.items()}
        spare = 0.0
        practice_min: dict[str, float] = {}

        def learn(m: str, budget: float) -> float:
            used = 0.0
            while queues[m] and budget - used > 0 and budget - used >= queues[m][0]["minutes"] * 0.5:
                it = queues[m].pop(0)
                items.append({**it, "late": d > learn_by[m]})
                used += it["minutes"]
                left[m] -= it["minutes"]
                if not queues[m]:
                    finished[m] = str(d)
            return used

        for m in sorted(share, key=lambda m: learn_by[m]):
            b = share[m]
            if queues[m]:
                spare += b - learn(m, b)
            elif real[m] and d < real[m]:
                # learnt early while others still have learning to do: up to 90 min of practice a day (all of its
                # share in the last 2 days before its exam); the rest of its share goes to learning the others
                cap_p = b if (real[m] - d).days <= 2 or not learning else min(b, 90)
                practice_min[m] = practice_min.get(m, 0) + cap_p
                spare += b - cap_p
            else:
                spare += b
        # spare time: first to whoever is furthest behind on learning (earliest learn_by), then practice
        for m in sorted((m for m in mcfg if queues[m]), key=lambda m: learn_by[m]):
            if spare < 15:
                break
            spare -= learn(m, spare)
        if spare >= 15:
            ahead = sorted((m for m in mcfg if not queues[m] and real[m] and d < real[m]), key=lambda m: real[m])
            if ahead:
                practice_min[ahead[0]] = practice_min.get(ahead[0], 0) + spare
        for m, mins in practice_min.items():
            items += practice_blocks(m, int(mins))
        days.append({"date": str(d), "cap": cap, "items": items, "exams": sitting,
                     "planned": sum(i["minutes"] for i in items)})
        d += dt.timedelta(days=1)
    summary = {}
    for m in mcfg:
        todo = lecture_items(m, mods[m], cfg, covered)
        total = sum(1 for l in mods[m] if l.get("term") != "TB2")
        topics_all = [t for i in lecture_items(m, mods[m], cfg) for t in i["topics"]]
        summary[m] = {"exam": str(real[m]) if real[m] else None, "plan_exam": str(exam[m]) if exam[m] else None,
                      "learn_by": str(learn_by[m]), "days_to_exam": (exam[m] - today).days if exam[m] else None,
                      "lectures": total, "studied": total - len(todo), "left_minutes": sum(i["minutes"] for i in todo),
                      "in_progress": sum(1 for i in todo if i.get("done")),
                      "topics_covered": sum(1 for t in topics_all if t in covered), "topics_left": len(topics_all),
                      "finish": finished.get(m) if todo else "done", "unscheduled_minutes": left[m],
                      "on_track": not todo or (m in finished and _d(finished[m]) <= learn_by[m]),
                      "format": mcfg[m].get("format", ""), "unsure": mcfg[m].get("unsure", "")}
    return {"today": str(today), "days": days, "modules": summary, "total_left": total_left, "hours": cfg["hours"],
            "left_out": [m for m, c in cfg["modules"].items() if not c.get("enabled", True)]}


def fmt_min(n: float) -> str:
    h, m = divmod(int(n), 60)
    return f"{h} h {m:02d}" if h else f"{m} min"


def note(p: dict) -> str:
    """The plan as an Obsidian note: status per module, then each day as a checklist (lectures as [[links]])."""
    out = ["---", "tags: [cram]", f"updated: {dt.datetime.now():%Y-%m-%d %H:%M}", "---", "# Cram plan", "",
           "> [!info] Rebuilt by the Study Hub (`tools/cram.py`) whenever you open the Cram page or tick a lecture Studied.",
           "> Learn everything first (in parallel), then practice only. Hours, days off and dates: the hub's Cram page (`Progress/cram.json`).", "",
           "## Where each module stands", "", "| Module | Exam | Learn by | Studied | In progress | Topics covered | Left to learn | On track |",
           "|---|---|---|---|---|---|---|---|"]
    for m, s in p["modules"].items():
        ex = s["exam"] or "TB2"
        if s["plan_exam"] and s["plan_exam"] != s["exam"]:
            ex += f" (planned as {s['plan_exam']})"
        out.append(f"| {m} | {ex} | {s['learn_by']} | {s['studied']}/{s['lectures']} | {s.get('in_progress', 0)} | "
                   f"{s.get('topics_covered', 0)}/{s.get('topics_left', 0)} | {fmt_min(s['left_minutes'])} | "
                   f"{'✅' if s['on_track'] else '❌ learning ends ' + str(s['finish'] or 'after the plan')} |")
    if p.get("left_out"):
        out += ["", f"Left out of this plan: {', '.join(p['left_out'])} (exam after December)."]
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
                verb = {"finish": "Finish", "in progress": "Carry on with"}.get(i.get("status"), "Learn")
                extra = f", {len(i.get('done', []))}/{len(i['topics'])} topics done" if i.get("done") else f", {len(i['topics'])} topics"
                out.append(f"- [ ] {verb} [[{i['lecture']}]] ({i['module']}{extra}, ~{fmt_min(i['minutes'])})"
                           + (" ⚠️ past its learn-by date" if i.get("late") else ""))
            elif i["kind"] == "fix":
                out.append(f"- [ ] Re-learn [[{i['topic']}]] ({i['module']}): it went badly, ~15 min")
            else:
                out.append(f"- [ ] Practise {i['module']}: {i['what']} (~{fmt_min(i['minutes'])})")
        if not day["items"]:
            out.append("- Rest" if not day["cap"] else "- Nothing left to schedule")
    return "\n".join(out) + "\n"


def read_lectures(module: str, vault: Path = VAULT) -> list[dict]:
    """Same shape and order as hub.lectures(), without the hub's dependencies (for the command line and tests)."""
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
    p = plan({m: read_lectures(m) for m in cfg["modules"] if (VAULT / "Modules" / m).exists()}, cfg,
             dt.date.today(), now=dt.datetime.now(), covered=covered())
    print(note(p))
    if "--write" in sys.argv:
        (VAULT / NOTE).write_text(note(p), encoding="utf-8")
