"""XP, levels, streaks and the growing world, all computed from what the student actually did.

Nothing is awarded by clicking a button: XP comes from the records the rest of the system already keeps (marked
question parts, flashcard reviews, fixed mistakes, solved practice problems, LeetCode/Codeforces solves, roadmap
tasks and steps, project milestones, GitHub pushes, skills evidence, focused study time). So it can't be
farmed, and it always agrees with the real work. Items without their own timestamp (ticked checkboxes) get the
time they were first seen, kept in .hub/game.json.

The world grows with the level: a seed, a sprout, a tree, a grove, a forest, a village, a town, a city, a
civilisation, and finally a space age. The streak is the run of days with any XP.

    python tools/game.py           # level, streak, XP by source
"""
from __future__ import annotations
import os

import datetime as dt
import json
import re
import sys
import time
from pathlib import Path

VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
sys.path.insert(0, str(Path(__file__).parent))

# what each kind of real work is worth
XP = {"question": 10, "full_marks": 10, "card": 2, "mistake_fixed": 30, "problem": 50, "lc_Easy": 20, "lc_Medium": 40,
      "lc_Hard": 80, "site_item": 15, "cf_base": 20, "roadmap_task": 100, "roadmap_step": 30, "milestone": 60,
      "push_day": 20, "skill": 40, "study_min": 0.5, "build_min": 0.25}
DAILY_MINUTES_CAP = 240     # time XP counts at most 4 hours a day, so a tab left open doesn't level you up

STAGES = [   # (from level, name, what it looks like)
    (0, "Seed", "A seed in fresh soil. Every bit of real work grows it."),
    (2, "Sprout", "The first leaves are out."),
    (4, "Sapling", "A young tree, finding its feet."),
    (7, "Tree", "A proper tree, with roots that hold."),
    (10, "Grove", "Seeds have spread: a small grove."),
    (15, "Forest", "A forest, with life moving through it."),
    (20, "Village", "People have arrived: cabins, a well, smoke from the chimneys."),
    (27, "Town", "A market town with a river crossing."),
    (35, "City", "Towers, streets and lights that stay on at night."),
    (45, "Civilisation", "A great city: domes, bridges, a skyline people travel to see."),
    (60, "Space age", "Rockets on the pads and a ring in orbit. What's next is up to you."),
]


def xp_for_level(level: int) -> int:
    return 80 * level * level


def level_of(xp: float) -> int:
    lv = 0
    while xp_for_level(lv + 1) <= xp:
        lv += 1
    return lv


def _day(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts).date().isoformat()


def _ts(s: str) -> float:
    s = str(s)
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s[:16] if " " in s else s[:10], fmt).timestamp()
        except ValueError:
            pass
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return time.time()


def _jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def events(vault: Path) -> list[dict]:
    """Every XP-earning thing the student has done: {key, ts, xp, kind, label}."""
    state_f = vault / ".hub" / "game.json"
    state = json.loads(state_f.read_text(encoding="utf-8")) if state_f.exists() else {"seen": {}}
    seen = state["seen"]
    now = time.time()
    ev: list[dict] = []

    def add(key, ts, xp, kind, label):
        ev.append({"key": key, "ts": ts, "xp": xp, "kind": kind, "label": label})

    def first_seen(key):
        return seen.setdefault(key, now)

    for i, r in enumerate(_jsonl(vault / "Progress" / "results.jsonl")):
        full = r.get("of") and r.get("marks") == r.get("of")
        add(f"q{i}", _ts(r.get("date", "")), XP["question"] + (XP["full_marks"] if full else 0), "Exam practice",
            f"{r.get('q', 'Question')}: {r.get('marks')}/{r.get('of')}" + (" (full marks)" if full else ""))
    for r in _jsonl(vault / "Progress" / "flashcards" / "reviews.jsonl"):
        if r.get("type") == "review":
            add(f"c{r.get('review_id')}", _ts(r.get("ts", "")), XP["card"], "Flashcards", "Flashcard review")
    mf = vault / "Progress" / "mistakes.json"
    for m in json.loads(mf.read_text(encoding="utf-8")) if mf.exists() else []:
        if m.get("status") == "fixed":
            rt = m.get("retests") or []
            when = _ts(rt[-1].get("date", "")) if rt and isinstance(rt[-1], dict) else first_seen(f"m{m['id']}")
            add(f"m{m['id']}", when, XP["mistake_fixed"], "Mistakes fixed", f"Fixed: {m.get('concept', 'a mistake')}")
    for rd in (vault / "Practice").glob("*/*/README.md"):
        if re.search(r"^status:\s*solved", rd.read_text(encoding="utf-8", errors="replace"), re.M):
            key = f"p{rd.parent.relative_to(vault).as_posix()}"
            add(key, first_seen(key), XP["problem"], "Course coding problems", f"Solved {rd.parent.name}")
    # LeetCode & co.
    try:
        import coding
        cd = coding.load(vault)
        try:
            allq = coding.leetcode_all(vault)
        except Exception:
            allq = {}
        for slug, v in cd["solved"].get("leetcode", {}).items():
            diff = allq.get(slug, {}).get("diff", "Medium")
            add(f"lc{slug}", v["at"], XP[f"lc_{diff}"], "LeetCode", f"LeetCode {diff}: {v.get('title') or slug}")
        for pid, v in cd["solved"].get("codeforces", {}).items():
            add(f"cf{pid}", v["at"], XP["cf_base"] + int((v.get("rating") or 800) - 800) // 20, "Codeforces",
                f"Codeforces {pid}" + (f" ({v['rating']})" if v.get("rating") else ""))
        for site, items in cd["solved"].items():
            if site in ("leetcode", "codeforces"):
                continue
            for pid, v in items.items():
                add(f"s{site}{pid}", v["at"], XP["site_item"], "Other practice sites", f"{site}: {v.get('title') or pid}")
        for day, n in cd["stats"].get("github", {}).get("push_days", {}).items():
            add(f"gh{day}", _ts(day) + 12 * 3600, XP["push_day"], "GitHub", f"Pushed {n} commit{'s' * (n != 1)} to GitHub")
    except Exception:
        pass
    # roadmap tasks, deep-dive steps and project milestones (checkboxes: dated when first seen ticked)
    try:
        import roadmap
        rm = vault / roadmap.NOTE
        if rm.exists():
            for t in roadmap.tasks(rm.read_text(encoding="utf-8")):
                if t["done"]:
                    key = f"r{t['text'][:80]}"
                    add(key, first_seen(key), XP["roadmap_task"], "Roadmap", f"Roadmap: {re.sub(r'[*_`]', '', t['text'])[:70]}")
        for n in (vault / "Roadmap notes").glob("*.md"):
            for t in roadmap.tasks(n.read_text(encoding="utf-8")):
                if t["done"] and t["h2"] == "Steps":
                    key = f"st{n.stem}:{t['text'][:60]}"
                    add(key, first_seen(key), XP["roadmap_step"], "Roadmap", f"{n.stem}: step done")
        for rd in list((vault / "Projects").glob("*/README.md")):
            for t in roadmap.tasks(rd.read_text(encoding="utf-8")):
                if t["done"] and t["h2"] == "Milestones":
                    key = f"ms{rd.parent.name}:{t['text'][:60]}"
                    add(key, first_seen(key), XP["milestone"], "Projects", f"{rd.parent.name}: milestone")
    except Exception:
        pass
    sk = vault / "Progress" / "skills.json"
    for i, e in enumerate(json.loads(sk.read_text(encoding="utf-8")).get("evidence", []) if sk.exists() else []):
        add(f"sk{i}", _ts(e.get("date", "")) + 12 * 3600, XP["skill"] * max(1, e.get("level") or 1) // 2 + 20,
            "Skills", f"Skill: {e.get('skill')} (level {e.get('level')})")
    # focused time, from the hub's activity heartbeat (capped per day)
    try:
        import timelog
        per_day: dict[str, int] = {}
        for r in _jsonl(vault / ".hub" / "activity.jsonl"):
            per_day.setdefault(_day(r["t"]), 0)
            per_day[_day(r["t"])] += 1     # one heartbeat ≈ one active minute
        for day, mins in per_day.items():
            mins = min(mins, DAILY_MINUTES_CAP)
            if mins >= 5:
                add(f"t{day}", _ts(day) + 20 * 3600, round(mins * XP["study_min"]), "Focused time", f"{mins} focused minutes")
        del timelog
    except Exception:
        pass
    state_f.parent.mkdir(exist_ok=True)
    state_f.write_text(json.dumps(state), encoding="utf-8")
    return sorted(ev, key=lambda e: e["ts"])


def streak(days: set[str], today: dt.date | None = None) -> tuple[int, int, bool]:
    """(current streak, best streak, whether today already counts). Yesterday's streak stays alive until midnight."""
    today = today or dt.date.today()
    cur, d = 0, today if today.isoformat() in days else today - dt.timedelta(days=1)
    while d.isoformat() in days:
        cur, d = cur + 1, d - dt.timedelta(days=1)
    best = run = 0
    prev = None
    for s in sorted(days):
        x = dt.date.fromisoformat(s)
        run = run + 1 if prev and (x - prev).days == 1 else 1
        best, prev = max(best, run), x
    return cur, best, today.isoformat() in days


def summary(vault: Path = VAULT) -> dict:
    ev = events(vault)
    total = sum(e["xp"] for e in ev)
    lv = level_of(total)
    days: dict[str, float] = {}
    by_kind: dict[str, float] = {}
    for e in ev:
        days[_day(e["ts"])] = days.get(_day(e["ts"]), 0) + e["xp"]
        by_kind[e["kind"]] = by_kind.get(e["kind"], 0) + e["xp"]
    cur, best, today_done = streak(set(days))
    stage_i = max(i for i, (frm, *_r) in enumerate(STAGES) if lv >= frm)
    frm = STAGES[stage_i][0]
    nxt = STAGES[stage_i + 1][0] if stage_i + 1 < len(STAGES) else None
    lo, hi = xp_for_level(lv), xp_for_level(lv + 1)
    today = dt.date.today().isoformat()
    return {"xp": round(total), "level": lv, "level_xp": round(total - lo), "level_need": hi - lo,
            "stage": stage_i, "stage_name": STAGES[stage_i][1], "stage_desc": STAGES[stage_i][2],
            "stage_progress": 1.0 if nxt is None else round((total - xp_for_level(frm)) / (xp_for_level(nxt) - xp_for_level(frm)), 3),
            "next_stage": {"name": STAGES[stage_i + 1][1], "level": nxt} if nxt is not None else None,
            "stages": [{"level": f, "name": n, "desc": d} for f, n, d in STAGES],
            "streak": cur, "best_streak": best, "today_done": today_done, "today_xp": round(days.get(today, 0)),
            "days": {k: round(v) for k, v in days.items()}, "by_kind": {k: round(v) for k, v in sorted(by_kind.items(), key=lambda kv: -kv[1])},
            "recent": [{"ts": e["ts"], "xp": round(e["xp"]), "label": e["label"], "kind": e["kind"]} for e in ev[-25:][::-1]],
            "xp_table": XP}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    s = summary()
    print(f"Level {s['level']} ({s['stage_name']}) · {s['xp']} XP · streak {s['streak']} (best {s['best_streak']})")
    for k, v in s["by_kind"].items():
        print(f"  {k}: {v}")
