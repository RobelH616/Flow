# /// script
# requires-python = ">=3.11"
# dependencies = ["python-frontmatter>=1.1", "fsrs==6.3.2", "pypdf>=4.0", "pypdfium2>=4.30", "pillow>=10.0", "sympy>=1.13"]
# ///
"""Same-day content pipeline: after the sync writes a new lecture's notes, get it practice-ready.

Per new lecture of a current unit (finished units - Maths A, IFP, Software Tools TB1 - are skipped):
  1. pack       cards.make_pack for each of its topics (verified typed checks)
  2. bank       verified MCQs for ONLY its topics up to TARGET per topic (generate.run_strict: Sonnet draft,
                3 blind Opus solves that must all agree, no two defensible options, not answerable from the stem
                alone, every distractor tied to a misconception, then the unchanged bank gate)
  3. templates  computable topics: template proposals (flow/template_proposer.py) run through the gate
  4. worksheets released worksheet questions mapped to ideas (worksheets.map_idea), served in Practice
  5. papers     lecturer mocks / past papers in the unit's Sources imported once, reserved for mocks (unseen)
  6. prime      a few questions on the NEXT lecture's topics, for its Prime
  7. ready      a one-line notice (Home -> material status)
State: .hub/flow/pipeline.json {"<module>|<lecture>": {steps: {name: "done" | "skipped: why" | "error: ..."}, ready}}.
Throttled: nothing starts once spend passes 80% of the daily cap (spend.prefetch_ok); what's left resumes on the
next sync (the overnight runs). The first run only records the lectures that already exist (no back-fill spend).
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

STATE = ".hub/flow/pipeline.json"
TARGET = 15            # verified bank questions per topic (15-20)
ROUND = 5              # drafted per topic per round
MAX_ROUNDS = 4
PRIME_PER_TOPIC = 2
STEPS = ("pack", "bank", "templates", "worksheets", "papers", "prime", "ready")
PAPER = re.compile(r"(mock|past[ _-]?paper|exam|formative|quiz)", re.I)


def load(vault: Path) -> dict:
    try:
        return json.loads((vault / STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"lectures": {}, "papers": {}, "baseline": ""}


def save(vault: Path, st: dict) -> None:
    f = vault / STATE
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)


def current_units(vault: Path) -> list[str]:
    """Units with teaching not marked finished (Practice's finished setting: Maths A, IFP, Software Tools TB1)."""
    from . import practice
    st = practice.load(vault)
    return [m["name"] for m in practice.active_modules(vault, st | {"show_finished": False}) if not m["finished"]]


def unit_lectures(vault: Path, module: str) -> list[str]:
    """The unit's lecture notes outside its finished part, in teaching order (only released ones exist: release.py)."""
    from . import practice
    fin = practice.load(vault)["finished"].get(module, "")
    lec = practice.lectures(vault, module)
    keep = [n for n, m in lec.items() if not (fin == "all" or (fin and m.get("term") == fin))]
    return sorted(keep, key=lambda n: (lec[n].get("week") or 99, n))


def topics_of(vault: Path, module: str, lecture: str) -> list[str]:
    from . import ideas
    return list(dict.fromkeys(e["topic"] for e in ideas.module_ideas(vault, module) if e.get("lecture") == lecture))


def todo(vault: Path, st: dict | None = None) -> list[tuple[str, str]]:
    st = st or load(vault)
    out = []
    for m in current_units(vault):
        for lec in unit_lectures(vault, m):
            r = st["lectures"].get(f"{m}|{lec}")
            if not r or not r.get("ready"):
                out.append((m, lec))
    return out


def set_baseline(vault: Path, log=print) -> int:
    """First run: every lecture that already exists counts as handled (its questions came from earlier work)."""
    st = load(vault)
    n = 0
    for m, lec in todo(vault, st):
        st["lectures"].setdefault(f"{m}|{lec}", {})["ready"] = "baseline"
        n += 1
    st["baseline"] = dt.date.today().isoformat()
    save(vault, st)
    log(f"pipeline: {n} existing lecture(s) recorded as baseline (no back-fill)")
    return n


# ---------------------------------------------------------------- the steps
def step_pack(vault: Path, module: str, lecture: str, log) -> str:
    from . import cards, ideas
    made = 0
    for t in topics_of(vault, module, lecture):
        entry = ideas.topic_entry(vault, module, t)
        if not entry:
            continue
        p = cards.load_pack(vault, module, t, entry["hash"])
        if p and p.get("version", 1) >= cards.PACK_VERSION:
            continue
        cards.make_pack(vault, module, entry)
        made += 1
    return f"done ({made} pack{'s' if made != 1 else ''} made)"


def _bank_count(vault: Path, module: str, topic: str) -> int:
    from learner import bank
    return sum(1 for i in bank.load(vault, module) if topic in i.get("concepts", []) and not i.get("reserved"))


def step_bank(vault: Path, module: str, lecture: str, log, target: int = TARGET, gen=None) -> str:
    from learner import generate
    from . import spend
    gen = gen or generate.run_strict
    added = 0
    for t in topics_of(vault, module, lecture):
        for _ in range(MAX_ROUNDS):
            have = _bank_count(vault, module, t)
            if have >= target:
                break
            if not spend.prefetch_ok(vault):
                return f"paused: AI spend near the daily cap ({added} added so far)"
            r = gen(vault, module, [t], min(ROUND, target - have), log=log)
            added += r.get("admitted", 0)
            if not r.get("admitted"):
                break   # nothing got through this round: don't keep paying for the same topic
    return f"done ({added} question{'s' if added != 1 else ''} admitted)"


def step_templates(vault: Path, module: str, lecture: str, log, proposer=None) -> str:
    from . import template_proposer
    proposer = proposer or template_proposer.propose
    ts = [t for t in topics_of(vault, module, lecture) if template_proposer.computable(t)]
    if not ts:
        return "skipped: nothing computable in this lecture"
    out = proposer(vault, module, ts, log=log)
    return f"done ({out.get('live', 0)} live of {out.get('written', 0)} proposed)"


def step_worksheets(vault: Path, module: str, lecture: str, log) -> str:
    from . import ideas, worksheets
    sheets = [s for s in worksheets.sheets(vault, module) if s.get("lecture") == lecture and not s.get("unparsed")]
    if not sheets:
        return "skipped: no worksheet for this lecture"
    entries = [e for e in (ideas.topic_entry(vault, module, t) for t in topics_of(vault, module, lecture)) if e]
    f = vault / ".hub" / "flow" / "worksheets" / f"{module}.json"
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    n = 0
    for s in sheets:
        rows = []
        for q, where, core in worksheets.classify(vault, s, entries):
            if where:
                rows.append({"n": q["n"], "topic": where[0], "idea": where[1], "core": core, "stars": q.get("stars", 0)})
        d[s["id"]] = {"lecture": lecture, "name": s["name"], "file": s["file"], "solutions": s.get("solutions", ""),
                      "questions": rows}
        n += len(rows)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
    return f"done ({n} question{'s' if n != 1 else ''} mapped)"


def papers_in(vault: Path, module: str) -> list[str]:
    """Lecturer mocks / past papers in the unit's Sources (indexed PDFs whose names say so)."""
    src = vault / "Modules" / module / "Sources"
    return sorted(p.relative_to(vault).as_posix() for p in src.rglob("*.pdf") if PAPER.search(p.stem)) if src.exists() else []


def step_papers(vault: Path, module: str, lecture: str, log, importer=None) -> str:
    from learner import generate
    from . import spend
    importer = importer or (lambda pdf: generate.import_paper(vault, module, pdf, log=log, reserve="mock"))
    st = load(vault)
    new = [p for p in papers_in(vault, module) if p not in st["papers"]]
    if not new:
        return "skipped: no new lecturer papers"
    n = 0
    for pdf in new:
        if not spend.prefetch_ok(vault):
            return f"paused: AI spend near the daily cap ({n} imported so far)"
        try:
            r = importer(pdf)
            st = load(vault)
            st["papers"][pdf] = {"date": dt.date.today().isoformat(), "admitted": r.get("admitted", 0)}
            save(vault, st)
            n += r.get("admitted", 0)
        except SystemExit as e:   # not in the page index yet: try again on the next sync
            log(f"  {pdf}: {e}")
    return f"done ({n} lecturer question{'s' if n != 1 else ''} kept for mocks)"


def step_prime(vault: Path, module: str, lecture: str, log, gen=None) -> str:
    """The next lecture's Prime needs a few questions on its topics (only if its notes are released)."""
    lecs = unit_lectures(vault, module)
    i = lecs.index(lecture) if lecture in lecs else -1
    if i < 0 or i + 1 >= len(lecs):
        return "skipped: no next lecture released yet"
    nxt = lecs[i + 1]
    have = sum(_bank_count(vault, module, t) for t in topics_of(vault, module, nxt))
    if have >= 5:
        return f"done (next lecture already has {have})"
    return step_bank(vault, module, nxt, log, target=PRIME_PER_TOPIC, gen=gen)


def step_ready(vault: Path, module: str, lecture: str, log) -> str:
    from . import parsons as _p  # noqa: F401  (Parsons cards come from the code files, when a unit has them)
    n = sum(_bank_count(vault, module, t) for t in topics_of(vault, module, lecture))
    return f"{lecture}: practice ready ({n} verified question{'s' if n != 1 else ''})"


RUN = {"pack": step_pack, "bank": step_bank, "templates": step_templates, "worksheets": step_worksheets,
       "papers": step_papers, "prime": step_prime, "ready": step_ready}


def run(vault: Path, log=print, only: str = "", steps=None) -> list[dict]:
    """Work through every lecture that isn't ready. Returns the lectures touched with their step results."""
    from . import spend
    st = load(vault)
    if not st.get("baseline"):
        set_baseline(vault, log)
        return []
    steps = steps or RUN
    out = []
    for m, lec in todo(vault, st):
        if only and m != only:
            continue
        key = f"{m}|{lec}"
        rec = load(vault)["lectures"].get(key) or {"steps": {}, "started": dt.date.today().isoformat()}
        rec.setdefault("steps", {})
        log(f"pipeline: {m} / {lec}")
        for name in STEPS:
            prev = rec["steps"].get(name, "")
            if prev.startswith(("done", "skipped")):
                continue
            if name not in ("worksheets", "ready") and not spend.prefetch_ok(vault):
                rec["steps"][name] = "paused: AI spend near the daily cap"
                break
            try:
                res = steps[name](vault, m, lec, log)
            except Exception as e:   # one bad step must never stop the sync
                res = f"error: {str(e)[:200]}"
            rec["steps"][name] = res
            log(f"  {name}: {res}")
            if name == "ready" and res:
                rec["ready"] = dt.date.today().isoformat()
                rec["notice"] = res
            if res.startswith("paused"):
                break
        st = load(vault)
        st["lectures"][key] = rec
        save(vault, st)
        out.append({"module": m, "lecture": lec, **rec})
        if not spend.prefetch_ok(vault):
            log("pipeline: AI spend near the daily cap: the rest waits for the next sync")
            break
    return out


def notices(vault: Path, days: int = 7) -> list[dict]:
    """The 'ready' lines of the last few days (Home -> material status)."""
    cut = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    st = load(vault)
    out = [{"module": k.split("|", 1)[0], "lecture": k.split("|", 1)[1], "date": r["ready"], "notice": r.get("notice", "")}
           for k, r in st["lectures"].items() if r.get("ready") and r["ready"] != "baseline" and r["ready"] >= cut]
    pending = [{"module": k.split("|", 1)[0], "lecture": k.split("|", 1)[1],
                "waiting": next((f"{n}: {v}" for n, v in r.get("steps", {}).items() if not v.startswith(("done", "skipped"))), "")}
               for k, r in st["lectures"].items() if not r.get("ready")]
    return sorted(out, key=lambda x: x["date"], reverse=True) + pending


if __name__ == "__main__":
    import argparse
    import os
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--module", default="")
    ap.add_argument("--status", action="store_true")
    a = ap.parse_args()
    v = Path(os.environ.get("STUDY_VAULT") or TOOLS.parent)
    if a.status:
        for x in notices(v, 30):
            print(x)
    else:
        run(v, only=a.module)
