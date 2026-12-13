"""The CLAUDE.md mastery rules as code, for marking the hub does itself (multiple-choice mocks).

    score = % of available marks on this concept in this attempt
    untested → mastery = score;  otherwise mastery = round(0.6 × old + 0.4 × score)
    tested += 1, last_tested = today, tag mastery/<band> from the lower of mastery and code (untested ignored)

Edits only those frontmatter lines, so the rest of the note (and its formatting) is untouched.
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path


def band(m: float | None, c: float | None) -> str:
    vals = [v for v in (m, c) if v is not None]
    if not vals:
        return "untested"
    low = min(vals)
    return "weak" if low < 50 else "shaky" if low < 80 else "strong"


def _num(v: str):
    try:
        return float(v) if v.strip() not in ("", "null", "~") else None
    except ValueError:
        return None


def note_path(vault: Path, concept: str) -> Path | None:
    return next(iter(vault.glob(f"Modules/*/Concepts/{concept}.md")), None)


def update(vault: Path, concept: str, score: float, field: str = "mastery", today: dt.date | None = None,
           absolute: bool = False) -> dict | None:
    """Apply one attempt's score (0-100) to a concept note. Returns {old, new, band} or None if there's no note.
    `absolute` writes the score as it is (the learner model's estimate) instead of blending it with the old value."""
    p = note_path(vault, concept)
    if not p:
        return None
    raw = p.read_bytes()
    crlf = b"\r\n" in raw
    text = raw.decode("utf-8").replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return None
    end = text.index("\n---", 4)
    fm, body = text[4:end], text[end:]

    def get(key):
        m = re.search(rf"^{key}:[ \t]*(.*)$", fm, re.M)
        return m.group(1) if m else ""

    def put(key, value):
        nonlocal fm
        if re.search(rf"^{key}:", fm, re.M):
            fm = re.sub(rf"^{key}:[ \t]*.*$", f"{key}: {value}", fm, count=1, flags=re.M)
        else:
            fm += f"\n{key}: {value}"

    old = _num(get(field))
    new = round(score) if old is None or absolute else round(0.6 * old + 0.4 * score)
    put(field, new)
    put("tested", int(_num(get("tested")) or 0) + 1)
    put("last_tested", (today or dt.date.today()).isoformat())
    m, c = (new, _num(get("code"))) if field == "mastery" else (_num(get("mastery")), new)
    b = band(m, c)
    tags = get("tags")
    if tags:
        put("tags", re.sub(r"mastery/\w+", f"mastery/{b}", tags) if "mastery/" in tags else tags.rstrip("]") + f", mastery/{b}]")
    else:   # a block list (Obsidian writes properties that way): "tags:\n  - concept\n  - mastery/weak"
        blk = re.search(r"^tags:[ \t]*\n((?:[ \t]+-[^\n]*(?:\n|$))+)", fm, re.M)
        if blk:
            items = blk.group(1)
            if "mastery/" in items:
                new_items = re.sub(r"mastery/\w+", f"mastery/{b}", items)
            else:
                ind = re.match(r"([ \t]+)-", items).group(1)
                new_items = items.rstrip("\n") + f"\n{ind}- mastery/{b}" + ("\n" if items.endswith("\n") else "")
            fm = fm[:blk.start(1)] + new_items + fm[blk.end(1):]
    out = "---\n" + fm + body
    p.write_bytes((out.replace("\n", "\r\n") if crlf else out).encode("utf-8"))
    return {"concept": concept, "old": old, "new": new, "band": b}
