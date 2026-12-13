"""Mistakes as patterns: the same slip across different topics, and named misconceptions that come back.

Two labels sit on each record in Progress/mistakes.json, beside its category:

    pattern        HOW it went wrong, from the fixed list below (off-by-one, sign-error, ...). The same pattern in
                   two topics is one weakness, not two.
    misconception  WHAT wrong idea was behind it: a short slug the marker chooses ("carry-out-means-overflow"),
                   reused whenever the same idea shows up again, in any topic.

The marker (Claude) is asked for both. Older records, and any added without a pattern, are tagged from their
wording by `guess`, which is deliberately conservative: no match means no pattern, never a wrong one.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

# id -> (what it is, wording that gives it away)
PATTERNS: dict[str, tuple[str, str]] = {
    "off-by-one": ("counts or indexes one too many or too few",
                   r"off[- ]by[- ]one|fence ?post|one too (many|few)|(start|end|index)\w* (at|from) (0|1|zero|one)|inclusive|exclusive|n ?[-+] ?1\b"),
    "sign-error": ("drops or flips a sign", r"\bsign\b|negative instead|positive instead|flipped the sign|dropped the minus|minus sign"),
    "notation": ("right idea, written in the wrong notation", r"bracket|brace|angle|delimiter|notation|symbol|wrote .* without|subscript"),
    "order-direction": ("gets an order or direction backwards", r"revers|backwards|wrong (order|way round|direction)|swapped|msb|lsb|least significant|most significant|left[- ]to[- ]right|right[- ]to[- ]left|endian"),
    "edge-case": ("misses an edge case", r"edge case|empty (list|set|string|input)|base case|boundary|zero case|null|corner case"),
    "misread": ("answers a different question from the one asked", r"misread|different question|asked for|didn.t read|not what was asked"),
    "incomplete": ("stops before all the marks are earned", r"incomplete|missing point|didn.t (state|say|mention|justify)|left out|omitted|only gave|partial"),
    "confused-terms": ("mixes up two similar terms or ideas", r"confus|mixed up|mistook|conflat|thought .* (was|is|meant) the same"),
    "negation-scope": ("gets a negation or quantifier's scope wrong", r"negat|quantifier|scope|de morgan|for all|there exists|∀|∃"),
    "wrong-base": ("works in the wrong number base or unit", r"\bbase\b|hex|binary instead|decimal instead|octal|\bunits?\b"),
    "arithmetic-slip": ("slip in the arithmetic", r"arithmetic|miscalculat|added wrong|slip|careless"),
    "precedence": ("applies operators in the wrong order", r"precedence|operator order|binds tighter|associativ"),
    "memory-safety": ("code: misuses memory or pointers", r"pointer|dangling|malloc|free|leak|out of bounds|buffer|null deref"),
    "type-mismatch": ("code: wrong or mismatched types", r"type (error|mismatch)|wrong type|signature|cast"),
    "time-pressure": ("ran out of time", r"ran out of time|time pressure|rushed"),
    "recall-gap": ("couldn't recall a fact or definition", r"forgot|couldn.t recall|didn.t recall|misremember|didn.t know"),
}
CATEGORY_DEFAULT = {"misread": "misread", "time": "time-pressure", "code-edge": "edge-case", "code-memory": "memory-safety",
                    "calculation": "arithmetic-slip", "notation": "notation", "incomplete": "incomplete", "recall": "recall-gap"}


def slug(text: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", (text or "").lower())).strip("-")[:60]


def guess(m: dict) -> str:
    """A pattern for a record that doesn't name one: from its wording, else from its category, else none."""
    words = " ".join(str(m.get(k, "")) for k in ("why", "summary")).lower()
    for pid, (_, rx) in PATTERNS.items():
        if pid != "recall-gap" and re.search(rx, words):
            return pid
    return CATEGORY_DEFAULT.get(m.get("category", ""), "")


def pattern_of(m: dict) -> str:
    return m.get("pattern") or guess(m)


def _load(vault: Path) -> list[dict]:
    f = vault / "Progress" / "mistakes.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []


def recurring(vault: Path, items: list[dict] | None = None) -> list[dict]:
    """Patterns seen in at least two topics, or three times in one: first-class weaknesses, most frequent first.
    Missed flashcards are left out (forgetting a card is the scheduler's job, not a pattern)."""
    groups: dict[str, list[dict]] = {}
    for m in (_load(vault) if items is None else items):
        p = pattern_of(m)
        if p and m.get("source") != "flashcards" and m.get("class") != "fragile":
            groups.setdefault(p, []).append(m)
    out = []
    for p, ms in groups.items():
        topics = sorted({m["concept"] for m in ms})
        if len(topics) >= 2 or len(ms) >= 3:
            out.append({"id": p, "name": p.replace("-", " "), "what": PATTERNS.get(p, ("",))[0], "count": len(ms),
                        "open": sum(1 for m in ms if m.get("status") != "fixed"), "topics": topics,
                        "modules": sorted({m.get("module", "") for m in ms} - {""}),
                        "last": max(m.get("date", "") for m in ms),
                        "examples": [m.get("summary", "")[:140] for m in sorted(ms, key=lambda m: m.get("date", ""))[-3:]]})
    return sorted(out, key=lambda p: (-p["open"], -p["count"], p["id"]))


def catalogue(vault: Path, items: list[dict] | None = None) -> dict[str, dict]:
    """Every named misconception: what it is, where it has shown up, and whether it is still alive."""
    out: dict[str, dict] = {}
    for m in (_load(vault) if items is None else items):
        s = m.get("misconception", "")
        if not s or m.get("class") == "fragile":
            continue
        c = out.setdefault(s, {"statement": "", "count": 0, "open": 0, "topics": [], "modules": [], "first": m.get("date", ""), "last": ""})
        c["count"] += 1
        c["open"] += m.get("status") != "fixed"
        c["statement"] = m.get("why") or c["statement"]
        c["last"] = max(c["last"], m.get("date", ""))
        for key, val in (("topics", m.get("concept", "")), ("modules", m.get("module", ""))):
            if val and val not in c[key]:
                c[key].append(val)
    return dict(sorted(out.items()))
