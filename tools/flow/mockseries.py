"""Adaptive mock series (Phase 6): a mock every 2-3 days, a fix-up block after each, one real paper held back.

Each mock is a personal mock (tools/mock_design.py: fix / probe / maintain / sharpen slots from the learner model and
open mistakes) steered by the series' drivers, as extra priority per topic:
  open mistakes (+ the misconception they aim at), RELAPSE (a fixed mistake back), root concepts (the prerequisite a
  mistake came from), confident-wrong answers (sure and wrong, last 3 weeks), "How I learn" lines naming a topic
  (explanations that didn't land / how they work), and coverage (taught topics the series hasn't asked yet).
In term the mock covers only what has been taught (lectures attended / studied / closed out, or from a past week)
and is short (SHORT_Q questions); in the last FULL_DAYS before the exam it is full length.
Coverage ledger: .hub/mockgen/<module>-coverage.json {series, topics: {t: {asked, right, last}}, misconceptions,
held_back}. One lecturer paper (imported by the pipeline, kept unseen) is held back and offered in the last
REAL_DAYS before the exam as the honest final check; its questions never go into a series mock.
After marking: an honest score (the mock's 80% range for so few questions, and the predicted exam range from the
learner model, untested topics counted as unknown), "What this mock was for" (mock_design) and "Not yet covered".
"""
from __future__ import annotations

import datetime as dt
import json
import math
import re
import sys
import threading
from pathlib import Path
from urllib.parse import quote

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

SHORT_Q = 15
FULL_DAYS = 14
REAL_DAYS = 10
MIN_TOPICS = 4
CONFIDENT_DAYS = 21
Z80 = 1.2816
DRIVER = {"open": 0.3, "relapse": 0.6, "root": 0.4, "confident": 0.4, "how": 0.2, "uncovered": 0.5}
_running: dict[str, threading.Thread] = {}


# ---------------------------------------------------------------- ledger
def _slug(module: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", module.lower()).strip("-")


def ledger_file(vault: Path, module: str) -> Path:
    return vault / ".hub" / "mockgen" / f"{_slug(module)}-coverage.json"


def load(vault: Path, module: str) -> dict:
    try:
        d = json.loads(ledger_file(vault, module).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d.setdefault("series", [])
    d.setdefault("topics", {})
    d.setdefault("misconceptions", {})
    d.setdefault("held_back", None)
    return d


def save(vault: Path, module: str, d: dict) -> None:
    f = ledger_file(vault, module)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)


# ---------------------------------------------------------------- scope: what has been taught
def taught(vault: Path, module: str, today: dt.date | None = None) -> list[str]:
    """Topics of lectures attended, studied, closed out, or from a week before the current one (released only)."""
    from . import ideas, loop, practice
    today = today or loop.today()
    st = loop.load(vault)
    fin = practice.load(vault)["finished"].get(module, "")
    lec = practice.lectures(vault, module)
    w = loop.term_week(vault, module)
    cur = sorted({m["term"] for m in lec.values() if m.get("week")})[-1:] or [""]
    ok = set()
    for n, m in lec.items():
        if fin == "all" or (fin and m.get("term") == fin):
            continue
        done = st["closeout"].get(f"{module}|{n}", {}).get("done")
        past = m.get("week") and w and (m.get("term") != cur[0] or m["week"] < w)
        if m.get("attended") or m.get("studied") or done or past:
            ok.add(n)
    return list(dict.fromkeys(e["topic"] for e in ideas.module_ideas(vault, module) if e.get("lecture") in ok))


def coverage(vault: Path, module: str, scope: list[str] | None = None, d: dict | None = None) -> dict:
    d = d or load(vault, module)
    scope = scope if scope is not None else taught(vault, module)
    asked = [t for t in scope if d["topics"].get(t, {}).get("asked")]
    return {"covered": len(asked), "total": len(scope), "pct": round(100 * len(asked) / len(scope)) if scope else 0,
            "missing": [t for t in scope if t not in set(asked)]}


# ---------------------------------------------------------------- drivers
def drivers(vault: Path, module: str, scope: list[str], rows: list[dict], ms: list[dict], d: dict,
            today: dt.date) -> tuple[dict[str, float], dict[str, list[str]]]:
    """Extra priority per topic, and why (shown in the mock's design note)."""
    sc = set(scope)
    boost: dict[str, float] = {}
    why: dict[str, list[str]] = {}

    def add(t, k, label):
        if t in sc:
            boost[t] = boost.get(t, 0) + DRIVER[k]
            why.setdefault(t, []).append(label)
    for m in ms:
        if m.get("module") != module or m.get("status") == "fixed":
            continue
        add(m.get("concept", ""), "open", "open mistake" + (f" ({m['misconception']})" if m.get("misconception") else ""))
        if m.get("relapse") is True or m.get("relapsed"):
            add(m.get("concept", ""), "relapse", "RELAPSE")
        if m.get("root_concept"):
            add(m["root_concept"], "root", f"root of a mistake on {m.get('concept', '')}")
    cut = (today - dt.timedelta(days=CONFIDENT_DAYS)).isoformat()
    for r in rows:
        if (r.get("module") == module and str(r.get("date", ""))[:10] >= cut and r.get("confidence") in ("sure", "high")
                and r.get("of") and r.get("marks", 0) < r["of"]):
            for c in r.get("concepts", [])[:1]:
                add(c, "confident", "confident and wrong")
    try:
        from learner import notes
        for e in notes.load(vault).get("entries", []):   # explanations that didn't land / how they work
            if e.get("section") in ("failed", "habits"):
                for ref in set(re.findall(r"\[\[([^\]|#]+)", " ".join([e.get("text", "")] + list(e.get("refs", []))))):
                    add(ref.strip(), "how", "How I learn")
    except Exception:
        pass
    for t in scope:
        if not d["topics"].get(t, {}).get("asked"):
            add(t, "uncovered", "not covered by the series yet")
    return boost, why


# ---------------------------------------------------------------- held-back real paper
def held_back(vault: Path, module: str, d: dict | None = None) -> dict | None:
    """The lecturer paper kept for the end: the reserved (pipeline-imported, never seen) paper with the most questions.
    Chosen once; {pdf, ids} or None when there is none."""
    from learner import bank
    d = d if d is not None else load(vault, module)
    items = bank.load(vault, module)
    if d.get("held_back"):
        pdf = d["held_back"]["pdf"]
        return {"pdf": pdf, "ids": [i["id"] for i in items if (i.get("source") or {}).get("path") == pdf]}
    by: dict[str, list[str]] = {}
    for i in items:
        if i.get("reserved") and i.get("origin") == "lecturer":
            by.setdefault((i.get("source") or {}).get("path", ""), []).append(i["id"])
    by.pop("", None)
    if not by:
        return None
    pdf = max(by, key=lambda p: (len(by[p]), p))
    d["held_back"] = {"pdf": pdf, "chosen": dt.date.today().isoformat(), "sat": ""}
    save(vault, module, d)
    return {"pdf": pdf, "ids": by[pdf]}


# ---------------------------------------------------------------- schedule
def exam_date(vault: Path, module: str) -> dt.date | None:
    f = vault / "Modules" / module / "_Overview.md"
    try:
        m = re.search(r"^exam:.*?(\d{4}-\d{2}-\d{2})", f.read_text(encoding="utf-8"), re.M)
        return dt.date.fromisoformat(m.group(1)) if m else None
    except (OSError, ValueError):
        return None


def gap_days(d: dict) -> int:
    """2 days after a weak mock (under 70%, or with 4+ misses), else 3."""
    last = next((s for s in reversed(d["series"]) if s.get("pct") is not None), None)
    return 2 if last and (last["pct"] < 70 or len(last.get("wrong_topics", [])) >= 4) else 3


def due(vault: Path, module: str, today: dt.date, d: dict | None = None) -> dict:
    d = d or load(vault, module)
    if not d["series"]:
        return {"due": True, "next": today.isoformat(), "gap": 0}
    last = dt.date.fromisoformat(d["series"][-1]["date"])
    nxt = last + dt.timedelta(days=gap_days(d))
    return {"due": today >= nxt and d["series"][-1].get("pct") is not None, "next": nxt.isoformat(), "gap": gap_days(d)}


def length(vault: Path, module: str, today: dt.date) -> int | None:
    """None = full length (the last FULL_DAYS before the exam), else SHORT_Q."""
    ex = exam_date(vault, module)
    return None if ex and 0 <= (ex - today).days <= FULL_DAYS else SHORT_Q


# ---------------------------------------------------------------- build
PER_TEMPLATE = 3


def template_items(vault: Path, module: str, scope: list[str], used: set[str], rng=None) -> list[dict]:
    """Live template variants as mock questions (answers computed, distractors named misconceptions): a few unused
    seeds per template on a taught topic. Ids t:<template>:<seed>, so a variant is never reused in another mock."""
    from . import templates as T
    rng = rng or __import__("random").Random()
    out = []
    for m in T.live(vault, module):
        if m.META["topic"] not in scope or m.META.get("type", "mcq") != "mcq":
            continue
        got = 0
        for _ in range(PER_TEMPLATE * 4):
            seed = rng.randrange(1, 10 ** 6)
            q = T.variant(m.META["id"], seed)
            if q["id"] in used or not q.get("answer"):
                continue
            out.append({"id": q["id"], "module": module, "concepts": [q["topic"]], "stem": q["stem"], "options": q["options"],
                        "answer": q["answer"], "explain": q.get("explain", ""), "difficulty": 2, "origin": "template",
                        "traps": {L: {"misconception": mis, "why": q["why_wrong"].get(L, "")} for L, mis in q["misconceptions"].items()},
                        "source": {"template": m.META["id"], "seed": seed}})
            got += 1
            if got >= PER_TEMPLATE:
                break
    return out


def build_next(vault: Path, module: str, log=print, today: dt.date | None = None, **inject) -> dict:
    import mistakes as mistake_log
    import mock_design
    import results
    from . import loop, spend
    today = today or loop.today()
    d = load(vault, module)
    scope = taught(vault, module, today)
    if len(scope) < MIN_TOPICS:
        raise RuntimeError(f"Only {len(scope)} topics taught so far: the series starts at {MIN_TOPICS}.")
    rows = results.load(vault)
    boost, why = drivers(vault, module, scope, rows, mistake_log.load(vault), d, today)
    hb = held_back(vault, module, d)
    d = load(vault, module)

    def generator(topics, per_topic):   # tops up only within the daily AI cap; else the mock is shortened
        if not spend.prefetch_ok(vault):
            raise RuntimeError("the daily AI cap is near, so the mock is shortened instead")
        from learner import generate
        return generate.run(vault, module, topics, per_topic=per_topic, log=log)

    def importer(pdf):                  # the uni's papers stay out of Drill: kept for mocks
        from learner import generate
        return generate.import_paper(vault, module, pdf, log=log, reserve="mock")
    out = mock_design.build(vault, module, force=True, today=today, log=log, only=set(scope), boost=boost,
                            exclude=set(hb["ids"]) if hb else set(), questions=length(vault, module, today),
                            generator=inject.get("generator", generator), importer=inject.get("importer", importer),
                            model_fn=inject.get("model_fn"), rng=inject.get("rng"),
                            extra_items=lambda: template_items(vault, module, scope, mock_design.used_in_mocks(vault, module)))
    key = json.loads((vault / "Papers" / module / ".schemes" / f"{Path(out['paper']).stem} - key.json").read_text(encoding="utf-8"))
    for q in key["questions"].values():
        t = d["topics"].setdefault(q["topic"], {"asked": 0, "right": 0, "last": ""})
        t["asked"] += 1
        t["last"] = today.isoformat()
        for tr in (q.get("traps") or {}).values():
            if tr.get("misconception"):
                d["misconceptions"][tr["misconception"]] = d["misconceptions"].get(tr["misconception"], 0) + 1
    d["series"].append({"n": len(d["series"]) + 1, "paper": out["paper"], "date": today.isoformat(),
                        "questions": out["questions"], "pct": None, "wrong_topics": [], "fixup": "",
                        "drivers": {t: w for t, w in why.items() if any(t == q["topic"] for q in key["questions"].values())}})
    save(vault, module, d)
    return out | {"n": len(d["series"])}


def build_async(vault: Path, module: str) -> str:
    """Start making the next mock in the background (its steps: .hub/mockgen/<module>.json). 'started' | 'running'."""
    import mock_design
    t = _running.get(module)
    if (t and t.is_alive()) or mock_design.running(vault, module):
        return "running"

    def work():
        try:
            build_next(vault, module)
        except Exception as e:   # shown on Today from the state file
            st = mock_design.read_state(vault, module)
            st.update(state="error", error=str(e)[:300])
            mock_design.state_file(vault, module).write_text(json.dumps(st, indent=1), encoding="utf-8")
    t = threading.Thread(target=work, daemon=True, name=f"mockseries-{module}")
    _running[module] = t
    t.start()
    return "started"


# ---------------------------------------------------------------- after marking
def wilson(k: int, n: int, z: float = Z80) -> tuple[float, float]:
    if not n:
        return 0.0, 1.0
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return max(0.0, mid - half), min(1.0, mid + half)


def predicted(model: dict, scope: list[str]) -> dict:
    """The exam range if it were today: the mean over taught topics of the model's (low, now, high); a topic never
    tested counts as anything from 0 to 100% (so many untested topics widen the range honestly)."""
    lo = now = hi = 0.0
    untested = 0
    for t in scope:
        m = model.get("topics", {}).get(t) or {}
        if m.get("now") is None:
            untested += 1
            lo, now, hi = lo + 0.0, now + 0.45, hi + 1.0
        else:
            lo, now, hi = lo + m["low"], now + m["now"], hi + m["high"]
    k = max(1, len(scope))
    return {"low": round(100 * lo / k), "now": round(100 * now / k), "high": round(100 * hi / k), "untested": untested}


def after_marking(vault: Path, paper: Path, out: dict, key: dict, model_fn=None) -> str:
    """A series mock was marked: ledger + honest score + Not yet covered appended to the Marked note."""
    module = next((m for m in (key.get("module"), paper.parent.name) if m), "")
    d = load(vault, module)
    rel = paper.relative_to(vault).as_posix() if paper.is_absolute() else str(paper)
    s = next((x for x in d["series"] if x["paper"] == rel), None)
    if not s:
        return ""
    rows = {r["q"]: r for r in out.get("rows", [])}
    wrong = []
    for qid, q in key.get("questions", {}).items():
        r = rows.get(qid)
        if not r:
            continue
        t = d["topics"].setdefault(q["topic"], {"asked": 0, "right": 0, "last": ""})
        if r["status"] == "correct":
            t["right"] += 1
        else:
            wrong.append(q["topic"])
    s["pct"], s["wrong_topics"], s["marked"] = out.get("pct", 0), sorted(set(wrong)), dt.date.today().isoformat()
    save(vault, module, d)
    scope = taught(vault, module)
    if model_fn is None:
        def model_fn():
            from learner import cli
            return cli.write(vault)
    try:
        pr = predicted(model_fn(), scope)
    except Exception:
        pr = None
    got, n = sum(1 for r in out.get("rows", []) if r["status"] == "correct"), len(out.get("rows", []))
    lo, hi = wilson(got, n)
    cov = coverage(vault, module, scope, d)
    lines = ["", "## Honest score", "",
             f"- **This mock:** {got}/{n} ({out.get('pct', 0)}%). With only {n} questions, your real level on these topics "
             f"is likely somewhere **{round(100 * lo)}-{round(100 * hi)}%** (80% range), so one mock moves the estimate, not the verdict."]
    if pr:
        lines.append(f"- **If the exam were today** (taught topics so far, learner model): about **{pr['now']}%**, likely "
                     f"**{pr['low']}-{pr['high']}%**" + (f"; {pr['untested']} topic{'s' if pr['untested'] != 1 else ''} never "
                                                         "tested count as unknown, which widens it" if pr["untested"] else "") + ".")
    lines.append(f"- **Series coverage:** {cov['covered']}/{cov['total']} taught topics asked so far ({cov['pct']}%).")
    lines += ["", "## Not yet covered", ""]
    lines += [", ".join(f"[[{t}]]" for t in cov["missing"]) + " (the next mocks bring these in first)."] if cov["missing"] else \
        ["Every taught topic has been in at least one mock of this series."]
    if s["wrong_topics"]:
        lines += ["", f"**Fix-up next:** a short Practice block on {', '.join(f'[[{t}]]' for t in s['wrong_topics'])} "
                      "(on Today), then the next mock in " + f"{gap_days(d)} days."]
    marked = paper.parent / f"{paper.stem} - Marked.md"
    text = "\n".join(lines) + "\n"
    if marked.exists():
        marked.write_text(marked.read_text(encoding="utf-8").rstrip("\n") + "\n" + text, encoding="utf-8")
    return text


def fixup_done(vault: Path, module: str, s: dict, rows: list[dict]) -> bool:
    """Done when every topic missed in the mock has a Practice answer since the mock was marked."""
    if not s.get("wrong_topics") or s.get("fixup"):
        return True
    since = s.get("marked") or s["date"]
    hit = {c for r in rows if r.get("module") == module and str(r.get("source", "")).startswith("flow-")
           and str(r.get("date", ""))[:10] >= since for c in r.get("concepts", [])}
    return set(s["wrong_topics"]) <= hit


# ---------------------------------------------------------------- Today
def today_blocks(vault: Path, today: dt.date, rows: list[dict]) -> list[dict]:
    import mock_design
    from . import practice
    out = []
    pst = practice.load(vault)
    for m in [x["name"] for x in practice.active_modules(vault, pst | {"show_finished": False}) if not x["finished"]]:
        d = load(vault, module=m)
        scope = taught(vault, m, today)
        if len(scope) < MIN_TOPICS:
            continue
        cov = coverage(vault, m, scope, d)
        last = d["series"][-1] if d["series"] else None
        bar = [cov["covered"], cov["total"]]
        if last and last.get("pct") is not None and not fixup_done(vault, m, last, rows):
            out.append({"id": f"fixup|{m}|{last['n']}", "kind": "practice", "module": m,
                        "title": f"Fix-up after mock {last['n']}", "why": "The topics you missed: "
                        + ", ".join(last["wrong_topics"][:4]) + ("…" if len(last["wrong_topics"]) > 4 else ""),
                        "minutes": min(25, 2 * len(last["wrong_topics"]) + 4),
                        "start": {"practice": {"module": m, "scope": "all", "n": 10, "filter": "all",
                                               "topics": last["wrong_topics"]}}})
        if last and last.get("pct") is None and (vault / last["paper"]).exists():
            out.append({"id": f"mock|{m}|{last['n']}", "kind": "mock", "module": m, "title": f"Mock {last['n']}: sit it",
                        "why": f"{last['questions']} questions, built from your mistakes and what the series hasn't asked yet.",
                        "minutes": 2 * last["questions"], "progress": bar,
                        "start": {"href": f"#/paper?path={quote(last['paper'])}"}})
        elif due(vault, m, today, d)["due"]:
            st = mock_design.read_state(vault, m)
            making = mock_design.running(vault, m)
            n = len(d["series"]) + 1
            out.append({"id": f"mock|{m}|{n}", "kind": "mock", "module": m,
                        "title": f"Mock {n}: {'being made…' if making else 'make it'}",
                        "why": (st.get("steps") or ["…"])[-1] if making else
                        f"Series coverage {cov['covered']}/{cov['total']} taught topics"
                        + (f" · last time: {st['error'][:80]}" if st.get("state") == "error" and st.get("error") else ""),
                        "minutes": 1, "progress": bar, "start": None if making else {"api": "/api/mockseries/build", "module": m}})
        ex = exam_date(vault, m)
        hb = d.get("held_back")
        if ex and hb and not hb.get("sat") and 0 <= (ex - today).days <= REAL_DAYS:
            out.append({"id": f"real|{m}", "kind": "mock", "module": m, "title": "The held-back real paper",
                        "why": f"{Path(hb['pdf']).name}: never seen, the honest check before the exam on {ex:%a %d %b}.",
                        "minutes": 60, "start": {"api": "/api/mockseries/real", "module": m}})
    return out


def build_real(vault: Path, module: str, today: dt.date | None = None) -> dict:
    """The held-back paper as a markable mock: its own questions, in order, the real format."""
    import random
    import mock_design
    from learner import bank
    today = today or dt.date.today()
    d = load(vault, module)
    hb = d.get("held_back")
    if not hb:
        raise RuntimeError("No real paper was held back for this unit.")
    items = [i for i in bank.load(vault, module) if (i.get("source") or {}).get("path") == hb["pdf"]]
    items.sort(key=lambda i: ((i.get("source") or {}).get("page", 0)))
    bp = mock_design.blueprint(vault, module)
    bp["strands"] = [{"name": module, "lectures": ".*", "questions": len(items)}]
    bp["minutes"] = max(5, round(bp["minutes"] * len(items) / max(1, bp["questions"])))
    bp["questions"] = len(items)
    filled = [{"strand": module, "topic": (i.get("concepts") or [""])[0], "purpose": "probe", "item": i, "misconception": ""}
              for i in items]
    name = f"{today} Real paper ({Path(hb['pdf']).stem})"
    text, key = mock_design.render(module, name, filled, bp, {"counts": {}}, today, random.Random(0))
    key["design"] = ""   # no purpose report: it's the real thing
    text = re.sub(r"> \[!info\]- How it was built.*?\n\n", "", text, flags=re.S)   # nothing to tell: it's their paper
    pdir = vault / "Papers" / module
    (pdir / ".schemes").mkdir(parents=True, exist_ok=True)
    (pdir / ".schemes" / f"{name} - key.json").write_text(json.dumps(key, indent=1, ensure_ascii=False), encoding="utf-8")
    (pdir / f"{name}.md").write_text(text, encoding="utf-8")
    hb["sat"] = today.isoformat()
    hb["paper"] = f"Papers/{module}/{name}.md"
    save(vault, module, d)
    return {"paper": hb["paper"], "questions": len(items)}
