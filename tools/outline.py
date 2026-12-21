"""Outline review before an expensive build (a lesson, a personal mock, a paper, a problem set): the hub proposes a
plan (topics in order, each with a purpose and a question count), the student drops, reorders or adds rows, then
confirms or presses "Just build it". This module proposes the plan and checks what comes back; nothing is built here.
The editable-outline idea follows OpenMAIC's outlines-editor (MIT, @36aa75eb; THIRD_PARTY/OpenMAIC-LICENSE).

Purposes are the mock design's (mock_design.ORDER): fix (weak or open mistake), probe (never tested), maintain
(fading), sharpen (strong; harder questions).
"""
from __future__ import annotations

import datetime as dt
import re
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

PURPOSES = ("fix", "probe", "maintain", "sharpen")
WHY = {"fix": "weak, or an open mistake", "probe": "never tested", "maintain": "fading", "sharpen": "strong: a harder one"}
KINDS = ("mock", "paper_targeted", "paper_full", "paper_topic", "paper_quick", "problem")
MAX_ROWS = 40
MAX_N = 6


def clean(rows, known: set[str], total_max: int | None = None) -> tuple[list[dict], list[str]]:
    """The student's edited outline -> rows [{topic, purpose, n}] in their order, plus what was dropped and why.
    Only the module's own topics are allowed; the same topic+purpose twice is merged; n is 1..MAX_N (0 drops the row)."""
    out, errs, at = [], [], {}
    for i, r in enumerate(rows if isinstance(rows, list) else []):
        if not isinstance(r, dict):
            errs.append(f"row {i + 1}: not a row")
            continue
        topic = re.sub(r"\s+", " ", str(r.get("topic", ""))).strip()
        if topic not in known:
            errs.append(f"row {i + 1}: '{topic[:60]}' isn't a topic of this module")
            continue
        purpose = str(r.get("purpose", "")).strip().lower()
        if purpose not in PURPOSES:
            purpose = "fix"
        try:
            n = int(r.get("n", 1))
        except (TypeError, ValueError):
            n = 1
        if n <= 0:
            continue
        n = min(n, MAX_N)
        k = (topic, purpose)
        if k in at:
            out[at[k]]["n"] = min(MAX_N, out[at[k]]["n"] + n)
            continue
        if len(out) >= MAX_ROWS:
            errs.append(f"more than {MAX_ROWS} rows: the rest were left out")
            break
        at[k] = len(out)
        out.append({"topic": topic, "purpose": purpose, "n": n})
    if total_max:
        if sum(r["n"] for r in out) > total_max:
            errs.append(f"more than {total_max} questions: trimmed from the end")
        left = total_max
        for r in out:
            r["n"] = min(r["n"], left)
            left -= r["n"]
        out = [r for r in out if r["n"] > 0]
    return out, errs


def from_slots(slots: list[dict]) -> list[dict]:
    """Mock design slots -> outline rows (one per topic+purpose, in slot order)."""
    rows, at = [], {}
    for s in slots:
        k = (s["topic"], s["purpose"])
        if k in at:
            rows[at[k]]["n"] += 1
            continue
        at[k] = len(rows)
        rows.append({"topic": s["topic"], "purpose": s["purpose"], "n": 1, "why": WHY.get(s["purpose"], ""),
                     "misconception": s.get("misconception", ""), "strand": s.get("strand", "")})
    return rows


def as_prompt(rows: list[dict]) -> str:
    """The approved outline, for a Claude job's prompt (papers, problem sets)."""
    lines = [f"{i}. {r['topic']}: {r['n']} question{'s' if r['n'] != 1 else ''}, purpose {r['purpose']} ({WHY[r['purpose']]})"
             for i, r in enumerate(rows, 1)]
    return ("\n\nThe student reviewed and approved this outline. Follow it: these topics, in this order, with these question "
            "counts; pitch each by its purpose (fix = aim at their weakness or open mistake; probe = a fair first test; "
            "maintain = a standard retrieval question; sharpen = a harder, edge-case question). Don't add other topics.\n"
            + "\n".join(lines) + "\n")


def _model(vault: Path) -> dict:
    from learner import cli
    return cli.write(vault)


def known_topics(vault: Path, module: str) -> set[str]:
    """The module's topic names, from the saved learner model (rebuilt only if it isn't there)."""
    import json
    f = vault / "Progress" / "learner" / "model.json"
    try:
        model = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        model = _model(vault)
    return set(topics_of(model, module))


def topics_of(model: dict, module: str) -> dict[str, dict]:
    return {n: t for n, t in model.get("topics", {}).items() if t.get("module") == module}


def propose(vault: Path, module: str, kind: str, topic: str = "", model: dict | None = None, mistakes: list | None = None,
            today: dt.date | None = None) -> dict:
    """The plan the hub would build, as editable rows. Costs nothing (no AI call)."""
    import mock_design
    import mistakes as mistake_log
    from learner import bank
    if kind not in KINDS:
        raise ValueError(f"no outline for {kind}")
    today = today or dt.date.today()
    model = model if model is not None else _model(vault)
    ms = mistakes if mistakes is not None else mistake_log.load(vault)
    mine = topics_of(model, module)
    if not mine:
        raise ValueError("No topics for that module in the learner model yet.")
    opens = mock_design._open_mistakes(ms, module)
    total_max = None
    if kind == "mock":
        bp = mock_design.blueprint(vault, module)
        d = mock_design.design(model, ms, bank.alive_labels(vault), module, bp, today)
        rows, total_max = from_slots(d["slots"]), bp["questions"]
    elif kind == "paper_full":
        rows = [{"topic": n, "purpose": (p := mock_design.classify(t, opens.get(n, []), today)), "n": 1, "why": WHY[p]}
                for n, t in sorted(mine.items(), key=lambda kv: (kv[1].get("lecture") or "", kv[0]))]
    else:
        only = {topic} if kind == "paper_topic" and topic in mine else None
        k = {"paper_targeted": 10, "paper_quick": 5, "paper_topic": 4, "problem": 1}[kind]
        bp = {"strands": [{"name": "all", "questions": k, "lectures": ".*"}]}
        d = mock_design.design(model, ms, bank.alive_labels(vault), module, bp, today, only=only)
        rows = from_slots(d["slots"])
        if kind == "paper_targeted":   # targeted = weak and due first: no sharpen rows unless nothing else
            rows = [r for r in rows if r["purpose"] != "sharpen"] or rows
        total_max = {"paper_quick": 5, "problem": 3}.get(kind)
    return {"module": module, "kind": kind, "rows": rows, "topics": sorted(mine), "total_max": total_max,
            "purposes": [{"id": p, "why": WHY[p]} for p in PURPOSES]}
