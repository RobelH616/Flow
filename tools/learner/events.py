"""Every piece of evidence about the student, read from the records the hub already keeps, as one stream.

Sources (all append-only or hub-managed; this module only reads them):
    Progress/results.jsonl             one row per marked question part
    Progress/flashcards/reviews.jsonl  one row per flashcard review
    Progress/mistakes.json             a mistake diagnosed as coming from a prerequisite counts against that prerequisite

How much one item says about a topic (its weight) depends on how it was earned: an unseen question under exam
conditions says the most, a second attempt at the same question the least.
"""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass
from pathlib import Path

# kind -> how much one mark-bearing item counts (1 = one unseen exam question)
WEIGHTS = {
    "exam": 1.0,     # mock or paper, first attempt
    "drill": 0.8,    # question bank, diagnostic, daily session, algorithm traces: unseen but not exam conditions
    "tutor": 0.5,    # asked in a tutor chat (help was at hand)
    "retry": 0.3,    # the same question again
    "card": 0.2,     # one flashcard: recall of a single fact
    "root": 0.5,     # a mistake elsewhere that was traced back to this topic
    "scaffold": 0.0, # a scaffolded step (Parsons): kept on record, but mastery counts only from-scratch code and traces
}
CARD_SCORE = {"again": 0.0, "hard": 0.6, "good": 1.0, "easy": 1.0}


@dataclass(frozen=True)
class Evidence:
    topic: str
    when: dt.datetime
    score: float      # 0..1 share of the marks
    weight: float
    kind: str
    source: str       # where it came from, for the explanation shown to the student
    module: str = ""
    recall: str = ""  # "unprompted" (asked cold) | "prompted" (straight after being told or hinted) | "" (not recorded)
    check: str = ""   # what kind of check it was: placement | check | retest | edge | teach | final | ""

    @property
    def day(self) -> dt.date:
        return self.when.date()


def kind_of(source: str, attempt: int = 1) -> str:
    """results.jsonl's `source` is free text ('mock', 'paper', 'tutor chat 2026-10-29', '[[some note]]', ...)."""
    s = (source or "").strip().lower()
    if attempt > 1:
        return "retry"
    if s in ("mock", "paper"):
        return "exam"
    if s.startswith("flow-parsons"):
        return "scaffold"
    if s.startswith("flow-"):   # Flow: help just given (a check right after a teach card, or after opening Ask)
        return "tutor" if s in ("flow-learn", "flow-read", "flow-practice-why") or s.endswith(("-ask", "-seen")) else "drill"   # is tutor evidence; asked cold, drill (-seen: an item met before)
    if s.startswith(("drill", "bank", "diagnostic", "session", "algo", "trace")):
        return "drill"
    return "tutor"


def _when(text: str) -> dt.datetime | None:
    text = (text or "").strip()
    for cut, fmt in ((16, "%Y-%m-%d %H:%M"), (10, "%Y-%m-%d")):
        try:
            return dt.datetime.strptime(text[:cut], fmt)
        except ValueError:
            pass
    try:
        return dt.datetime.fromisoformat(text).astimezone().replace(tzinfo=None)
    except ValueError:
        return None


def _jsonl(f: Path) -> list[dict]:
    if not f.exists():
        return []
    out = []
    for line in f.read_text(encoding="utf-8").splitlines():
        try:
            if line.strip():
                r = json.loads(line)
                if r.get("amended") not in ("reset-fallback", "untaught"):   # a voided mark is no evidence
                    out.append(r)
        except ValueError:
            pass     # a half-written line must never break the model
    return out


def from_results(vault: Path) -> list[Evidence]:
    out = []
    for r in _jsonl(vault / "Progress" / "results.jsonl"):
        when, of, topics = _when(r.get("date", "")), r.get("of") or 0, r.get("concepts") or []
        if not when or of <= 0 or not topics:
            continue
        kind = kind_of(r.get("source", ""), r.get("attempt", 1) or 1)
        # a question worth more marks says more; one that spans several topics says less about each
        w = WEIGHTS[kind] * min(2.0, of ** 0.5) / len(topics) ** 0.5
        label = Path(r["paper"]).stem if r.get("paper") else (r.get("source") or "question")
        for t in topics:
            out.append(Evidence(t, when, max(0.0, min(1.0, r.get("marks", 0) / of)), w, kind,
                                f"{label} {r.get('q', '')}".strip(), r.get("module", ""),
                                r.get("recall", "") or "", r.get("check", "") or ""))
    return out


def from_cards(vault: Path) -> list[Evidence]:
    rows = _jsonl(vault / "Progress" / "flashcards" / "reviews.jsonl")
    undone = {r.get("review_id") for r in rows if r.get("type") == "undo"}
    out = []
    for r in rows:
        path = (r.get("after") or {}).get("path", "")
        when = _when(r.get("ts") or r.get("date") or "")
        if r.get("type") != "review" or not path or not when or r.get("grade") not in CARD_SCORE or r.get("review_id") in undone:
            continue
        parts = Path(path).parts
        out.append(Evidence(Path(path).stem, when, CARD_SCORE[r["grade"]], WEIGHTS["card"], "card", "flashcard",
                            parts[1] if len(parts) > 2 and parts[0] == "Modules" else ""))
    return out


def from_mistakes(vault: Path) -> list[Evidence]:
    f = vault / "Progress" / "mistakes.json"
    if not f.exists():
        return []
    out = []
    for m in json.loads(f.read_text(encoding="utf-8")):
        root, when = m.get("root_concept", ""), _when(m.get("date", ""))
        if root and root != m.get("concept") and when:
            out.append(Evidence(root, when, 0.0, WEIGHTS["root"], "root", f"mistake in {m.get('concept', '?')}", ""))
    return out


def from_flow_ideas(vault: Path) -> list[Evidence]:
    """Flow's idea reviews (Progress/flow/idea_reviews.jsonl) count like flashcards. A review whose answer already
    wrote a results.jsonl row (`logged`) is skipped, so one answer never counts twice."""
    out = []
    for r in _jsonl(vault / "Progress" / "flow" / "idea_reviews.jsonl"):
        when = _when(r.get("ts", ""))
        if not when or r.get("logged") or r.get("grade") not in CARD_SCORE or not r.get("topic"):
            continue
        out.append(Evidence(r["topic"], when, CARD_SCORE[r["grade"]], WEIGHTS["card"], "card", "Flow idea review",
                            r.get("module", "")))
    return out


def load(vault: Path) -> list[Evidence]:
    return sorted(from_results(vault) + from_cards(vault) + from_mistakes(vault) + from_flow_ideas(vault),
                  key=lambda e: e.when)
