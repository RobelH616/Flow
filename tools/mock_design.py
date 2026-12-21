# /// script
# dependencies = ["pyyaml>=6"]
# ///
"""Personal mock exams: written only when the student presses Generate, and only once a module's lectures are all
learnt (student, 2026-12-04: "make mocks only be written when I press generate after I have learnt everything, so
it's designed to maintain and sharpen my strengths and improve my weaknesses").

How a mock is made (`build`):
  1. GATE      every TB1 lecture of the module is ticked Studied (the cram plan's definition of "learnt").
  2. FORMAT    the module's `Exam blueprint.md`: question count, strands (IFP: 16 Haskell + 9 C), minutes, options,
               scoring, and `past_papers:`, the university's own papers.
  3. UNI       any uni paper not yet in the question bank is imported through the bank's own pipeline
               (`generate.import_paper`: transcribed, solved blind, gated), so the examiners' questions are used too.
  4. DESIGN    from the learner model and the mistake log, every slot gets a topic, a purpose and a difficulty:
                 fix      weak topics and open mistakes (about 45%): aimed at the misconception still open
                 probe    topics learnt but never tested (about 15%): find out where they stand
                 maintain strong topics that are fading (about 25%): retrieval keeps them strong
                 sharpen  strong topics (about 15%): hard questions, to push them further
               inside each strand, at most two questions per topic (three for a very weak one), so it stays broad.
  5. FILL      each slot takes an unseen verified question from the bank (same topic; the trap for their open
               misconception, the examiners' own questions and the right difficulty preferred).
  6. TOP UP    slots the bank can't fill are written by `generate.run` (draft from the lecture pages with their
               mistakes in view, computed check, blind solve, gate) and filled again; anything still empty falls back
               to an unseen question from the same strand, and only then is the mock shortened (and its time scaled).
  7. RENDER    `Papers/<Module>/<date> Personal mock N.md` + `.schemes/<…> - key.json` (tools/mock.py marks it
               instantly) + `.schemes/<…> - design.json`; after marking, a "What this mock was for" section is added
               to the Marked note (`report`).

Questions used in a mock count as seen for Drill too (`bank_history`), so nothing is met "fresh" twice.

    uv run --with python-frontmatter tools/mock_design.py status --module "Software Tools"
    uv run --with python-frontmatter tools/mock_design.py design --module "Software Tools"    # print the plan only
    uv run --with python-frontmatter tools/mock_design.py build  --module "Software Tools"    # the hub runs this
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import random
import re
import sys
import time
import traceback
from pathlib import Path

VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
sys.path.insert(0, str(VAULT / "tools"))

SHARES = {"fix": 0.45, "probe": 0.15, "maintain": 0.25, "sharpen": 0.15}
ORDER = ("fix", "probe", "maintain", "sharpen")
PURPOSE_TEXT = {"fix": "fix a weak spot", "probe": "find out (learnt, never tested)",
                "maintain": "keep a strong topic from fading", "sharpen": "push a strong topic further"}
DEFAULT_QUESTIONS = 30          # when the blueprint doesn't confirm a length
STATE_DIR = ".hub/mockgen"


# ---------------------------------------------------------------- 1. gate
def learnt(vault: Path, module: str) -> dict:
    """Has every TB1 lecture of the module been ticked Studied?"""
    import cram
    ls = [l for l in cram.read_lectures(module, vault) if l.get("term") != "TB2"]
    missing = [l["name"] for l in ls if not l.get("studied")]
    return {"ok": bool(ls) and not missing, "studied": len(ls) - len(missing), "total": len(ls), "missing": missing}


# ---------------------------------------------------------------- 2. format
def blueprint(vault: Path, module: str) -> dict:
    """The parts of `Exam blueprint.md` a mock needs, with safe defaults for anything unconfirmed."""
    import yaml
    f = vault / "Modules" / module / "Exam blueprint.md"
    meta = {}
    if f.exists():
        m = re.match(r"---\r?\n(.*?)\r?\n---", f.read_text(encoding="utf-8"), re.S)
        meta = (yaml.safe_load(m.group(1)) if m else {}) or {}
    mk = meta.get("mock") or {}
    n = mk.get("questions")
    confirmed = isinstance(n, int)
    n = n if confirmed else DEFAULT_QUESTIONS
    strands = meta.get("strands") or [{"name": module, "lectures": ".*", "questions": n}]
    if sum(int(s["questions"]) for s in strands) != n:   # strands are the truth when they disagree
        n = sum(int(s["questions"]) for s in strands)
    sc = {"correct": 1, "abstain": 0, "wrong": 0, "abstain_letter": "", "penalty_if_confirmed": 0}
    for k, v in (meta.get("scoring") or {}).items():
        if isinstance(v, (int, float)) or k == "abstain_letter":
            sc[k] = v
    opts = str(mk.get("options", ""))
    if not sc["abstain_letter"] and re.search(r"\bE\b.*do not want any marks", opts, re.I):
        sc["abstain_letter"], sc["penalty_if_confirmed"] = "E", 1
    minutes = mk.get("minutes") if isinstance(mk.get("minutes"), int) else 2 * n
    return {"questions": n, "confirmed": confirmed, "strands": strands, "minutes": minutes,
            "marks_per_question": mk.get("marks_per_question") if isinstance(mk.get("marks_per_question"), int) else 1,
            "scoring": sc, "book": str(mk.get("book", "")), "past_papers": list(meta.get("past_papers") or []),
            "assessment": str(meta.get("assessment", ""))}


# ---------------------------------------------------------------- 4. design
def _open_mistakes(mistakes: list[dict], module: str) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for m in mistakes:
        if m.get("module") == module and m.get("status") != "fixed":
            out.setdefault(m.get("concept", ""), []).append(m)
    return out


def classify(t: dict, open_ms: list[dict], today: dt.date) -> str:
    now = t.get("now")
    if now is None:
        return "probe"
    if open_ms or now < 0.6:
        return "fix"
    if t.get("fading") or (t.get("retention") is not None and t["retention"] < 0.8) or (t.get("due") and t["due"] <= today.isoformat()):
        return "maintain"
    if now >= 0.8:
        return "sharpen"
    return "fix"                                  # 60-80% and holding: still worth strengthening


def _priority(purpose: str, t: dict, open_ms: list[dict], alive: set[str]) -> float:
    now = t.get("now")
    if purpose == "fix":
        live = any(m.get("misconception") in alive or m.get("pattern") in alive for m in open_ms)
        return (1 - (now if now is not None else 0.45)) + 0.3 * min(len(open_ms), 3) + (0.3 if live else 0)
    if purpose == "probe":
        return len(t.get("unlocks") or []) + 0.1
    if purpose == "maintain":
        return 1 - (t.get("retention") if t.get("retention") is not None else 0.8)
    return now or 0


def _counts(k: int, available: dict[str, int]) -> dict[str, int]:
    """Split k slots over the purposes by SHARES (largest remainder), never more than a purpose can hold; what one
    can't hold spills to the next in ORDER, then anywhere with room."""
    raw = {p: k * SHARES[p] for p in ORDER}
    c = {p: int(raw[p]) for p in ORDER}
    for p in sorted(ORDER, key=lambda p: -(raw[p] - c[p]))[: k - sum(c.values())]:
        c[p] += 1
    spill = 0
    for p in ORDER:
        if c[p] > available.get(p, 0):
            spill += c[p] - available.get(p, 0)
            c[p] = available.get(p, 0)
    for p in ORDER:
        room = available.get(p, 0) - c[p]
        take = min(room, spill)
        c[p] += take
        spill -= take
    return c


def design(model: dict, mistakes: list[dict], alive: set[str], module: str, bp: dict, today: dt.date,
           rng: random.Random | None = None, only: set[str] | None = None, boost: dict[str, float] | None = None) -> dict:
    """Slots for one mock: [{n, strand, topic, purpose, difficulty, misconception}], plus what didn't fit.
    only: just these topics (a term-time mock: what has been taught so far); boost: extra priority per topic (the mock
    series' drivers: relapses, confident misses, root concepts, coverage gaps)."""
    rng = rng or random.Random()
    boost = boost or {}
    opens = _open_mistakes(mistakes, module)
    topics = {n: t for n, t in model["topics"].items() if t.get("module") == module and (only is None or n in only)}
    slots, notes = [], []
    for s in bp["strands"]:
        k = int(s["questions"])
        mine = {n: t for n, t in topics.items() if re.match(s.get("lectures", ".*"), t.get("lecture") or "")}
        if not mine:
            if only is None:
                notes.append(f"{s['name']}: no topics found for lectures matching {s.get('lectures')!r}")
            continue
        by_p: dict[str, list[tuple[float, str]]] = {p: [] for p in ORDER}
        for n, t in mine.items():
            p = classify(t, opens.get(n, []), today)
            by_p[p].append((_priority(p, t, opens.get(n, []), alive) + boost.get(n, 0) + rng.uniform(0, 0.05), n))
        for p in ORDER:
            by_p[p].sort(reverse=True)

        def cap(p: str, n: str) -> int:
            if p != "fix":
                return 1
            now = mine[n].get("now")
            return 3 if now is not None and now < 0.3 else 2
        avail = {p: sum(cap(p, n) for _, n in by_p[p]) for p in ORDER}
        counts = _counts(k, avail)
        if sum(counts.values()) < k:   # every topic used to its cap: allow one more each, weakest first
            notes.append(f"{s['name']}: only {len(mine)} topics for {k} questions, so some appear more often")
        for p in ORDER:
            given: dict[str, int] = {}
            want = counts[p]
            while want > 0 and by_p[p]:
                progressed = False
                for _, n in by_p[p]:
                    if want <= 0:
                        break
                    if given.get(n, 0) >= cap(p, n):
                        continue
                    given[n] = given.get(n, 0) + 1
                    want -= 1
                    progressed = True
                    t, nth = mine[n], given[n]
                    now = t.get("now")
                    diff = {"fix": 1 if (now is not None and now < 0.35) else 2, "probe": 2, "maintain": 2, "sharpen": 3}[p]
                    diff = min(3, diff + nth - 1)          # a second question on the same weak topic steps up
                    ms = sorted(opens.get(n, []), key=lambda m: m.get("date", ""), reverse=True)
                    mis = next((m.get("misconception") or m.get("pattern") for m in ms if m.get("misconception") or m.get("pattern")), "")
                    slots.append({"strand": s["name"], "topic": n, "purpose": p, "difficulty": diff, "misconception": mis or "",
                                  "lecture": t.get("lecture", ""), "now": now})
                if not progressed:
                    break
        short = k - sum(1 for x in slots if x["strand"] == s["name"])
        while short > 0:                               # tiny strand: repeat the weakest topics
            pool = sorted(mine, key=lambda n: (mine[n].get("now") if mine[n].get("now") is not None else 0.45))
            n = pool[short % len(pool)]
            slots.append({"strand": s["name"], "topic": n, "purpose": classify(mine[n], opens.get(n, []), today),
                          "difficulty": 2, "misconception": "", "lecture": mine[n].get("lecture", ""), "now": mine[n].get("now")})
            short -= 1
    for i, x in enumerate(slots, 1):
        x["n"] = i
    return {"module": module, "slots": slots, "notes": notes,
            "counts": {p: sum(1 for x in slots if x["purpose"] == p) for p in ORDER}}


# ---------------------------------------------------------------- 5. fill
def from_outline(model: dict, mistakes: list[dict], module: str, bp: dict, rows: list[dict]) -> dict:
    """Slots from an outline the student reviewed (tools/outline.py): their topics, order, purposes and counts; the
    difficulty and target misconception are set the same way design() sets them."""
    opens = _open_mistakes(mistakes, module)
    topics = {n: t for n, t in model["topics"].items() if t.get("module") == module}
    strand_of = lambda lec: next((s["name"] for s in bp["strands"] if re.match(s.get("lectures", ".*"), lec or "")), bp["strands"][0]["name"] if bp["strands"] else "")
    slots = []
    for r in rows:
        t = topics.get(r["topic"])
        if not t:
            continue
        now = t.get("now")
        ms = sorted(opens.get(r["topic"], []), key=lambda m: m.get("date", ""), reverse=True)
        mis = next((m.get("misconception") or m.get("pattern") for m in ms if m.get("misconception") or m.get("pattern")), "")
        for nth in range(1, int(r["n"]) + 1):
            p = r["purpose"]
            diff = {"fix": 1 if (now is not None and now < 0.35) else 2, "probe": 2, "maintain": 2, "sharpen": 3}[p]
            slots.append({"strand": strand_of(t.get("lecture")), "topic": r["topic"], "purpose": p, "difficulty": min(3, diff + nth - 1),
                          "misconception": mis or "", "lecture": t.get("lecture", ""), "now": now})
    for i, x in enumerate(slots, 1):
        x["n"] = i
    return {"module": module, "slots": slots, "notes": ["built from the outline you reviewed"],
            "counts": {p: sum(1 for x in slots if x["purpose"] == p) for p in ORDER}}


def bank_history(vault: Path, rows: list[dict], module: str) -> dict[str, list[dict]]:
    """bank.history plus the bank questions answered inside personal mocks (results rows carry the mock's Q ids)."""
    from learner import bank
    hist = bank.history(rows, module)
    by_paper: dict[str, dict[str, str]] = {}
    for kf in (vault / "Papers" / module / ".schemes").glob("* - key.json"):
        try:
            key = json.loads(kf.read_text(encoding="utf-8"))
        except ValueError:
            continue
        ids = {q: v["bank_id"] for q, v in key.get("questions", {}).items() if v.get("bank_id")}
        if ids:
            by_paper[f"Papers/{module}/{kf.name[:-len(' - key.json')]}.md"] = ids
    for r in rows:
        bid = by_paper.get(r.get("paper", ""), {}).get(r.get("q", ""))
        if bid:
            hist.setdefault(bid, []).append(r)
    return hist


def used_in_mocks(vault: Path, module: str) -> set[str]:
    """Bank questions already placed in a personal mock (answered or not): never reused in another mock."""
    out = set()
    for kf in (vault / "Papers" / module / ".schemes").glob("* - key.json"):
        try:
            out |= {v["bank_id"] for v in json.loads(kf.read_text(encoding="utf-8")).get("questions", {}).values() if v.get("bank_id")}
        except ValueError:
            pass
    return out


def fill(slots: list[dict], items: list[dict], seen: set[str], rng: random.Random | None = None) -> tuple[list[dict], list[dict]]:
    """Give each slot an unseen verified question on its topic. Returns (filled, missing)."""
    rng = rng or random.Random()
    taken = set(seen)
    filled, missing = [], []
    for s in sorted(slots, key=lambda s: (ORDER.index(s["purpose"]), -bool(s["misconception"]))):
        best, score = None, -1e9
        for i in items:
            if i["id"] in taken or s["topic"] not in i.get("concepts", []):
                continue
            traps = i.get("traps") or {}
            sc = -abs(int(i.get("difficulty", 2)) - s["difficulty"]) + rng.uniform(0, 0.3)
            if s["misconception"] and any(s["misconception"] in (tr.get("misconception"), tr.get("pattern")) for tr in traps.values()):
                sc += 3
            if i.get("origin") == "lecturer":
                sc += 1.5
            if len(i.get("concepts", [])) > 1:
                sc -= 0.2
            if sc > score:
                best, score = i, sc
        if best:
            taken.add(best["id"])
            filled.append({**s, "item": best})
        else:
            missing.append(s)
    return filled, missing


def fallback(missing: list[dict], items: list[dict], seen: set[str], strand_of) -> tuple[list[dict], list[dict]]:
    """Still empty after topping up: an unseen question from the same strand (nearest difficulty) instead."""
    taken = set(seen)
    filled, left = [], []
    for s in missing:
        pool = [i for i in items if i["id"] not in taken and any(strand_of(c) == s["strand"] for c in i.get("concepts", []))]
        if not pool:
            left.append(s)
            continue
        i = min(pool, key=lambda i: abs(int(i.get("difficulty", 2)) - s["difficulty"]))
        taken.add(i["id"])
        filled.append({**s, "item": i, "topic": i["concepts"][0], "fallback": True})
    return filled, left


# ---------------------------------------------------------------- 7. render
def _order(filled: list[dict], strands: list[dict], rng: random.Random) -> list[dict]:
    """Strand by strand (as the blueprint lists them); inside a strand shuffled, with no topic twice in a row."""
    out = []
    for s in strands:
        qs = [f for f in filled if f["strand"] == s["name"]]
        rng.shuffle(qs)
        for _ in range(len(qs) * 2):
            clash = next((i for i in range(1, len(qs)) if qs[i]["topic"] == qs[i - 1]["topic"]), None)
            if clash is None:
                break
            j = rng.randrange(len(qs))
            qs[clash], qs[j] = qs[j], qs[clash]
        out += qs
    return out


def paper_name(vault: Path, module: str, today: dt.date) -> str:
    n = 1 + sum(1 for _ in (vault / "Papers" / module).glob("* Personal mock *.md") if " - Marked" not in _.name)
    while (vault / "Papers" / module / f"{today} Personal mock {n}.md").exists():
        n += 1
    return f"{today} Personal mock {n}"


def render(module: str, name: str, filled: list[dict], bp: dict, d: dict, today: dt.date,
           rng: random.Random | None = None) -> tuple[str, dict]:
    rng = rng or random.Random()
    qs = _order(filled, bp["strands"], rng)
    mpq = bp["marks_per_question"]
    sc = bp["scoring"]
    minutes = max(5, round(bp["minutes"] * len(qs) / bp["questions"])) if bp["questions"] else bp["minutes"]
    counts = {p: sum(1 for q in qs if q["purpose"] == p) for p in ORDER}
    topics_by = {p: sorted({q["topic"] for q in qs if q["purpose"] == p}) for p in ORDER}
    lines = ["---", f"module: {module}", "type: mock", "design: personal", f"generated: {today}", f"time_limit: {minutes} min",
             f"total_marks: {len(qs) * mpq}", "status: ready", "score:", f'scheme: "[[{name} - key.json]]"',
             "tags: [paper, mock, personal-mock]", "---", f"# {name}", "",
             f"A mock in the real {module} format ({bp['assessment'] or 'see the exam blueprint'}), built from your own results. "
             f"**{len(qs)} questions, {minutes} minutes**, {mpq} mark each. Write one letter in each answer box."
             + (f" **{sc['abstain_letter']}** means \"I do not want any marks\"." if sc.get("abstain_letter") else "")
             + (" Closed book apart from your notes sheet." if "sheet" in bp["book"] else ""), ""]
    if len(qs) < bp["questions"]:
        lines += [f"> [!warning] Shorter than the real exam ({len(qs)} of {bp['questions']}): not enough verified questions "
                  "could be found or written for the rest, so the time is scaled to match.", ""]
    if not bp["confirmed"]:
        lines += [f"> [!note] The real exam's length isn't confirmed, so this uses {bp['questions']} questions.", ""]
    lines += ["> [!info]- How it was built for you (open after you've finished if you'd rather not know)"]
    for p in ORDER:
        if counts[p]:
            lines.append(f"> - **{counts[p]} to {PURPOSE_TEXT[p]}**: {', '.join(f'[[{t}]]' for t in topics_by[p])}")
    lines.append("")
    key = {"scoring": sc, "design": f"{name} - design.json", "generated": str(today), "questions": {}}
    strand_now = None
    for i, q in enumerate(qs, 1):
        it = q["item"]
        if len(bp["strands"]) > 1 and q["strand"] != strand_now:
            strand_now = q["strand"]
            lines += [f"## Part: {strand_now}", ""]
        lines += [f"### Q{i} ({mpq} mark{'s' if mpq != 1 else ''})", it["stem"].strip(), ""]
        for letter in sorted(it["options"]):
            lines.append(f"{letter}) {it['options'][letter]}")
        if sc.get("abstain_letter") and sc["abstain_letter"] not in it["options"]:
            lines.append(f"{sc['abstain_letter']}) I do not want any marks")
        lines += ["", "**Answer:**", f"<!-- answer:Q{i} -->", "", "<!-- /answer -->", ""]
        key["questions"][f"Q{i}"] = {"answer": it["answer"], "concepts": it.get("concepts", [])[:3], "marks": mpq,
                                     "explain": it.get("explain", ""), "traps": it.get("traps") or {},
                                     "question": it["stem"][:300], "bank_id": it["id"], "origin": it.get("origin", ""),
                                     "purpose": q["purpose"], "topic": q["topic"], "strand": q["strand"],
                                     "source": it.get("source", {})}
    return "\n".join(lines) + "\n", key


# ---------------------------------------------------------------- after marking
def report(key: dict, out: dict, design_doc: dict | None = None) -> str:
    """'What this mock was for': marks per purpose, and what each result means for the next one."""
    rows = {r["q"]: r for r in out.get("rows", [])}
    by: dict[str, list[tuple[str, dict, dict]]] = {p: [] for p in ORDER}
    for qid, q in key.get("questions", {}).items():
        if q.get("purpose") in by and qid in rows:
            by[q["purpose"]].append((qid, q, rows[qid]))
    lines = ["", "## What this mock was for", "", "| Purpose | Marks | |", "|---|---|---|"]
    verdict = {"fix": ("still weak", "fixed today"), "probe": ("new gaps found", "already solid"),
               "maintain": ("slipping", "held"), "sharpen": ("missed a hard one", "sharpened")}
    for p in ORDER:
        if not by[p]:
            continue
        got = sum(r["marks"] for _, _, r in by[p])
        of = sum(r["of"] for _, _, r in by[p])
        lines.append(f"| {PURPOSE_TEXT[p]} | {got}/{of} | {verdict[p][1] if got == of else verdict[p][0]} |")
    for p, title in (("fix", "Weak spots still open"), ("probe", "New gaps (learnt, but wrong when first tested)"),
                     ("maintain", "Strong topics that slipped"), ("sharpen", "Hard questions missed on strong topics")):
        bad = sorted({q["topic"] for _, q, r in by[p] if r["status"] != "correct"})
        if bad:
            lines += ["", f"**{title}:** " + ", ".join(f"[[{t}]]" for t in bad)]
    good = sorted({q["topic"] for _, q, r in by["fix"] if r["status"] == "correct"})
    if good:
        lines += ["", "**Weak spots answered right today:** " + ", ".join(f"[[{t}]]" for t in good)
                  + " (one right answer isn't fixed yet: the next mock asks again from another angle)."]
    lines += ["", "The next mock you generate is designed from these results: wrong answers become fix questions aimed at "
              "the same misconception, and topics you held move to maintain/sharpen."]
    return "\n".join(lines) + "\n"


def append_report(paper: Path, out: dict, key: dict):
    if not key.get("design"):
        return
    marked = paper.parent / f"{paper.stem} - Marked.md"
    if marked.exists():
        marked.write_text(marked.read_text(encoding="utf-8").rstrip("\n") + "\n" + report(key, out), encoding="utf-8")


# ---------------------------------------------------------------- the whole build (the hub runs it as a subprocess)
def _slug(module: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", module.lower()).strip("-")


def state_file(vault: Path, module: str) -> Path:
    return vault / STATE_DIR / f"{_slug(module)}.json"


def read_state(vault: Path, module: str) -> dict:
    f = state_file(vault, module)
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def running(vault: Path, module: str, stale_after: int = 3 * 3600) -> bool:
    s = read_state(vault, module)
    return s.get("state") == "running" and time.time() - s.get("heartbeat", s.get("started", 0)) < stale_after


class Progress:
    def __init__(self, vault: Path, module: str):
        self.f = state_file(vault, module)
        self.f.parent.mkdir(parents=True, exist_ok=True)
        self.s = {"module": module, "state": "running", "started": time.time(), "heartbeat": time.time(), "steps": [], "pid": os.getpid()}
        self._save()

    def _save(self):
        tmp = self.f.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.s, indent=1), encoding="utf-8")
        tmp.replace(self.f)

    def step(self, text: str):
        print(text, flush=True)
        self.s["steps"].append(f"{dt.datetime.now():%H:%M} {text}")
        self.s["steps"] = self.s["steps"][-40:]
        self.s["heartbeat"] = time.time()
        self._save()

    def done(self, **kw):
        self.s.update(kw, finished=time.time(), heartbeat=time.time())
        self._save()


def _imported(items: list[dict], pdf: str) -> bool:
    return any((i.get("source") or {}).get("path") == pdf and i.get("origin") == "lecturer" for i in items)


def build(vault: Path, module: str, *, force: bool = False, generator=None, importer=None, model_fn=None,
          today: dt.date | None = None, rng: random.Random | None = None, log=print, only: set[str] | None = None,
          boost: dict[str, float] | None = None, exclude: set[str] = frozenset(), questions: int | None = None,
          extra_items=None, outline: list[dict] | None = None) -> dict:
    """Make one personal mock. generator(topics, per_topic) / importer(pdf) / model_fn() are injectable for tests."""
    from learner import bank
    import mistakes as mistake_log
    import results
    today, rng = today or dt.date.today(), rng or random.Random()
    gate = learnt(vault, module)
    if not gate["ok"] and not force:
        raise PermissionError(f"Learn every lecture first: {gate['studied']}/{gate['total']} studied "
                              f"(next: {', '.join(gate['missing'][:3])}).")
    bp = blueprint(vault, module)
    if questions and questions < bp["questions"]:   # a shorter mock (the series in term): strands scaled, time too
        f = questions / bp["questions"]
        bp["strands"] = [{**x, "questions": max(1, round(int(x["questions"]) * f))} for x in bp["strands"]]
        bp["minutes"] = max(5, round(bp["minutes"] * sum(int(x["questions"]) for x in bp["strands"]) / bp["questions"]))
        bp["questions"] = sum(int(x["questions"]) for x in bp["strands"])
    log(f"Format: {bp['questions']} questions, {bp['minutes']} min, strands: "
        + ", ".join(f"{s['name']} {s['questions']}" for s in bp["strands"]))

    if importer is None:
        def importer(pdf):
            from learner import generate
            return generate.import_paper(vault, module, pdf, log=log)
    if generator is None:
        def generator(topics, per_topic):
            from learner import generate
            return generate.run(vault, module, topics, per_topic=per_topic, log=log)
    if model_fn is None:
        def model_fn():
            from learner import cli
            return cli.write(vault)

    more_items = extra_items or (lambda: [])   # e.g. live template variants (computed answers), alongside the bank
    items = bank.load(vault, module) + more_items()
    for pdf in bp["past_papers"]:
        if not (vault / pdf).exists():
            log(f"Uni paper not in the vault yet: {pdf}")
        elif not _imported(items, pdf):
            log(f"Bringing in the uni's own questions from {Path(pdf).name} (transcribed, solved blind, gated)…")
            try:
                r = importer(pdf)
                log(f"  {r.get('admitted', 0)} of {r.get('drafted', 0)} admitted")
            except (Exception, SystemExit) as e:   # noqa: BLE001  (a paper that can't be read must not stop the mock)
                log(f"  couldn't import it: {e}")
            items = bank.load(vault, module) + more_items()

    m = model_fn()
    ms = mistake_log.load(vault)
    alive = bank.alive_labels(vault)
    d = from_outline(m, ms, module, bp, outline) if outline else design(m, ms, alive, module, bp, today, rng, only=only, boost=boost)
    log("Design: " + ", ".join(f"{d['counts'][p]} {p}" for p in ORDER if d["counts"][p]))
    for n in d["notes"]:
        log(f"  note: {n}")
    rows = results.load(vault)
    seen = set(bank_history(vault, rows, module)) | used_in_mocks(vault, module) | set(exclude)
    filled, missing = fill(d["slots"], items, seen, rng)
    log(f"From the verified bank: {len(filled)} of {len(d['slots'])} questions")
    for rnd in (1, 2):
        if not missing:
            break
        need: dict[str, int] = {}
        for s in missing:
            need[s["topic"]] = need.get(s["topic"], 0) + 1
        topics = sorted(need, key=lambda t: -need[t])
        log(f"Writing new verified questions for {len(topics)} topic{'s' if len(topics) != 1 else ''} (round {rnd}; "
            f"each is drafted from the lecture pages, solved blind and gated: a few minutes per two topics)…")
        try:
            r = generator(topics, min(4, max(need.values()) + rnd))
            log(f"  {r.get('admitted', 0)} admitted of {r.get('drafted', 0)} drafted")
        except Exception as e:   # noqa: BLE001  (e.g. the usage limit: keep what was admitted)
            log(f"  writing stopped: {e}")
        items = bank.load(vault, module) + more_items()
        more, missing = fill(missing, items, seen | {f["item"]["id"] for f in filled}, rng)
        filled += more
    if missing:
        strand_of = {n: s["name"] for s in bp["strands"] for n, t in m["topics"].items()
                     if t.get("module") == module and re.match(s.get("lectures", ".*"), t.get("lecture") or "")}.get
        more, missing = fallback(missing, items, seen | {f["item"]["id"] for f in filled}, strand_of)
        filled += more
        if more:
            log(f"  {len(more)} slot{'s' if len(more) != 1 else ''} used another topic from the same part instead")
    if not filled:
        raise RuntimeError("No verified questions could be found or written for this module.")
    if missing:
        log(f"  {len(missing)} question{'s' if len(missing) != 1 else ''} short: the mock is shortened and its time scaled")

    name = paper_name(vault, module, today)
    text, key = render(module, name, filled, bp, d, today, rng)
    problems = validate(text, key, bp)
    if problems:
        raise RuntimeError("The mock failed its own checks: " + "; ".join(problems[:5]))
    pdir = vault / "Papers" / module
    (pdir / ".schemes").mkdir(parents=True, exist_ok=True)
    (pdir / ".schemes" / f"{name} - key.json").write_text(json.dumps(key, indent=1, ensure_ascii=False), encoding="utf-8")
    (pdir / ".schemes" / f"{name} - design.json").write_text(json.dumps(
        {**{k: v for k, v in d.items() if k != "slots"}, "slots": [{k: v for k, v in s.items() if k != "item"} for s in d["slots"]],
         "filled": [{"q": q, "bank_id": v["bank_id"], "purpose": v["purpose"], "topic": v["topic"]} for q, v in key["questions"].items()],
         "short": len(missing), "blueprint": bp}, indent=1, ensure_ascii=False), encoding="utf-8")
    (pdir / f"{name}.md").write_text(text, encoding="utf-8")
    log(f"Ready: {name} ({len(key['questions'])} questions)")
    return {"paper": f"Papers/{module}/{name}.md", "questions": len(key["questions"]), "short": len(missing), "counts": d["counts"]}


def validate(text: str, key: dict, bp: dict) -> list[str]:
    """The paper and its key must agree before anything is saved."""
    import mock
    probs = []
    boxes = list(mock.ANSWER.finditer(text))
    ids = [b["id"] for b in boxes]
    if ids != list(key["questions"]):
        probs.append("answer boxes and key don't match")
    for qid, q in key["questions"].items():
        if not re.fullmatch(r"[A-F]", str(q["answer"])):
            probs.append(f"{qid}: answer {q['answer']!r} isn't one letter")
        if not q.get("concepts"):
            probs.append(f"{qid}: no topic")
    if len(set(v["bank_id"] for v in key["questions"].values())) != len(key["questions"]):
        probs.append("a question appears twice")
    if len(key["questions"]) > bp["questions"]:
        probs.append("more questions than the exam")
    return probs


def status(vault: Path, module: str) -> dict:
    from learner import bank
    g = learnt(vault, module)
    bp = blueprint(vault, module)
    return {"module": module, "learnt": g, "questions": bp["questions"], "bank": len(bank.load(vault, module)),
            "past_papers": [{"path": p, "exists": (vault / p).exists()} for p in bp["past_papers"]],
            "build": read_state(vault, module), "running": running(vault, module)}


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["status", "design", "build"])
    ap.add_argument("--module", required=True)
    ap.add_argument("--force", action="store_true", help="skip the learnt-everything gate (testing only)")
    ap.add_argument("--outline", metavar="FILE.json", help="build from an outline the student reviewed (tools/outline.py rows)")
    a = ap.parse_args()
    if a.cmd == "status":
        print(json.dumps(status(VAULT, a.module), indent=1))
        return
    if a.cmd == "design":
        from learner import bank, cli
        import mistakes as mistake_log
        bp = blueprint(VAULT, a.module)
        d = design(cli.write(VAULT), mistake_log.load(VAULT), bank.alive_labels(VAULT), a.module, bp, dt.date.today())
        print(json.dumps({"counts": d["counts"], "notes": d["notes"],
                          "slots": [f"{s['n']:>2} {s['purpose']:<8} d{s['difficulty']} {s['topic']}" + (f"  [{s['misconception']}]" if s["misconception"] else "")
                                    for s in d["slots"]]}, indent=1, ensure_ascii=False))
        return
    if running(VAULT, a.module):
        print("A mock is already being built for this module.")
        sys.exit(2)
    pr = Progress(VAULT, a.module)
    try:
        outl = json.loads(Path(a.outline).read_text(encoding="utf-8")) if a.outline else None
        out = build(VAULT, a.module, force=a.force, log=pr.step, outline=outl)
        pr.done(state="done", **out)
    except PermissionError as e:
        pr.step(str(e))
        pr.done(state="blocked", error=str(e))
        sys.exit(3)
    except Exception as e:   # noqa: BLE001
        pr.step(f"Failed: {e}")
        pr.done(state="failed", error=str(e), trace=traceback.format_exc()[-2000:])
        sys.exit(1)


if __name__ == "__main__":
    main()
