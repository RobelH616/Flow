"""Fast grading for written answers: a direct, tool-less Claude call with a JSON schema (the pattern of
hub.check_spoken), never the slow full tutor job.

Two votes run in parallel on the quick model; if they disagree a third vote on the stronger model decides.
The standard is the card's expected answer, which was checked word-for-word against a lecture page (or is the
student's own note text) when the card was made. Empty / "don't know" answers are 0 at once, with no call.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

from . import spend, usage_guard

CLAUDE = shutil.which("claude") or "claude"
QUICK = os.environ.get("FLOW_GRADE_MODEL", "haiku")
DECIDER = os.environ.get("FLOW_DECIDE_MODEL", "sonnet")

SCHEMA = {"type": "object", "required": ["score", "abstain", "evidence", "missing", "misconception", "feedback"],
          "properties": {
              "score": {"type": "integer", "enum": [0, 1, 2]},
              "abstain": {"type": "boolean"},
              "evidence": {"type": "string"},
              "missing": {"type": "string"},
              "misconception": {"type": "string"},
              "feedback": {"type": "string"}}}

SYSTEM = (
    "You mark ONE short written answer from a university student against the expected answer, which comes from "
    "their lecture notes and is the standard. Mark the MEANING, not the wording: an answer in the student's own words "
    "that says the same thing is right (e.g. 'unambiguous, the answer doesn't change with context or who asks' = "
    "'well defined, definitely true or false, no grey areas'); never require the lecture's exact words, its "
    "examples, or every illustration. Rubric: 2 = the key idea is there in any wording and nothing said is false; "
    "1 = the core idea is right but a key point is missing or vague (name that point in missing); 0 = the key idea "
    "is missing or wrong, or something actually false is said (a paraphrase or a looser wording is not false). "
    "evidence: quote the exact words from the student's answer that earned or lost the marks. missing: the key "
    "points left out or got wrong, in a few words. misconception: if they said something false, a short kebab-case "
    "slug naming the wrong idea (e.g. 'caret-always-anchors'), else ''. feedback: one or two short sentences to "
    "the student, specific, no praise padding, no follow-up question. abstain: true only if you cannot tell "
    "whether the answer is right (then score your best guess).")

BLANK = re.compile(r"^\s*(|\?+|idk|i don'?t know|dunno|no idea|not sure|pass|skip|-+)\s*\.?\s*$", re.I)


def claude_json(system: str, prompt: str, schema: dict, model: str, timeout: int = 120, effort: str = "") -> dict:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        raise RuntimeError("not run in tests")
    if usage_guard.VAULT:   # the one gate in front of every Claude call (marking is always a card you are on)
        ok, why = usage_guard.allow(usage_guard.VAULT, "fg", 0)
        if not ok:
            raise RuntimeError(why)
    elif spend.capped():
        raise RuntimeError("Daily AI budget reached")
    cmd = [CLAUDE, "-p", "--model", model] + (["--effort", effort] if effort else []) + ["--output-format", "json", "--json-schema", json.dumps(schema),
           "--system-prompt", system, "--tools", "", "--strict-mcp-config", "--disable-slash-commands",
           "--no-session-persistence"]
    r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout, cwd=tempfile.gettempdir())   # outside the vault: no CLAUDE.md, no skills
    out = json.loads(r.stdout)
    spend.add(out.get("total_cost_usd"), "mark")
    if usage_guard.VAULT:
        usage_guard.record(usage_guard.VAULT, "mark", model or "", out.get("total_cost_usd"), "fg")
    if out.get("is_error"):
        raise RuntimeError((out.get("result") or "Claude error")[:300])
    data = out.get("structured_output")
    if data is None:
        data = json.loads(re.search(r"\{.*\}", out.get("result", ""), re.S).group(0))
    return data


DRAW_SYSTEM = SYSTEM + (
    " The answer is a PICTURE of the student's working (a whiteboard drawing or handwriting): first use the Read "
    "tool on the image file named in the message, then mark what it shows. Mark the final answer AND the working: "
    "a right answer reached by a wrong method is 1. If you cannot read it, abstain.")


def grade_drawing(card: dict, png: str, model: str | None = None) -> dict:
    """Mark a whiteboard answer: one call that may only Read files in the drawing's own folder."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        raise RuntimeError("not run in tests")
    if usage_guard.VAULT:   # the one gate in front of every Claude call (marking is always a card you are on)
        ok, why = usage_guard.allow(usage_guard.VAULT, "fg", 0)
        if not ok:
            raise RuntimeError(why)
    elif spend.capped():
        raise RuntimeError("Daily AI budget reached")
    folder = os.path.dirname(png)
    cmd = [CLAUDE, "-p", "--model", model or DECIDER, "--output-format", "json", "--json-schema", json.dumps(SCHEMA),
           "--system-prompt", DRAW_SYSTEM, "--tools", "Read", "--allowedTools", "Read", "--strict-mcp-config",
           "--disable-slash-commands", "--no-session-persistence"]
    prompt = _prompt(card, f"(a drawing: read the image file {os.path.basename(png)} in the current folder)")
    r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=180, cwd=folder)
    out = json.loads(r.stdout)
    spend.add(out.get("total_cost_usd"), "mark")
    if usage_guard.VAULT:
        usage_guard.record(usage_guard.VAULT, "mark", model or "", out.get("total_cost_usd"), "fg")
    if out.get("is_error"):
        raise RuntimeError((out.get("result") or "Claude error")[:300])
    best = out.get("structured_output") or json.loads(re.search(r"\{.*\}", out.get("result", ""), re.S).group(0))
    return {"score": int(best["score"]), "of": 2, "evidence": best.get("evidence", ""), "missing": best.get("missing", ""),
            "misconception": best.get("misconception", ""), "feedback": best.get("feedback", ""),
            "abstain": bool(best.get("abstain")), "votes": 1}


WS_SCHEMA = {"type": "object", "required": ["read", "parts", "overall", "first_error", "fix", "abstain"], "properties": {
    "read": {"type": "string"},
    "parts": {"type": "array", "items": {"type": "object", "required": ["part", "verdict", "note"], "properties": {
        "part": {"type": "string"}, "verdict": {"type": "string", "enum": ["right", "partly", "wrong", "missing"]},
        "note": {"type": "string"}}}},
    "overall": {"type": "string", "enum": ["right", "partial", "wrong"]},
    "first_error": {"type": "string"}, "fix": {"type": "string"}, "abstain": {"type": "boolean"}}}
WS_SYSTEM = ("You mark a university maths / programming worksheet answer written by hand on a whiteboard. Use the Read tool on "
             "board.png (the student's working), and on solution.png / question.png when they are named. First transcribe what "
             "the board says into `read` (plain text, maths as LaTeX between $...$; write [unclear] where you cannot read it). "
             "Then mark each part of the question against the official solution: a right final answer reached by a wrong method "
             "is 'partly'; a different but valid method is right; a part with nothing on the board is 'missing'. `first_error`: "
             "the first wrong step, quoted from the board, and why it is wrong (empty if none). `fix`: one or two sentences on "
             "what to do instead. Use the lecture's notation. If the board is blank or unreadable, abstain. Be brief.")


def grade_ws_board(question: str, solution: str, folder: str, files: list[str], model: str | None = None) -> dict:
    """Mark a worksheet whiteboard against the official solution: one call that may only Read the files in `folder`."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        raise RuntimeError("not run in tests")
    if usage_guard.VAULT:   # the one gate in front of every Claude call
        ok, why = usage_guard.allow(usage_guard.VAULT, "fg", 0)
        if not ok:
            raise RuntimeError(why)
    elif spend.capped():
        raise RuntimeError("Daily AI budget reached")
    cmd = [CLAUDE, "-p", "--model", model or DECIDER, "--output-format", "json", "--json-schema", json.dumps(WS_SCHEMA),
           "--system-prompt", WS_SYSTEM, "--tools", "Read", "--allowedTools", "Read", "--strict-mcp-config",
           "--disable-slash-commands", "--no-session-persistence"]
    prompt = (f"Question (text from the worksheet PDF):\n{question[:3000]}\n\nOfficial solution (text):\n{solution[:3000] or '(see solution.png)'}\n\n"
              f"Files in the current folder: {', '.join(files)}. The student's working is board.png.")
    r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=180, cwd=folder)
    out = json.loads(r.stdout)
    spend.add(out.get("total_cost_usd"), "mark")
    if usage_guard.VAULT:
        usage_guard.record(usage_guard.VAULT, "mark", model or "", out.get("total_cost_usd"), "fg")
    if out.get("is_error"):
        raise RuntimeError((out.get("result") or "Claude error")[:300])
    return out.get("structured_output") or json.loads(re.search(r"\{.*\}", out.get("result", ""), re.S).group(0))


def _prompt(card: dict, answer: str) -> str:
    pts = "\n".join(f"- {p}" for p in card.get("key_points") or [])
    return (f"Question: {card['prompt']}\n\nExpected answer (from the lecture notes): {card['expected']}\n"
            + (f"Key points:\n{pts}\n" if pts else "") + f"\nStudent's answer: {answer}")


def grade_fast(card: dict, answer: str, caller=None) -> dict:
    """Study: one quick vote (Haiku, effort low) shown at once; a second opinion (Sonnet) only when the first is
    borderline (partial credit or abstained), and the stricter of the two is kept if they disagree."""
    if BLANK.match(answer or ""):
        return grade_written(card, answer, caller)
    call = caller or (lambda s, p, sc, m: claude_json(s, p, sc, m, 60, "low"))
    prompt = _prompt(card, answer)
    first = call(SYSTEM, prompt, SCHEMA, QUICK)
    votes = [first]
    best = first
    if int(first["score"]) == 1 or first.get("abstain"):
        try:
            second = call(SYSTEM, prompt, SCHEMA, DECIDER)
            votes.append(second)
            if not second.get("abstain"):
                best = second if first.get("abstain") else min((first, second), key=lambda v: int(v["score"]))
        except Exception:
            pass
    return {"score": int(best["score"]), "of": 2, "evidence": best.get("evidence", ""), "missing": best.get("missing", ""),
            "misconception": best.get("misconception", ""), "feedback": best.get("feedback", ""),
            "abstain": bool(best.get("abstain")), "votes": len(votes), "second": len(votes) > 1}


def grade_written(card: dict, answer: str, caller=None) -> dict:
    """{score 0-2, of 2, evidence, missing, misconception, feedback, abstain, votes}"""
    if BLANK.match(answer or ""):
        return {"score": 0, "of": 2, "evidence": "", "missing": card["expected"], "misconception": "",
                "feedback": "No answer given: here is what it should say.", "abstain": False, "votes": 0}
    call = caller or claude_json
    prompt = _prompt(card, answer)
    with ThreadPoolExecutor(2) as ex:
        futs = [ex.submit(call, SYSTEM, prompt, SCHEMA, QUICK) for _ in range(2)]
        votes = []
        for f in futs:
            try:
                votes.append(f.result())
            except Exception:   # one vote failing still leaves the other
                pass
    if len(votes) == 2 and votes[0]["score"] == votes[1]["score"] and not any(v.get("abstain") for v in votes):
        best = votes[0]
    else:
        try:
            best = call(SYSTEM, prompt, SCHEMA, DECIDER)
            votes.append(best)
        except Exception:
            if not votes:
                raise
            best = min(votes, key=lambda v: v["score"])   # can't decide: the stricter mark
    return {"score": int(best["score"]), "of": 2, "evidence": best.get("evidence", ""), "missing": best.get("missing", ""),
            "misconception": best.get("misconception", ""), "feedback": best.get("feedback", ""),
            "abstain": bool(best.get("abstain")), "votes": len(votes)}
