"""AI-proposed flashcards, auto-approved when they pass the quality gates.

Proposals live in Progress/flashcards/proposals.json. Approving one appends a normal `Question::Answer` line to
its concept note's #flashcards section (the same place hand-written cards go), and only then does the scheduler
see it. The student asked (2026-10-24) not to pick cards by hand, so every card is approved automatically unless
it might be wrong (evidence not found in the lecture files) or clutter (a near-duplicate); only those wait in
Cards → New cards. Rejected proposals are kept (status "rejected") so the same card isn't proposed again.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import threading
from pathlib import Path

from cardgate import check

_lock = threading.Lock()
# gate reasons that stop a card being auto-approved: it may be wrong, or it repeats a card you already have
HOLD = ("very similar to an existing card", "no evidence quote", "evidence quote doesn't match")


def auto_ok(gate: dict) -> bool:
    return gate["verdict"] == "ok" or (gate["verdict"] == "warn" and not any(r.startswith(HOLD) for r in gate["reasons"]))


def _approve(vault: Path, item: dict, q: str | None = None, a: str | None = None, auto: bool = False):
    item["q"], item["a"] = (q or item["q"]).replace("\n", " ").strip(), (a or item["a"]).replace("\n", " ").strip()
    item["edited"] = q is not None or a is not None
    sep = ":::" if item.get("type") == "reverse" else "::"
    note = vault / item["note"]
    t = note.read_text(encoding="utf-8")
    line = f"{item['q']}{sep}{item['a']}"
    if line not in t:
        if "#flashcards" not in t:
            t = t.rstrip() + "\n\n## Flashcards\n#flashcards\n"
        t = t.rstrip("\n") + "\n" + line + "\n"   # the #flashcards section is the last section of a concept note
        note.write_text(t, encoding="utf-8")
    item["status"] = "approved"
    item["auto"] = auto
    item["approved"] = f"{dt.datetime.now():%Y-%m-%d %H:%M}"


def _file(vault: Path) -> Path:
    f = vault / "Progress" / "flashcards" / "proposals.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    return f


def load(vault: Path) -> list[dict]:
    f = _file(vault)
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []


def save(vault: Path, items: list[dict]):
    f = _file(vault)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)


def existing_questions(vault: Path) -> list[str]:
    qs = []
    for p in vault.glob("Modules/*/Concepts/*.md"):
        t = p.read_text(encoding="utf-8")
        if "#flashcards" in t:
            qs += [l.split("::", 1)[0] for l in t.split("#flashcards", 1)[1].splitlines() if "::" in l]
    return qs


def propose(vault: Path, note: Path, module: str, lecture: str, cards: list[dict], cited: list[str], source_scope: str) -> dict:
    """Run the quality gates and queue proposals for one note. Returns counts."""
    with _lock:
        items = load(vault)
        known = {i["id"] for i in items}
        existing = existing_questions(vault) + [i["q"] for i in items if i["status"] != "rejected"]
        counts = {"ok": 0, "warn": 0, "reject": 0, "skipped": 0}
        rel = note.relative_to(vault).as_posix()
        for c in cards:
            q = (c.get("q") or "").replace("\n", " ").strip()
            a = (c.get("a") or "").replace("\n", " ").strip()
            pid = hashlib.sha1(f"{rel}|{q.lower()}".encode()).hexdigest()[:12]
            if pid in known:
                counts["skipped"] += 1
                continue
            card = {"q": q, "a": a, "evidence": (c.get("evidence") or "").strip()}
            gate = check(card, existing, cited)
            counts[gate["verdict"]] += 1
            items.append(item := {"id": pid, "status": "pending", "q": q, "a": a, "type": c.get("type", "basic"),
                          "note": rel, "concept": note.stem, "module": module, "lecture": lecture,
                          "evidence": card["evidence"], "source": c.get("source", ""), "scope": source_scope,
                          "gate": gate, "created": f"{dt.datetime.now():%Y-%m-%d %H:%M}"})
            if auto_ok(gate) and (vault / rel).exists():
                _approve(vault, item, auto=True)
                counts["approved"] = counts.get("approved", 0) + 1
            existing.append(q)
        save(vault, items)
        return counts


def decide(vault: Path, pid: str, action: str, q: str | None = None, a: str | None = None) -> dict:
    with _lock:
        items = load(vault)
        item = next((i for i in items if i["id"] == pid), None)
        if not item:
            raise KeyError(pid)
        if action == "reject":
            item["status"] = "rejected"
        elif action == "approve":
            if item["status"] == "approved":
                return item
            _approve(vault, item, q, a)
        save(vault, items)
        return item


def approve_backlog(vault: Path) -> dict:
    """Auto-approve every waiting card that passes auto_ok (for cards queued before auto-approval existed)."""
    with _lock:
        items = load(vault)
        n = {"approved": 0, "held": 0}
        for i in items:
            if i["status"] != "pending":
                continue
            if auto_ok(i["gate"]) and (vault / i["note"]).exists():
                _approve(vault, i, auto=True)
                n["approved"] += 1
            else:
                n["held"] += 1
        save(vault, items)
        return n


def pending(vault: Path, module: str = "") -> list[dict]:
    return [i for i in load(vault) if i["status"] == "pending" and (not module or i["module"] == module)]

