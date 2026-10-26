"""Coursework guard: the hub never helps with assessed work (CLAUDE.md rule; e.g. CA "Encrypt" is AI Category 1).

Each module's `_Overview.md` lists its assessed work under `assessed:` (name, weight, due, triggers, globs, practice).
Before a tutor message, hint, code review or new problem goes to Claude, the hub calls `check()`. A match means the
request is declined without calling Claude, with links to practise the underlying concepts instead.

Matching is deliberately specific so ordinary study isn't blocked: a trigger phrase (the assignment's name with
"assignment/coursework", or a file/module name only that assignment uses), or a file path matching its globs.
"""
from __future__ import annotations

import re
from datetime import date
from fnmatch import fnmatch
from urllib.parse import quote


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.lower().replace("\\", "/"))


def check(text: str = "", paths: list[str] = (), entries: list[dict] = ()) -> dict | None:
    """The assessed entry this request touches, or None. `entries` carry a `module` key."""
    t = _norm(text)
    today = date.today().isoformat()
    for e in entries:
        if e.get("until") and str(e["until"]) < today:   # e.g. a formative: fine to discuss once its deadline has passed
            continue
        for trig in e.get("triggers") or []:
            if _norm(trig) in t:
                return {**e, "matched": trig}
        for p in paths:
            p = p.replace("\\", "/")
            for g in e.get("globs") or []:
                if fnmatch(p, g) or fnmatch("/" + p, g):
                    return {**e, "matched": p}
    return None


def decline(hit: dict) -> str:
    """The reply shown instead of calling Claude."""
    mod = hit.get("module", "")
    due = hit.get("due")
    links = ", ".join(f"[{c}](#/topic?path={quote(f'Modules/{mod}/Concepts/{c}.md')})" for c in hit.get("practice") or [])
    if hit.get("kind") == "formative":
        return (f"**This looks like the real \"{hit['name']}\"** for {mod}. It isn't credit-bearing, but it's your honest "
                f"read on where you stand, so do it on your own (open book: your notes and the lecture material are fine). "
                f"I won't answer its questions before the deadline{' (' + str(hit['until']) + ')' if hit.get('until') else ''}; "
                f"afterwards, bring your marked answer sheet and we'll go through every question you lost.\n\n"
                f"To prepare now, practise the same topics with fresh questions: {links or 'use Mock exam or a topic paper'}.\n\n"
                f"<small>Matched: `{hit['matched']}`.</small>")
    return (f"**This looks like it's about \"{hit['name']}\"**, assessed coursework for {mod}"
            f" ({hit.get('weight', '')}{', due ' + str(due) if due and due != 'unconfirmed' else ''})"
            f"{'; AI use: ' + hit['ai'] if hit.get('ai') else ''}. I can't help with assessed work: it has to be all yours.\n\n"
            f"What I *can* do is help you get really good at the ideas underneath it, using practice that isn't the coursework:"
            f" {links or 'pick the topic in Topics and press Teach me'}. Ask me to teach or quiz you on any of those, "
            f"or set a practice problem on them.\n\nFor help with the coursework itself, use the unit forum, the labs/drop-ins "
            f"or the staff running it (the coursework sheet lists them).\n\n"
            f"<small>Matched: `{hit['matched']}`. If this isn't about the coursework, rephrase without that term.</small>")
