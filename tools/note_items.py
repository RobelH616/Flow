"""The checklist of a topic's concept note, and which items its saved explanations have actually covered.

2026-12-07 (student, from a "Test me" that asked about sort/uniq/wc -l when the explanation had never covered them):
"Explain it" must cover every item in the concept note, and "Test me" must only test what was explained.

Items come from the note itself: each bullet under ## Explanation (nested ones too), each sentence of ## Common mistakes,
and each flashcard question that names a command or term not already on the list. An item's terms are its inline code
(placeholders such as `command`, `file`, `N` dropped) or, with no code, its bold label / main words. An item is
explained once the topic's saved explanations (Saved/Explanations/<Topic>.md) mention every one of its terms, ignoring
the tutor's own "Covered from your note:" and "Check later:" lines.

    python tools/note_items.py "Unix Pipelines and Redirection"          # checklist + not yet explained
    python tools/note_items.py --module "Software Tools"                # every topic with gaps
"""
from __future__ import annotations
import os

import re
import sys
from pathlib import Path

VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
PLACEHOLDERS = {"command", "cmd", "cmd1", "cmd2", "file", "file1", "file2", "n", "string", "dir", "path",
                "name", "args", "arg", "pattern", "user", "host", "...", "<file>", "<command>"}
STOP = {"the", "and", "for", "with", "from", "into", "that", "this", "what", "which", "does", "how", "why", "when",
        "are", "is", "of", "a", "an", "to", "in", "on", "or", "its", "their", "using", "use", "used", "between"}


def _section(text: str, name: str) -> str:
    m = re.search(rf"^## {re.escape(name)}\s*\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    return m.group(1) if m else ""


def _terms(s: str) -> list[str]:
    out = []
    for code in re.findall(r"`([^`]+)`", s):
        toks = [t for t in re.split(r"\s+", code.strip()) if t and t.lower().strip('"\'') not in PLACEHOLDERS]
        if not toks:
            continue
        if re.fullmatch(r"[<>|&2]+", toks[0]) or len(toks) == 1:   # an operator, or a single command
            out.append(toks[0])
        else:
            out.append(toks[0] if re.match(r"[A-Za-z]", toks[0]) else code.strip())
        for t in toks[1:]:
            if re.fullmatch(r"[<>|]{1,3}|<\(|<<<.*", t):
                out.append(t if not t.startswith("<<<") else "<<<")
    out = ["<(" if t.startswith("<(") else "<<<" if t.startswith("<<<") else t for t in out]
    out = [t.replace("...", "").rstrip("\\") if t.startswith("\\(...") else t for t in out]   # `\(...\)` → `\(`
    return list(dict.fromkeys(out))


def _words(s: str) -> list[str]:
    bold = re.findall(r"\*\*([^*]+)\*\*", s)
    src = bold[0] if bold else re.sub(r"`[^`]*`|\$[^$]*\$", " ", s)
    return [w for w in re.findall(r"[A-Za-z][A-Za-z'-]{2,}", src) if w.lower() not in STOP][:4]


MARKER = re.compile(r"<!-- app:start [\w-]+ -->.*?<!-- app:end [\w-]+ -->", re.S)


def items(note: str) -> list[dict]:
    """[{label, terms, words, where}] in the note's order, duplicates (same terms) dropped. App-written marker blocks
    (the Obsidian layer's mistakes and traps) are never note content."""
    note = MARKER.sub("", note)
    out, seen = [], set()

    def add(label: str, where: str):
        label = re.sub(r"\s+", " ", label).strip(" -:")
        if len(label) < 3:
            return
        terms = _terms(label)
        words = [] if terms else _words(label)
        key = frozenset(t.lower() for t in terms) or frozenset(w.lower() for w in words)
        if not key or key in seen:
            return
        seen.add(key)
        out.append({"label": label[:160], "terms": terms, "words": words, "where": where})
    for line in _section(note, "Explanation").splitlines():
        m = re.match(r"\s*[-*]\s+(.*)", line)
        if m:
            body = m.group(1)
            if re.fullmatch(r"\*\*[^*]+\*\*:?\s*", body.strip()):   # a heading bullet ("**Core Text Utilities**:")
                continue
            add(body, "explanation")
    for s in re.split(r"(?<=[.!?])\s+", _section(note, "Common mistakes").strip()):
        if s.strip():
            add(s, "common mistakes")
    for line in _section(note, "Flashcards").splitlines():
        if "::" in line:
            q, a = line.split("::", 1)
            a = a.strip()
            if re.fullmatch(r"[\w .+-]{1,25}\.?", a) and len(a.split()) <= 3:   # a one-word answer is the term ("diff.")
                a = f"`{a.rstrip('.').strip()}`"
            q2 = re.sub(r"'([^']{1,30})'", r"`\1`", q + " " + a)
            if _terms(q2):
                add(q2, "flashcard")
    # a flashcard that only repeats an item already listed adds nothing
    listed = {x.lower() for i in out if i["where"] != "flashcard" for x in i["terms"]}
    out = [i for i in out if i["where"] != "flashcard" or not {x.lower() for x in i["terms"]} <= listed]
    # a term several items share (`stdout`, `sort` in "uniq ... preceded by sort") doesn't identify any of them
    freq: dict[str, int] = {}
    for i in out:
        for x in {y.lower() for y in i["terms"]}:
            freq[x] = freq.get(x, 0) + 1
    for i in out:
        i["terms"] = [x for x in i["terms"] if freq[x.lower()] == 1] or i["terms"][:1]
    return out


def _clean(expl: str) -> str:
    return "\n".join(l for l in expl.splitlines() if not re.search(r"Covered from your note:|Check later:", l))


def _has(term: str, text: str) -> bool:
    """A term counts as mentioned when it appears as itself: `cat` not inside "category", `>` not inside `>>` or `2>&1`.
    Terms of 1-2 letters (`r`, `x`, `wc`) must appear in backticks; operators in backticks or standing alone."""
    t = term.lower().replace("control+", "ctrl+")
    text = text.replace("control+", "ctrl+")
    if t.startswith("#!"):   # any shebang line (`#!/bin/bash`, `#! /usr/bin/env bash`) teaches the same thing
        return "`#!" in text
    if f"`{t}" in text and re.search(rf"`{re.escape(t)}(?![\w>|<&])", text):
        return True
    if re.fullmatch(r"[a-z0-9]{1,2}", t):
        return False
    if re.fullmatch(r"[\w.-]+", t):
        return bool(re.search(rf"(?<![\w-]){re.escape(t)}(?![\w-])", text))
    return bool(re.search(rf"(?<![\w<>|&]){re.escape(t)}(?![\w<>|&])", text))


def mentioned(item: dict, text: str) -> bool:
    if item["terms"]:
        ts = item["terms"]
        hit = sum(_has(t, text) for t in ts)
        if len(ts) <= 2:
            return hit == len(ts)   # every thing the item names, e.g. both `>` and `>>`
        return hit * 3 >= len(ts) * 2   # a long list (`&`, `\1`, `\2`, `\(`): two thirds of it, so `\2` alone can't fail it
    ws = [w.lower() for w in item["words"]]
    return bool(ws) and sum(w in text for w in ws) * 2 >= len(ws)


def coverage(topic: str, vault: Path = VAULT) -> dict:
    """{topic, note, items: [...+explained], explained: [labels], not_explained: [labels]} for a topic name."""
    hits = list((vault / "Modules").glob(f"*/Concepts/{topic}.md"))
    if not hits:
        return {"topic": topic, "note": "", "items": [], "explained": [], "not_explained": []}
    its = items(hits[0].read_text(encoding="utf-8", errors="replace"))
    ef = vault / "Saved" / "Explanations" / f"{topic}.md"
    text = _clean(ef.read_text(encoding="utf-8", errors="replace")).lower() if ef.exists() else ""
    for i in its:
        i["explained"] = bool(text) and mentioned(i, text)
    return {"topic": topic, "note": hits[0].relative_to(vault).as_posix(), "items": its,
            "explained": [i["label"] for i in its if i["explained"]],
            "not_explained": [i["label"] for i in its if not i["explained"]]}


def checklist_prompt(topic: str, vault: Path = VAULT) -> str:
    """The teach-mode instruction: cover every item of the note, then say what was covered."""
    c = coverage(topic, vault)
    if not c["items"]:
        return ""
    lines = "\n".join(f"{n}. {i['label']}" for n, i in enumerate(c["items"], 1))
    return (f"CHECKLIST from the concept note {c['note']} (student, 2026-12-07: the explanation must cover everything the "
            f"note lists, because Test me tests it). Cover EVERY item below, in this order, each with its own step or "
            f"bullet (one or two lines is enough for a simple one). Anything you add from outside the note comes AFTER "
            f"the note's items, never instead of them, and only if it helps them understand this topic or answer exam "
            f"questions on it (no general background or tangents). An item you can't verify with ask_course.py is still covered, "
            f"tagged [added]. After the explanation, one line `**Covered from your note:** <the items, by short name>`, "
            f"then the **Check later:** line as usual. No question at the end.\n{lines}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = sys.argv[1:]
    if args[:1] == ["--module"]:
        for f in sorted((VAULT / "Modules" / args[1] / "Concepts").glob("*.md")):
            c = coverage(f.stem)
            if (VAULT / "Saved" / "Explanations" / f"{f.stem}.md").exists() and c["not_explained"]:
                print(f"{f.stem}: not yet explained: " + "; ".join(c["not_explained"]))
    else:
        c = coverage(" ".join(args))
        for i in c["items"]:
            print(("✅ " if i["explained"] else "❌ ") + i["label"] + f"   [{', '.join(i['terms'] or i['words'])}]")
