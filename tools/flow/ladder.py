"""The programming ladder for a topic with code: ~3 traces / predict-the-output -> 1 Parsons -> 1+ from scratch.

Read from results.jsonl only (nothing new is stored). A rung counts only what the student did unaided:
- trace: right answers to trace / predict-the-output questions (types trace/short from code cards), drill evidence
  (not after Ask, not a repeat) - the learner model's `kind_of` decides;
- parsons: a right Parsons answer (flow-parsons; it is the scaffold rung, so it never counts towards mastery);
- scratch: a right from-scratch program (type code from check-code, a coding problem or a Flow code check),
  never a Parsons.
"""
from __future__ import annotations

import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import results  # noqa: E402
from learner import events  # noqa: E402

RUNGS = [("trace", 3, "Trace it / predict the output", "Practice: trace and output questions on this topic"),
         ("parsons", 1, "Put the lecture code in order (Parsons)", "Practice: a Parsons card on this topic"),
         ("scratch", 1, "Write it from scratch", "Code: a coding problem on this topic (write it yourself)")]


def _rung(r: dict) -> str:
    src = str(r.get("source", ""))
    kind = events.kind_of(src, r.get("attempt", 1))
    if src.startswith("flow-parsons") or str(r.get("paper", "")).startswith("parsons:"):
        return "parsons"
    if kind == "retry" or src.endswith(("-ask", "-seen")):
        return ""          # helped or a repeat: not a rung
    if r.get("type") == "code":
        return "scratch"   # check-code, a coding problem, a Flow code check: written by the student
    unaided = kind in ("drill", "exam") or (kind == "tutor" and r.get("recall") == "unprompted")
    if unaided and (r.get("type") == "trace" or (r.get("type") == "short" and "output" in str(r.get("q", "")).lower())):
        return "trace"
    return ""


def status(vault: Path, module: str, topic: str, rows: list[dict] | None = None) -> dict:
    """{rungs: [{id, need, have, done, label, how}], next: id or "", done: bool}."""
    rows = results.load(vault) if rows is None else rows
    have = {k: 0 for k, *_ in RUNGS}
    for r in rows:
        if topic not in r.get("concepts", []) or (module and r.get("module") and r["module"] != module):
            continue
        if r.get("of") and r.get("marks", 0) >= r["of"]:
            k = _rung(r)
            if k:
                have[k] += 1
    out, nxt = [], ""
    for k, need, label, how in RUNGS:
        done = have[k] >= need
        out.append({"id": k, "need": need, "have": have[k], "done": done, "label": label, "how": how})
        if not done and not nxt:
            nxt = k
    return {"topic": topic, "rungs": out, "next": nxt, "done": not nxt}
