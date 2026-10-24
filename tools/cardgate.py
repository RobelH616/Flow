"""Deterministic quality gates for AI-proposed flashcards (no AI involved in judging).

verdict: "ok" (can be bulk-approved), "warn" (look at it first), "reject" (hidden unless you ask).
"""
from __future__ import annotations

import re

STOP = set("a an the of to in on for is are be by with as at or and what which how why when does do it its this that "
           "from into than then there their your you we i".split())
SECRET = re.compile(r"(api[_-]?key|password|passwd|secret|token)\s*[:=]|sk-[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}|"
                    r"[\w.+-]+@[\w-]+\.[\w.]+", re.I)


def words(s: str) -> list[str]:
    s = re.sub(r"\$[^$]*\$", " math ", s.lower())
    return [w for w in re.findall(r"[a-z0-9']+", s) if w not in STOP]


def similar(a: str, b: str) -> float:
    A, B = set(words(a)), set(words(b))
    return len(A & B) / len(A | B) if A and B else 0.0


def grounded(evidence: str, cited: list[str]) -> bool:
    """Is the card's evidence quote really in the lecture text that was read (indexed pages or NotebookLM citations)?"""
    ev = set(words(evidence))
    if len(ev) < 3:
        return False
    return any(len(ev & set(words(c))) / len(ev) >= 0.6 for c in cited)


def check(card: dict, existing: list[str], cited: list[str]) -> dict:
    q, a, ev = card.get("q", "").strip(), card.get("a", "").strip(), card.get("evidence", "").strip()
    reject, warn = [], []
    if not q or not a:
        reject.append("empty question or answer")
    if SECRET.search(q + " " + a):
        reject.append("looks like it contains private data or a secret")
    dup = max((similar(q, e) for e in existing), default=0)
    if dup >= 0.8:
        reject.append("duplicate of an existing card")
    elif dup >= 0.6:
        warn.append("very similar to an existing card")
    if len(words(q)) < 3:
        warn.append("question is vague (too short)")
    if len(q) > 220:
        warn.append("question is long: split it?")
    if len(a) > 260:
        warn.append("answer is long: one fact per card works better")
    if q.count("?") > 1 or re.search(r"\band (why|how|what|when)\b", q, re.I):
        warn.append("asks two things at once")
    aw = set(words(a))
    if aw and len(aw & set(words(q))) / len(aw) >= 0.7:
        warn.append("answer is mostly given away in the question")
    if re.search(r"https?://", q + a):
        warn.append("contains a link")
    if (q + a).count("$") % 2 or (q + a).count("`") % 2:
        warn.append("broken maths/code formatting")
    if re.search(r"\b(etc|and so on|various|things)\b", a, re.I):
        warn.append("answer is vague")
    if not ev:
        warn.append("no evidence quote from the lecture files")
    elif cited and not grounded(ev, cited):
        warn.append("evidence quote doesn't match the lecture pages, so check it against the slides")
    verdict = "reject" if reject else "warn" if warn else "ok"
    return {"verdict": verdict, "reasons": reject + warn}
