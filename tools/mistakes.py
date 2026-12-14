"""The mistake log: every meaningful mistake as a record, so repeats show up and each one gets retested until fixed.

Records live in Progress/mistakes.json. Each one also keeps the one-line `## Gaps` entry in its concept note (papers
and the tutor read those).

Schema 2 (Study mode, 2026-12-11; every new field is optional): each record has a `class` (learner/classify.py:
misconception, missing, procedural, slip, fragile) that decides what Flow shows next, a retest `step` on
STEPS = 0, 1, 3, 7 days (squeezed before the exam) with its `due` date, and closes on evidence:
  counted retests = correct, not in the same session (`session`), after the last wrong answer
  fixed: counted retests on 3 separate days, 2 of them on a different question (`iso`), the last answered "sure";
         4 days for a high-confidence error (`hc`); a slip: 1 later-day correct; fragile: 2 days, the last "sure"
The same mistake again in the same topic reopens its record (`reopen_count`; twice -> a misconception) instead of
adding a new one; a fixed one coming back is a relapse. Older records keep their status (`closed_by: legacy`).

Each record also carries a diagnosis: `category` (the kind of error), `pattern` (how it went wrong, from
learner/patterns.py: the same pattern in two topics is one weakness), `misconception` (a short reusable slug for the
wrong idea), `root_concept` (the prerequisite it really came from, which the learner model then marks down) and
`working` (a link to the working it was diagnosed from).

    python tools/mistakes.py add --concept "Two's Complement" --question "..." --mine "..." --expected "..." \
        --category method --why "..." --followup "..." --source "[[2026-10-24 Quiz 1]]" \
        [--pattern sign-error] [--misconception carry-out-means-overflow] [--root-concept "Binary Addition"] [--working "![[x.png]]"]
    python tools/mistakes.py result <id> correct|wrong
    python tools/mistakes.py list [--open] [--concept NAME] [--due]
    python tools/mistakes.py patterns          the pattern list, and the misconceptions named so far
    python tools/mistakes.py recheck           re-apply the fixed rule to old records (run once after upgrading)
"""
from __future__ import annotations
import os

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
import threading
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
sys.path.insert(0, str(VAULT / "tools"))
from cardgate import similar  # noqa: E402
from learner import patterns  # noqa: E402

FIX_DAYS = 2    # (schema 1 only) correct retests on this many separate days...
FIX_SPAN = 2    # ...the last at least this many days after the mistake (or the last wrong retest)
STEPS = [0, 1, 3, 7]
SCHEMA = 2

CATEGORIES = {
    "concept": "misunderstood the idea",
    "recall": "forgot or misremembered a fact / definition",
    "method": "wrong method or a step missing",
    "calculation": "slip in working / arithmetic",
    "notation": "wrong notation or convention",
    "incomplete": "right idea, but missing points that carry marks",
    "misread": "answered a different question",
    "code-logic": "code: wrong logic",
    "code-edge": "code: missed an edge case",
    "code-memory": "code: memory / pointers",
    "time": "ran out of time",
}
_lock = threading.Lock()


def _file(vault: Path) -> Path:
    return vault / "Progress" / "mistakes.json"


def load(vault: Path = VAULT) -> list[dict]:
    f = _file(vault)
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []


def save(vault: Path, items: list[dict]):
    f = _file(vault)
    f.parent.mkdir(exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)


def concept_note(vault: Path, concept: str) -> Path | None:
    hits = sorted(vault.glob(f"Modules/*/Concepts/{concept}.md"))
    return hits[0] if hits else None


def gap_line(m: dict) -> str:
    return f"- {m['date']}: {m['summary']}" + (f" ({m['source']})" if m.get("source") else "")


def _add_gap(note: Path, line: str):
    t = note.read_text(encoding="utf-8")
    if line in t:
        return
    if "## Gaps" not in t:
        t = t.replace("## Flashcards", "## Gaps\n-\n\n## Flashcards", 1) if "## Flashcards" in t else t.rstrip() + "\n\n## Gaps\n-\n"
    t = re.sub(r"(## Gaps\n)(-\s*\n)?", lambda m: m.group(1) + line + "\n", t, count=1)
    note.write_text(t, encoding="utf-8")


def _remove_gap(note: Path, line: str):
    t = note.read_text(encoding="utf-8")
    if line + "\n" in t:
        t = t.replace(line + "\n", "", 1)
        if re.search(r"## Gaps\n(?=\n|## |\Z)", t):
            t = re.sub(r"## Gaps\n(?=\n|## |\Z)", "## Gaps\n-\n", t, count=1)
        note.write_text(t, encoding="utf-8")


def occurrences(m: dict) -> int:
    """How many times this mistake actually happened: the record itself plus each time it reopened."""
    return 1 + sum(1 for r in m.get("retests", []) if r.get("note") == "the same mistake again")


def counted(m: dict) -> list[dict]:
    """Correct retests that count towards closing: not in the same session, after the last wrong answer."""
    run = []
    for r in m.get("retests", []):
        if not r.get("correct"):
            run = []
        elif not r.get("session"):
            run.append(r)
    return run


def _sure(r: dict) -> bool:
    return r.get("confidence", "") in ("", "sure", "high")   # unknown (tutor / CLI) counts as sure


def schedule(m: dict, today: dt.date, exam: dt.date | None = None) -> str:
    """The next retest date for the record's step; intervals shrink when the exam is under 2 weeks away."""
    d = STEPS[min(m.get("step", 0), len(STEPS) - 1)]
    if d and exam:
        left = (exam - today).days
        d = max(1, round(d * min(1, left / 14)))
        d = min(d, max(1, left - 1))
    return (today + dt.timedelta(days=d)).isoformat()


def streak(m: dict) -> list[dict]:
    """The correct retests since the mistake was made or last got wrong."""
    run = []
    for r in m.get("retests", []):
        run = run + [r] if r.get("correct") else []
    return run


def status_of(m: dict) -> str:
    """open -> improving -> fixed, from the retest history alone (see the module docstring for the rule)."""
    if m.get("schema") == SCHEMA:
        if m.get("closed_by") == "legacy" and not [r for r in m.get("retests", []) if not r.get("correct") and r.get("date", "") > m.get("closed_at", "")]:
            return "fixed"
        run = counted(m)
        if not run:
            return "open"
        days = sorted({r["date"] for r in run})
        cls = m.get("class", "")
        wrong = [r["date"] for r in m.get("retests", []) if not r.get("correct")]
        start = max(wrong) if wrong else m["date"]
        if cls == "slip":
            return "fixed" if any(d > start for d in days) else "improving"
        if cls == "fragile":
            return "fixed" if len(days) >= 2 and _sure(run[-1]) else "improving"
        need = 4 if m.get("hc") else 3
        iso = sum(1 for r in run if r.get("iso", True))
        return "fixed" if len(days) >= need and iso >= 2 and _sure(run[-1]) else "improving"
    run = streak(m)
    if not run:
        return "open"
    wrong = [r["date"] for r in m.get("retests", []) if not r.get("correct")]
    start = dt.date.fromisoformat(max(wrong) if wrong else m["date"])
    days = sorted({r["date"] for r in run})
    spaced = len(days) >= FIX_DAYS and (dt.date.fromisoformat(days[-1]) - start).days >= FIX_SPAN
    return "fixed" if spaced else "improving"


def retest_due(m: dict, today: dt.date | None = None) -> bool:
    """Is it time to retest this one? Schema 2: its `due` date has come (once a day). Older records: open, once a
    day; improving, two days after the last retest."""
    today = today or dt.date.today()
    if m["status"] == "fixed" or m.get("my_status") in ("fixed", "ignore") or m.get("held"):
        return False
    if m.get("schema") == SCHEMA and m.get("due"):
        last = max((r["date"] for r in m.get("retests", []) if not r.get("session")), default="")
        return m["due"] <= today.isoformat() and last != today.isoformat()
    last = max((r["date"] for r in m.get("retests", [])), default="")
    if m["status"] == "open" or not last:
        return last != today.isoformat()
    return (today - dt.date.fromisoformat(last)).days >= FIX_SPAN


def add(vault: Path, concept: str, question: str, mine: str, expected: str, category: str, why: str = "",
        followup: str = "", source: str = "", module: str = "", confidence: str = "", summary: str = "",
        pattern: str = "", misconception: str = "", root_concept: str = "", working: str = "",
        today: dt.date | None = None) -> dict:
    if category not in CATEGORIES:
        raise ValueError(f"category must be one of {', '.join(CATEGORIES)}")
    note = concept_note(vault, concept)
    pattern, misconception = patterns.slug(pattern), patterns.slug(misconception)
    with _lock:
        items = load(vault)
        # the same mistake again: the same named misconception (in ANY topic), or in this topic a similar question,
        # or the same kind of error explained the same way
        prev = [i for i in items if (misconception and i.get("misconception") == misconception) or
                (i["concept"] == concept and
                 (similar(i["question"], question) >= 0.5 or
                  (i["category"] == category and why and similar(i["why"], why) >= 0.4)))]
        relapse = bool(prev) and prev[-1]["status"] == "fixed"
        day = f"{today or dt.date.today()}"
        same = [i for i in prev if i["concept"] == concept and i.get("class") != "fragile"
                and not (misconception and i.get("misconception") and i["misconception"] != misconception)]
        if same:   # the same mistake again in this topic: reopen its record instead of adding another
            p = same[-1]
            was_fixed = p["status"] == "fixed"
            had_right = bool(counted(p)) or was_fixed
            p.setdefault("retests", []).append({"date": day, "correct": False, "note": "the same mistake again",
                                                "confidence": confidence, "mine": mine.strip()[:300]})
            p["repeats"] = p.get("repeats", 0) + 1
            if had_right:
                p["reopen_count"] = p.get("reopen_count", 0) + 1
            if was_fixed:
                p["relapse"], p["relapsed"] = True, day
            p.update(schema=SCHEMA, status="open", step=0, due=day, correct_retests=0, closed_by="", reopened=True)
            p["hc"] = bool(p.get("hc")) or confidence in ("sure", "high")
            if misconception and not p.get("misconception"):
                p["misconception"] = misconception
            from learner import classify
            p["class"], p["class_src"] = classify.classify(p, items)
            save(vault, items)
            if note and p.get("class") != "fragile":
                _add_gap(note, gap_line(p))
            return p
        if relapse:
            prev[-1]["relapsed"] = day
        m = {"id": hashlib.sha1(f"{concept}|{question}|{dt.datetime.now()}".encode()).hexdigest()[:10],
             "date": f"{today or dt.date.today()}", "module": module or (note.parent.parent.name if note else ""),
             "concept": concept, "note": note.relative_to(vault).as_posix() if note else "",
             "question": question.strip(), "mine": mine.strip(), "expected": expected.strip(), "category": category,
             "why": why.strip(), "followup": followup.strip(), "source": source.strip(), "confidence": confidence,
             "summary": (summary or f"{CATEGORIES[category]}: {why or question}").strip()[:200],
             "status": "open", "correct_retests": 0, "retests": [], "repeat_of": prev[-1]["id"] if prev else "",
             "repeats": (prev[-1].get("repeats", 0) + 1) if prev else 0, "relapse": relapse,
             "pattern": pattern, "misconception": misconception, "root_concept": root_concept.strip(),
             "working": working.strip()}
        m["pattern"] = m["pattern"] or patterns.guess(m)
        from learner import classify
        m.update(schema=SCHEMA, hc=confidence in ("sure", "high"), step=0, due=m["date"])
        m["class"], m["class_src"] = classify.classify(m, items)
        items.append(m)
        save(vault, items)
    if note:
        _add_gap(note, gap_line(m))
    return m


def card_miss(vault: Path, note_rel: str, q: str, a: str) -> dict:
    """A forgotten flashcard. Missing the same card again counts as a repeat of its open record, not a new one."""
    concept = Path(note_rel).stem
    with _lock:
        items = load(vault)
        open_ = next((i for i in items if i["concept"] == concept and i["question"] == q.strip() and i["status"] != "fixed"), None)
        if open_:
            open_["repeats"] += 1
            open_["correct_retests"] = 0
            open_["status"] = "open"
            save(vault, items)
            return open_
    return add(vault, concept, q, "(didn't recall it)", a or "(see the card)", "recall", source="flashcards",
               summary=f"flashcard missed: {q}")


def result(vault: Path, mid: str, correct: bool, note_text: str = "", today: dt.date | None = None,
           confidence: str = "", qkey: str = "", session: bool = False, exam: dt.date | None = None) -> dict:
    """A retest of a mistake. `session`: re-asked in the same sitting (helps, but doesn't count towards closing);
    `qkey`: which question it was (a different one from the original and earlier retests counts as `iso`)."""
    today = today or dt.date.today()
    with _lock:
        items = load(vault)
        m = next(i for i in items if i["id"] == mid)
        used = {m.get("qkey", "")} | {r.get("qkey", "") for r in m.get("retests", [])}
        before = m["status"]
        had_right = bool(counted(m)) or before == "fixed"
        m["retests"].append({"date": f"{today}", "correct": correct, "note": note_text, "confidence": confidence,
                             "qkey": qkey, "iso": (qkey not in used) if qkey else True, "session": session})
        m["correct_retests"] = len(streak(m))
        if m.get("schema") == SCHEMA:
            if correct and not session:
                m["step"] = m.get("step", 0) + 1
            elif not correct:
                m["step"] = 0
                if had_right:   # wrong again after progress: reopened; twice -> it's a misconception
                    m["reopen_count"] = m.get("reopen_count", 0) + 1
                    if before == "fixed":
                        m["relapse"], m["relapsed"] = True, f"{today}"
                    from learner import classify
                    m["class"], m["class_src"] = classify.classify(m, items)
            if not session or not correct:
                m["due"] = schedule(m, today, exam) if correct else f"{today}"
        m["status"] = status_of(m)
        if m["status"] == "fixed" and before != "fixed":
            m["closed_by"] = "evidence"
            m["pre_exam"] = bool(m.get("hc") or m.get("class") == "misconception" or m.get("reopen_count"))
        save(vault, items)
    if m["status"] == "fixed" and m["note"] and m.get("class") != "fragile":
        _remove_gap(vault / m["note"], gap_line(m))
    elif m["status"] != "fixed" and m["note"] and (vault / m["note"]).exists() and m.get("class") != "fragile" and m.get("reopen_count"):
        _add_gap(vault / m["note"], gap_line(m))
    return m


def hold(vault: Path, taught: set[str]) -> int:
    """Open mistakes on topics Flow hasn't taught yet are held: not retested, not overdue (held=True, due=None) until
    the topic is taught; the topic's explanations still use them. Returns how many were newly held."""
    n = 0
    with _lock:
        items = load(vault)
        for m in items:
            if m.get("status") != "fixed" and not m.get("held") and m.get("concept") not in taught \
                    and m.get("my_status") not in ("fixed", "ignore"):
                m["held"], m["due"] = True, None
                n += 1
        if n:
            save(vault, items)
    return n


def repair_cut(vault: Path) -> int:
    """Mistakes saved with an expected answer cut at the 160-character idea label: the note's whole sentence instead."""
    from flow import cards
    n = 0
    with _lock:
        items = load(vault)
        for m in items:
            e = m.get("expected") or ""
            if 150 <= len(e) <= 161 and not e.rstrip().endswith((".", "!", "?", ")", "”", '"')):
                note = concept_note(vault, m.get("concept", ""))
                full = cards.full_text(e, note.read_text(encoding="utf-8", errors="replace")) if note else e
                if full != e and not full.endswith("…"):
                    m["expected"], n = full, n + 1
        if n:
            save(vault, items)
    return n


def release(vault: Path, mid: str, today: dt.date) -> None:
    """The held mistake's topic has been taught: an ordinary retest from today on."""
    with _lock:
        items = load(vault)
        for m in items:
            if m["id"] == mid and m.get("held"):
                m["held"], m["due"] = False, f"{today}"
                save(vault, items)
                return


def migrate(vault: Path, today: dt.date | None = None) -> int:
    """Schema 1 -> 2, idempotent: fixed records stay fixed (closed_by legacy); open ones get a class, a step (their
    later-day correct retests, max 3) and a due date. Returns how many records changed."""
    from learner import classify
    today = today or dt.date.today()
    n = 0
    with _lock:
        items = load(vault)
        for m in items:
            if m.get("schema") == SCHEMA:
                continue
            n += 1
            m["schema"] = SCHEMA
            m["hc"] = m.get("confidence") in ("sure", "high")
            m["class"], src = classify.classify(m, items)
            m["class_src"] = "legacy"
            if m.get("status") == "fixed":
                m.update(closed_by="legacy", closed_at=f"{today}", step=len(STEPS) - 1, due="")
                continue
            later = sorted({r["date"] for r in streak(m) if r["date"] > m["date"]})
            m["step"] = min(3, len(later))
            last = max((r["date"] for r in m.get("retests", [])), default=m["date"])
            m["due"] = schedule(m, dt.date.fromisoformat(last))
            m["status"] = status_of(m)
        if n:
            save(vault, items)
    return n


def annotate(vault: Path, mid: str, idea_state: dict | None = None, **fields) -> dict | None:
    """Add Flow's context to a record (idea id, question key, the grader's error type...) and classify it again."""
    from learner import classify
    with _lock:
        items = load(vault)
        m = next((i for i in items if i["id"] == mid), None)
        if not m:
            return None
        m.update({k: v for k, v in fields.items() if v not in (None, "")})
        if not m.get("reopened") or idea_state is not None:
            m["class"], m["class_src"] = classify.classify(m, items, idea_state)
        save(vault, items)
        return m


def fragile(vault: Path, concept: str, question: str, expected: str, module: str = "", confidence: str = "guess",
            idea: str = "", qkey: str = "", today: dt.date | None = None, exam: dt.date | None = None) -> dict:
    """Right, but a guess: a light record at step 1 (a retest later), no Gaps line, not counted as a pattern."""
    today = today or dt.date.today()
    with _lock:
        items = load(vault)
        old = next((i for i in items if i.get("class") == "fragile" and i["concept"] == concept and i["question"] == question.strip()
                    and i["status"] != "fixed"), None)
        if old:
            return old
        note = concept_note(vault, concept)
        m = {"id": hashlib.sha1(f"fragile|{concept}|{question}|{dt.datetime.now()}".encode()).hexdigest()[:10],
             "date": f"{today}", "module": module or (note.parent.parent.name if note else ""), "concept": concept,
             "note": note.relative_to(vault).as_posix() if note else "", "question": question.strip(),
             "mine": "(right, but a guess)", "expected": expected.strip(), "category": "recall", "why": "", "followup": "",
             "source": "Flow (fragile)", "confidence": confidence, "summary": f"right but guessed: {question.strip()[:150]}",
             "status": "open", "correct_retests": 0, "retests": [], "repeat_of": "", "repeats": 0, "relapse": False,
             "pattern": "", "misconception": "", "root_concept": "", "working": "", "schema": SCHEMA,
             "class": "fragile", "class_src": "rule", "hc": False, "step": 1, "idea": idea, "qkey": qkey}
        m["due"] = schedule(m, today, exam)
        items.append(m)
        save(vault, items)
    return m


def reflect(vault: Path, mid: str, thought: str = "", because: str = "", check: str = "", skip: bool = False) -> dict:
    """The student's own words on why it went wrong (asked after a misconception or a confident error)."""
    with _lock:
        items = load(vault)
        m = next(i for i in items if i["id"] == mid)
        if skip:
            m["reflection_skipped"] = True
        else:
            m["reflection"] = {"thought": thought.strip()[:300], "because": because.strip()[:300], "check": check.strip()[:300],
                               "date": f"{dt.date.today()}"}
        save(vault, items)
        return m


def wants_reflection(m: dict | None) -> bool:
    return bool(m) and (m.get("class") == "misconception" or bool(m.get("hc"))) and not m.get("reflection") and \
        (not m.get("reflection_skipped") or m.get("reopened"))


def top_traps(vault: Path, module: str | None = None, exam_at: dict | None = None) -> list[dict]:
    """One row per thing to check in the exam: each reflection's "next time check", each promoted slip trap, each
    misconception without a reflection. Written to Progress/flow/top_traps.json."""
    items = [m for m in load(vault) if (not module or m.get("module") == module) and m.get("my_status") != "ignore"]
    rows: dict[str, dict] = {}
    for m in items:
        if m.get("class") == "fragile":
            continue
        refl = m.get("reflection") or {}
        if refl.get("check"):
            key, check, src = f"r:{m['id']}", refl["check"], "reflection"
        elif m.get("trap"):
            key, check, src = f"t:{m['module']}|{m['trap']}", patterns.PATTERNS.get(m["trap"], (m["trap"], ""))[0], "slip"
        elif m.get("class") == "misconception":
            key, check, src = f"m:{m.get('misconception') or m['id']}", m.get("why") or m.get("summary", ""), "misconception"
        else:
            continue
        r = rows.setdefault(key, {"id": key, "module": m.get("module", ""), "concepts": [], "check": check[:200], "source": src,
                                  "misconception": m.get("misconception", ""), "pattern": m.get("pattern", ""), "count": 0,
                                  "open": 0, "hc": 0, "reopen_count": 0, "last": ""})
        r["count"] += 1
        r["open"] += m["status"] != "fixed"
        r["hc"] += bool(m.get("hc"))
        r["reopen_count"] += m.get("reopen_count", 0)
        r["last"] = max(r["last"], m.get("date", ""))
        if m["concept"] not in r["concepts"]:
            r["concepts"].append(m["concept"])
    out = sorted(rows.values(), key=lambda r: (-(r["count"] + 2 * r["hc"]), r["last"]), reverse=False)
    for r in out:
        r["notes_sheet"] = bool(r["open"] or r["hc"] or r["reopen_count"])
        ex = (exam_at or {}).get(r["module"])
        if ex:
            e = dt.datetime.fromisoformat(ex)
            r["review_at"] = [(e - dt.timedelta(hours=48)).isoformat(timespec="minutes"),
                              (e - dt.timedelta(hours=24)).isoformat(timespec="minutes"), e.replace(hour=7, minute=0).isoformat(timespec="minutes")]
    f = vault / "Progress" / "flow" / "top_traps.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def export(vault: Path) -> list[dict]:
    """Flat rows for the Obsidian layer."""
    keys = ("id", "date", "module", "concept", "class", "status", "misconception", "hc", "reopen_count", "due", "step", "summary")
    return [{k: m.get(k) for k in keys} for m in load(vault)]


def recheck(vault: Path) -> list[dict]:
    """Re-apply the fixed rule to every record. Ones marked fixed under the old rule (two correct retests, even in one
    sitting) go back to "improving" and get their Gaps line back, so they are retested on a later day."""
    migrate(vault)
    changed = []
    with _lock:
        items = load(vault)
        for m in items:
            new = status_of(m)
            if new != m["status"]:
                m["status"] = new
                changed.append(m)
            m.setdefault("pattern", patterns.guess(m))
        save(vault, items)
    for m in changed:
        if m["note"] and (vault / m["note"]).exists():
            (_remove_gap if m["status"] == "fixed" else _add_gap)(vault / m["note"], gap_line(m))
    return changed


def make_card(vault: Path, mid: str) -> dict:
    """The student turns a mistake into a flashcard (their own choice, so it goes straight into the note)."""
    with _lock:
        items = load(vault)
        m = next(i for i in items if i["id"] == mid)
        if not m["note"]:
            raise ValueError("this mistake isn't linked to a concept note")
        note = vault / m["note"]
        q = re.sub(r"\s+", " ", m["question"]).replace("::", ":")
        a = re.sub(r"\s+", " ", m["expected"]).replace("::", ":")
        line = f"{q}::{a}"
        t = note.read_text(encoding="utf-8")
        if line not in t:
            if "#flashcards" not in t:
                t = t.rstrip() + "\n\n## Flashcards\n#flashcards\n"
            note.write_text(t.rstrip("\n") + "\n" + line + "\n", encoding="utf-8")
        m["card"] = True
        save(vault, items)
        return m


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add")
    for f in ("concept", "question", "mine", "expected", "category"):
        p.add_argument("--" + f, required=True)
    for f in ("why", "followup", "source", "module", "confidence", "summary", "pattern", "misconception", "root-concept", "working"):
        p.add_argument("--" + f, default="")
    p = sub.add_parser("result"); p.add_argument("id"); p.add_argument("outcome", choices=["correct", "wrong"]); p.add_argument("--note", default="")
    p = sub.add_parser("list"); p.add_argument("--open", action="store_true"); p.add_argument("--concept", default="")
    p.add_argument("--due", action="store_true")
    sub.add_parser("patterns"); sub.add_parser("recheck")
    a = ap.parse_args()
    if a.cmd == "add":
        m = add(VAULT, a.concept, a.question, a.mine, a.expected, a.category, a.why, a.followup, a.source, a.module,
                a.confidence, a.summary, a.pattern, a.misconception, a.root_concept, a.working)
        print(f"recorded {m['id']}" + (f" · REPEAT ({m['repeats']}× before, last {m['repeat_of']})" if m["repeats"] else "")
              + (" · RELAPSE: this was marked fixed before, so say so and go deeper than last time" if m["relapse"] else "")
              + (f" · pattern {m['pattern']}" if m["pattern"] else "")
              + ("" if m["note"] else " · ⚠️ no concept note with that name, so no Gaps line was written"))
    elif a.cmd == "result":
        m = result(VAULT, a.id, a.outcome == "correct", a.note)
        print(f"{m['id']}: {m['status']} ({m['correct_retests']} correct retest(s) in a row"
              + ("; it needs a correct retest on a later day before it counts as fixed)" if m["status"] == "improving" else ")"))
    elif a.cmd == "patterns":
        print("Patterns (use the id with --pattern):")
        for pid, (what, _) in patterns.PATTERNS.items():
            print(f"  {pid}: {what}")
        cat = patterns.catalogue(VAULT)
        print("Misconceptions named so far (reuse the slug with --misconception when it's the same wrong idea):"
              if cat else "No misconceptions named yet: choose a short slug for each wrong idea, e.g. carry-out-means-overflow.")
        for s, c in cat.items():
            print(f"  {s} (x{c['count']}, {c['open']} open; {', '.join(c['topics'][:3])}): {c['statement'][:110]}")
    elif a.cmd == "recheck":
        for m in recheck(VAULT):
            print(f"{m['id']} {m['concept']}: now {m['status']}")
    else:
        for m in load(VAULT):
            if (a.open and m["status"] == "fixed") or (a.concept and m["concept"] != a.concept) or (a.due and not retest_due(m)):
                continue
            print(f"{m['id']} [{m['status']}] {m['concept']} · {m['category']}{' · repeat' if m['repeats'] else ''}: {m['summary'][:100]}")
            if m["followup"]:
                print(f"    retest: {m['followup'][:140]}")
