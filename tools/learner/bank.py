"""The question bank: verified multiple-choice questions per module, picked to fit the learner model and marked
instantly (no Claude call, so drills cost no usage and can't drift).

    Papers/<Module>/.bank/Question bank.json   admitted questions (hidden in Obsidian, never search-indexed: it holds answers)
    Papers/<Module>/.bank/rejected.json        candidates that failed the gate, with the reasons (for audit)

NOTHING enters the bank except through `admit`, and `gate` refuses any question unless
  - it is well formed (four distinct options, one answer, an explanation, topics that have notes),
  - its source quote is found word for word on the lecture page it cites, and
  - its answer was confirmed independently: a blind second solve that saw only the question and options reached the
    same letter, or a computation (tools/verify_math.py) produced the stated result; any check that DISAGREES
    rejects the question even if another agrees.

A question:
    {"id", "module", "concepts": [...], "stem", "options": {"A".."D"}, "answer": "B", "explain",
     "difficulty": 1|2|3, "traps": {"A": {"misconception": slug, "why": "...", "pattern": id}},
     "source": {"file", "page", "quote"},
     "verification": {"solves": [{"by": "...", "answer": "B"}], "computed": {"cmd": [...], "expect": "...", "output": "..."}}}
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import random
import re
import threading
from pathlib import Path

from . import patterns

LETTERS = ("A", "B", "C", "D")
FRESH_DAYS = 10          # a question answered correctly isn't asked again for this long (it wouldn't be new evidence)
COVERAGE_SHARE = 0.25    # share of a drill kept for topics that look fine, so coverage stays honest
_lock = threading.Lock()


def bank_file(vault: Path, module: str) -> Path:
    return vault / "Papers" / module / ".bank" / "Question bank.json"


def paper_ref(module: str) -> str:
    return f"Papers/{module}/.bank/Question bank.json"


def load(vault: Path, module: str) -> list[dict]:
    f = bank_file(vault, module)
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []


def _save(f: Path, items: list[dict]):
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", str(text).lower())).strip()


def plain(text: str) -> str:
    """Case and spacing ignored, symbols kept: `p ∧ q` and `p ∨ q` are different answers."""
    return re.sub(r"\s+", " ", str(text)).strip().casefold()


def similar(a: str, b: str) -> float:
    A, B = set(plain(a).split()), set(plain(b).split())
    return len(A & B) / len(A | B) if A and B else 0.0


def squash(text: str) -> str:
    """Letters and digits only: PDF text loses and gains spaces ("orsurjectivefunctions"), so spacing can't count."""
    text = str(text).replace("ﬁ", "fi").replace("ﬂ", "fl")
    return re.sub(r"[\W_]+", "", text.lower())


def quote_found(quote: str, page: str) -> bool:
    q = squash(quote)
    return len(q) >= 20 and q in squash(page)


# ---------------------------------------------------------------- the gate
def gate(item: dict, topics: set[str], page_text, existing: list[dict] = ()) -> list[str]:
    """Why this question can't be admitted ([] = it can). `page_text(file, page)` returns the lecture page's text."""
    bad = []
    stem, opts, ans = str(item.get("stem", "")).strip(), item.get("options") or {}, str(item.get("answer", "")).strip()
    if len(stem) < 8:
        bad.append("no real question text")
    if tuple(sorted(opts)) != LETTERS or any(not str(v).strip() for v in opts.values()):
        bad.append("needs exactly four options A-D, none empty")
    elif len({plain(v) for v in opts.values()}) < 4:
        bad.append("two options say the same thing")
    if ans not in LETTERS:
        bad.append("answer must be one of A-D")
    if not str(item.get("explain", "")).strip():
        bad.append("no explanation")
    cs = item.get("concepts") or []
    if not cs or any(c not in topics for c in cs):
        bad.append("topics missing or not in the vault: " + ", ".join(c for c in cs if c not in topics))
    if item.get("difficulty") not in (1, 2, 3):
        bad.append("difficulty must be 1, 2 or 3")
    for letter, trap in (item.get("traps") or {}).items():
        if letter not in LETTERS or letter == ans or not isinstance(trap, dict):
            bad.append(f"trap {letter} is not a wrong option")
    src = item.get("source") or {}
    if not (src.get("file") and src.get("quote")):
        bad.append("no lecture source")
    elif not quote_found(src["quote"], page_text(src.get("path") or src["file"], src.get("page") or 1) or ""):
        bad.append(f"quote not found on {src['file']} p.{src.get('page')}")
    v = item.get("verification") or {}
    solves = [s for s in v.get("solves") or [] if s.get("answer")]
    comp = v.get("computed") or {}
    agree = [s for s in solves if s["answer"] == ans]
    if any(s["answer"] != ans for s in solves):
        bad.append("an independent solve disagreed: " + ", ".join(f"{s.get('by', '?')} said {s['answer']}" for s in solves if s["answer"] != ans))
    if comp and not (comp.get("expect") and norm(comp["expect"]) in norm(comp.get("output", ""))):
        bad.append("the computed result does not match the stated answer")
    if not agree and not (comp and comp.get("expect") and norm(comp["expect"]) in norm(comp.get("output", ""))):
        bad.append("not verified: needs an agreeing independent solve or a matching computation")
    if any(similar(stem, e["stem"]) >= 0.8 for e in existing):
        bad.append("too close to a question already in the bank")
    return bad


def item_id(item: dict) -> str:
    return hashlib.sha1(plain(item["stem"]).encode()).hexdigest()[:10]


def admit(vault: Path, module: str, candidates: list[dict], topics: set[str], page_text, today: dt.date | None = None) -> dict:
    """Run every candidate through the gate. Returns {"admitted": [...], "rejected": [(item, reasons)]}."""
    stamp = f"{today or dt.date.today()}"
    with _lock:
        items = load(vault, module)
        rej_f = bank_file(vault, module).with_name("rejected.json")
        rejected = json.loads(rej_f.read_text(encoding="utf-8")) if rej_f.exists() else []
        out = {"admitted": [], "rejected": []}
        for c in candidates:
            why = gate(c, topics, page_text, items)
            if why:
                out["rejected"].append((c, why))
                rejected.append({"date": stamp, "reasons": why, "item": c})
                continue
            c = {**c, "id": item_id(c), "module": module, "made": stamp}
            for trap in (c.get("traps") or {}).values():
                trap["misconception"] = patterns.slug(trap.get("misconception", ""))
                trap["pattern"] = patterns.slug(trap.get("pattern", ""))
            items.append(c)
            out["admitted"].append(c)
        _save(bank_file(vault, module), items)
        if out["rejected"]:
            _save(rej_f, rejected)
    return out


# ---------------------------------------------------------------- choosing questions for this student
def history(rows: list[dict], module: str) -> dict[str, list[dict]]:
    """Past answers per question id, from results.jsonl."""
    out: dict[str, list[dict]] = {}
    for r in rows:
        if r.get("paper") == paper_ref(module):
            out.setdefault(r["q"], []).append(r)
    return out


def want(item: dict, model: dict, alive: set[str], hist: list[dict], today: dt.date) -> float:
    """How useful this question is right now (0 = don't ask)."""
    if hist:
        last = hist[-1]
        age = (today - dt.date.fromisoformat(last["date"][:10])).days
        if last["marks"] >= last["of"] and age < FRESH_DAYS:
            return 0.0                      # answered right recently: asking again proves nothing new
        if age < 1:
            return 0.0                      # never the same question twice in a day
    ts = [model["topics"][c] for c in item["concepts"] if c in model["topics"]]
    if not ts:
        return 0.0
    now = min((t["now"] if t["now"] is not None else 0.45) for t in ts)   # untested sits just under "weak"
    score = 1.0 - now
    if any(t["fading"] or (t["due"] and t["due"] <= today.isoformat()) for t in ts):
        score += 0.3
    if any(t["now"] is None for t in ts):
        score += 0.15                      # nothing known yet: worth finding out
    traps = item.get("traps") or {}
    if any(tr.get("misconception") in alive or tr.get("pattern") in alive for tr in traps.values()):
        score += 0.5                       # written to catch a mistake they are still making
    # just above their level: easy questions for weak topics, hard ones once a topic looks strong
    target = 1 if now < 0.5 else 2 if now < 0.8 else 3
    score *= {0: 1.0, 1: 0.6, 2: 0.3}[abs(item.get("difficulty", 2) - target)]
    if hist and hist[-1]["marks"] < hist[-1]["of"]:
        score += 0.25                      # got it wrong last time
    if item.get("origin") == "lecturer":
        score += 0.15                      # the examiners' own question: the truest sample of the exam
    return max(score, 0.01)


def alive_labels(vault: Path) -> set[str]:
    """Misconception slugs and recurring pattern ids with a mistake still open."""
    f = vault / "Progress" / "mistakes.json"
    ms = [m for m in (json.loads(f.read_text(encoding="utf-8")) if f.exists() else []) if m.get("status") != "fixed"]
    return {m["misconception"] for m in ms if m.get("misconception")} | {p["id"] for p in patterns.recurring(vault) if p["open"]}


PAST_SHARE, PAST_SHARE_NEAR, NEAR_DAYS = 1 / 3, 1 / 2, 14


def pick(items: list[dict], model: dict, alive: set[str], hist: dict[str, list[dict]], n: int,
         today: dt.date | None = None, rng: random.Random | None = None, exam_days: int | None = None) -> list[dict]:
    """n questions: mostly the most useful, a quarter from topics that look fine, no topic more than twice,
    then shuffled so topics are interleaved.

    The lecturers' own questions (origin "lecturer": real past papers and examples) that have never been answered
    go in first, up to a third of the set, or half once the exam is within NEAR_DAYS: they are the truest sample
    of the exam, and each can only be met fresh once. Questions that catch a mistake still open are already
    favoured by want(). (The order "open mistakes, then past-exam questions, then the rest" is Exam Cram
    Coach's, ZeKaiNie/universal-examprep-skill, MIT; here it is a share inside the existing weighting.)"""
    today, rng = today or dt.date.today(), rng or random.Random()
    items = [i for i in items if not i.get("reserved")]   # kept unseen for a mock (a lecturer paper the pipeline imported)
    scored = [(want(i, model, alive, hist.get(i["id"], []), today) * rng.uniform(0.85, 1.15), i) for i in items]
    scored = sorted(((s, i) for s, i in scored if s > 0), key=lambda x: -x[0])

    def fine(i):
        ts = [model["topics"].get(c, {}) for c in i["concepts"]]
        return all(t.get("now") is not None and t["now"] >= 0.8 for t in ts)

    keep = max(1, round(n * COVERAGE_SHARE)) if n >= 4 else 0
    chosen, per_topic = [], {}

    def take(pool, k):
        for _, i in pool:
            if len(chosen) >= k:
                break
            if i in chosen or any(per_topic.get(c, 0) >= 2 for c in i["concepts"]):
                continue
            chosen.append(i)
            for c in i["concepts"]:
                per_topic[c] = per_topic.get(c, 0) + 1

    share = PAST_SHARE_NEAR if exam_days is not None and 0 <= exam_days <= NEAR_DAYS else PAST_SHARE
    past = [x for x in scored if x[1].get("origin") == "lecturer" and not hist.get(x[1]["id"])]
    if past and n >= 3:
        take(past, max(1, round(n * share)))
    take([x for x in scored if not fine(x[1])], n - keep)
    take([x for x in scored if fine(x[1])], n)
    take(scored, n)                         # top up from whatever is left
    rng.shuffle(chosen)
    return chosen


def diagnostic(items: list[dict], model: dict, hist: dict[str, list[dict]], n: int = 25, rng: random.Random | None = None) -> list[dict]:
    """A placement test: one mid-difficulty question on each untested topic, the topics most others build on first."""
    rng = rng or random.Random()
    by_topic: dict[str, list[dict]] = {}
    for i in items:
        if i["id"] not in hist:
            for c in i["concepts"]:
                by_topic.setdefault(c, []).append(i)
    untested = [c for c in by_topic if model["topics"].get(c, {}).get("now") is None and c in model["topics"]]
    untested.sort(key=lambda c: (-len(model["topics"][c]["unlocks"]), c))
    chosen = []
    for c in untested:
        pool = sorted((i for i in by_topic[c] if i not in chosen), key=lambda i: (abs(i.get("difficulty", 2) - 2), rng.random()))
        if pool and len(chosen) < n:
            chosen.append(pool[0])
    return chosen


# ---------------------------------------------------------------- showing and marking
def public(item: dict) -> dict:
    """What the page may see before an answer is given."""
    return {"id": item["id"], "stem": item["stem"], "options": item["options"], "module": item["module"]}


def mark(vault: Path, module: str, qid: str, choice: str, confidence: str = "", seconds: float | None = None,
         source: str = "drill", recall: str = "", check: str = "", mistake_source: str = "question bank",
         add_mistake: bool = True) -> dict:
    """Mark one answer: log it, update the topic, and diagnose a wrong choice from the trap it fell into."""
    import mastery
    import mistakes
    import results
    item = next(i for i in load(vault, module) if i["id"] == qid)
    choice = choice.strip().upper()[:1]
    right = choice == item["answer"]
    results.add(vault, qid, item["concepts"], "mcq", 1 if right else 0, 1, paper=paper_ref(module), module=module,
                source=source, confidence=confidence if confidence in results.CONFIDENCE else "", seconds=seconds,
                recall=recall, check=check)
    from . import events, model
    evidence = events.load(vault)
    for c in item["concepts"]:   # the note's mastery number follows the learner model, not a swing per question
        est = model.estimate([e for e in evidence if e.topic == c], dt.date.today())
        if est["now"] is not None:
            mastery.update(vault, c, 100 * est["now"], absolute=True)
    out = {"id": qid, "correct": right, "answer": item["answer"], "explain": item["explain"], "concepts": item["concepts"],
           "source": item.get("source", {}), "origin": item.get("origin", ""), "diagnosis": "", "repeat": False}
    if not right and choice in LETTERS and not add_mistake:   # a cold pretest: placement evidence, no mistake row
        trap = (item.get("traps") or {}).get(choice, {})
        out |= {"diagnosis": trap.get("why", "")}
    elif not right and choice in LETTERS:
        trap = (item.get("traps") or {}).get(choice, {})
        m = mistakes.add(vault, item["concepts"][0], item["stem"], f"{choice}: {item['options'][choice]}",
                         f"{item['answer']}: {item['options'][item['answer']]}", trap.get("category", "concept"),
                         why=trap.get("why", ""), source=mistake_source, module=module, confidence=confidence,
                         pattern=trap.get("pattern", ""), misconception=trap.get("misconception", ""),
                         root_concept=trap.get("root_concept", ""))
        out |= {"diagnosis": trap.get("why", ""), "repeat": bool(m["repeats"]), "relapse": m["relapse"], "mistake": m["id"]}
    return out
