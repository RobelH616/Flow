"""The learner model from the command line.

    python tools/learner/cli.py build                      rebuild Progress/learner/ (model.json + Learner model.md)
    python tools/learner/cli.py show [--module "<Module>"] the model as text (what skills and the tutor read)
    python tools/learner/cli.py explain "<Topic>"          the evidence behind one topic's number
    python tools/learner/cli.py levels [--module "<Module>"] [--topics "A;B"] [--lecture "<Lecture>"] [--focus "A"]
                                                           the 0-5 skill map (computed from the evidence, never stored)
    python tools/learner/cli.py retests [--module "<Module>"]   topics due an unannounced re-test
    python tools/learner/cli.py final --topics "A;B"       did today's final mixed test pass (rows logged --check final)
"""
from __future__ import annotations
import os

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(VAULT / "tools"))
from learner import events, level, model, notes, patterns  # noqa: E402


def current(vault: Path = VAULT, today: dt.date | None = None) -> dict:
    """The model as of now, built fresh from the records (fast: a few hundred notes and a few thousand rows)."""
    evidence = events.load(vault)
    m = model.build(vault, evidence, today)
    m["levels"] = level.all_levels(vault, m, evidence)
    m["patterns"] = patterns.recurring(vault)
    m["misconceptions"] = patterns.catalogue(vault)
    m["how_they_learn"] = notes.text(vault, today)
    return m


def pct(x) -> str:
    return "?" if x is None else f"{round(100 * x)}%"


def text(m: dict, module: str = "", limit: int = 10) -> str:
    """A short, honest summary for prompts and the terminal."""
    ts = {n: t for n, t in m["topics"].items() if not module or t["module"] == module}
    tested = {n: t for n, t in ts.items() if t["now"] is not None}
    lines = [f"Learner model ({m['built']}): {len(tested)} of {len(ts)} topics have evidence."]
    if not tested:
        lines.append("No estimate yet for any topic here: find their level with a short diagnostic before assuming anything.")
    weak = sorted((x for x in tested.items() if x[1]["now"] < model.STRONG), key=lambda x: x[1]["now"])[:limit]
    if weak:
        lines.append("Weakest today (estimate, likely range): " + "; ".join(
            f"{n} {pct(t['now'])} ({pct(t['low'])}-{pct(t['high'])})" for n, t in weak) + ".")
    fading = sorted((x for x in tested.items() if x[1]["fading"]), key=lambda x: x[1]["retention"])[:limit]
    if fading:
        lines.append("Fading (knew it, not seen since): " + "; ".join(
            f"{n} was {pct(t['known'])} on {t['last']}, about {pct(t['now'])} now" for n, t in fading) + ".")
    thin = sorted(n for n, t in tested.items() if t["days"] < 2 and t["known"] >= model.STRONG)
    if thin:
        lines.append("Looks strong but only tested on one day (not yet proof it has stuck): " + ", ".join(thin[:limit]) + ".")
    first = {}
    for n, t in tested.items():
        for p in t["fix_first"]:
            first.setdefault(p, []).append(n)
    if first:
        lines.append("Fix these prerequisites first: " + "; ".join(
            f"{p} ({pct(m['topics'][p]['now']) if m['topics'][p]['now'] is not None else 'untested'}) holds back {', '.join(sorted(v)[:3])}"
            for p, v in sorted(first.items(), key=lambda kv: -len(kv[1]))[:6]) + ".")
    pats = [p for p in m.get("patterns", []) if not module or module in p["modules"]]
    if pats:
        lines.append("Mistakes they repeat across topics: " + "; ".join(
            f"{p['name']} x{p['count']} ({', '.join(p['topics'][:3])}{'; ' + str(p['open']) + ' still open' if p['open'] else ''})"
            for p in pats[:6]) + ".")
    if m.get("how_they_learn"):
        lines.append(m["how_they_learn"])
    if m.get("unmatched"):
        lines.append("Results filed under names with no topic note (fix the names): " + ", ".join(m["unmatched"][:8]) + ".")
    return "\n".join(lines)


def markdown(m: dict) -> str:
    out = ["---", "tags: [progress, learner-model]", f"updated: {m['built']}", "---", "# Learner model", "",
           "_Rebuilt by the hub from marked answers, flashcard reviews and the mistake log. Don't edit: change the "
           "evidence instead. `python tools/learner/cli.py explain \"<Topic>\"` shows where any number comes from._", ""]
    for mod, s in m["modules"].items():
        b = s["bands"]
        out += [f"## {mod}", "",
                f"{s['tested']} of {s['topics']} topics tested: {b['strong']} strong, {b['shaky']} shaky, {b['weak']} weak. "
                f"{s['due']} due, {s['fading']} fading.", ""]
        rows = sorted(((n, t) for n, t in m["topics"].items() if t["module"] == mod and t["now"] is not None), key=lambda x: x[1]["now"])
        if rows:
            out += ["| Topic | Today | Likely range | When tested | Kept | Days of evidence | Due |", "|---|---|---|---|---|---|---|"]
            out += [f"| [[{n}]] | {pct(t['now'])} | {pct(t['low'])}-{pct(t['high'])} | {pct(t['known'])} | {pct(t['retention'])} | "
                    f"{t['days']} | {t['due']} |" for n, t in rows]
            out.append("")
    if m.get("patterns"):
        out += ["## Mistakes repeated across topics", ""]
        out += [f"- **{p['name']}** ({p['what']}): {p['count']} times, {p['open']} open, last {p['last']}. "
                + ", ".join(f"[[{t}]]" for t in p["topics"]) for p in m["patterns"]]
        out.append("")
    return "\n".join(out)


def write(vault: Path = VAULT, today: dt.date | None = None) -> dict:
    m = current(vault, today)
    d = vault / "Progress" / "learner"
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "model.tmp"
    tmp.write_text(json.dumps(m, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(d / "model.json")
    (d / "Learner model.md").write_text(markdown(m), encoding="utf-8")
    return m


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build")
    p = sub.add_parser("show"); p.add_argument("--module", default="")
    p = sub.add_parser("explain"); p.add_argument("topic")
    p = sub.add_parser("levels"); p.add_argument("--module", default=""); p.add_argument("--topics", default="")
    p.add_argument("--lecture", default=""); p.add_argument("--focus", default="")
    p = sub.add_parser("retests"); p.add_argument("--module", default="")
    p = sub.add_parser("final"); p.add_argument("--topics", required=True)
    a = ap.parse_args()
    if a.cmd == "build":
        m = write()
        print(f"wrote Progress/learner/ ({sum(s['tested'] for s in m['modules'].values())} topics with evidence)")
    elif a.cmd == "show":
        print(text(current(), a.module))
    elif a.cmd == "levels":
        m = current()
        names = [t.strip() for t in a.topics.split(";") if t.strip()]
        if a.lecture:
            from learner import path as _path
            names += [n for mod in m["modules"] for lec, (_, listed) in _path.lecture_order(VAULT, mod).items()
                      if a.lecture.lower() in lec.lower() for n in listed]
        if not names:
            names = [n for n, t in m["topics"].items() if not a.module or t["module"] == a.module]
        unknown = [n for n in names if n not in m["levels"]]
        print(level.skill_map(m["levels"], list(dict.fromkeys(names)), a.focus) or "No such topics.")
        if unknown:
            print("No topic note called: " + ", ".join(unknown) + " (use the exact note names)")
    elif a.cmd == "retests":
        m = current()
        rs = level.retests(m, m["levels"], a.module)
        print("\n".join(f"{r['topic']}: level {r['level']}, last checked {r['days']} days ago, about {round(100 * r['retention'])}% retained"
                        for r in rs) or "Nothing is due a re-test.")
    elif a.cmd == "final":
        sys.path.insert(0, str(VAULT / "tools"))
        import results
        r = level.final_result(results.load(VAULT), [t.strip() for t in a.topics.split(";") if t.strip()], dt.date.today().isoformat())
        print(("PASSED" if r["passed"] else "NOT PASSED") + ": " + r["why"])
    else:
        print(model.explain(a.topic, events.load(VAULT)))
