"""The only place Flow writes records. Every graded answer is logged by the server here, never by Claude.

  results.jsonl  via results.add (MCQs via bank.mark, which also diagnoses the trap and updates the note's number)
  mistakes.json  via mistakes.add on a wrong or partly-right answer; mistakes.result when it re-asks one

How a Flow answer counts as evidence (learner/events.kind_of reads `source`):
  mode      source        kind    recall      check
  learn     flow-learn    tutor   prompted    check       (straight after a teach card: help was just given)
  testout   flow-testout  drill   unprompted  placement   (asked cold: can open path.py's gate)
  boss      flow-boss     drill   unprompted  final
  review    flow-review   drill   unprompted  retest      (phase 3)
  cram      flow-cram     drill   unprompted  check       (phase 3)
  any answer given after opening Ask on that card: source + "-ask" -> tutor, recall prompted.
"""
from __future__ import annotations

import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import mistakes  # noqa: E402
import results  # noqa: E402
from learner import bank  # noqa: E402

# Flow answer type -> results.TYPES (no new types needed)
TYPE_MAP = {"mcq": "mcq", "predict": "short", "written": "explain", "cloze": "short", "maths": "calculation",
            "whiteboard": "calculation", "code": "code", "sql": "code", "terminal": "code", "parsons": "code",
            "trace": "trace", "truthtable": "calculation", "boolean": "calculation", "choice": "mcq",
            "faded": "calculation"}
MODES = {"learn": ("prompted", "check"), "testout": ("unprompted", "placement"), "boss": ("unprompted", "final"),
         "review": ("unprompted", "retest"), "cram": ("unprompted", "check"), "read": ("prompted", "check"),
         "worksheet": ("unprompted", "check")}   # a worksheet question, self-marked: source flow-worksheet


def how(mode: str, asked: bool) -> tuple[str, str, str]:
    """(source, recall, check) for a Flow answer."""
    recall, check = MODES[mode]
    source = f"flow-{mode}" + ("-ask" if asked else "")
    return source, ("prompted" if asked else recall), check


def mcq(vault: Path, module: str, qid: str, choice: str, mode: str, asked: bool = False, confidence: str = "",
        seconds: float | None = None, retest_of: str = "", add_mistake: bool = True, retest_session: bool = False) -> dict:
    source, recall, check = how(mode, asked)
    r = bank.mark(vault, module, qid, choice, confidence, seconds, source, recall=recall, check=check,
                  mistake_source=f"Flow ({mode})", add_mistake=add_mistake)
    if retest_of:
        _retest(vault, retest_of, r["correct"], confidence, qid, retest_session or asked, module)
    return r


def written(vault: Path, module: str, card: dict, answer: str, g: dict, mode: str, asked: bool = False,
            confidence: str = "", seconds: float | None = None, retest_of: str = "", log_row: bool = True,
            add_mistake: bool = True, retest_session: bool = False, self_marked: bool = False) -> dict:
    """Log a graded written answer (g from grade.grade_written). Returns {row, mistake}.
    log_row=False: the answer's evidence goes in another log (a Flow idea review), so no results.jsonl row."""
    source, recall, check = how(mode, asked)
    if isinstance(answer, dict):      # a whiteboard drawing
        answer = f"(whiteboard drawing: {answer.get('drawing', '')})"
    elif not isinstance(answer, str):   # typed answers: blanks, lines, rows
        answer = " | ".join(map(str, answer or []))
    row = None if not log_row else results.add(vault, f"Flow: {card['prompt'][:90]}", [card["topic"]], TYPE_MAP[card["type"]], g["score"], g["of"],
                      module=module, source=source, confidence=confidence if confidence in results.CONFIDENCE else "",
                      seconds=seconds, recall=recall, check=check, self_marked=self_marked)
    m = None
    if g["score"] < g["of"] and add_mistake:
        if not card.get("expected"):   # cloze / order cards keep their key elsewhere: write it out for the log
            from . import answers as _ans
            card["expected"] = _ans.expected_text(card)
        m = mistakes.add(vault, card["topic"], card.get("prompt") or "Fill in the gap.", answer or "(no answer)", card["expected"],
                         "incomplete" if g["score"] > 0 else ("recall" if not (answer or "").strip() else "concept"),
                         why=g.get("missing", ""), source=f"Flow ({mode})", module=module, confidence=confidence,
                         misconception=g.get("misconception", ""))
    if retest_of:
        _retest(vault, retest_of, g["score"] == g["of"], confidence, card.get("key") or card.get("prompt", "")[:80],
                retest_session or asked, module)
    return {"row": row, "mistake": m}


def _retest(vault: Path, mid: str, correct: bool, confidence: str = "", qkey: str = "", session: bool = False,
            module: str = ""):
    """A retest of a mistake. `session`: re-asked in the sitting it was explained, or with Ask open (it helps, but
    doesn't count towards closing it)."""
    exam = None
    try:
        from . import planner
        e = planner.exam_dt(vault, module) if module else None
        exam = e.date() if e else None
    except Exception:
        pass
    try:
        mistakes.result(vault, mid, correct, "Flow re-ask", confidence=confidence, qkey=qkey, session=session, exam=exam)
    except StopIteration:   # the mistake was removed meanwhile
        pass
