"""U = undo the last answer, I = "I was right" (§8h.2).

Before Study records an answer, `snapshot` keeps the small state files it can change (study.json, learn.json, the idea
schedule, mistakes.json) and the length of results.jsonl. `undo` puts them back, removes the rows the answer added,
takes out any Gaps line a new mistake wrote, and makes the card answerable again. `override` does the same, then
records the answer as right (a full-marks row, the right-answer path through Study) and logs it to
Progress/flow/overrides.jsonl so grader errors can be audited. Only the last few answers are kept, in memory.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
from pathlib import Path

import mistakes
import results

FILES = ("Progress/flow/study.json", "Progress/flow/learn.json", "Progress/flow/idea_state.json", "Progress/mistakes.json")
KEEP = 5
LAST: dict[str, dict] = {}
_lock = threading.Lock()


def _results(vault: Path) -> Path:
    return vault / "Progress" / "results.jsonl"


def _lines(vault: Path) -> list[str]:
    f = _results(vault)
    return f.read_text(encoding="utf-8").splitlines(keepends=True) if f.exists() else []


def snapshot(vault: Path, card_id: str, p: dict, given, seconds, confidence: str, asked: bool):
    snap = {"files": {}, "results_n": len(_lines(vault)), "mistake_ids": {m["id"] for m in mistakes.load(vault)},
            "p": dict(p), "given": given, "seconds": seconds, "confidence": confidence, "asked": asked,
            "at": dt.datetime.now().isoformat(timespec="seconds")}
    for rel in FILES:
        f = vault / rel
        snap["files"][rel] = f.read_text(encoding="utf-8") if f.exists() else None
    with _lock:
        LAST[card_id] = snap
        while len(LAST) > KEEP:
            LAST.pop(next(iter(LAST)))


def done(vault: Path, card_id: str):
    """Called once the answer is recorded: the rows it added are the ones after results_n."""
    with _lock:
        s = LAST.get(card_id)
    if s is not None:
        s["results_after"] = len(_lines(vault))


def _restore(vault: Path, s: dict):
    new = [m for m in mistakes.load(vault) if m["id"] not in s["mistake_ids"]]
    for m in new:   # a mistake this answer made: its Gaps line goes too
        if m.get("note") and (vault / m["note"]).exists() and m.get("class") != "fragile":
            try:
                mistakes._remove_gap(vault / m["note"], mistakes.gap_line(m))
            except Exception:
                pass
    for rel, text in s["files"].items():
        f = vault / rel
        if text is None:
            f.unlink(missing_ok=True)
        else:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text, encoding="utf-8")
    lines = _lines(vault)
    a, b = s["results_n"], s.get("results_after", len(lines))
    if b > a and len(lines) >= b:
        _results(vault).write_text("".join(lines[:a] + lines[b:]), encoding="utf-8")


def undo(vault: Path, card_id: str) -> dict:
    from . import session
    with _lock:
        s = LAST.pop(card_id, None)
    if not s:
        return {"error": "Nothing to undo (only the last few answers can be undone)."}
    _restore(vault, s)
    session.PENDING[card_id] = {k: v for k, v in s["p"].items() if k not in ("answered", "grading")}
    session.RESULTS.pop(card_id, None)
    return {"ok": True, "card_id": card_id}


def override(vault: Path, card_id: str, correct: bool = True) -> dict:
    """The marker was wrong: put things back, then count it as right."""
    from . import planner, record, review, session, study
    with _lock:
        s = LAST.pop(card_id, None)
    if not s:
        return {"error": "That answer can't be changed any more (only the last few can)."}
    _restore(vault, s)
    p = s["p"]
    role = p.get("role", "check")
    mode = study.MODE_FOR.get(role, "learn")
    source, recall, check = record.how(mode, s["asked"])
    if role not in ("relearn", "review"):
        qtype = "mcq" if p["type"] == "mcq" else record.TYPE_MAP.get(p["type"], "short")
        results.add(vault, p.get("qid") or f"Flow: {p.get('prompt', '')[:90]}", [p["topic"]], qtype, 1, 1, module=p["module"],
                    source=source, confidence=s["confidence"] if s["confidence"] in results.CONFIDENCE else "",
                    seconds=s["seconds"], recall=recall, check=check)
    if p.get("retest_of"):
        record._retest(vault, p["retest_of"], correct, s["confidence"], p.get("qid") or p.get("key", ""),
                       bool(p.get("retest_session")) or s["asked"], p["module"])
    fb = {"correct": correct, "overridden": True}
    if role in ("relearn", "review"):
        fb |= review.after(vault, "*", p, correct, s["seconds"], logged=True)
    p["confidence"] = s["confidence"]
    fb |= study._apply(vault, p, correct, s["seconds"], s["asked"], {"mistake": ""})
    f = vault / "Progress" / "flow" / "overrides.jsonl"
    f.parent.mkdir(parents=True, exist_ok=True)
    with f.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"at": dt.datetime.now().isoformat(timespec="seconds"), "module": p["module"], "topic": p.get("topic"),
                             "type": p["type"], "prompt": (p.get("prompt") or p.get("question") or "")[:300],
                             "given": s["given"] if isinstance(s["given"], str) else str(s["given"])[:300],
                             "expected": p.get("expected", ""), "now": correct}, ensure_ascii=False) + "\n")
    planner._memo.clear() if hasattr(planner, "_memo") else None
    return {"feedback": fb, "next": study.next_card(vault, "")}
