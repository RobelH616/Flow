"""The one rule for every question source (quiz, check, review, mixed quiz, topic test, retest, catch-up): a question may
only target an idea whose `taught` stamp is set. A source that can't fill its quota from taught ideas asks fewer.

  is_taught(rec)                   the idea's study record has `taught`
  finished_topics(vault, st, m)    topics whose every examinable idea is taught and checked (cross-topic mixing draws
                                   from these only, and only between topics or in Review, never mid-topic)
  bank_items(vault, st, m, items, topics)   bank questions that match a TAUGHT idea of one of `topics` (bank questions are
                                   tagged by topic, so a question about a later idea of the same topic never gets in)
"""
from __future__ import annotations

from pathlib import Path


def is_taught(rec: dict | None) -> bool:
    return bool((rec or {}).get("taught"))


def finished_topics(vault: Path, st: dict, m: str) -> set[str]:
    from . import study, triage
    out = set()
    for e in triage.entries(vault, m):
        if e["ideas"] and study.can_complete(e, st):
            out.add(e["topic"])
    return out


def taught_ideas(vault: Path, st: dict, m: str, topics: set[str]) -> list[tuple[dict, dict]]:
    from . import triage
    ideas = st.get("ideas", {})
    return [(e, i) for e in triage.entries(vault, m) if e["topic"] in topics
            for i in e["ideas"] + e.get("deferred_ideas", []) if is_taught(ideas.get(i["id"]))]


def bank_items(vault: Path, st: dict, m: str, items: list[dict], topics: set[str]) -> list[dict]:
    from . import cards, triage
    names = {e["topic"] for e in triage.entries(vault, m)}
    out, seen = [], set()
    for e, idea in taught_ideas(vault, st, m, topics):
        for it in cards.bank_for(items, e["topic"], idea):
            if it["id"] in seen or any(c in names and c not in topics for c in it.get("concepts", [])):
                continue   # also never an item that touches a topic that isn't finished
            seen.add(it["id"])
            out.append(it)
    return out
