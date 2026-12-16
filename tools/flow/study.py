"""Study mode: ONE cram mode. The planner picks the idea worth the most exam marks per minute; the idea is explained
in small chunks, checked, brought back on later days, and timed exam practice comes in at the right moments.

State: Progress/flow/study.json (new file; learn.json is left as it was, as a backup).
Records go through record.py's existing modes only:
  pretest, topic test-out          testout   (placement; a cold pretest miss makes no mistake row)
  check after teaching / re-teach  learn     (prompted check)
  later-day relearn, due reviews   review    (retest) + review.after once (logged=True)
  timed block                      cram      (unprompted check)
  topic-start, explain chunks      not recorded
"""
from __future__ import annotations

import datetime as dt
import json
import random
import re
import statistics
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import mistakes  # noqa: E402
import note_items  # noqa: E402,F401
from learner import bank, events, model  # noqa: E402

from . import lecture, spend, taught, usage_guard, adapt, cards, cram_flow, explain, ideas, mastery, planner, record, review, session  # noqa: E402

STATE = "Progress/flow/study.json"
MODE_FOR = {"pretest": "testout", "check": "learn", "quiz": "learn", "worksheet": "learn", "relearn": "review", "review": "review", "timed": "cram", "recap": "review",
            "prereq": "review", "readcheck": "read", "mistake": "review"}
EXPECT_S = {"mcq": 30, "written": 60}
FAST_S = {"mcq": 20, "written": 45}
REASK = (3, 5)
RNG = random.Random()
_lock = threading.RLock()


# ---------------------------------------------------------------- state
def _file(vault: Path) -> Path:
    return vault / STATE


def _blank() -> dict:
    return {"version": 1, "ideas": {}, "topics": {}, "modules": {}, "days": {}, "session": {}}


def load(vault: Path) -> dict:
    f = _file(vault)
    for k in range(6):   # another thread may be swapping the file in (Windows briefly denies/blanks it): retry, never migrate over it
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except FileNotFoundError:
            break
        except (OSError, ValueError):
            time.sleep(0.05 * (k + 1))
    else:
        raise OSError(f"study state unreadable: {f}")
    return migrate(vault)


def save(vault: Path, st: dict):
    f = _file(vault)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    for k in range(8):   # the swap can be denied while a reader has the file open
        try:
            tmp.replace(f)
            return
        except PermissionError:
            if k == 7:
                raise
            time.sleep(0.05 * (k + 1))


def migrate(vault: Path) -> dict:
    """First run: carry Learn's progress over (learn.json stays as it was, as the backup)."""
    st = _blank()
    old = session.load(vault)
    today = (planner.study_day(planner.now()) - dt.timedelta(days=1)).isoformat()   # carried over: a relearn is due today
    for m, ms in (old.get("modules") or {}).items():
        for topic, ts in (ms.get("topics") or {}).items():
            passed = bool(ts.get("cleared")) or ts.get("testout") == "passed"
            for iid, s in (ts.get("ideas") or {}).items():
                if iid.startswith("__"):
                    continue
                if passed or s.get("cleared"):
                    st["ideas"][iid] = _idea_rec(m, topic, state="learned", ok=2, learned_on=today, migrated=True)
                elif s.get("taught"):
                    st["ideas"][iid] = _idea_rec(m, topic, state="taught", ok=min(s.get("streak", 0), 1))
            for r in ts.get("requeue") or []:
                st["session"].setdefault("requeue", []).append({"iid": r["idea"], "module": m, "topic": topic,
                                                               "after": r.get("after", 3), "phase": "explain", "full": True})
    if old.get("modules"):
        save(vault, st)
    return st


def _idea_rec(m, topic, **kw) -> dict:
    return {"module": m, "topic": topic, "state": "new", "depth": "", "ok": 0, "halts": 0, "relearn": [], "misses": 0,
            "min": 0.0, "seen": [], "chunk": 0, "full": False} | kw


def _day(t: dt.datetime) -> str:
    return planner.study_day(t).isoformat()


def _sess(st: dict, t: dt.datetime) -> dict:
    s = st.setdefault("session", {})
    if s.get("day") != _day(t):   # a new study day: fresh counters, misses still waiting keep their place
        keep = s.get("requeue", [])
        stay = {k: s.get(k) for k in ("pick", "pin", "parked")}
        s.clear()
        s.update({"day": _day(t), "started": t.isoformat(timespec="minutes"), "n": 0, "since_timed_min": 0.0,
                  "recent": [], "rt": [], "baseline": None, "break_until": "", "timed": None, "requeue": keep,
                  "prereq": [], "current": None, "last_topic": "", "pick": stay["pick"] or "auto", "opened": [],
                  "pin": stay["pin"], "parked": stay["parked"] or {}})
    return s


# ---------------------------------------------------------------- helpers
def _entry(vault: Path, m: str, topic: str) -> dict | None:
    """The topic's entry with its idea budget applied (deferred ideas are out of Study until brought back)."""
    from . import triage
    return next((e for e in triage.entries(vault, m) if e["topic"] == topic), None)


def _idea(entry: dict, iid: str) -> dict | None:
    """The idea, including a skim one opened in full (E on its skim card)."""
    return next((i for i in entry["ideas"] + list(entry.get("deferred_ideas") or []) if i["id"] == iid), None)


def _accuracy(s: dict) -> float | None:
    r = s.get("recent", [])[-10:]
    return sum(r) / len(r) if len(r) >= 5 else None


def _head(vault: Path, m: str, topic: str, entry: dict | None, st: dict) -> dict:
    cov = []
    try:   # an idea's stored label is cut at 160 chars (its id depends on it): show the note's whole passage
        ntext = (vault / entry["note"]).read_text(encoding="utf-8", errors="replace") if entry and entry.get("note") else ""
    except OSError:
        ntext = ""
    for i in (entry or {}).get("ideas", []):
        rec = st["ideas"].get(i["id"]) or {}
        state = {"learned": "done", "retired": "done", "taught": "doing", "pretested": "doing"}.get(rec.get("state", ""), "todo")
        cov.append({"id": i["id"], "label": cards.full_text(i["label"], ntext) if ntext else i["label"], "state": state})
    return {"engine": "study", "module": m, "topic": topic, "note": (entry or {}).get("note", ""),
            "lecture": (entry or {}).get("lecture", ""), "coverage": cov, "dots": dots(entry, st), "ai": spend.status(vault)}


DOTS_MAX = 25


def _dot_state(rec: dict) -> str:
    if rec.get("checked") or (rec.get("state") in planner.LEARNED and not rec.get("nocheck") and rec.get("state") != "retired"):
        return "checked"
    if rec.get("state") == "retired" or rec.get("skipped"):
        return "gap"
    return "taught" if rec.get("taught") else "todo"


def dots(entry: dict | None, st: dict) -> list[dict]:
    """The topic's sections in note order: one dot per idea, or per note heading past DOTS_MAX ideas.
    Each: id (the idea a click jumps to), label, state (todo|taught|checked|gap), ids, current."""
    ideas_ = (entry or {}).get("ideas", [])
    cur = ((st.get("session") or {}).get("current") or {}).get("iid", "")
    rows = [{"id": i["id"], "label": i["label"], "state": _dot_state(st["ideas"].get(i["id"]) or {}), "ids": [i["id"]],
             "section": i.get("section") or ""} for i in ideas_]
    if len(rows) > DOTS_MAX:
        groups: dict[str, dict] = {}
        for r in rows:
            g = groups.setdefault(r["section"] or "Other", {"label": r["section"] or "Other", "ids": [], "states": []})
            g["ids"].append(r["id"]); g["states"].append(r["state"])
        rows = []
        for g in groups.values():
            sts = g["states"]
            state = "checked" if all(x == "checked" for x in sts) else "taught" if any(x in ("taught", "checked") for x in sts) \
                else "gap" if all(x == "gap" for x in sts) else "todo"
            first = next((i for i, x in zip(g["ids"], sts) if x not in ("checked",)), g["ids"][0])
            rows.append({"id": first, "label": f"{g['label']} ({len(g['ids'])})", "state": state, "ids": g["ids"]})
    for r in rows:
        r.pop("section", None)
        r["current"] = cur in r["ids"]
    return rows


def note_span(idea: dict, note_text: str) -> str:
    """The idea's own text from the concept note (its whole span, with the maths lines after it), never an empty card.
    No span found: the idea's summary plus the matching '## Explanation' bullet."""
    from . import selfcontained
    lines = note_text.splitlines()
    key = re.sub(r"[`*#\s]+", " ", re.sub(r"^Worked example:\s*", "", idea.get("label", ""))).strip()[:40].lower()
    at = next((k for k, l in enumerate(lines) if key and re.sub(r"[`*#\s]+", " ", l).strip().lstrip("-+ ").lower().startswith(key)), -1)
    if at >= 0:
        block = [lines[at]]
        for l in lines[at + 1:]:
            if not l.strip() or l.startswith("#") or re.match(r"\s*[-*+]\s", l) and not l.startswith(" "):
                break
            block.append(l)
        txt = "\n".join(block).strip()
        if len(txt) >= 2:
            return txt
    summ = selfcontained.summary_of(idea, note_text) or idea.get("label", "")
    mm = re.search(r"^##\s*Explanation\s*$(.*?)(?=^##\s|\Z)", note_text, re.M | re.S | re.I)
    bullets = [x.strip() for x in re.split(r"\n(?=[-*] )", mm.group(1)) if x.strip()] if mm else []
    best = sorted(bullets, key=lambda x: -cards._overlap(idea, x))[:1]
    return summ + ("\n\n" + best[0] if best and cards._overlap(idea, best[0]) > 0 and best[0] not in summ else "")


def prefetch(vault: Path, m: str, entry: dict, idea: dict):
    """While you study: the next 6 ideas of this topic and the first 3 of the next topic, one job at a time, in the
    order you'll meet them (the usage guard decides whether they may run)."""
    ids = [i["id"] for i in entry["ideas"]]
    k = ids.index(idea["id"]) if idea["id"] in ids else 0
    explain.request(vault, m, entry, 1, limit=6, ids=ids[k + 1:k + 7])
    if len(ids) - k - 1 < 6:
        order = [e["topic"] for e in ideas.module_ideas(vault, m)]
        j = order.index(entry["topic"]) if entry["topic"] in order else -1
        ne = _entry(vault, m, order[j + 1]) if 0 <= j < len(order) - 1 else None
        if ne:
            explain.request(vault, m, ne, 1, limit=3)


def chunks_for(vault: Path, m: str, entry: dict, idea: dict) -> tuple[list[dict], dict]:
    """The idea's explanation in chunks: the verified pack's teach lines (one per chunk, its re-teach lines as the
    'full' chunks), else the note itself (the idea, plus matching worked-example / mistake / exam lines)."""
    v4 = explain.load_idea(vault, m, entry, idea["id"])
    tips = [{"k": "exam", "depth": "fast", "text": "How it's examined: " + re.sub(r"(?i)^\W*how it'?s examined\W*", "", x),
             "tag": f"[from your note: {Path(entry['note']).stem}]"} for x in (idea.get("exam_tips") or [])[:2]]
    if v4:   # the AI explanation written for a beginner (first 3 chunks = the quick pass)
        out = [c | {"depth": "fast" if k < 3 else "full"} for k, c in enumerate(v4["chunks"])]
        out += tips + [c | {"depth": "full"} for c in v4["reteach"]]
        return out, {"status": "ready"}
    gen = explain.status(vault, m, entry, idea["id"])
    if gen["status"] == "none" and not explain.rejected() and not spend.capped(vault):
        explain.request(vault, m, entry, 0, idea["id"])
        gen = explain.status(vault, m, entry, idea["id"])
    if gen["status"] == "none" and not explain.off():
        ok, why = usage_guard.allow(vault, "fg", 0)
        gen = dict(gen, status="paused", why=why or "Paused: usage guard")
    try:
        prefetch(vault, m, entry, idea)
    except Exception:
        pass
    gen = dict(gen, fallback=True)   # what follows is NOT the AI explanation: never cached, swapped once it's written
    p = cards.load_pack(vault, m, entry["topic"], entry["hash"]) or {}
    c = (p.get("ideas") or {}).get(idea["id"]) or {}
    if c.get("verified") and c.get("teach"):
        ks = ["claim", "example", "why", "trap", "exam"]
        out = [{"k": ks[min(k, 4)], "depth": "fast" if k < 3 else "full", "text": line, "tag": c.get("tag", "")}
               for k, line in enumerate(c["teach"])]
        out += [{"k": "reteach", "depth": "full", "text": line, "tag": c.get("tag", "")} for line in (c.get("reteach") or [])]
        return [x | {"fallback": True} for x in out + tips], gen
    tag = f"[from your note: {Path(entry['note']).stem}]"
    try:
        text = (vault / entry["note"]).read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    out = [{"k": "claim", "depth": "fast", "text": note_span(idea, text), "tag": tag}]
    for head, k in (("Worked examples?", "example"), ("Common mistakes", "trap"), ("How it'?s examined", "exam")):
        mm = re.search(rf"^##\s*{head}\s*$(.*?)(?=^##\s|\Z)", text, re.M | re.S | re.I)
        if not mm:
            continue
        paras = [x.strip() for x in re.split(r"\n\s*\n|\n(?=[-*] )", mm.group(1)) if len(x.strip()) > 20]
        best = sorted(paras, key=lambda x: -cards._overlap(idea, x))[:1]
        for b in best:
            if cards._overlap(idea, b) > 0:
                out.append({"k": k, "depth": "fast" if k != "exam" else "full", "text": b, "tag": tag})
    return [x | {"fallback": True} for x in out + tips], gen


def _pretest_card(vault: Path, m: str, entry: dict, idea: dict, items: list[dict], seen: list[str],
                  asked: list[str] | None = None) -> dict | None:
    """One non-lecturer bank MCQ or an instantly-marked typed check, if the idea has one (lecturer questions are kept
    for timed blocks)."""
    for c in cards.checks_for(vault, m, entry, idea, items):
        if c["key"] in seen or (asked is not None and _dup(_stem(c), asked)):
            continue
        if c["type"] == "mcq" and c.get("origin") != "lecturer":
            return c
        if c["type"] in ("cloze", "maths", "boolean", "truthtable", "trace"):
            return c
    return None


def clip(s: str, n: int) -> str:
    """Shorten for a label at a word boundary OUTSIDE any $...$ span, with "…" (never mid-word, never inside maths)."""
    s = str(s or "").strip()
    if len(s) <= n:
        return s
    head = s[:n]
    if len(s) > n and not s[n].isspace():
        head = head.rsplit(" ", 1)[0] if " " in head else head
    opens = [m.start() for m in re.finditer(r"(?<!\\)\$", head)]
    if len(opens) % 2:   # the cut falls inside $...$: stop before that span began
        head = head[:opens[-1]]
    return head.rstrip(" ,;:") + "…"


def _fresh(vault: Path, s: dict, m: str, topic: str, **kw) -> dict | None:
    """review._fresh_check, minus anything already asked in this topic today; what it serves is remembered."""
    asked = _asked(s, topic)
    c = review._fresh_check(vault, m, topic, skip=lambda x: _dup(_stem(x), asked), **kw)
    if c:
        asked.append(_stem(c))
    return c


def _stem(c: dict) -> str:
    """What a check asks, normalised: two checks with the same (or a ≥80% similar) stem are the same question."""
    import re
    q = " ".join(str(x) for x in (c.get("prompt"), c.get("text"), (c.get("public") or {}).get("stem"), c.get("stem")) if x)
    return re.sub(r"\s+", " ", q or c.get("key", "")).strip().lower()[:400]


def _dup(stem: str, asked: list[str]) -> bool:
    import difflib
    return any(stem == a or difflib.SequenceMatcher(None, stem, a).ratio() >= 0.8 for a in asked)


def _asked(s: dict, topic: str) -> list[str]:
    """Stems already asked in this topic today: never asked again (a miss is re-asked with a DIFFERENT question)."""
    return s.setdefault("asked_q", {}).setdefault(topic, [])


def _check_card(vault: Path, m: str, entry: dict, idea: dict, items: list[dict], seen: list[str],
                asked: list[str] | None = None) -> dict | None:
    pool = [c for c in cards.checks_for(vault, m, entry, idea, items) if c["key"] not in seen
            and not (asked is not None and _dup(_stem(c), asked))]
    return pool[0] if pool else None


def _serve(card: dict, m: str, role: str, head: dict, extra: dict | None = None) -> dict:
    out = session._serve(card | {"engine": "study", "role": role, "item_module": m}, m, MODE_FOR.get(role, "learn"),
                         {"engine": "study", "role": role} | (extra or {}))
    shown = {k: v for k, v in (extra or {}).items() if k in ("label", "timed_i", "timed_n", "pace", "iid")}
    return head | {"kind": "check"} | out | {"role": role} | shown


def _tick(s: dict, topic: str):
    s["n"] = s.get("n", 0) + 1
    for r in s.get("requeue", []):
        r["after"] -= 1
    s["last_topic"] = topic


# ---------------------------------------------------------------- fast pace: one idea per card, a quiz per section
PROC_TOPIC = re.compile(r"natural deduction|deduction|counting|combinat|permutation|binomial|truth table|bayes|trac(e|ing)|recurs|induction", re.I)


def _fast(vault: Path, m: str) -> bool:
    return planner.teach_pace(vault, m) == "fast"


def _fast_idea(vault: Path, m: str, cur: dict, rec: dict) -> bool:
    """A first-time pass through an idea in fast pace (a re-teach after a miss is the full explanation)."""
    return _fast(vault, m) and not cur.get("reteach") and not rec.get("full")


def _open_miss(vault: Path, iid: str) -> bool:
    try:
        return any(x.get("idea") == iid and x.get("status") != "fixed" and not x.get("held") and x.get("my_status") != "ignore"
                   for x in mistakes.load(vault))
    except Exception:
        return False


def _fast_card(vault: Path, st: dict, s: dict, t: dt.datetime, entry: dict, idea: dict, rec: dict, cur: dict, head: dict) -> dict | None:
    """The idea in plain words plus one example, on one card. A procedural idea (steps, code, deduction, counting...)
    gets its worked example first, as its own card. Deeper parts (why, trap, how it's examined) wait behind S. An idea
    already known shows the claim only. Never a bare label: the note's own sentence while the AI one is written."""
    m, topic = cur["module"], cur["topic"]
    cfg = planner.fast_cfg(vault)
    chunks, gen = chunks_for(vault, m, entry, idea)
    if gen.get("status") in ("making", "queued") and cur.get("chunk", 0) == 0:
        w = _wait(cur, t)
        if w:
            return w
    if cur.get("fallback") and not gen.get("fallback"):   # the AI explanation is ready: swap it in
        cur["fallback"] = False
    if gen.get("fallback"):
        cur["fallback"] = True
    claim = next((c for c in chunks if c["k"] in ("claim", "reteach")), chunks[0] if chunks else None)
    if claim is None:
        return None
    ex = next((c for c in chunks if c["k"] == "example"), None)
    deeper = [{"k": c["k"], "text": c["text"], "tag": c.get("tag", "")} for c in chunks if c is not claim and c is not ex]
    ctext = claim["text"]
    if claim.get("fallback"):
        try:
            ctext = cards.full_text(idea["label"], (vault / entry["note"]).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            ctext = idea["label"]
    known = bool(rec.get("taught") or rec.get("state") in ("taught", "learned", "retired")) and not _open_miss(vault, idea["id"])
    proc = ex is not None and not known and (idea.get("where") in cfg["worked_first"] or bool(PROC_TOPIC.search(topic)))
    one = proc and _lec_mode(vault, m, entry.get("lecture", ""))   # lecture mode: worked example + idea on ONE card
    stage = cur.get("chunk", 0) if proc and not one else 0
    if one:
        parts = [{"h": "Worked example", "k": "example", "text": ex["text"], "tag": ex.get("tag", "")},
                 {"h": "The idea", "k": "claim", "text": ctext, "tag": claim.get("tag", "")}]
        label, last, proc = "Learn", True, False
    elif proc and stage == 0:
        parts = [{"h": "Worked example", "k": "example", "text": ex["text"], "tag": ex.get("tag", "")}]
        label, last = "Worked example", False
    else:
        parts = [{"h": "The idea", "k": "claim", "text": ctext, "tag": claim.get("tag", "")}]
        if ex is not None and not known and not proc:
            parts.append({"h": "Example", "k": "example", "text": ex["text"], "tag": ex.get("tag", "")})
        label, last = "Learn", True
    words = sum(len(p["text"].split()) for p in parts)
    dwell = min(4 if known else cfg["dwell_cap_s"], words / 450 * 60)
    card = {"type": "explain", "idea": idea["id"], "topic": topic, "key": f"explain:{idea['id']}:f{stage}",
            "fast": True, "last": last}
    out = session._serve(card | {"engine": "study", "role": "explain"}, m, "learn", {"engine": "study", "role": "explain"})
    return head | {"kind": "explain", "card_id": out["card_id"], "iid": idea["id"], "chunk": stage + 1, "of": 2 if proc else 1,
                   "k": parts[0]["k"], "text": "\n\n".join(p["text"] for p in parts), "tag": parts[0]["tag"], "parts": parts,
                   "deeper": deeper, "fast": True, "known": known, "dwell_s": round(dwell, 1), "gen": gen,
                   "label": idea["label"], "reteach": False, "mode": "learn", "tailored": None, "for_you": False,
                   "fallback": bool(claim.get("fallback")), "section_label": label}


def _skim(vault: Path, st: dict, s: dict, t: dt.datetime, m: str, scope) -> dict | None:
    """Fast pace covers EVERY idea: the ideas the budget deferred are skimmed (the claim only, ~12 s). Topic mode: at the end of
    their topic, after its section quizzes. Lecture mode: once every fully taught idea of the LECTURE is taught, the rest of
    the lecture's ideas in its own order, then the lecture's one quiz (which asks them)."""
    s["lec_next"] = ""
    if not _fast(vault, m) or s.get("quiz") or s.get("quiz_due") or s.get("endquiz") or s.get("lquiz"):
        return None
    topic = scope["topic"] if scope != "auto" and "topic" in scope else s.get("last_topic", "")
    entry = _entry(vault, m, topic) if topic else None
    if not entry:
        return None
    lec_on = _lec_mode(vault, m, entry.get("lecture", ""))
    if lec_on:
        from . import triage
        ents = lecture.lecture_entries(triage.entries(vault, m), entry["lecture"])
        # note order: a skim card comes where its line is in the note, between the full cards (nothing saved for the end)
        seq = []
        for e in ents:
            sk = set(e.get("skim_ids") or [])
            allx = [(i, False) for i in e["ideas"] if not i.get("nonexam")] + [(i, True) for i in e.get("deferred_ideas", []) if i["id"] in sk]
            seq += [(e, i, k) for i, k in sorted(allx, key=lambda x: int(x[0].get("line") or 0))]
        seen0 = _seen(st, s)
        first = next(((e, i, k) for e, i, k in seq if not _was_taught(st["ideas"].get(i["id"]))
                      and (st["ideas"].get(i["id"]) or {}).get("state") not in planner.LEARNED
                      and not (k and (i["id"] in seen0["ids"] or _textkey(i["label"]) in seen0["text"]))), None)
        if not first or not first[2] or (s.get("current") or {}).get("iid"):
            s["lec_next"] = first[1]["id"] if first and not first[2] else ""   # step 11 teaches exactly this one next
            return None   # the next one in the note is a full card (or one is under way): the normal flow teaches it
        cands = [(e, i) for e, i, k in seq if k]
        cands = [(first[0], first[1])] + [c for c in cands if c[1]["id"] != first[1]["id"]]
    else:
        if not entry.get("deferred_ideas"):
            return None
        ts = (st.get("topics") or {}).get(f"{m}|{topic}") or {}
        if any(not _was_taught(st["ideas"].get(i["id"])) for i in entry["ideas"] if not i.get("nonexam")):
            return None
        if _quiz_runs(vault, entry) and not ts.get("quiz_done"):
            return None
        cands = [(entry, i) for i in entry["deferred_ideas"]]
    seen = _seen(st, s)
    pick = next(((e, i) for e, i in cands if not _was_taught(st["ideas"].get(i["id"]))
                 and i["id"] not in seen["ids"] and _textkey(i["label"]) not in seen["text"]), None)
    if not pick:
        return None
    entry, idea = pick
    topic = entry["topic"]
    _mark_seen(s, idea)   # shown once per sitting, even if its Enter never arrives (expired card, a restart)
    also = None   # lecture mode: the next line of the same note rides on this card when it is a skim too (2 lines, ~15 s)
    if lec_on:
        k0 = next((n for n, x in enumerate(seq) if x[1]["id"] == idea["id"]), None)
        if k0 is not None and k0 + 1 < len(seq):
            e2, i2, sk2 = seq[k0 + 1]
            if sk2 and e2["topic"] == topic and not _was_taught(st["ideas"].get(i2["id"])):
                also = i2
                _mark_seen(s, i2)
    v4 = explain.load_idea(vault, m, entry, idea["id"])   # the AI claim if it already exists; never requested for a skim
    tag = f"[from your note: {Path(entry['note']).stem}]"
    if v4 and v4.get("chunks"):
        text, tag = v4["chunks"][0]["text"], v4["chunks"][0].get("tag", tag)
    else:
        try:
            text = cards.full_text(idea["label"], (vault / entry["note"]).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            text = idea["label"]
    if also:
        try:
            t2 = cards.full_text(also["label"], (vault / entry["note"]).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            t2 = also["label"]
        text = f"{text}\n\n{t2}"
    done = sum(1 for _, i in cands if _was_taught(st["ideas"].get(i["id"])))
    card = {"type": "explain", "idea": idea["id"], "topic": topic, "key": f"skim:{idea['id']}", "skim": True,
            "also": [also["id"]] if also else []}
    out = session._serve(card | {"engine": "study", "role": "skim"}, m, "learn", {"engine": "study", "role": "skim"})
    parts = [{"h": "Skim", "k": "claim", "text": text, "tag": tag}]
    return _head(vault, m, topic, entry, st) | {
        "kind": "explain", "card_id": out["card_id"], "iid": idea["id"], "chunk": 1, "of": 1, "k": "claim", "text": text, "tag": tag,
        "parts": parts, "deeper": [], "fast": True, "skim": True, "known": False, "dwell_s": round(min(3.0, len(text.split()) / 450 * 60), 1),
        "gen": {"status": "ready"}, "label": idea["label"], "reteach": False, "mode": "learn", "tailored": None, "for_you": False,
        "fallback": False, "ctx": _ctx(vault, entry, idea), "section_label": f"Skim {done + 1}/{len(cands)} · E for the full card"}


def _textkey(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(label or "").lower()).strip()[:120]


def _seen(st: dict, s: dict) -> dict:
    """Ideas already shown or taught in this sitting (today): by id, and by wording (two ids, same sentence)."""
    day = s.get("day", "")
    ids = set(s.get("shown_ideas") or [])
    for iid, r in st["ideas"].items():
        if str(r.get("taught") or "")[:10] == day or str(r.get("last_taught") or "")[:10] == day:
            ids.add(iid)
    text = set(s.get("shown_text") or [])
    return {"ids": ids, "text": text}


def _mark_seen(s: dict, idea: dict):
    s.setdefault("shown_ideas", []).append(idea["id"])
    s.setdefault("shown_text", []).append(_textkey(idea["label"]))


def _was_taught(rec: dict | None) -> bool:
    return taught.is_taught(rec)   # the one rule: a question may only target an idea whose `taught` is set


def can_complete(entry: dict, st: dict) -> bool:
    """The only path to topic-done: every examinable idea taught AND checked (or flagged nocheck: no question exists)."""
    ex = [i for i in entry["ideas"] if not i.get("nonexam")]
    for i in ex:
        r = st["ideas"].get(i["id"]) or {}
        if not r.get("taught") and r.get("state") not in ("learned", "retired") :
            return False
        if not r.get("checked") and not r.get("nocheck") and not r.get("migrated"):
            return False
    return bool(ex)


def _quiz_runs(vault: Path, entry: dict) -> list[list[dict]]:
    cfg = planner.fast_cfg(vault)
    return ideas.sections(entry, cfg["section_target"], cfg["section_max"], cfg["section_min"])


def _run_key(run: list[dict]) -> str:
    return run[0]["id"]


def _quiz_due(vault: Path, st: dict, s: dict, m: str, entry: dict, iid: str) -> None:
    """After an idea is taught: if its run of 3-5 ideas is now all taught, its quiz is due."""
    if _lec_mode(vault, m, entry.get("lecture", "")):
        return   # lecture mode: one quiz per lecture instead
    ts = st.setdefault("topics", {}).get(f"{m}|{entry['topic']}") or {}
    for run in _quiz_runs(vault, entry):
        if any(i["id"] == iid for i in run):
            if _run_key(run) not in ts.get("quiz_runs", []) and all((st["ideas"].get(i["id"]) or {}).get("taught") for i in run):
                s["quiz_due"] = {"module": m, "topic": entry["topic"], "key": _run_key(run)}
            return


def _quiz_check(vault: Path, m: str, entry: dict, idea: dict, items: list[dict], seen: list[str], asked: list[str]) -> dict | None:
    cfg = planner.fast_cfg(vault)
    types = set(cfg["quiz_types"]) | ({"written"} if cfg.get("written_in_quiz") else set())
    for c in cards.checks_for(vault, m, entry, idea, items):
        if c["key"] in seen or c["type"] not in types or _dup(_stem(c), asked):
            continue
        if c.get("from") == "explain":
            c = c | {"prompt": f"{(c.get('ctx') or {}).get('concept') or idea['topic']}: fill the gap."}   # in a quiz it is a plain question, not "from what you just read"
        return c
    return None


def _sectionquiz(vault: Path, st: dict, s: dict, t: dt.datetime, m: str, items: list[dict]) -> dict | None:
    """One question per idea of a just-taught run of 3-5 ideas, shuffled, instant types only (no AI marking). Right =
    checked; a miss = a re-teach, then a different question 3-5 cards later (all before the topic test)."""
    q = s.get("quiz")
    if not q:
        d = s.get("quiz_due")
        if not d or d["module"] != m:
            return None
        s["quiz_due"] = None
        entry = _entry(vault, m, d["topic"])
        ts = st.setdefault("topics", {}).setdefault(f"{m}|{d['topic']}", {})
        run = next((r for r in (_quiz_runs(vault, entry) if entry else []) if _run_key(r) == d["key"]), None)
        if not run or d["key"] in ts.get("quiz_runs", []):
            return None
        ids = [i["id"] for i in run]
        RNG.shuffle(ids)
        q = s["quiz"] = {"module": m, "topic": d["topic"], "key": d["key"], "ids": ids, "i": 0, "right": 0, "n": 0, "wrong": []}
    entry = _entry(vault, q["module"], q["topic"])
    while entry and q["i"] < len(q["ids"]):
        iid = q["ids"][q["i"]]
        q["i"] += 1
        idea = _idea(entry, iid)
        rec = st["ideas"].setdefault(iid, _idea_rec(q["module"], q["topic"]))
        if not idea or not rec.get("taught"):   # an untaught idea is never quizzed
            continue
        c = _quiz_check(vault, q["module"], entry, idea, bank.load(vault, q["module"]), rec.setdefault("seen", []), _asked(s, q["topic"]))
        if not c:   # nothing instant to ask: the end-of-topic test tries again (and flags it if there is truly nothing)
            rec["await_check"] = not rec.get("checked")
            continue
        rec.setdefault("seen", []).append(c["key"])
        _asked(s, q["topic"]).append(_stem(c))
        q["n"] += 1
        _tick(s, q["topic"])
        return _serve(c, q["module"], "quiz", _head(vault, q["module"], q["topic"], entry, st),
                      {"iid": iid, "label": f"Quick quiz {q['i']}/{len(q['ids'])} · {q['topic']}"})
    s["quiz"] = None
    ts = st.setdefault("topics", {}).setdefault(f"{q['module']}|{q['topic']}", {})
    ts.setdefault("quiz_runs", []).append(q["key"])
    if entry and all(_run_key(r) in ts["quiz_runs"] for r in _quiz_runs(vault, entry)):
        ts["quiz_done"] = True
    s["at_boundary"] = True   # mistake retests are allowed here, one at most
    if not q["n"]:
        return None
    wrong = [clip(w, 40) for w in dict.fromkeys(q["wrong"])]
    return {"kind": "endquiz-done", "engine": "study", "module": q["module"], "topic": q["topic"], "right": q["right"], "n": q["n"],
            "section": True, "text": f"{q['right']}/{q['n']}" + (f" · re-teaching: {', '.join(wrong[:4])}" if wrong else " · every idea right")}


def _ctx(vault: Path, entry: dict, idea: dict) -> dict:
    """The idea's name and its rule in plain English, for cards that would otherwise lean on an earlier card."""
    from . import selfcontained
    try:
        nt = (vault / entry["note"]).read_text(encoding="utf-8", errors="replace")
    except OSError:
        nt = ""
    return {"concept": selfcontained.concept_of(idea), "summary": selfcontained.summary_of(idea, nt, reveal=True)}


def _recall_card(vault: Path, st: dict, s: dict, iid: str, m: str) -> dict | None:
    """Light retrieval: an ungraded tap-to-reveal gap on an idea just shown (never recorded, never a mistake)."""
    rec = st["ideas"].get(iid) or {}
    entry = _entry(vault, m, rec.get("topic", ""))
    idea = _idea(entry, iid) if entry else None
    ex = (explain.load_idea(vault, m, entry, iid) or {}) if entry else {}
    ck = next(iter(ex.get("checks") or []), None)
    if not (idea and ck) or iid in s.setdefault("recalled", []):   # one recap per idea per sitting
        return None
    s["recalled"].append(iid)
    return _head(vault, m, entry["topic"], entry, st) | {
        "kind": "recall", "engine": "study", "iid": iid, "text": ck["text"], "blanks": ck["blanks"], "tag": ck.get("tag", ""),
        "label": idea["label"], "ctx": _ctx(vault, entry, idea)}


# ---------------------------------------------------------------- worksheets, as cards
def _ws_sheets(vault: Path, m: str) -> list[dict]:
    """The module's worksheets: lecture-mode lectures with picks get one virtual sheet each (their hand-picked questions);
    the other lectures keep the lecturers' whole sheet as before."""
    from . import worksheets, wsblock
    lecs = list(dict.fromkeys(e["lecture"] for e in ideas.module_ideas(vault, m)))
    virtual = [x for x in wsblock.sheets(vault, m, lecs) if lecture.scoped(vault, m, x["lecture"])
               and lecture.budget(vault, m, x["lecture"])["ws"] != 0]   # no minutes for it: no worksheet
    have = {x["lecture"] for x in virtual}
    old = [x for x in worksheets.sheets(vault, m) if not x.get("unparsed") and x["lecture"] not in have
           and not lecture.scoped(vault, m, x["lecture"])]
    return old + virtual


def _ws_lecture_ready(vault: Path, st: dict, m: str, sheet: dict) -> bool:
    from . import triage
    if sheet.get("picks"):   # lecture mode: after the lecture's quiz and the re-teach of what it missed
        ls = (st.get("lectures") or {}).get(f"{m}|{sheet['lecture']}") or {}
        sess = (st.get("session") or {})
        names = {e["topic"] for e in triage.entries(vault, m) if e["lecture"] == sheet["lecture"]}
        return bool(ls.get("quiz_done")) and not any(r["topic"] in names for r in sess.get("requeue", []))
    es = [e for e in triage.entries(vault, m) if e["lecture"] == sheet["lecture"]]
    return bool(es) and all(can_complete(e, st) or not e["ideas"] for e in es)


def _ws_pending(vault: Path, st: dict, s: dict, m: str) -> dict | None:
    """The worksheet to be on: one in progress / opened by hand, else the first whose lecture is fully checked."""
    done = st.setdefault("worksheets", {})
    forced = s.get("ws")
    sheets = _ws_sheets(vault, m)
    if forced:
        sh = next((x for x in sheets if x["id"] == forced), None)
        if sh and not (done.get(f"{m}|{sh['id']}") or {}).get("done"):
            return sh
        s["ws"] = None
    parked = set(s.get("ws_parked") or [])
    for sh in sheets:
        if sh["id"] in parked:
            continue   # Esc parked it: the Topics drawer reopens it
        if not (done.get(f"{m}|{sh['id']}") or {}).get("done") and _ws_lecture_ready(vault, st, m, sh):
            return sh
    return None


def _worksheet(vault: Path, st: dict, s: dict, t: dt.datetime, m: str, plan: dict) -> dict | None:
    """The next worksheet question as a normal Flow card (one at a time, no calculator, whiteboard underneath). Lecture mode:
    the hand-picked questions (config/worksheet_picks.json); otherwise short on time (the quick-pass depth): only the
    questions on top-weight ideas, and the card says how many were left out."""
    from . import triage, worksheets, wsblock
    sh = _ws_pending(vault, st, s, m)
    if not sh:
        return None
    ents = [e for e in triage.entries(vault, m) if e["lecture"] == sh["lecture"]]
    picked = bool(sh.get("picks"))
    if picked:
        its = wsblock.items(vault, m, sh)
        cap = lecture.budget(vault, m, sh["lecture"]).get("ws")
        if cap is not None:
            its = its[:int(cap)]
        full = [e | {"ideas": e["ideas"] + e.get("deferred_ideas", [])} for e in ents]
        keep = [({"n": it["n"], "stars": it["stars"], "text": it["text"], "solution": it["solution"], "item": it},
                 worksheets.map_idea(full, (it["text"] or it["solution"] or ""), strict=False), not it["optional"]) for it in its]
    else:
        rows = worksheets.classify(vault, sh, ents)   # core first, then optional
        quick = plan["modules"][m]["depth"] == "recognition" and not s.get("ws")   # short on time: core only
        keep = [(q, mp_, core) for q, mp_, core in rows if core or not quick] or rows[:1]
    rec = st["worksheets"].setdefault(f"{m}|{sh['id']}", {"i": 0, "right": 0, "marks": {}})
    rec["skipped"] = 0 if picked else len(rows) - len(keep)
    rec["total"] = len(keep)
    if rec["i"] >= len(keep):
        rec["done"] = True
        s["ws"] = None
        return None
    q, mp_, core = keep[rec["i"]]
    topic, iid = mp_ if mp_ else (ents[-1]["topic"] if ents else "", "")
    entry = _entry(vault, m, topic)
    it = q.get("item")
    card = {"type": "worksheet", "idea": iid, "topic": topic, "key": f"ws:{sh['id']}:{q['n']}", "expected": q["solution"],
            "sheet_id": sh["id"], "n": q["n"], "prompt": q["text"] or f"{sh['name']} question {q['n']}", "item": it}
    out = session._serve(card | {"engine": "study", "role": "worksheet"}, m, "learn", {"engine": "study", "role": "worksheet"})
    nq = 1 if it and it.get("qspec") else 0   # the crop itself is made by /ws/img (prepared ahead below), never here
    if it:
        nxt = keep[rec["i"] + 1][0].get("item") if rec["i"] + 1 < len(keep) else None
        wsblock.prewarm(vault, [it.get("qspec"), it.get("sspec"), (nxt or {}).get("qspec"), (nxt or {}).get("sspec")])
    base = f"/api/flow/ws/img?card_id={out['card_id']}&k=q&i="
    return _head(vault, m, topic, entry, st) | {
        "kind": "worksheet", "card_id": out["card_id"], "iid": iid, "sheet": sh["name"], "sheet_id": sh["id"], "n": q["n"],
        "stars": q["stars"], "i": rec["i"] + 1, "of": len(keep), "skipped": rec["skipped"], "ncore": sum(1 for r in keep if r[2]), "text": q["text"],
        "qimgs": [base + str(k) for k in range(nq)], "lecture_ws": picked, "alt": wsblock.ALT.get(json.dumps((it or {}).get("qspec"), sort_keys=True)) or (it or {}).get("alt", ""),
        "has_solution": bool(q["solution"] or (it or {}).get("sspec")), "board_key": f"ws-{sh['id']}-{re.sub(r'[^A-Za-z0-9.]+', '-', str(q['n']))}"
                                                                          + (f"-{it['sheet']}" if it and it.get("sheet") else ""),
        "file": sh["file"] or (it or {}).get("qspec", {}).get("pdf", ""),
        "core": core, "label": f"{sh['name']} · question {q['n']} ({rec['i'] + 1}/{len(keep)})" + ("" if core else " · optional"), "module": m, "topic": topic}


def worksheet_solution(vault: Path, card_id: str, typed: str = "") -> dict:
    """Show answer: the official solution for THIS question only (the student's working stays on the board), the images of
    its page region when the sheet has them, the sheet's correction note if it has one, and a short method note (generated
    once, cached, tagged [generated]). Nothing of this is in the card before this call."""
    from . import worksheets, wsblock
    p = session.PENDING.get(card_id)
    if not p or p.get("type") != "worksheet":
        return {"error": "That question has gone."}
    p["revealed"] = True
    it = p.get("item") or {}
    out = {"solution": p.get("expected", ""), "match": worksheets.instant(typed, p.get("expected", ""))}
    if it:
        sp = it.get("sspec")
        out["images"] = [f"/api/flow/ws/img?card_id={card_id}&k=s&i={k}" for k in range(wsblock.count(vault, sp))] if sp else []
        out["note"] = it.get("note", "")
        out["tag"] = it.get("tag", "")
        method = wsblock.cached_method(vault, p["module"], it)
        if not method:
            try:
                method = wsblock.explain_method(vault, p["module"], it)
            except Exception as e:
                print("flow: ws method:", e)
        out["method"] = method
    return out


def worksheet_markboard(vault: Path, card_id: str, png_b64: str) -> dict:
    """Mark my board: the whiteboard (a PNG from the page) marked against the official solution by Claude. Only after Show
    answer. Nothing is recorded here: the student still marks themselves 1 / 2 / 3 (the suggestion is only shown)."""
    import base64, shutil, tempfile
    from . import grade, wsblock
    p = session.PENDING.get(card_id)
    if not p or p.get("type") != "worksheet":
        return {"error": "That question has gone."}
    if not p.get("revealed"):
        return {"error": "Show the answer first."}
    try:
        raw = base64.b64decode(png_b64.split(",", 1)[-1], validate=False)
    except ValueError:
        return {"error": "Couldn't read the board picture."}
    if len(raw) < 200:
        return {"error": "The board is empty."}
    it = p.get("item") or {}
    folder = tempfile.mkdtemp(prefix="wsmark-")
    try:
        (Path(folder) / "board.png").write_bytes(raw)
        files = ["board.png"]
        for name, spec in (("solution.png", it.get("sspec")), ("question.png", it.get("qspec"))):
            try:
                img = wsblock.image(vault, spec, 0) if spec else None
            except Exception:
                img = None
            if img:
                (Path(folder) / name).write_bytes(img)
                files.append(name)
        q = it.get("alt") or wsblock.ALT.get(json.dumps(it.get("qspec"), sort_keys=True)) or p.get("prompt") or ""
        try:
            r = grade.grade_ws_board(str(q), str(p.get("expected") or ""), folder, files)
        except Exception as e:
            return {"error": f"Couldn't mark it: {str(e)[:200]}"}
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    p["board_mark"] = r
    return r


def worksheet_image(vault: Path, card_id: str, kind: str, i: int) -> bytes | None:
    """A crop from the question's (or, once revealed, the solution's) page; never the solution before Show answer."""
    from . import wsblock
    p = session.PENDING.get(card_id)
    it = (p or {}).get("item")
    if not it:
        return None
    if kind == "s" and not p.get("revealed"):
        return None
    spec = it.get("qspec") if kind == "q" else it.get("sspec")
    try:
        return wsblock.image(vault, spec, i) if spec else None
    except Exception as e:
        print("flow: ws image:", e)
        return None


def _ws_state(st: dict, m: str, sheet_id: str) -> dict:
    return st.setdefault("worksheets", {}).setdefault(f"{m}|{sheet_id}", {"i": 0, "right": 0, "marks": {}})


def worksheet_mark(vault: Path, card_id: str, mark: str, mine: str = "") -> dict:
    """Self-mark after the reveal: right / partial / wrong, plus an optional "what went wrong" line. Recorded through record.py
    (source flow-worksheet, self_marked); a partial or wrong one is a mistake whose misconception is the student's own words
    (no AI diagnosis) and goes into Review."""
    from . import record
    t = planner.now()
    p = session.PENDING.pop(card_id, None)
    if not p or p.get("type") != "worksheet" or mark not in ("right", "partial", "wrong"):
        return next_card(vault, "")
    m, topic, iid = p["module"], p["topic"], p.get("idea", "")
    score = {"right": 2, "partial": 1, "wrong": 0}[mark]
    mine = (mine or "").strip()[:400]
    fb: dict = {}
    if topic:
        r = record.written(vault, m, {"type": "written", "prompt": p["prompt"], "topic": topic, "expected": (p.get("expected", "") or "see the official solution")[:600]},
                           "(worked on the board)", {"score": score, "of": 2, "missing": mine or "see the official solution",
                                                    "misconception": mine}, "worksheet", self_marked=True)
        fb["mistake"] = (r.get("mistake") or {}).get("id", "")
    with _lock:
        st = load(vault)
        s = _sess(st, t)
        w = _ws_state(st, m, p["sheet_id"])
        w["marks"][str(p["n"])] = mark
        w["right"] += 1 if mark == "right" else 0
        w["i"] += 1
        rec = st["ideas"].get(iid) if iid else None
        if rec is not None and mark != "right":
            rec["misses"] = rec.get("misses", 0) + 1   # no re-teach card mid-worksheet: Review brings it back
            try:
                review._ideas(vault).review({"id": iid, "topic": topic, "module": m, "label": ""}, "again",
                                            f"ws-{iid}-{_day(t)}-{p['n']}", logged=True)
            except Exception as e:
                print("flow: worksheet review:", e)
        _tick(s, topic)
        save(vault, st)
    return next_card(vault, "")


def worksheet_skip(vault: Path, card_id: str) -> dict:
    """S: on to the next question; this one stays not attempted (nothing recorded)."""
    p = session.PENDING.pop(card_id, None)
    if not p or p.get("type") != "worksheet":
        return next_card(vault, "")
    with _lock:
        st = load(vault)
        w = _ws_state(st, p["module"], p["sheet_id"])
        w["marks"][str(p["n"])] = "skipped"
        w["i"] += 1
        save(vault, st)
    return next_card(vault, "")


def worksheet_park(vault: Path, card_id: str) -> dict:
    """Esc: park the worksheet where it is (the Topics drawer shows its progress and reopens it)."""
    p = session.PENDING.pop(card_id, None)
    t = planner.now()
    with _lock:
        st = load(vault)
        s = _sess(st, t)
        if p and p.get("type") == "worksheet":
            pk = s.setdefault("ws_parked", [])
            if p["sheet_id"] not in pk:
                pk.append(p["sheet_id"])
            s["ws"] = None
        save(vault, st)
    return next_card(vault, "")


def worksheet_open(vault: Path, module: str, sheet_id: str, redo: bool = False) -> dict:
    """G -> Open: resume a worksheet where it stopped (Redo starts it again), whatever the lecture's progress."""
    with _lock:
        st = load(vault)
        s = _sess(st, planner.now())
        w = (st.get("worksheets") or {}).get(f"{module}|{sheet_id}") or {}
        if redo or w.get("done"):
            st.setdefault("worksheets", {}).pop(f"{module}|{sheet_id}", None)
        s["ws_parked"] = [x for x in s.get("ws_parked", []) if x != sheet_id]
        s["ws"] = sheet_id
        s["pick"] = module
        save(vault, st)
    return next_card(vault, module)


def _ws_minutes(vault: Path, m: str, sh: dict) -> tuple[float, float]:
    from . import triage, worksheets, wsblock
    if sh.get("picks"):   # from the picks list alone: no PDF is opened to estimate time
        picks = [str(p) for p in ((wsblock.load_picks().get(m) or {}).get(sh["code"]) or [])]
        cap = lecture.budget(vault, m, sh["lecture"]).get("ws")
        picks = picks[:int(cap)] if cap is not None else picks
        per = lecture.WS_MIN.get(m, 4.0)
        return per * sum(1 for p in picks if not p.endswith("?")), per * sum(1 for p in picks if p.endswith("?"))
    ents = [e for e in triage.entries(vault, m) if e["lecture"] == sh["lecture"]]
    return worksheets.minutes(worksheets.classify(vault, sh, ents))


def _ws_count(vault: Path, m: str, sh: dict) -> int:
    from . import wsblock
    n = len((wsblock.load_picks().get(m) or {}).get(sh["code"]) or [])
    cap = lecture.budget(vault, m, sh["lecture"]).get("ws")
    return min(n, int(cap)) if cap is not None else n


def worksheets_view(vault: Path, st: dict, m: str) -> list[dict]:
    from . import wsblock
    out = []
    for sh in _ws_sheets(vault, m):
        w = (st.get("worksheets") or {}).get(f"{m}|{sh['id']}") or {}
        core_m, opt_m = _ws_minutes(vault, m, sh)
        out.append({"id": sh["id"], "name": sh["name"], "lecture": sh["lecture"], "done": bool(w.get("done")),
                    "core_min": round(core_m), "optional_min": round(opt_m),
                    "answered": len(w.get("marks") or {}), "right": w.get("right", 0), "ready": _ws_lecture_ready(vault, st, m, sh),
                    "picks": bool(sh.get("picks")), "total": w.get("total") or (_ws_count(vault, m, sh) if sh.get("picks") else 0),
                    "parked": sh["id"] in set(((st.get("session") or {}).get("ws_parked")) or [])})
    return out


# ---------------------------------------------------------------- the next card
RESUME_GAP_MIN = 20


def _lecture_order(vault: Path, m: str, last: str, ranked: list[dict]) -> list[dict]:
    """After a topic, the next one is the next topic of the same lecture in its note order (if it is open to study),
    not whichever scores best; only when the lecture has none left does the score decide."""
    if not last or not ranked:
        return ranked
    ents = [e for e in planner.module_plan(vault, m, dt.datetime.now())["entries"]]
    cur = next((e for e in ents if e["topic"] == last), None)
    if not cur:
        return ranked
    names = [e["topic"] for e in ents if e["lecture"] == cur["lecture"]]
    open_ = {r["topic"] for r in ranked}
    after = names[names.index(last) + 1:] if last in names else []
    nxt = next((t_ for t_ in after if t_ in open_), None) or next((t_ for t_ in names if t_ in open_ and t_ != last), None)
    if not nxt:
        return ranked
    return [r for r in ranked if r["topic"] == nxt] + [r for r in ranked if r["topic"] != nxt]


def next_card(vault: Path, module: str = "auto", resume: bool = False, topic: str = "", idea: str = "", unpin: bool = False) -> dict:
    t = planner.now()
    with _lock:
        st = load(vault)
        s = _sess(st, t)
        _inherit_merged(vault, st)
        before = s.get("pick")
        if unpin:   # the drop-down changed, or the scope chip's ×: a pinned topic lets go
            s["pin"] = None
        if module and module != "auto" and module != "*":
            s["pick"] = module
        elif module == "auto":
            s["pick"] = "auto"
        if topic and module not in ("", "auto", "*"):   # Study this topic now (deep link / Topics drawer / a dot)
            s["pin"] = {"module": module, "topic": topic, "idea": idea}
            s["live"] = {}
            cur = s.get("current")
            if cur and cur["topic"] == topic and idea and cur.get("iid") != idea:   # a dot: the half-done section waits
                pk = s.setdefault("parked_ideas", {})
                pk[cur["iid"]] = cur
                while len(pk) > 8:
                    pk.pop(next(iter(pk)))
                s["current"] = None
            elif cur and cur["topic"] != topic:
                s["current"] = None   # another topic's idea: parked by scope below
        card = _resume_card(vault, st, s, t) if resume else None
        live = s.get("live") or {}
        lp = session.PENDING.get(live.get("card_id", ""))
        if not card and lp and not lp.get("answered") and not lp.get("grading") and s.get("pick") == before \
                and in_scope(live.get("card"), _scope(s)):
            card = live["card"]   # a refresh or mode switch: the same card again (no question burned)
        if not card:
            card = _choose(vault, st, s, t)
            for _ in range(3):   # never the same card twice in a row (a re-teach after a miss is a different card)
                k = _card_key(card)
                if not k or k != s.get("last_key") or (s.get("current") or {}).get("reteach"):
                    break
                _repeat_log(vault, k, card)
                iid = card.get("iid") or card.get("idea")
                if iid:
                    r_ = st["ideas"].setdefault(iid, _idea_rec(card.get("module") or "", card.get("topic") or ""))
                    r_["state"] = "taught" if r_.get("state") in ("new", "pretested", None) else r_["state"]
                    r_["taught"] = r_.get("taught") or t.isoformat(timespec="minutes")
                    r_["checked"] = r_.get("checked") or t.isoformat(timespec="minutes")
                    s.setdefault("shown_ideas", []).append(iid)
                if (s.get("current") or {}).get("iid") == iid:
                    s["current"] = None
                card = _choose(vault, st, s, t)
            s["last_key"] = _card_key(card)
            if card.get("kind") in ("check", "explain"):   # rationing: cards since the last mistake retest
                s["since_retest"] = 0 if card.get("role") == "mistake" else s.get("since_retest", 99) + (card.get("kind") == "check")
            s["live"] = {"card_id": card["card_id"], "card": card} if card.get("card_id") and card.get("kind") in ("check", "explain") else {}
        s["last_at"] = t.isoformat(timespec="seconds")
        sc = _scope(s)
        card["scope"] = "" if sc == "auto" else (f"Pinned: {sc['topic']}" if "topic" in sc else f"Module: {planner_short(sc['module'])}")
        save(vault, st)
        return card


def _card_key(card: dict) -> str:
    """What makes a card 'the same card': its kind, idea / question and section (not the random card id)."""
    if card.get("kind") not in ("explain", "check"):
        return ""
    return "|".join(str(card.get(k) or "") for k in ("kind", "iid", "idea", "chunk", "k", "question"))


def _repeat_log(vault: Path, key: str, card: dict) -> None:
    try:
        f = vault / ".hub" / "flow" / "repeat.log"
        f.parent.mkdir(parents=True, exist_ok=True)
        with f.open("a", encoding="utf-8") as fh:
            fh.write(f"{planner.now().isoformat(timespec='seconds')} WARNING same card twice in a row, moved on: {key[:160]} "
                     f"| {str(card.get('label') or '')[:80]}\n")
    except OSError:
        pass


def _plan(vault: Path, t: dt.datetime) -> dict:
    return planner.today(vault, t)


def _module_now(vault: Path, st: dict, s: dict, plan: dict) -> str | None:
    mods = list(plan["modules"])
    if not mods:
        return None
    if s.get("pick") in mods:
        return s["pick"]
    day = st.get("days", {}).get(plan["day"], {})
    learning = [m for m in mods if not plan["modules"][m]["past_stop"]] or mods
    def behind(m):
        want = plan["modules"][m]["minutes"] or 1
        return day.get(m, 0) / want
    return min(learning, key=behind)


def _choose(vault: Path, st: dict, s: dict, t: dt.datetime) -> dict:
    sett = planner.settings(vault)["study"]
    scope = _scope(s)
    _park(s, scope, t)
    # a recap question after "Resume where you left off"
    if s.get("recap_due"):
        iid = s.pop("recap_due")
        rec = st["ideas"].get(iid)
        c = _fresh(vault, s, rec["module"], rec["topic"], idea_id=iid) if rec and in_scope(rec, scope) else None
        if c:
            entry = _entry(vault, rec["module"], rec["topic"])
            _tick(s, rec["topic"])
            return _serve(c | {"idea": iid}, rec["module"], "recap", _head(vault, rec["module"], rec["topic"], entry, st),
                          {"iid": iid, "label": "Recap: where you left off"})
    # 2. a break
    if s.get("break_until") and t < dt.datetime.fromisoformat(s["break_until"]):
        return {"kind": "break", "engine": "study", "until": s["break_until"][11:16],
                "why": s.get("break_why", "")}
    plan = _plan(vault, t)
    m = scope["module"] if scope != "auto" and scope["module"] in plan["modules"] else _module_now(vault, st, s, plan)
    if not m:
        return {"kind": "study-done", "engine": "study", "why": "No exam coming up in Progress/cram.json."}
    mp = plan["modules"][m]
    items = bank.load(vault, m)
    # 4. a timed block under way
    if s.get("timed") and (scope != "auto" and ("topic" in scope or s["timed"]["module"] != m)):
        s["timed"] = None   # a quiz from outside what you picked stops
    if s.get("timed"):
        c = _timed_next(vault, st, s, t)
        if c:
            return c
    # 5. the mock, in the last hours before the exam
    if mp["mock_window"] and "topic" not in (scope if scope != "auto" else {}) and not (st["modules"].get(m) or {}).get("mock_seen"):
        st["modules"].setdefault(m, {})["mock_seen"] = t.isoformat(timespec="minutes")
        return {"kind": "mock", "engine": "study", "module": m, "exam": mp["exam"],
                "sheet": m in ("Mathematics A", "Imperative and Functional Programming")}
    # 6. time for timed exam practice
    if s.get("since_timed_min", 0) >= sett["block_min"] and "topic" not in (scope if scope != "auto" else {}):
        c = _timed_start(vault, st, s, t, m, items)
        if c:
            return c
        s["since_timed_min"] = 0.0
    acc = _accuracy(s)
    live = set(plan["modules"])
    s["requeue"] = [r for r in s.get("requeue", []) if r["module"] in live]   # an exam already sat: its misses drop
    if s.get("current") and s["current"]["module"] not in live:
        s["current"] = None
    # a worksheet opened by hand comes first; the idea under way waits in `current` and resumes after it
    if s.get("ws"):
        c = _worksheet(vault, st, s, t, m, plan)
        if c:
            return c
    # the idea under way finishes first (its explanation and checks)
    if s.get("current"):
        c = _continue_idea(vault, st, s, t, items_for=bank.load(vault, s["current"]["module"]))
        if c:
            return c
    # 7a. fast pace: an ungraded recall after every second new card, then the section quiz when a run is taught
    if s.get("recall"):
        iid_r, s["recall"] = s["recall"], None
        c = _recall_card(vault, st, s, iid_r, m)
        if c:
            return c
    if s.get("quiz") or s.get("quiz_due"):
        c = _sectionquiz(vault, st, s, t, m, items)
        if c:
            return c
    if s.get("lquiz"):   # the lecture's one quiz runs as a block
        c = _lecturequiz(vault, st, s, t, m, scope, items)
        if c:
            return c
    # 8. due work: misses whose countdown is done come back next, always
    rq = [r for r in s.get("requeue", []) if r["after"] <= 0]
    if rq:
        r = rq[0]
        s["requeue"].remove(r)
        s["current"] = {"iid": r["iid"], "module": r["module"], "topic": r["topic"], "phase": r.get("phase", "explain"),
                        "chunk": 0, "full": r.get("full", True), "reteach": True, "mistake": r.get("mistake", "")}
        c = _continue_idea(vault, st, s, t, items_for=bank.load(vault, r["module"]))
        if c:
            return c
    alld = [d for d in _due(vault, st, s, t, plan) if in_scope(d, scope)]
    pinned = scope != "auto" and "topic" in scope
    # mistake retests: rationed (at most 1 in 4 cards, never two in a row), none while a topic is pinned
    mdue = [] if pinned else [d for d in alld if d["kind"] == "mistake"]
    due = [d for d in alld if d["kind"] != "mistake"]
    past_stop = mp["past_stop"]
    # 7. warm-up: the first minutes of the day relearn yesterday's ideas
    today_min = sum((st.get("days", {}).get(plan["day"]) or {}).values())
    warm = [d for d in due if d["kind"] == "relearn" and d.get("yesterday")]
    if warm and today_min < sett["warmup_min"]:
        return _serve_due(vault, st, s, t, warm[0], label="Warm-up")
    # 8b. mistakes due a retest
    boundary = s.pop("at_boundary", False) if _fast(vault, m) else None
    if mdue and (boundary if boundary is not None else s.get("since_retest", 99) >= 3):
        for d in (mdue[:1] if boundary else mdue[:3]):
            c = _serve_due(vault, st, s, t, d)
            if c:
                return c
    # 9. reviews mixed in
    if due and (s.get("n", 0) % sett["review_every"] == sett["review_every"] - 1 or (acc is not None and acc < sett["band"][0]) or past_stop):
        c = _serve_due(vault, st, s, t, due[0])
        if c:
            return c
    # 10. no new ideas when struggling or past the stop-new time
    if (acc is not None and acc < sett["band"][0] and not pinned) or past_stop:   # a topic you pinned is taught anyway
        for d in due:
            c = _serve_due(vault, st, s, t, d)
            if c:
                return c
        c = _timed_start(vault, st, s, t, m, items) if not pinned else None
        if c:
            return c
        if past_stop:
            return {"kind": "study-done", "engine": "study", "module": m,
                    "why": "New learning has stopped for this exam: reviews and timed practice only, and nothing is due right now."}
    # 10b. the topic's deferred ideas, skimmed (claim only), then its end-of-topic quiz
    c = _skim(vault, st, s, t, m, scope)
    if c:
        return c
    c = _lecturequiz(vault, st, s, t, m, scope, items)   # lecture mode: all of the lecture taught -> its ONE quiz
    if c:
        return c
    c = _endquiz(vault, st, s, t, m, scope, items)
    if c:
        return c
    # 10c. a lecture's worksheet, once its last topic is checked (a pinned topic is never interrupted)
    if not pinned and not past_stop or s.get("ws"):
        c = _worksheet(vault, st, s, t, m, plan)
        if c:
            return c
    # 11. the best idea on the frontier (a topic pinned from the Topics drawer goes first)
    ranked = planner.rank_ideas(vault, m, t)
    ranked = _lecture_order(vault, m, s.get("last_topic", ""), ranked)   # carry on down the lecture, never jump about
    if s.get("lec_next") and not s.get("pin"):   # lecture mode: the next full idea in note order
        ranked = [r for r in ranked if r["iid"] == s["lec_next"]] + [r for r in ranked if r["iid"] != s["lec_next"]]
    if not pinned:
        c = _recap_lecture(vault, st, s, m, ranked)
        if c:
            return c
    pin = s.get("pin")
    if pinned:   # a pinned topic: only its own ideas
        entry = _entry(vault, m, pin["topic"])
        left = [i for i in (entry or {}).get("ideas", []) + [i for i in (entry or {}).get("deferred_ideas", []) if i["id"] == pin.get("idea")]
                if (st["ideas"].get(i["id"]) or {}).get("state") not in planner.LEARNED or i["id"] == pin.get("idea")]
        if pin.get("idea"):   # a link to one idea starts there
            left = sorted(left, key=lambda i: i["id"] != pin["idea"])
        ranked = [{"iid": i["id"], "topic": pin["topic"], "module": m} for i in left]
        want = pin.get("idea")
        if want and not s.get("current"):
            back = (s.get("parked_ideas") or {}).pop(want, None)
            if back:   # a section left half-done: carry on where it was
                s["current"] = back
                pin["idea"] = ""
                c = _continue_idea(vault, st, s, t, items_for=items)
                if c:
                    return c
            elif want not in [r["iid"] for r in ranked]:   # already learned: its check
                pin["idea"] = ""
                c = _fresh(vault, s, m, pin["topic"], idea_id=want)
                if c:
                    _tick(s, pin["topic"])
                    return _serve(c | {"idea": want}, m, "review", _head(vault, m, pin["topic"], entry, st),
                                  {"iid": want, "label": "Check: the section you picked"})
    for r in ranked:
        rec = st["ideas"].get(r["iid"]) or {}
        if rec.get("state") in planner.LEARNED or rec.get("await_check") or any(q["iid"] == r["iid"] for q in s.get("requeue", [])):
            continue
        if rec.get("grading"):
            continue
        if rec.get("taught") and not rec.get("checked") and _fast(vault, m):   # taught: its section quiz comes
            continue
        if rec.get("taught") and _fast(vault, m) and _lec_mode(vault, m, (_entry(vault, m, r["topic"]) or {}).get("lecture", "")):
            continue   # lecture mode: a taught idea is never taught again from the frontier (its quiz / Review / a miss re-teach it)
        key = f"{m}|{r['topic']}"
        if key not in s.setdefault("opened", []):   # a new topic opens with the plan strip
            s["opened"].append(key)
            entry = _entry(vault, m, r["topic"])
            if entry:
                explain.request(vault, m, entry, 0, r["iid"], limit=7)
                order = [e["topic"] for e in ideas.module_ideas(vault, m)]   # the NEXT topic in course order: its first 3 ideas
                k = order.index(r["topic"]) if r["topic"] in order else -1
                ne = _entry(vault, m, order[k + 1]) if 0 <= k < len(order) - 1 else None
                if ne:
                    explain.request(vault, m, ne, 1, limit=3)
            n_left = sum(1 for i in (entry or {}).get("ideas", []) if (st["ideas"].get(i["id"]) or {}).get("state") not in planner.LEARNED)
            try:   # the note's "In one sentence": the topic's gist, shown first (it isn't an idea of its own)
                summ = ideas.note_items._section((vault / entry["note"]).read_text(encoding="utf-8", errors="replace"), "In one sentence").strip() if entry else ""
            except OSError:
                summ = ""
            return _head(vault, m, r["topic"], entry, st) | {
                "kind": "topic-start", "summary": summ, "minutes": round(n_left * planner.module_plan(vault, m, t)["ewma"]),
                "ideas_left": n_left, "exam_days": mp["days"], "ready": mp["ready"], "depth": mp["depth"],
                "warnings": plan["warnings"], "triage": [x for x in plan["triage"] if f"of {planner_short(m)}" in x], "module_share": mp["share"]}
        if key not in s.setdefault("pretrained", []):   # key words + the question to keep in mind, once per topic
            entry = _entry(vault, m, r["topic"])
            tp = explain.load_topic(vault, m, entry) if entry else None
            if tp and (tp.get("pretrain") or tp.get("prequestion")):
                s["pretrained"].append(key)
                return _head(vault, m, r["topic"], entry, st) | {"kind": "pretrain", "terms": tp.get("pretrain") or [],
                                                                 "prequestion": (tp.get("prequestion") or {}).get("question", "")}
            gs = explain.status(vault, m, entry, r["iid"]) if entry else {"status": "none"}
            if gs["status"] in ("making", "queued"):
                w = _wait(s.setdefault("pre_wait", {}), t, key)
                if w:
                    return w
            s["pretrained"].append(key)
        back = (s.get("parked_ideas") or {}).pop(r["iid"], None)
        if back:   # a section parked by a jump resumes where it was
            s["current"] = back
            c = _continue_idea(vault, st, s, t, items_for=items)
            if c:
                return c
            continue
        st["ideas"].setdefault(r["iid"], _idea_rec(m, r["topic"]))
        st["ideas"][r["iid"]]["depth"] = st["ideas"][r["iid"]].get("depth") or mp["depth"]
        s["current"] = {"iid": r["iid"], "module": m, "topic": r["topic"], "phase": "pretest", "chunk": 0,
                        "full": st["ideas"][r["iid"]].get("full", False)}   # never several ideas per card
        c = _continue_idea(vault, st, s, t, items_for=items)
        if c:
            return c
    for d in due + (mdue if s.get("since_retest", 99) >= 1 and not _fast(vault, m) else []):
        c = _serve_due(vault, st, s, t, d)
        if c:
            return c
    if pinned:   # the pinned topic is done: say so, never drift into another topic
        for r_ in st["ideas"].values():   # taught but nothing fresh left to ask: no question exists (the audit lists it)
            if r_.get("topic") == pin["topic"] and r_.get("await_check") and not r_.get("checked"):
                r_.update(await_check=False, nocheck=True, state="learned", learned_on=_day(t))
        s["pin"] = None
        nxt = next((r for r in _lecture_order(vault, m, pin["topic"], planner.rank_ideas(vault, m, t)) if r["topic"] != pin["topic"]), None)
        return {"kind": "topic-done", "engine": "study", "module": m, "topic": pin["topic"], "next_topic": (nxt or {}).get("topic", "")}
    return {"kind": "study-done", "engine": "study", "module": m, "why": "Nothing on the frontier right now."}


ENDQUIZ_MAX = 10   # overridden by study.fast.topic_test_max in fast pace


def _endquiz(vault: Path, st: dict, s: dict, t: dt.datetime, m: str, scope, items: list[dict]) -> dict | None:
    """A mixed quiz when a topic's last idea has been taught: every examinable idea once (max 10; misses, slow ones and
    unchecked ones first), new questions only, shuffled. Right = checked; wrong = a normal miss (re-asked differently)."""
    q = s.get("endquiz")
    if not q:
        topic = scope["topic"] if scope != "auto" and "topic" in scope else s.get("last_topic", "")
        entry = _entry(vault, m, topic) if topic else None
        if entry and _lec_mode(vault, m, entry.get("lecture", "")):
            return None   # lecture mode: the lecture's quiz replaces the per-topic test
        key = f"{m}|{topic}"
        if not entry or (st.setdefault("topics", {}).get(key) or {}).get("endquiz") == _day(t):
            return None
        fast = _fast(vault, m)
        if fast and (entry.get("band") == "low" or not (st["topics"].get(key) or {}).get("quiz_done")):
            return None   # every section quiz first; a low-weight topic has no end-of-topic test
        exam = [i for i in entry["ideas"] if not i.get("nonexam") and _was_taught(st["ideas"].get(i["id"]))]
        recs = {i["id"]: st["ideas"].get(i["id"]) or {} for i in exam}
        if len(exam) < 2 or any(r.get("state", "new") in ("new", "pretested") for r in recs.values()) \
                or (s.get("current") or {}).get("topic") == topic or any(r["topic"] == topic for r in s.get("requeue", [])):
            return None
        order = sorted(exam, key=lambda i: (not recs[i["id"]].get("await_check"), -(recs[i["id"]].get("misses") or 0),
                                            -(recs[i["id"]].get("min") or 0)))[:planner.fast_cfg(vault)["topic_test_max"] if fast else ENDQUIZ_MAX]
        RNG.shuffle(order)
        q = s["endquiz"] = {"module": m, "topic": topic, "ids": [i["id"] for i in order], "i": 0, "right": 0, "n": 0, "wrong": []}
    entry = _entry(vault, q["module"], q["topic"])
    while entry and q["i"] < len(q["ids"]):
        iid = q["ids"][q["i"]]
        q["i"] += 1
        idea = _idea(entry, iid)
        rec = st["ideas"].setdefault(iid, _idea_rec(q["module"], q["topic"]))
        c = _check_card(vault, q["module"], entry, idea, bank.load(vault, q["module"]), rec.setdefault("seen", []), _asked(s, q["topic"])) if idea else None
        if not c:
            if rec.get("await_check"):   # nothing fresh to ask at all: taught is all there is (the audit lists it)
                rec.update(await_check=False, nocheck=True, state="learned", learned_on=_day(t))
            continue
        rec.setdefault("seen", []).append(c["key"])
        _asked(s, q["topic"]).append(_stem(c))
        q["n"] += 1
        _tick(s, q["topic"])
        return _serve(c, q["module"], "endquiz", _head(vault, q["module"], q["topic"], entry, st),
                      {"iid": iid, "label": f"End-of-topic quiz {q['i']}/{len(q['ids'])} · {q['topic']}"})
    s["endquiz"] = None
    st.setdefault("topics", {}).setdefault(f"{q['module']}|{q['topic']}", {})["endquiz"] = _day(t)
    if not q["n"]:
        return None
    wrong = list(dict.fromkeys(q["wrong"]))
    wrong = [clip(w, 40) for w in wrong]
    return {"kind": "endquiz-done", "engine": "study", "module": q["module"], "topic": q["topic"], "right": q["right"], "n": q["n"],
            "text": f"{q['right']}/{q['n']}" + (f" · re-teaching: {', '.join(wrong[:4])}" if wrong else " · every idea right")}


def _lec_mode(vault: Path, m: str, lec: str = "") -> bool:
    """Lecture mode for this lecture (Maths A 11+, IFP all): one spoon-feed and one quiz per lecture."""
    return bool(lec) and _fast(vault, m) and lecture.scoped(vault, m, lec)


def _recap_lecture(vault: Path, st: dict, s: dict, m: str, ranked: list[dict]) -> dict | None:
    """Lecture mode: ideas of the lecture you already learned get a one-line recap card when it starts, not a re-teach."""
    if not ranked:
        return None
    from . import triage
    entry = _entry(vault, m, ranked[0]["topic"])
    if not entry or not _lec_mode(vault, m, entry.get("lecture", "")):
        return None
    key = f"{m}|{entry['lecture']}"
    if (st.get("lectures") or {}).get(key, {}).get("quiz_done"):
        return None
    done = s.setdefault("recapped", [])
    for e in lecture.lecture_entries(triage.entries(vault, m), entry["lecture"]):
        for i in e["ideas"]:
            r = st["ideas"].get(i["id"]) or {}
            if r.get("state") in planner.LEARNED and i["id"] not in done:
                done.append(i["id"])
                card = {"type": "explain", "idea": i["id"], "topic": e["topic"], "key": f"recapline:{i['id']}"}
                out = session._serve(card | {"engine": "study", "role": "recapline"}, m, "learn", {"engine": "study", "role": "recapline"})
                try:
                    text = cards.full_text(i["label"], (vault / e["note"]).read_text(encoding="utf-8", errors="replace"))
                except OSError:
                    text = i["label"]
                return _head(vault, m, e["topic"], e, st) | {
                    "kind": "explain", "card_id": out["card_id"], "iid": i["id"], "chunk": 1, "of": 1, "k": "claim", "text": text,
                    "tag": f"[from your note: {Path(e['note']).stem}]", "parts": [{"h": "Recap", "k": "claim", "text": text}], "deeper": [],
                    "fast": True, "skim": True, "known": True, "dwell_s": 1.0, "gen": {"status": "ready"}, "label": i["label"],
                    "reteach": False, "mode": "learn", "tailored": None, "for_you": False, "fallback": False, "ctx": _ctx(vault, e, i),
                    "section_label": "Recap · already learned, tested in the quiz"}
    return None


def _lq_check(vault: Path, m: str, entry: dict, idea: dict, items: list[dict], seen: list[str], asked: list[str]) -> dict | None:
    """The lecture quiz's question for one idea: a bank MCQ first (the lecturers' own preferred, 5 options preferred), then
    a cached check, then any other computer-marked type."""
    cfg = planner.fast_cfg(vault)
    types = set(cfg["quiz_types"])
    cands = [c for c in cards.checks_for(vault, m, entry, idea, items)
             if c["key"] not in seen and c["type"] in types and not _dup(_stem(c), asked)]
    if not cands:
        return None
    def rank(c):
        n_opt = len(((c.get("public") or {}).get("options")) or {}) if c["type"] == "mcq" else 0
        return (c["type"] != "mcq", c.get("origin") != "lecturer", n_opt != 5)
    c = min(cands, key=rank)
    if c.get("from") == "explain":
        c = c | {"prompt": f"{(c.get('ctx') or {}).get('concept') or idea['topic']}: fill the gap."}
    return c


def _lecture_ready(vault: Path, st: dict, s: dict, m: str, lec: str, ents: list[dict]) -> bool:
    """Every fully taught idea of the lecture and every skim is taught, and nothing of it is half done or waiting to be re-asked."""
    need = [i for e in ents for i in e["ideas"] if not i.get("nonexam")]
    need += [i for e in ents for i in e.get("deferred_ideas", []) if i["id"] in set(e.get("skim_ids") or [])]
    if not need or any(not _was_taught(st["ideas"].get(i["id"])) and (st["ideas"].get(i["id"]) or {}).get("state") not in planner.LEARNED
                       for i in need):
        return False
    names = {e["topic"] for e in ents}
    return not ((s.get("current") or {}).get("topic") in names or any(r["topic"] in names for r in s.get("requeue", [])))


def _lecturequiz(vault: Path, st: dict, s: dict, t: dt.datetime, m: str, scope, items: list[dict]) -> dict | None:
    """Lecture mode: when the whole lecture has been taught (spoon-feed and skims), ONE quiz sized to its minutes: each idea
    once (full ideas first), mixed order, bank MCQs first then cached checks. Every answer is recorded as usual; at the end the
    correct answers, a line of explanation and the score by idea are shown together; each missed idea gets a 1-card re-teach
    (before the worksheet) and goes into Review; under 60% the lecture is flagged for a review session."""
    from . import triage
    q = s.get("lquiz")
    if not q:
        topic = scope["topic"] if scope != "auto" and "topic" in scope else s.get("last_topic", "")
        entry = _entry(vault, m, topic) if topic else None
        if not entry or not _lec_mode(vault, m, entry.get("lecture", "")):
            return None
        lec = entry["lecture"]
        lst = st.setdefault("lectures", {}).setdefault(f"{m}|{lec}", {})
        if lst.get("quiz_done"):
            return None
        ents = lecture.lecture_entries(triage.entries(vault, m), lec)
        if not _lecture_ready(vault, st, s, m, lec, ents):
            return None
        ids = lecture.quiz_ids(ents, st["ideas"], RNG, lecture.quiz_cap(vault, m, lec))
        if not ids:
            return None
        s["pin"] = None   # the quiz crosses the lecture's topics
        q = s["lquiz"] = {"module": m, "lecture": lec, "ids": ids, "i": 0, "right": 0, "n": 0, "wrong": [], "missed": [], "review": []}
    ents = {e["topic"]: e for e in triage.entries(vault, q["module"])}
    title = re.sub(r"^\d+-\S+\s*", "", q["lecture"]) or q["lecture"]
    while q["i"] < len(q["ids"]):
        topic, iid = q["ids"][q["i"]]
        q["i"] += 1
        entry = ents.get(topic)
        idea = next((i for i in entry["ideas"] + entry.get("deferred_ideas", []) if i["id"] == iid), None) if entry else None
        rec = st["ideas"].setdefault(iid, _idea_rec(q["module"], topic))
        if not idea:
            continue
        c = _lq_check(vault, q["module"], entry, idea, bank.load(vault, q["module"]), rec.setdefault("seen", []), _asked(s, topic))
        if not c:   # nothing computer-marked to ask: flagged, never silently passed
            rec["await_check"] = not rec.get("checked")
            q.setdefault("unasked", []).append(iid)
            continue
        rec.setdefault("seen", []).append(c["key"])
        _asked(s, topic).append(_stem(c))
        q["n"] += 1
        _tick(s, topic)
        return _serve(c, q["module"], "lquiz", _head(vault, q["module"], topic, entry, st),
                      {"iid": iid, "label": f"Lecture quiz {q['i']}/{len(q['ids'])} · {title}"})
    s["lquiz"] = None
    lst = st.setdefault("lectures", {}).setdefault(f"{q['module']}|{q['lecture']}", {})
    s["at_boundary"] = True
    if not q["n"]:
        return None
    pct = round(100 * q["right"] / q["n"])
    lst.update(quiz_done=_day(t), quiz=f"{q['right']}/{q['n']}", quiz_pct=pct, quiz_asked=q["n"], unasked=len(q.get("unasked", [])))
    if pct < 60:
        lst["flag"] = "review"   # the plan books a review session for this lecture
    for topic_, iid_ in q.get("missed", []):   # a 1-card re-teach each, before the worksheet
        s.setdefault("requeue", []).append({"iid": iid_, "module": q["module"], "topic": topic_, "after": 0, "phase": "explain",
                                            "full": True, "mistake": ""})
    wrong = list(dict.fromkeys(q["wrong"]))
    return {"kind": "endquiz-done", "engine": "study", "module": q["module"], "topic": title, "lecture": True, "right": q["right"], "n": q["n"],
            "text": f"{q['right']}/{q['n']} ({pct}%)" + (f" · {len(wrong)} to re-teach, in Review: {', '.join(clip(w, 40) for w in wrong[:4])}" if wrong else " · every idea right")
                    + (" · under 60%: this lecture is flagged for a review session" if pct < 60 else ""),
            "review": q["review"], "flag": pct < 60}


def _scope(s: dict) -> dict | str:
    """What you picked: a pinned topic beats a picked module; otherwise Auto."""
    pin = s.get("pin")
    if pin and pin.get("topic"):
        return {"topic": pin["topic"], "module": pin["module"]}
    if s.get("pick") and s["pick"] not in ("auto", "*"):
        return {"module": s["pick"]}
    return "auto"


def in_scope(item: dict | None, scope) -> bool:
    if scope == "auto" or not item:
        return True
    if "topic" in scope:
        return item.get("topic") == scope["topic"]
    return item.get("module") == scope["module"]


def _park(s: dict, scope, t: dt.datetime) -> None:
    """Work outside the scope waits in s["parked"][module] (requeue counters frozen) and comes back when it's in scope."""
    parked = s.setdefault("parked", {})
    for mod, p in list(parked.items()):
        if p.get("current") and not s.get("current") and in_scope(p["current"], scope):
            s["current"], p["current"] = p["current"], None
        back = [r for r in p.get("requeue", []) if in_scope(r, scope)]
        if back:
            s.setdefault("requeue", []).extend(back)
            p["requeue"] = [r for r in p["requeue"] if r not in back]
        if not p.get("current") and not p.get("requeue"):
            parked.pop(mod)
    cur = s.get("current")
    if cur and not in_scope(cur, scope):
        slot = parked.setdefault(cur["module"], {"current": None, "requeue": [], "at": t.isoformat(timespec="minutes")})
        slot["current"] = cur   # one half-done idea per module (an older one goes back to the frontier)
        s["current"] = None
    out = [r for r in s.get("requeue", []) if not in_scope(r, scope)]
    for r in out:
        parked.setdefault(r["module"], {"current": None, "requeue": [], "at": t.isoformat(timespec="minutes")})["requeue"].append(r)
    if out:
        s["requeue"] = [r for r in s["requeue"] if in_scope(r, scope)]


def _continue_idea(vault: Path, st: dict, s: dict, t: dt.datetime, items_for: list[dict]) -> dict | None:
    cur = s["current"]
    m, topic = cur["module"], cur["topic"]
    entry = _entry(vault, m, topic)
    idea = _idea(entry, cur["iid"]) if entry else None
    if not idea:
        s["current"] = None
        return None
    rec = st["ideas"].setdefault(idea["id"], _idea_rec(m, topic))
    head = _head(vault, m, topic, entry, st)
    acc = _accuracy(s)
    sett = planner.settings(vault)["study"]
    if cur["phase"] == "pretest":
        cur["phase"] = "explain"
        if rec["state"] == "new" and not _fast_idea(vault, m, cur, rec):   # fast pace: taught first, no guess
            c = _pretest_card(vault, m, entry, idea, items_for, rec.setdefault("seen", []), _asked(s, topic))
            if c:
                rec.setdefault("seen", []).append(c["key"])
                _asked(s, topic).append(_stem(c))
                _tick(s, topic)
                return _serve(c, m, "pretest", head, {"iid": idea["id"], "label": "Before you're taught: a guess"})
    cur.pop("group", None); cur.pop("members", None)   # no card ever holds two ideas
    if _fast_idea(vault, m, cur, rec) and cur["phase"] == "explain":
        c = _fast_card(vault, st, s, t, entry, idea, rec, cur, head)
        if c:
            return c
    if cur["phase"] == "explain":
        chunks, gen = chunks_for(vault, m, entry, idea)
        if gen.get("status") in ("making", "queued") and cur.get("chunk", 0) == 0:
            w = _wait(cur, t)
            if w:
                return w
        full = cur.get("full") or rec.get("full") or rec.get("depth") == "full"
        show = [c for c in chunks if c["depth"] == "fast"] if not full else chunks
        if cur.get("reteach"):   # after a miss: the full explanation, the parts not shown before first
            show = chunks   # everything, in teaching order (the idea itself first)
        if acc is not None and acc > sett["band"][3] and not cur.get("reteach"):
            show = show[:1]   # going well: one chunk, then a check
        show = show or chunks[:1]
        if cur.get("fallback") and not gen.get("fallback"):   # the AI explanation is ready now: swap it in
            cur.pop("shown", None); cur.pop("fallback", None); cur["chunk"] = 0
        if gen.get("fallback"):
            cur["fallback"] = True
        if "shown" not in cur:   # tailored once per pass through the idea, so chunk numbers stay put
            if cur.get("chunk", 0) == 0:
                try:
                    tshow, tinfo = adapt.tailor(vault, m, entry, idea, show if not (rec.get("halts") and not full) else chunks, st)
                except Exception as e:
                    print("flow: tailor:", e)
                    tshow, tinfo = show, None
                cur["shown"], cur["tinfo"] = tshow, tinfo
        show = cur.get("shown") or show
        i = cur.get("chunk", 0)
        if i < len(show):
            ch = show[i]
            card = {"type": "explain", "idea": idea["id"], "topic": topic, "key": f"explain:{idea['id']}:{i}"}
            out = session._serve(card | {"engine": "study", "role": "explain"}, m, "learn", {"engine": "study", "role": "explain"})
            return head | {"kind": "explain", "card_id": out["card_id"], "iid": idea["id"], "chunk": i + 1, "of": len(show),
                           "k": ch["k"], "text": ch["text"], "tag": ch["tag"], "gen": gen, "label": idea["label"],
                           "reteach": bool(cur.get("reteach")), "mode": "learn", "tailored": cur.get("tinfo"),
                           "for_you": bool(ch.get("tailored")), "fallback": bool(ch.get("fallback"))}
        rec["state"] = "taught" if rec["state"] in ("new", "pretested") else rec["state"]
        mastery.mark(rec, "taught", t)
        cur["phase"], cur["chunk"] = "check", 0
    if cur["phase"] == "check":
        ids = [i["id"] for i in entry["ideas"]]
        skip = (rec.get("depth") == "recognition" and not cur.get("reteach") and idea.get("where") != "common mistakes"
                and idea["id"] in ids and ids.index(idea["id"]) % 2 == 1)   # cram depth: every second chunk (traps always)
        c = None if skip else _check_card(vault, m, entry, idea, items_for, rec.setdefault("seen", []), _asked(s, topic))
        if not c:   # no fresh question: skip rather than repeat one; the end-of-topic quiz asks it
            if rec.get("checked") and rec["state"] not in planner.LEARNED:   # one right already: that's enough
                rec.update(state="learned", learned_on=_day(t))
            elif not rec.get("checked"):
                rec["await_check"] = True
                if not skip:
                    try:
                        explain.request(vault, m, entry, 1, idea["id"])   # P1: more checks for this topic
                    except Exception:
                        pass
            s["current"] = None
            _sync(vault, st)
            return None
        rec.setdefault("seen", []).append(c["key"])
        _asked(s, topic).append(_stem(c))
        _tick(s, topic)
        return _serve(c, m, "check", head, {"iid": idea["id"], "label": "Check" if not cur.get("reteach") else "Check again",
                                            "retest_of": cur.get("mistake", ""), "retest_session": True})
    s["current"] = None
    return None


def _wait(holder: dict, t: dt.datetime, key: str = "wait_since") -> dict | None:
    """A 'writing…' card while an explanation streams in, for at most explain.WAIT_S; then the note is used."""
    since = holder.get(key)
    if not since:
        holder[key] = since = t.isoformat(timespec="seconds")
    if (t - dt.datetime.fromisoformat(since)).total_seconds() > explain.WAIT_S and not explain.CLOCK_FREE:
        return None
    if explain.CLOCK_FREE and holder.get(key + "_n", 0) >= explain.WAIT_POLLS:
        return None
    holder[key + "_n"] = holder.get(key + "_n", 0) + 1
    return {"kind": "writing", "engine": "study", "text": "Writing your explanation… the first one takes about 15 seconds."}


def _resume_card(vault: Path, st: dict, s: dict, t: dt.datetime) -> dict | None:
    """Back after a gap (or a reload): where you were, then one recap question on the last idea learned."""
    last = s.get("last_at")
    if not last or (t - dt.datetime.fromisoformat(last)).total_seconds() < RESUME_GAP_MIN * 60:
        return None
    today = _day(t)
    learned = [(r.get("learned_on", ""), iid) for iid, r in st["ideas"].items() if r.get("learned_on") == today]
    cur = s.get("current")
    if not learned and not cur:
        return None
    iid = learned[-1][1] if learned else None
    rec = st["ideas"].get(iid) if iid else None
    where = cur or {"module": rec["module"], "topic": rec["topic"]}
    entry = _entry(vault, where["module"], where["topic"])
    if iid:
        s["recap_due"] = iid
    return _head(vault, where["module"], where["topic"], entry, st) | {
        "kind": "resume", "learned_today": len(learned), "recap": bool(iid),
        "away_min": round((t - dt.datetime.fromisoformat(last)).total_seconds() / 60)}


def variant(vault: Path, card_id: str, kind: str, n: int = 0) -> dict:
    """S / E / W / D on an explain card: the same idea another way, cached per idea + kind."""
    p = session.PENDING.get(card_id)
    if not p or p.get("role") != "explain":
        return {"status": "error", "error": "That card has moved on."}
    entry = _entry(vault, p["module"], p["topic"])
    idea = _idea(entry, p["idea"]) if entry else None
    if not idea:
        return {"status": "error", "error": "Couldn't find that idea."}
    return explain.variant(vault, p["module"], entry, idea, kind, n)


def _due(vault: Path, st: dict, s: dict, t: dt.datetime, plan: dict) -> list[dict]:
    """Prerequisite pushes, relearn-due ideas (learned on an earlier day), then the idea schedule, then Review's queue."""
    today = _day(t)
    yday = (planner.study_day(t) - dt.timedelta(days=1)).isoformat()
    out = [{"kind": "prereq", "iid": iid} for iid in s.get("prereq", [])]
    mods = set(plan["modules"])
    try:   # mistakes due a retest (0/1/3/7 days): before anything else that's due
        done = set(s.get("mistakes_done", []))
        final = {}
        for mm in mods:   # the last 48 h before an exam: a final pass over every open or risky mistake
            e = planner.exam_dt(vault, mm)
            fs = planner.stop_new(vault, mm) or (e - dt.timedelta(hours=48) if e else None)
            if e and fs and fs <= t < e:
                final[mm] = fs.date().isoformat()
        taught_topics = {r["topic"] for r in st["ideas"].values() if r.get("taught")}
        if not st.get("held_migrated"):   # one-off: open mistakes on untaught topics are held
            st["held_migrated"] = mistakes.hold(vault, taught_topics) or True
        if not st.get("cut_repaired"):   # one-off: expected answers saved cut at 160 characters get their whole sentence
            st["cut_repaired"] = mistakes.repair_cut(vault) or True
        complete = {}
        def topic_complete(mm, tp):   # every idea of the topic checked (or learned)
            if (mm, tp) not in complete:
                e_ = _entry(vault, mm, tp)
                complete[(mm, tp)] = bool(e_) and all((st["ideas"].get(i["id"]) or {}).get("state") in planner.LEARNED
                                                      or (st["ideas"].get(i["id"]) or {}).get("checked") for i in e_["ideas"])
            return complete[(mm, tp)]
        for x in mistakes.load(vault):
            if x.get("module") not in mods or x["id"] in done or x.get("my_status") == "ignore":
                continue
            if x.get("held"):   # held until its topic is taught, then retested right after the topic
                if x.get("concept") in taught_topics and topic_complete(x["module"], x["concept"]):
                    mistakes.release(vault, x["id"], planner.study_day(t))
                    x = x | {"held": False, "due": _day(t)}
                else:
                    continue
            elif x.get("concept") not in taught_topics and x.get("status") != "fixed":
                continue
            if x.get("idea") and not taught.is_taught(st["ideas"].get(x["idea"])):
                continue   # a retest of an idea that was never taught is never served
            fp = x["module"] in final and (x.get("status") != "fixed" or x.get("pre_exam")) and \
                not any(r["date"] >= final[x["module"]] and r.get("correct") for r in x.get("retests", []))
            if fp or mistakes.retest_due(x, planner.study_day(t)):
                out.append({"kind": "mistake", "mid": x["id"], "module": x["module"], "topic": x["concept"],
                            "iid": x.get("idea", ""), "mistake": x, "final": fp})
    except Exception as e:
        print("flow: mistakes due:", e)
    for iid, r in st["ideas"].items():
        if r["module"] not in mods or r["state"] != "learned" or not taught.is_taught(r):
            continue
        last = (r.get("relearn") or [r.get("learned_on", today)])[-1]
        if last < today:
            out.append({"kind": "relearn", "iid": iid, "module": r["module"], "topic": r["topic"],
                        "yesterday": last == yday})
    seen = {d.get("iid") for d in out}
    try:
        for d in review._ideas(vault).due():
            if d["idea"] not in seen and d.get("module") in mods and taught.is_taught(st["ideas"].get(d["idea"])):
                out.append({"kind": "idea", "iid": d["idea"], "module": d["module"], "topic": d["topic"], "item": d})
    except Exception:
        pass
    # never two similar ones back to back (mistakes stay first)
    last = s.get("last_topic", "")
    out.sort(key=lambda d: (d["kind"] != "mistake", d.get("topic") == last))
    return out


def _serve_due(vault: Path, st: dict, s: dict, t: dt.datetime, d: dict, label: str = "") -> dict | None:
    if d["kind"] == "prereq":
        s["prereq"] = [x for x in s.get("prereq", []) if x != d["iid"]]
        rec = st["ideas"].get(d["iid"])
        if not rec:
            return None
        s["current"] = {"iid": d["iid"], "module": rec["module"], "topic": rec["topic"], "phase": "explain", "chunk": 0,
                        "full": True, "reteach": True}
        return _continue_idea(vault, st, s, t, bank.load(vault, rec["module"]))
    m, topic = d["module"], d["topic"]
    if d["kind"] == "mistake":
        x = d["mistake"]
        s.setdefault("mistakes_done", []).append(x["id"])
        c = _fresh(vault, s, m, topic, idea_id=x.get("idea") or "", avoid_stem=x.get("question", ""))
        if not c:
            return None
        _tick(s, topic)
        label = "Final pass" if d.get("final") else {"misconception": "Your mistake from before, again", "slip": "A slip from before",
                 "fragile": "You guessed this one", "procedural": "Your mistake from before, again"}.get(x.get("class", ""), "Your mistake from before")
        return _serve(c | {"review_kind": "mistake"}, m, "mistake", _head(vault, m, topic, _entry(vault, m, topic), st),
                      {"iid": x.get("idea", ""), "label": label, "retest_of": x["id"], "why": x.get("summary", ""),
                       "mistake_class": x.get("class", "")})
    c = _fresh(vault, s, m, topic, idea_id=d["iid"])
    if not c:
        if d["kind"] == "relearn":   # nothing to ask: count today's relearn as done
            st["ideas"][d["iid"]].setdefault("relearn", []).append(_day(t))
        return None
    entry = _entry(vault, m, topic)
    meta = {"id": d["iid"], "topic": topic, "module": m, "label": (_idea(entry, d["iid"]) or {}).get("label", "") if entry else ""}
    _tick(s, topic)
    return _serve(c | {"review_kind": "idea", "idea_meta": meta, "idea": d["iid"]}, m, "relearn" if d["kind"] == "relearn" else "review",
                  _head(vault, m, topic, entry, st), {"iid": d["iid"], "label": label or ("Remember this?" if d["kind"] == "relearn" else "Due for review")})


def _timed_start(vault: Path, st: dict, s: dict, t: dt.datetime, m: str, items: list[dict]) -> dict | None:
    sett = planner.settings(vault)["study"]
    fin = taught.finished_topics(vault, st, m)   # a mixed quiz draws from finished topics only, and only between topics
    if _mid_topic(vault, st, s, m, fin):
        return None
    pool = taught.bank_items(vault, st, m, items, fin)
    taught_topics = fin
    if not pool:   # no question bank (IFP): a mixed set from the learned ideas' own checks, across topics
        return _timed_from_ideas(vault, st, s, t, m, fin)
    pace = cram_flow.pace(vault, m)
    n = min(sett["timed_n"], max(4, int(sett["timed_max_min"] * 60 // max(1, pace))))
    rows = __import__("results").load(vault)
    hist = bank.history(rows, m)
    mdl = model.build(vault, events.load(vault), planner.study_day(t))
    pick = bank.pick(pool, mdl, taught_topics, hist, n, rng=RNG)
    if not pick:
        return None
    topics = {(i.get("concepts") or [""])[0] for i in pick}
    s["timed"] = {"module": m, "qids": [i["id"] for i in pick], "ok": [i["id"] for i in pick], "i": 0, "right": 0, "pace": pace,
                  "mixed": len(topics) >= 2}   # spans 2+ topics: a mixed quiz (right answers set the `mixed` stage)
    return _timed_next(vault, st, s, t)


def _mid_topic(vault: Path, st: dict, s: dict, m: str, fin: set[str]) -> bool:
    """Learning a topic right now (an idea in hand, or the last topic has taught ideas but isn't finished)."""
    if s.get("current"):
        return True
    lt = s.get("last_topic")
    return bool(lt and lt not in fin and any(r.get("topic") == lt and r["module"] == m and taught.is_taught(r) for r in st["ideas"].values()))


def _timed_from_ideas(vault: Path, st: dict, s: dict, t: dt.datetime, m: str, fin: set[str] | None = None) -> dict | None:
    """Taught and checked ideas of FINISHED topics, from 2+ topics (most recently checked first, round-robin over topics)."""
    sett = planner.settings(vault)["study"]
    fin = taught.finished_topics(vault, st, m) if fin is None else fin
    done = [(iid, r) for iid, r in st["ideas"].items() if r["module"] == m and r.get("checked") and taught.is_taught(r) and r["topic"] in fin]
    if len({r["topic"] for _, r in done}) < 2:
        return None
    done.sort(key=lambda x: x[1].get("checked", ""), reverse=True)
    done.sort(key=lambda x: bool(x[1].get("mixed")))   # not yet mixed first (stable: recent first within each)
    by_topic: dict[str, list] = {}
    for iid, r in done:
        by_topic.setdefault(r["topic"], []).append(iid)
    pick, topics = [], list(by_topic)
    while len(pick) < sett["timed_n"] and any(by_topic.values()):
        for tp in topics:
            if by_topic[tp] and len(pick) < sett["timed_n"]:
                pick.append((by_topic[tp].pop(0), tp))
    s["timed"] = {"module": m, "ideas": pick, "qids": [], "i": 0, "right": 0, "pace": cram_flow.pace(vault, m), "mixed": True}
    return _timed_next(vault, st, s, t)


def _timed_next(vault: Path, st: dict, s: dict, t: dt.datetime) -> dict | None:
    tb = s["timed"]
    m = tb["module"]
    if not tb.get("ideas") and "ok" not in tb:   # a quiz picked before the taught-only rule: never finished
        s["timed"] = None
        return None
    if tb.get("ideas"):   # a mixed set from ideas (no bank)
        while tb["i"] < len(tb["ideas"]):
            iid, topic = tb["ideas"][tb["i"]]
            tb["i"] += 1
            c = _fresh(vault, s, m, topic, idea_id=iid)
            if not c:
                continue
            _tick(s, topic)
            return _serve(c | {"idea": iid}, m, "timed", _head(vault, m, topic, _entry(vault, m, topic), st),
                          {"iid": iid, "label": f"Mixed quiz {tb['i']}/{len(tb['ideas'])} · no notes", "timed_i": tb["i"],
                           "timed_n": len(tb["ideas"]), "pace": tb["pace"]})
        s["timed"] = None
        s["since_timed_min"] = 0.0
        return None
    items = {i["id"]: i for i in bank.load(vault, m)}
    while tb["i"] < len(tb["qids"]):
        it = items.get(tb["qids"][tb["i"]])
        tb["i"] += 1
        if not it:
            continue
        topic = (it.get("concepts") or [""])[0]
        card = cards.mcq_card(it, {"id": "", "topic": topic}) | {"key": it["id"]}
        _tick(s, topic)
        return _serve(card, m, "timed", _head(vault, m, topic, _entry(vault, m, topic), st),
                      {"label": f"{'Mixed quiz' if tb.get('mixed') else 'Timed'} {tb['i']}/{len(tb['qids'])} · no notes", "timed_i": tb["i"], "timed_n": len(tb["qids"]), "pace": tb["pace"]})
    s["timed"] = None
    s["since_timed_min"] = 0.0
    return None


def planner_short(m: str) -> str:
    return {"Mathematics A": "Maths A", "Imperative and Functional Programming": "IFP"}.get(m, m)


def _tomorrow(vault: Path, t: dt.datetime) -> list[str]:
    try:
        tm = (dt.datetime.combine(planner.study_day(t) + dt.timedelta(days=1), dt.time(9)))
        out = []
        for m in planner.exam_modules(vault, tm)[:2]:
            r = planner.rank_ideas(vault, m, tm)[:1]
            if r:
                out.append(f"{m}: {r[0]['topic']}")
        return out
    except Exception:
        return []


# ---------------------------------------------------------------- answers
def advance(vault: Path, card_id: str, seconds: float | None = None) -> dict:
    """Continue on an explain card (next chunk) or the topic-start card."""
    t = planner.now()
    with _lock:
        p = session.PENDING.pop(card_id, None)
        st = load(vault)
        s = _sess(st, t)
        if p and p.get("role") == "skim":   # Enter: skimmed, taught at depth "skim" (no quiz, no check)
            for iid_ in [p["idea"]] + list(p.get("also") or []):   # a 2-line skim card: both lines
                rec = st["ideas"].setdefault(iid_, _idea_rec(p["module"], p["topic"]))
                rec["state"] = "taught" if rec["state"] in ("new", "pretested") else rec["state"]
                rec.update(taught_depth="skim", nocheck=True)   # a skim is never checked (the quiz asks the full ideas)
                mastery.mark(rec, "taught", t)
            s["skim_n"] = s.get("skim_n", 0) + 1
            _spend(st, s, t, p["module"], p["idea"], seconds)
            save(vault, st)
            return next_card(vault, "")
        if p and p.get("role") == "explain" and s.get("current") and s["current"]["iid"] == p.get("idea"):
            cur = s["current"]
            _spend(st, s, t, cur["module"], p.get("idea"), seconds)
            if p.get("fast") and p.get("last"):   # Enter/Y: taught (the claim); its section quiz is what checks it
                m, topic = cur["module"], cur["topic"]
                rec = st["ideas"].setdefault(p["idea"], _idea_rec(m, topic))
                rec["state"] = "taught" if rec["state"] in ("new", "pretested") else rec["state"]
                rec["taught_depth"] = rec.get("taught_depth") or "claim"
                mastery.mark(rec, "taught", t)
                s["current"] = None
                s["fast_n"] = s.get("fast_n", 0) + 1
                entry = _entry(vault, m, topic)
                if s["fast_n"] % 2 == 0 and not (entry and _lec_mode(vault, m, entry.get("lecture", ""))):
                    s["recall"] = p["idea"]   # light retrieval after every second new card (lecture mode: the lecture quiz does it)
                if entry:
                    _quiz_due(vault, st, s, m, entry, p["idea"])
            else:
                cur["chunk"] = cur.get("chunk", 0) + 1
        save(vault, st)
    return next_card(vault, "")


def reset_from(vault: Path, m: str, topic: str, iid: str, day: str, void_q: list[str] = (),
               reason: str = "reset-fallback") -> dict:
    """Put the learner back at `iid`: it and every idea after it in the topic go back to untaught (earlier ideas keep
    their progress), their retests and today's idea reviews go, the topic is not done, the topic is pinned with that
    idea next. Marks recorded on `day` whose question starts with one of `void_q` (a bad card, not the student) are
    voided: results rows get amended=reason (never counted), their mistakes my_status=ignore + amended (no retest).
    Returns {ideas, voided_results, voided_mistakes}."""
    import results as results_mod
    entry = ideas.topic_entry(vault, m, topic)
    ids = [i["id"] for i in entry["ideas"]]
    span = ids[ids.index(iid):]
    with _lock:
        st = load(vault)
        for x in span:
            rec = st["ideas"].get(x)
            if not rec:
                continue
            rec.update(state="new", taught=None, checked=None, retained=None, mixed=None, ok=0, await_check=False)
            for k in ("learned_on", "halts", "full"):
                rec.pop(k, None)
            rec["seen"] = []   # the keys a record must always have stay (a missing one crashed the check phase)
        s = _sess(st, planner.now())
        s["requeue"] = [r for r in s.get("requeue", []) if r.get("iid") not in span]
        ts = st["topics"].setdefault(f"{m}|{topic}", {})
        for k in ("done", "endquiz", "topic_done", "complete", "requeue"):
            ts.pop(k, None)
        (s.get("parked_ideas") or {}).pop(iid, None)
        s["pin"] = {"module": m, "topic": topic, "idea": iid}
        s["current"] = {"iid": iid, "module": m, "topic": topic, "phase": "explain", "chunk": 0, "full": False, "group": 1}
        for k in [k for k, p in session.PENDING.items() if p.get("topic") == topic]:
            session.PENDING.pop(k, None)
        save(vault, st)
    f = vault / "Progress" / "flow" / "idea_state.json"
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        gone = [x for x in span if x in d.get("ideas", {}) and str((d["ideas"][x].get("fsrs") or {}).get("last_review", ""))[:10] == day]
        for x in gone:
            d["ideas"].pop(x)
        if gone:
            f.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    except (OSError, ValueError):
        pass
    vr = 0
    rf = results_mod._file(vault)
    if void_q and rf.exists():
        lines = rf.read_text(encoding="utf-8").splitlines()
        for k, l in enumerate(lines):
            try:
                r = json.loads(l)
            except ValueError:
                continue
            q = (r.get("q") or "").removeprefix("Flow: ")
            if str(r.get("date", "")).startswith(day) and not r.get("amended") and any(q.startswith(v[:60]) or v.startswith(q[:60]) for v in void_q):
                r["amended"] = reason
                lines[k] = json.dumps(r, ensure_ascii=False)
                vr += 1
        rf.write_text("\n".join(lines) + "\n", encoding="utf-8")
    vm = 0
    with mistakes._lock:
        ms = mistakes.load(vault)
        for x in ms:
            if str(x.get("date", "")).startswith(day) and not x.get("amended") and (
                    x.get("idea") in span and x.get("concept") == topic or any((x.get("question") or "").startswith(v[:60]) for v in void_q)):
                x["amended"], x["my_status"] = reason, "ignore"
                vm += 1
        if vm:
            mistakes.save(vault, ms)
    return {"ideas": len(span), "voided_results": vr, "voided_mistakes": vm}


def skip_card(vault: Path, card_id: str) -> dict:
    """A check the page couldn't give an answer box for: dropped unmarked, never asked again today."""
    with _lock:
        p = session.PENDING.pop(card_id, None)
        if p and p.get("topic"):
            st = load(vault)
            s = _sess(st, planner.now())
            _asked(s, p["topic"]).append(_stem(p))
            save(vault, st)
    return next_card(vault, "")


def explain_now(vault: Path, peek: bool = False) -> dict:
    """E on a note-fallback card: write this topic's explanation now (P0, this idea first). When it's ready the idea
    starts again on the real chunks. {status, card?}"""
    with _lock:
        st = load(vault)
        cur = (st.get("session") or {}).get("current") or {}
    if not cur:
        return {"status": "none"}
    entry = ideas.topic_entry(vault, cur["module"], cur["topic"])
    if not entry:
        return {"status": "none"}
    if explain.load_idea(vault, cur["module"], entry, cur["iid"]):
        with _lock:
            st = load(vault)
            c2 = (_sess(st, planner.now()).get("current") or {})
            if c2.get("iid") == cur["iid"] and c2.get("fallback"):
                c2.pop("shown", None); c2.pop("fallback", None); c2["chunk"] = 0; c2["phase"] = "explain"
                for k in [k for k, p in session.PENDING.items() if p.get("role") == "explain" and p.get("idea") == cur["iid"]]:
                    session.PENDING.pop(k, None)   # the fallback card on screen: replaced, not re-served
            save(vault, st)
        return {"status": "ready", "card": next_card(vault, "")}
    if explain.rejected():
        return {"status": "paused", "error": "AI usage limit reached: it will be written as soon as usage is back."}
    if peek:   # the card's own poll: report only, never start a job
        gs = explain.status(vault, cur["module"], entry, cur["iid"])
        return {"status": gs["status"], "why": gs.get("why", "")}
    r = explain.request(vault, cur["module"], entry, 0, cur["iid"])
    if r == "paused":
        return {"status": "paused", "error": explain.WHY.get(f"{cur['module']}|{cur['topic']}") or "Paused: usage guard"}
    return {"status": r}


def skip(vault: Path, card_id: str) -> dict:
    """K on an explain card: straight to the idea's check (skipping is earned by answering it)."""
    t = planner.now()
    with _lock:
        p0 = session.PENDING.get(card_id) or {}
        if p0.get("fast"):   # fast pace: nothing to skip (a known idea is a one-key card already)
            return next_card(vault, "")
        session.PENDING.pop(card_id, None)
        st = load(vault)
        s = _sess(st, t)
        if s.get("current") and s["current"]["phase"] == "explain":
            s["current"]["phase"] = "check"
            s["current"]["skipped"] = True
        save(vault, st)
    return next_card(vault, "")


def take_break(vault: Path, action: str) -> dict:
    t = planner.now()
    with _lock:
        st = load(vault)
        s = _sess(st, t)
        if action == "start":   # "Take a break" (P or the plan strip): never offered automatically
            s["break_until"] = (t + dt.timedelta(minutes=planner.settings(vault)["study"]["break_min"])).isoformat(timespec="seconds")
        else:
            s["break_until"] = ""
        s["break_why"] = ""
        save(vault, st)
    return next_card(vault, "")


def _spend(st: dict, s: dict, t: dt.datetime, m: str, iid: str | None, seconds):
    mins = min(10.0, max(0.0, float(seconds or 0) / 60))
    day = st.setdefault("days", {}).setdefault(_day(t), {})
    day[m] = round(day.get(m, 0) + mins, 2)
    s["since_timed_min"] = s.get("since_timed_min", 0) + mins
    if iid and iid in st["ideas"]:
        st["ideas"][iid]["min"] = round(st["ideas"][iid].get("min", 0) + mins, 2)


def _sync(vault: Path, st: dict):
    """Learned and retired ideas enter the idea schedule (FSRS) once, as Review does for Learn's cleared ideas."""
    try:
        sched = review._ideas(vault)
        for iid, r in st["ideas"].items():
            if r["state"] in planner.LEARNED and not sched.has(iid):
                sched.review({"id": iid, "topic": r["topic"], "module": r["module"], "label": ""}, "good",
                             f"study-learned-{iid}", logged=True)
    except Exception as e:   # the schedule must never break studying
        print("flow: study schedule:", e)


MARK_WAIT_S = 4.0   # a written answer: the card stays up; if the mark takes longer the page polls /result


def answer(vault: Path, card_id: str, p: dict, given, seconds=None, confidence: str = "", asked: bool = False,
           wait: bool = True) -> dict:
    m = p["module"]
    role = p.get("role", "check")
    mode = MODE_FOR.get(role, "learn")
    add_mistake = role not in ("pretest", "mistake")   # a mistake retest updates its own record
    p["confidence"] = confidence
    try:   # U (undo) and I (I was right) put things back from this
        from . import undo
        undo.snapshot(vault, card_id, p, given, seconds, confidence, asked)
    except Exception as e:
        print("flow: undo snapshot:", e)
    if p["type"] == "mcq":
        r = record.mcq(vault, m, p["qid"], given, mode, asked, confidence, seconds, p.get("retest_of", ""),
                       add_mistake=add_mistake, retest_session=bool(p.get("retest_session")))
        fb = {"correct": r["correct"], "answer": r["answer"], "explain": r["explain"], "diagnosis": r.get("diagnosis", ""),
              "source": r.get("source", {}), "relapse": r.get("relapse", False), "mistake": r.get("mistake", "")}
        if role in ("relearn", "review"):
            fb |= review.after(vault, "*", p, r["correct"], seconds, logged=True)
        fb |= _apply(vault, p, r["correct"], seconds, asked, fb)
        _undo_done(vault, card_id)
        session.PENDING.pop(card_id, None)
        return {"feedback": fb, "next": next_card(vault, "")}

    if p.get("type") == "cloze" and not p.get("expected"):   # the key (server-side only) for the log and the feedback
        p["expected"] = session.answers.expected_text(p)

    def work():
        try:
            g = session._mark(p, given, fast=True)
        except Exception as e:   # a grader failure is never "wrong": nothing recorded until it is marked (by you, or later)
            paused = bool(re.search(r"usage|limit|rate|429|reject|overload|credit|budget", str(e), re.I))
            with session._lock:
                session.RESULTS[card_id] = {"status": "error", "error": "Couldn't mark this right now.",
                                            "expected": p.get("expected", ""), "given": given if isinstance(given, str) else "",
                                            "self_mark": True, "paused": paused, "budget": "budget" in str(e).lower()}
                session.FAILED[card_id] = {"p": p, "given": given, "seconds": seconds, "confidence": confidence, "asked": asked}
                session.PENDING.pop(card_id, None)
            if paused:
                session.GRADER_PAUSED["until"] = time.time() + 600
            with _lock:
                st = load(vault)
                if p.get("idea") in st["ideas"]:
                    st["ideas"][p["idea"]].pop("grading", None)
                save(vault, st)
            return
        correct = g["score"] == g["of"]
        rec = record.written(vault, m, p, given, g, mode, asked, confidence, seconds, p.get("retest_of", ""),
                             log_row=role not in ("relearn", "review"), add_mistake=add_mistake,
                             retest_session=bool(p.get("retest_session")))
        fb = {"status": "done", "correct": correct, "score": g["score"], "of": g["of"],
              "expected": p.get("expected", "") or (session.answers.expected_text(p) if p.get("type") == "cloze" else ""),
              "blanks": g.get("blanks"),
              "feedback": g["feedback"], "missing": g["missing"], "diagnosis": g.get("misconception", ""),
              "mistake": (rec["mistake"] or {}).get("id", "")}
        if role in ("relearn", "review"):
            fb |= review.after(vault, "*", p, correct, seconds, logged=False)
        fb |= _apply(vault, p, correct, seconds, asked, fb)
        _undo_done(vault, card_id)
        with session._lock:
            session.RESULTS[card_id] = fb
            session.PENDING.pop(card_id, None)

    with session._lock:
        p["grading"] = True
    now = session.GRADER is not None or session._instant(p, given)
    if not now and wait:   # stay on the card: wait a few seconds, then the page polls for the mark
        th = threading.Thread(target=work, daemon=True)
        th.start()
        th.join(MARK_WAIT_S)
        with session._lock:
            done = session.RESULTS.get(card_id)
        if done:
            return {"feedback": done, "next": next_card(vault, "")}
        return {"feedback": {"status": "marking", "card_id": card_id, "wait": True}}
    if not now:
        with _lock:   # "don't wait for written marks": the idea waits for its mark; studying carries on
            st = load(vault)
            if p.get("idea") in st["ideas"]:
                st["ideas"][p["idea"]]["grading"] = True
                s = _sess(st, planner.now())
                if s.get("current") and s["current"]["iid"] == p.get("idea"):
                    s["current"] = None
            save(vault, st)
    th = threading.Thread(target=work, daemon=True)
    th.start()
    if now:
        th.join()
        return {"feedback": session.RESULTS.get(card_id), "next": next_card(vault, "")}
    return {"feedback": {"status": "marking", "card_id": card_id}, "next": next_card(vault, "")}


def self_mark(vault: Path, card_id: str, correct: bool) -> dict:
    """The grader couldn't mark it: you mark it (Right = I, Wrong). Recorded exactly like a mark from the grader."""
    with session._lock:
        f = session.FAILED.pop(card_id, None)
        session.RESULTS.pop(card_id, None)
    if not f:
        return {"error": "That answer has gone.", "next": next_card(vault, "")}
    p, given, seconds, confidence, asked = f["p"], f["given"], f["seconds"], f["confidence"], f["asked"]
    m, role = p["module"], p.get("role", "check")
    mode = MODE_FOR.get(role, "learn")
    g = {"score": 2 if correct else 0, "of": 2, "evidence": "", "missing": "" if correct else "(marked by you)",
         "misconception": "", "feedback": "Marked by you.", "abstain": False, "votes": 0}
    rec = record.written(vault, m, p, given, g, mode, asked, confidence, seconds, p.get("retest_of", ""),
                         log_row=role not in ("relearn", "review"), add_mistake=role not in ("pretest", "mistake"),
                         retest_session=bool(p.get("retest_session")))
    fb = {"status": "done", "correct": correct, "score": g["score"], "of": 2, "expected": p.get("expected", ""),
          "feedback": g["feedback"], "missing": g["missing"], "diagnosis": "", "mistake": (rec["mistake"] or {}).get("id", ""),
          "self_marked": True}
    if role in ("relearn", "review"):
        fb |= review.after(vault, "*", p, correct, seconds, logged=False)
    fb |= _apply(vault, p, correct, seconds, asked, fb)
    return {"feedback": fb, "next": next_card(vault, "")}


def _mark_mixed(vault: Path, st: dict, m: str, p: dict, t: dt.datetime):
    """A right answer in a mixed quiz: the idea it tests (best match in its topic) reaches `mixed`, if already checked."""
    entry = _entry(vault, m, p.get("topic", ""))
    if not entry:
        return
    pub = p.get("public") or {}
    text = " ".join([str(pub.get("stem", "")), *map(str, (pub.get("options") or {}).values())]) if isinstance(pub, dict) else str(pub)
    best = max(entry["ideas"], key=lambda i: cards._overlap(i, text), default=None)
    if best and cards._overlap(best, text) > 0:
        rec = st["ideas"].get(best["id"])
        if rec and rec.get("checked"):
            mastery.mark(rec, "mixed", t)


def _undo_done(vault: Path, card_id: str):
    try:
        from . import undo
        undo.done(vault, card_id)
    except Exception:
        pass
    try:   # the Obsidian layer: one quiet sync 2 s after the last answer
        import obsidian_sync
        obsidian_sync.schedule(vault)
    except Exception as e:
        print("flow: obsidian sync:", e)


def _apply(vault: Path, p: dict, correct: bool, seconds, asked: bool, fb: dict) -> dict:
    t = planner.now()
    role = p.get("role", "check")
    m = p["module"]
    iid = p.get("idea") or ""
    out: dict = {}
    with _lock:
        st = load(vault)
        s = _sess(st, t)
        _spend(st, s, t, m, iid, seconds)
        ratio = float(seconds or 0) / EXPECT_S.get(p["type"], 45) if seconds else None
        if role != "pretest":
            s["recent"] = (s.get("recent", []) + [1 if correct else 0])[-20:]
        if ratio:
            s["rt"] = (s.get("rt", []) + [ratio])[-30:]
            if not s.get("baseline") and len(s["rt"]) >= 6:
                s["baseline"] = statistics.median(s["rt"][:6])
        if role == "timed" and s.get("timed"):
            s["timed"]["right"] += 1 if correct else 0
            if correct and s["timed"].get("mixed"):
                r0 = st["ideas"].get(iid)
                if s["timed"].get("ideas") and r0 is not None and r0.get("checked"):
                    mastery.mark(r0, "mixed", t)
                else:
                    _mark_mixed(vault, st, m, p, t)
        rec = st["ideas"].get(iid)
        if rec is not None:
            rec.pop("grading", None)
            cur = s.get("current") or {}
            same = cur.get("iid") == iid
            if role == "pretest":
                fast = seconds is not None and seconds <= FAST_S.get(p["type"], 30)
                rec["pretest"] = ("right_fast" if fast and p.get("confidence", "") != "guess" else "right") if correct else "wrong"
                if correct and fast and p.get("confidence", "") != "guess":
                    rec["ok"] = 1
                    rec["state"] = "pretested"
            elif role == "check":
                if correct and not asked:
                    rec["ok"] += 1
                need = 1 if rec.get("depth") == "fast" or planner.teach_pace(vault, m) == "fast" else 2
                if correct:
                    if not rec.get("taught") and cur.get("skipped") and same:   # K: skipping is earned by answering it
                        mastery.mark(rec, "taught", t)
                    mastery.mark(rec, "checked", t)
                if correct and rec["ok"] >= need:
                    rec["state"], rec["learned_on"] = "learned", _day(t)
                    rec["relearn"] = []
                    out["idea_cleared"] = True
                    if same:
                        s["current"] = None
                elif correct:
                    if same:
                        s["current"] = {**cur, "phase": "check"}
                    else:   # its mark came in late: one more check soon
                        s.setdefault("requeue", []).append({"iid": iid, "module": m, "topic": rec["topic"], "after": 1, "phase": "check", "full": False})
                else:
                    _missed(vault, st, s, rec, iid, m, fb, same)
            elif role == "quiz":   # the section quiz: right = checked; a miss = re-teach, then a different question
                q = s.get("quiz") or {}
                if correct:
                    mastery.mark(rec, "checked", t)
                    rec["await_check"] = False
                    if rec["state"] not in planner.LEARNED:
                        rec.update(state="learned", learned_on=_day(t))
                    q["right"] = q.get("right", 0) + 1
                else:
                    e_ = _entry(vault, m, rec["topic"])
                    q.setdefault("wrong", []).append(((_idea(e_, iid) or {}).get("label") or rec["topic"]) if e_ else rec["topic"])
                    _missed(vault, st, s, rec, iid, m, fb, False)
                out["idea_line"] = clip(((_idea(_entry(vault, m, rec["topic"]) or {"ideas": []}, iid) or {}).get("label") or ""), 160)
            elif role == "endquiz":
                q = s.get("endquiz") or {}
                if correct:
                    mastery.mark(rec, "checked", t)
                    rec["await_check"] = False
                    if rec["state"] not in planner.LEARNED:
                        rec.update(state="learned", learned_on=_day(t))
                    q["right"] = q.get("right", 0) + 1
                else:
                    e_ = _entry(vault, m, rec["topic"])
                    q.setdefault("wrong", []).append(((_idea(e_, iid) or {}).get("label") or rec["topic"]) if e_ else rec["topic"])
                    _missed(vault, st, s, rec, iid, m, fb, False)
            elif role == "lquiz":   # the lecture quiz: right = checked; a miss is queued into Review (no re-teach mid-quiz)
                q = s.get("lquiz") or {}
                e_ = _entry(vault, m, rec["topic"])
                label = ((_idea(e_, iid) or {}).get("label") or rec["topic"]) if e_ else rec["topic"]
                pub = p.get("public") or {}
                q.setdefault("review", []).append({
                    "label": clip(label, 160), "ok": bool(correct), "topic": rec["topic"],
                    "q": clip(str(pub.get("stem") or p.get("text") or p.get("prompt") or ""), 600),
                    "answer": clip(str(fb.get("answer") or fb.get("expected") or ""), 400), "explain": clip(str(fb.get("explain") or ""), 700)})
                if correct:
                    mastery.mark(rec, "checked", t)
                    rec["await_check"] = False
                    if rec["state"] not in planner.LEARNED:
                        rec.update(state="learned", learned_on=_day(t))
                    q["right"] = q.get("right", 0) + 1
                else:
                    q.setdefault("wrong", []).append(label)
                    q.setdefault("missed", []).append([rec["topic"], iid])
                    rec["ok"] = 0
                    rec["misses"] = rec.get("misses", 0) + 1
                    rec["full"] = True
                    rec["state"] = "taught"
                    try:   # into Review: due now, ahead of the rest
                        review._ideas(vault).review({"id": iid, "topic": rec["topic"], "module": m, "label": ""}, "again",
                                                    f"lquiz-{iid}-{_day(t)}", logged=True)
                    except Exception as e:
                        print("flow: lecture quiz review:", e)
                    try:
                        mistakes.annotate(vault, fb.get("mistake", ""), idea_state=rec, idea=iid) if fb.get("mistake") else None
                    except Exception as e:
                        print("flow: classify:", e)
                out["idea_line"] = clip(label, 160)
            elif role == "readcheck":   # the check after an idea's last span in Read mode
                if correct:
                    mastery.mark(rec, "checked", t)
                    rec["ok"] += 0 if asked else 1
                    if rec["ok"] >= (1 if rec.get("depth") == "fast" else 2) and rec["state"] not in planner.LEARNED:
                        rec.update(state="learned", learned_on=_day(t), relearn=[])
                        out["idea_cleared"] = True
                else:
                    _missed(vault, st, s, rec, iid, m, fb, False)
            elif role == "recap":
                if correct:
                    mastery.mark(rec, "retained", t)
                if not correct:
                    mastery.decay(rec)
                    _missed(vault, st, s, rec, iid, m, fb, False)
            elif role in ("relearn", "review"):
                if correct:
                    mastery.mark(rec, "retained", t)
                    rec.setdefault("relearn", []).append(_day(t))
                    need = min(2 if rec.get("depth") == "full" else 1, max(1, planner.relearn_days(vault, m, planner.study_day(t))))
                    if len(set(rec["relearn"])) >= need:
                        rec["state"] = "retired"
                else:
                    mastery.decay(rec)
                    rec["state"], rec["ok"] = "taught", 0
                    _missed(vault, st, s, rec, iid, m, fb, False)
        if role == "mistake" and rec is not None:
            if correct:
                mastery.mark(rec, "retained", t) if rec.get("checked") else None
            else:
                mastery.decay(rec)
                fb = fb | {"mistake": p.get("retest_of", "")}
                _missed(vault, st, s, rec, iid, m, fb, False)
        # fatigue: slower than usual, or 3 of the last 5 wrong
        rt = s.get("rt", [])[-6:]
        tough = [x for x in s.get("recent", [])[-5:]]
        if (s.get("baseline") and len(rt) >= 6 and statistics.median(rt) > 1.4 * s["baseline"]) or \
                (len(tough) >= 5 and tough.count(0) >= 3 and role in ("relearn", "review", "timed")):
            s["slowing"] = True   # shown as a hint only: breaks are never forced (P or "Take a break")
            s["rt"], s["baseline"] = [], None
        save(vault, st)
        _sync(vault, st)
    mid = fb.get("mistake") or (p.get("retest_of") if role == "mistake" else "")
    if mid:
        x = next((i for i in mistakes.load(vault) if i["id"] == mid), None)
        if x:
            out["mistake_class"] = x.get("class", "")
            out["retest"] = role == "mistake"
            if not correct and mistakes.wants_reflection(x):
                out["reflect"] = {"id": mid, "mine": (x.get("mine") or "")}
    if correct and p.get("confidence") == "guess" and role not in ("pretest",) and p.get("topic"):
        try:   # right, but a guess: a light retest later (no Gaps line)
            e = planner.exam_dt(vault, m)
            mistakes.fragile(vault, p["topic"], p.get("prompt") or p.get("question", ""), p.get("expected", "") or str(fb.get("answer", "")),
                             module=m, idea=iid, qkey=p.get("qid") or p.get("key", ""), today=planner.study_day(planner.now()),
                             exam=e.date() if e else None)
            out["fragile"] = True
        except Exception as e:
            print("flow: fragile:", e)
    if not correct and iid and role != "pretest" and out.get("mistake_class") != "slip":
        entry = _entry(vault, m, p["topic"])
        idea = _idea(entry, iid) if entry else None
        if entry and idea:
            v4 = explain.load_idea(vault, m, entry, iid)
            if v4 and v4["reteach"]:
                out |= {"reteach": [c["text"] for c in v4["reteach"]], "reteach_tag": v4["reteach"][0]["tag"]}
            else:
                lines, tag = cards.reteach_lines(vault, m, entry, idea)
                out |= {"reteach": lines, "reteach_tag": tag}
    if out.get("idea_cleared") and p.get("topic"):
        entry = _entry(vault, m, p["topic"])
        with _lock:
            st2 = load(vault)
        if entry and can_complete(entry, st2):
            tp = explain.load_topic(vault, m, entry) or {}
            out["topic_done"] = {"topic": p["topic"], **(tp.get("prequestion") or {})}
    with _lock:
        a = _accuracy(_sess(load(vault), planner.now()))
    return out | {"combo": _combo(vault), "accuracy": None if a is None else round(100 * a)}


def _missed(vault: Path, st: dict, s: dict, rec: dict, iid: str, m: str, fb: dict, same: bool):
    """A wrong answer on an idea. Why it went wrong (mistakes.json `class`) decides what comes next: a slip is only
    noted (a retest tomorrow); a misconception, a gap or a method error gets a re-teach 3-5 cards later, written
    for that kind of error (adapt.DELTA_SYSTEM), then a different question."""
    mid = fb.get("mistake", "")
    cls = ""
    if mid:
        try:
            x = mistakes.annotate(vault, mid, idea_state=rec, idea=iid)
            cls = (x or {}).get("class", "")
            if cls == "slip" and x:   # retest tomorrow, not today
                x2 = mistakes.load(vault)
                for i in x2:
                    if i["id"] == mid:
                        i["due"] = (planner.study_day(planner.now()) + dt.timedelta(days=1)).isoformat()
                mistakes.save(vault, x2)
        except Exception as e:
            print("flow: classify:", e)
    if cls == "slip" and rec.get("state") != "new":
        rec["misses"] = rec.get("misses", 0) + 1
        if same:
            s["current"] = None
        return
    rec["ok"] = 0
    rec["halts"] = rec.get("halts", 0) + 1
    rec["misses"] = rec.get("misses", 0) + 1
    rec["full"] = True
    rec["state"] = "taught"
    if same:
        s["current"] = None
    try:   # the re-teach 3-5 cards from now: a delta aimed at this mistake, written while other cards are shown
        e2 = _entry(vault, m, rec["topic"])
        i2 = _idea(e2, iid) if e2 else None
        if i2:
            adapt.request_delta(vault, m, e2, i2, adapt.learner_context(vault, m, rec["topic"], i2, st))
    except Exception as e:
        print("flow: delta request:", e)
    s.setdefault("requeue", []).append({"iid": iid, "module": m, "topic": rec["topic"], "after": RNG.randint(*REASK),
                                        "phase": "explain", "full": True, "mistake": fb.get("mistake", "")})
    if rec["halts"] >= 2:   # stuck twice: the weakest prerequisite idea first
        rec["halts"] = 0
        entry = _entry(vault, m, rec["topic"])
        for pt in (entry or {}).get("prereqs", []):
            pe = _entry(vault, m, pt)
            if not pe:
                continue
            weak = [i for i in pe["ideas"] if (st["ideas"].get(i["id"]) or {}).get("state") not in ("retired",)]
            if weak:
                pid = weak[0]["id"]
                st["ideas"].setdefault(pid, _idea_rec(m, pt))
                if pid not in s.setdefault("prereq", []):
                    s["prereq"].append(pid)
                break


def _combo(vault: Path) -> int:
    with _lock:
        st = load(vault)
    r = (st.get("session") or {}).get("recent", [])
    n = 0
    for x in reversed(r):
        if not x:
            break
        n += 1
    return n


def plan_view(vault: Path) -> dict:
    t = planner.now()
    p = planner.today(vault, t)
    with _lock:
        st = load(vault)
    day = st.get("days", {}).get(p["day"], {})
    p["spent"] = {m: round(v) for m, v in day.items()}
    p["learned_today"] = sum(1 for r in st["ideas"].values() if r.get("learned_on") == p["day"])
    return p


def overview(vault: Path) -> dict:
    with _lock:
        st = load(vault)
    s = st.get("session") or {}
    r = s.get("recent", [])[-10:]
    return {"combo": _combo(vault), "accuracy": round(100 * sum(r) / len(r)) if len(r) >= 4 else None,
            "learned": sum(1 for x in st["ideas"].values() if x["state"] in planner.LEARNED)}


# ---------------------------------------------------------------- Topics drawer: every topic, in course order
def topics_view(vault: Path, module: str = "*") -> dict:
    from . import guard
    t = planner.now()
    with _lock:
        st = load(vault)
    sti = st.get("ideas", {})
    mods = planner.exam_modules(vault, t) if module in ("*", "", "auto") else [module]
    mdl = model.build(vault, events.load(vault), planner.study_day(t))
    viol = guard.invariants(vault, st, t)
    flagged = {(v["module"], v["topic"]): v["code"] for v in viol}
    out = {"generated": t.isoformat(timespec="minutes"), "violations": len(viol), "items": viol, "modules": []}
    from . import reader
    for m in mods:
        from . import triage
        entries = {e["topic"]: e for e in triage.entries(vault, m)}
        try:
            cov = reader._cov(vault, m)
        except Exception as e:
            print("flow: coverage:", e)
            cov = None
        rows = {r["topic"]: r for r in sorted(planner.module_plan(vault, m, t, mdl)["rows"], key=lambda r: -r["gain"])}
        rank = {tp: k + 1 for k, tp in enumerate(dict.fromkeys(r["topic"] for r in sorted(planner.module_plan(vault, m, t, mdl)["rows"], key=lambda r: -r["gain"])))}
        bar = {"ideas": 0, "taught": 0, "learned": 0, "retired": 0}
        lectures: dict[str, dict] = {}
        follow: dict[str, list[dict]] = {}
        for e0 in entries.values():
            if e0.get("cluster") in entries:
                follow.setdefault(e0["cluster"], []).append(e0)
        gone = {x for e0 in entries.values() for x in e0.get("merged", []) if x not in entries}   # merged away entirely
        for pos, (n, lec) in enumerate(guard.course(vault, m, mdl), 1):
            e = entries.get(n) or {"ideas": [], "note": ""}
            if n in gone or (e.get("cluster") in entries):
                continue   # shown under the note it was merged into
            if follow.get(n):
                e = e | {"ideas": e["ideas"] + [i for f in follow[n] for i in f["ideas"]],
                         "deferred_ideas": list(e.get("deferred_ideas", [])) + [i for f in follow[n] for i in f.get("deferred_ideas", [])]}
            st_t = (st.get("topics") or {}).get(f"{m}|{n}") or {}
            skim_set = set(e.get("skim_ids") or []) | {i for f in follow.get(n, []) for i in (f.get("skim_ids") or [])}
            shown = e["ideas"] + [i for i in e.get("deferred_ideas", []) if i["id"] in skim_set]   # skim cards count: they are taught
            states = [(sti.get(i["id"]) or {}).get("state", "new") for i in shown]
            c = {"total": len(states), "taught": sum(s in guard.TAUGHT for s in states),
                 "learned": sum(s in ("learned", "retired") for s in states), "retired": sum(s == "retired" for s in states)}
            for k in ("taught", "learned", "retired"):
                bar[k] += c[k]
            bar["ideas"] += c["total"]
            if st_t.get("skip"):
                status = "skipped"
            elif not c["total"] and e.get("merged_into"):
                status = "merged into " + ", ".join(e["merged_into"])
            elif not c["total"]:
                status = "gap"
            elif c["retired"] == c["total"] or (cov and e.get("ideas") and mastery.topic_status(e, st, cov)["fully_learned"]):
                status = "fully learned"
            elif c["learned"] == c["total"]:
                status = "learned"
            elif c["taught"]:
                status = "in progress"
            else:
                status = "not started"
            r = rows.get(n)
            why = (f"Plan rank {rank.get(n, '–')} of {len(rank)}: ~{r['q']:.1f} exam questions, {round(r['p'] * 100)}% likely right now."
                   if r else "Not in the plan (skipped, or no ideas).")
            q = f"module={quote(m)}&topic={quote(n)}"
            ms = mastery.topic_status(e, st, cov) if e.get("ideas") else None
            gaps = ((cov or {}).get("topics", {}).get(n) or {}).get("gaps", [])
            lectures.setdefault(lec or "(no lecture)", {"lecture": lec or "(no lecture)", "topics": []})["topics"].append({
                "topic": n, "display": f"{n} ({e['merged_n']} notes merged)" if e.get("merged_n") else n,
                "pos": pos, "note": e.get("note", ""), "status": status, "flag": flagged.get((m, n), ""),
                "ideas": c, "why": why, "skip": st_t.get("skip"),
                "idea_list": [{"id": i["id"], "label": clip(__import__("flow.selfcontained", fromlist=["x"]).idea_name(i), 140), "state": (sti.get(i["id"]) or {}).get("state", "new")} for i in e["ideas"]],
                "band": e.get("band", ""),
                "deferred": [{"id": i["id"], "label": clip(__import__("flow.selfcontained", fromlist=["x"]).idea_name(i), 140), "why": "deferred, low weight"} for i in e.get("deferred_ideas", [])],
                "stages": ms, "gaps": gaps[:20], "pct": (ms or {}).get("pct"),
                "links": {"study": f"#/flow?{q}&view=study", "read": f"#/flow?{q}&view=read"}})
        wsv = worksheets_view(vault, st, m)
        by_lec_ws = {w["lecture"]: w for w in wsv}
        if lecture.on(vault):   # per lecture: the spoon-feed's size, its one quiz and its worksheet block
            sett = planner.settings(vault)["study"]
            for L in lectures.values():
                if not lecture.scoped(vault, m, L["lecture"]):
                    continue
                es = [entries[t_["topic"]] for t_ in L["topics"] if t_["topic"] in entries]
                es += [f for e0 in list(es) for f in follow.get(e0["topic"], [])]
                kept = [i for e0 in es for i in e0["ideas"]]
                new_ = [i for i in kept if not _was_taught(sti.get(i["id"]))]
                skim_ = sum(len(e0.get("skim_ids") or e0.get("deferred_ideas", [])) for e0 in es)
                ls = (st.get("lectures") or {}).get(f"{m}|{L['lecture']}") or {}
                L["unit"] = {"ideas": len(kept), "to_teach": len(new_), "skim": skim_,
                             "spoon_min": round((len(new_) * lecture.PACE["full"] + (skim_ + 1) // 2 * lecture.PACE["skim"]) / 60),
                             "quiz": ls.get("quiz", ""), "quiz_done": bool(ls.get("quiz_done")), "flag": ls.get("flag", ""),
                             "learn_done": not new_ and all(_was_taught(sti.get(i["id"])) for e0 in es for i in e0.get("deferred_ideas", [])
                                                           if i["id"] in set(e0.get("skim_ids") or [])),
                             "merged": sum(max(0, e0.get("merged_n", 1) - 1) for e0 in es)}
                w_ = by_lec_ws.get(L["lecture"])
                if w_ and w_.get("picks"):
                    L["unit"]["ws"] = {"id": w_["id"], "done": w_["answered"], "total": w_["total"], "finished": w_["done"], "parked": w_["parked"],
                                       "min": w_["core_min"], "right": w_["right"]}
        out["modules"].append({"module": m, "exam": planner.exam_dt(vault, m).isoformat(timespec="minutes") if planner.exam_dt(vault, m) else "",
                               "bar": bar, "lectures": list(lectures.values()), "worksheets": wsv})
    return out


def undefer(vault: Path, module: str, topic: str, iid: str) -> dict:
    """Bring a deferred (over-budget) idea back into Study from the Topics drawer."""
    with _lock:
        st = load(vault)
        ts = st.setdefault("topics", {}).setdefault(f"{module}|{topic}", {})
        if iid not in ts.setdefault("undefer", []):
            ts["undefer"].append(iid)
        save(vault, st)
    return {"ok": True}


def _inherit_merged(vault: Path, st: dict) -> None:
    """An old span idea folded into a host idea: what was taught under its old id carries over to the host."""
    for m in planner.exam_modules(vault, planner.now()):
        for old, host in ideas.merged_map(vault, m).items():
            key = f"{old}>{host}"
            if key in st.setdefault("merged_done", []):
                continue
            st["merged_done"].append(key)
            ro, rh = st["ideas"].get(old), st["ideas"].get(host)
            if ro and _was_taught(ro) and rh is not None and not _was_taught(rh):
                rh["state"] = "taught" if rh.get("state") in (None, "new", "pretested") else rh["state"]
                rh["taught"] = ro.get("taught") or rh.get("taught")
                rh["taught_depth"] = "claim"


def topic_skip(vault: Path, module: str, topic: str, reason: str = "", undo: bool = False) -> dict:
    with _lock:
        st = load(vault)
        tt = st.setdefault("topics", {}).setdefault(f"{module}|{topic}", {})
        if undo:
            tt.pop("skip", None)
        else:
            tt["skip"] = {"reason": reason or "skipped by you", "at": planner.now().isoformat(timespec="minutes")}
        save(vault, st)
    planner._memo.clear()
    return {"ok": True, "skipped": not undo}


def catch_up(vault: Path, module: str, topic: str) -> dict:
    with _lock:
        st = load(vault)
        s = _sess(st, planner.now())
        s["pin"] = {"module": module, "topic": topic}
        s["live"] = {}
        save(vault, st)
    entry = _entry(vault, module, topic)
    n = sum(1 for i in (entry or {}).get("ideas", []) if (st["ideas"].get(i["id"]) or {}).get("state") not in planner.LEARNED)
    return {"ok": True, "queued": n, "message": f"{topic}: {n} idea(s) next."}


def note_review(vault: Path, iid: str, correct: bool):
    """A review of an idea outside Study (Review mode): retained on a later day, or decay on a miss."""
    with _lock:
        st = load(vault)
        rec = st.get("ideas", {}).get(iid)
        if not rec:
            return
        if correct:
            mastery.mark(rec, "retained", planner.now())
        else:
            mastery.decay(rec)
        save(vault, st)
