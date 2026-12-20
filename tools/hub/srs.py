"""Spaced repetition for the vault's existing flashcards (FSRS via py-fsrs, MIT).

Cards stay where they always were: `Question::Answer` lines (and `Question:::Answer` for two-way cards)
under `#flashcards` in concept notes. This module only adds scheduling state next to them:

    Progress/flashcards/state.json     per-card FSRS state + flags (suspended, leech)
    Progress/flashcards/reviews.jsonl  append-only review log (one line per review; undo appends an "undo" line)

Nothing in the notes is rewritten. A card's id is a hash of its note + question, and if a question is edited
the state follows it when the answer is unchanged.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import threading
from pathlib import Path

from fsrs import Card, Rating, Scheduler, State

SCHEDULER_VERSION = "fsrs-6.3.2/default-params"
DAY_STARTS_AT = 4            # like Anki: a "day" rolls over at 04:00 local time
LEECH_LAPSES = 6             # this many lapses → suspend and ask for a rewrite
GRADES = {"again": Rating.Again, "hard": Rating.Hard, "good": Rating.Good, "easy": Rating.Easy}
_lock = threading.Lock()
_scan_cache: dict[str, tuple] = {}   # note path -> ((mtime, size), its cards)


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class Deck:
    def __init__(self, vault: Path, now=utcnow):
        self.vault = vault
        self.dir = vault / "Progress" / "flashcards"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.state_f = self.dir / "state.json"
        self.log_f = self.dir / "reviews.jsonl"
        self.now = now
        # fuzzing off → identical inputs give identical intervals (testable, and previews match reality)
        self.scheduler = Scheduler(enable_fuzzing=False)
        self.state = json.loads(self.state_f.read_text(encoding="utf-8")) if self.state_f.exists() else {
            "version": 1, "scheduler": SCHEDULER_VERSION, "settings": {"new_per_day": 20, "reviews_per_day": 200}, "cards": {}}

    # ------------------------------------------------------------ cards from notes
    @staticmethod
    def card_id(note_path: str, question: str, reverse: bool = False) -> str:
        q = re.sub(r"\s+", " ", question.strip().lower())
        return hashlib.sha1(f"{note_path}|{q}|{'r' if reverse else 'f'}".encode()).hexdigest()[:12]

    def scan(self) -> list[dict]:
        """Read every card from the notes (read-only)."""
        cards = []
        for p in sorted(self.vault.glob("Modules/*/Concepts/*.md")):
            st = p.stat()
            hit = _scan_cache.get(str(p))
            if not (hit and hit[0] == (st.st_mtime, st.st_size)):   # only re-read a note when it changed
                hit = ((st.st_mtime, st.st_size), self._cards_in(p))
                _scan_cache[str(p)] = hit
            cards += [dict(c) for c in hit[1]]
        self._follow_edits(cards)
        return cards

    def _cards_in(self, p: Path) -> list[dict]:
        text = p.read_text(encoding="utf-8")
        if "#flashcards" not in text:
            return []
        rel = p.relative_to(self.vault).as_posix()
        module = p.parent.parent.name
        out = []
        for line in text.split("#flashcards", 1)[1].splitlines():
            if line.startswith("#") or "::" not in line:
                continue
            two_way = ":::" in line
            q, a = (s.strip() for s in line.split(":::" if two_way else "::", 1))
            if not q or not a:
                continue
            out.append({"id": self.card_id(rel, q), "q": q, "a": a, "concept": p.stem, "path": rel, "module": module, "reverse": False})
            if two_way:
                out.append({"id": self.card_id(rel, q, True), "q": a, "a": q, "concept": p.stem, "path": rel, "module": module, "reverse": True})
        return out

    def _follow_edits(self, cards: list[dict]):
        """If a question was edited (same note, same answer), carry its history over instead of starting again."""
        known = self.state["cards"]
        live = {c["id"] for c in cards}
        orphans = {k: v for k, v in known.items() if k not in live and v.get("fsrs")}
        for c in cards:
            if c["id"] in known:
                continue
            for k, v in list(orphans.items()):
                if v.get("path") == c["path"] and v.get("a") == c["a"]:
                    known[c["id"]] = v | {"q": c["q"], "renamed_from": k}
                    del known[k], orphans[k]
                    break

    # ------------------------------------------------------------ queue
    def day_start(self) -> dt.datetime:
        local = self.now().astimezone()
        start = local.replace(hour=DAY_STARTS_AT, minute=0, second=0, microsecond=0)
        if local < start:
            start -= dt.timedelta(days=1)
        return start.astimezone(dt.timezone.utc)

    def _today_counts(self) -> tuple[int, int]:
        new = rev = 0
        since = self.day_start().isoformat()
        for e in self._log():
            if e.get("ts", "") >= since and e.get("type") == "review":
                if e.get("was_new"):
                    new += 1
                else:
                    rev += 1
        return new, rev

    def info(self, c: dict) -> dict:
        s = self.state["cards"].get(c["id"], {})
        f = s.get("fsrs")
        status = "suspended" if s.get("suspended") else "new" if not f else State(f["state"]).name.lower()
        return {"status": status, "due": f["due"] if f else None, "lapses": s.get("lapses", 0), "leech": s.get("leech", False),
                "reps": s.get("reps", 0)}

    def queue(self, module: str = "", concept_priority: dict | None = None) -> dict:
        now = self.now()
        cards = [c for c in self.scan() if not module or c["module"] == module]
        new_done, rev_done = self._today_counts()
        settings = self.state["settings"]
        due, fresh = [], []
        for c in cards:
            i = self.info(c)
            if i["status"] == "suspended":
                continue
            if i["status"] == "new":
                fresh.append(c | i)
            elif dt.datetime.fromisoformat(i["due"]) <= now:
                due.append(c | i)
        # learning/relearning first (short steps), then reviews by most overdue
        due.sort(key=lambda c: (c["status"] not in ("learning", "relearning"), c["due"]))
        due = due[:max(0, settings["reviews_per_day"] - rev_done)]
        # new cards: weakest concepts first, one new card per concept at a time (bury new siblings)
        pr = concept_priority or {}
        fresh.sort(key=lambda c: -pr.get(c["concept"], 0))
        seen, picked = set(), []
        for c in fresh:
            if c["concept"] not in seen:
                picked.append(c)
                seen.add(c["concept"])
        picked = picked[:max(0, settings["new_per_day"] - new_done)]
        return {"cards": due + picked, "due": len(due), "new": len(picked), "new_done": new_done, "rev_done": rev_done}

    def due_now(self, concept: str) -> int:
        """A wrong answer on `concept` elsewhere (Flow Practice): its existing, already-scheduled cards become due now.
        New and suspended cards are left alone (no new cards appear this way). Returns how many moved."""
        with _lock:
            now, n = self.now().isoformat(), 0
            for c in self.scan():
                s = self.state["cards"].get(c["id"], {})
                f = s.get("fsrs")
                if c.get("concept") != concept or not f or s.get("suspended") or f.get("due", now) <= now:
                    continue
                f["due"] = now
                n += 1
            if n:
                self._save()
            return n

    # ------------------------------------------------------------ reviewing
    def _card(self, cid: str) -> Card:
        f = self.state["cards"].get(cid, {}).get("fsrs")
        return Card.from_dict(f) if f else Card(due=self.now())

    def preview(self, cid: str) -> dict:
        now, out = self.now(), {}
        for name, r in GRADES.items():
            nxt, _ = self.scheduler.review_card(self._card(cid), r, now)
            out[name] = human(nxt.due - now)
        return out

    def review(self, card: dict, grade: str, review_id: str) -> dict:
        with _lock:
            if any(e.get("review_id") == review_id for e in self._log()):
                return {"duplicate": True}              # a double-click / retried request never counts twice
            cid, now = card["id"], self.now()
            s = self.state["cards"].setdefault(cid, {})
            before = json.loads(json.dumps(s))
            nxt, _ = self.scheduler.review_card(self._card(cid), GRADES[grade], now)
            was_new = not s.get("fsrs")
            lapse = grade == "again" and not was_new and s.get("fsrs", {}).get("state") == State.Review.value
            s.update({"fsrs": nxt.to_dict(), "q": card["q"], "a": card["a"], "path": card["path"],
                      "reps": s.get("reps", 0) + 1, "lapses": s.get("lapses", 0) + (1 if lapse else 0)})
            leech = s["lapses"] >= LEECH_LAPSES and not s.get("leech")
            if leech:
                s["leech"] = s["suspended"] = True
            self._append({"type": "review", "review_id": review_id, "card": cid, "grade": grade, "ts": now.isoformat(),
                          "was_new": was_new, "before": before, "after": json.loads(json.dumps(s)), "scheduler": SCHEDULER_VERSION})
            self._save()
            return {"next": human(nxt.due - now), "leech": leech}

    def undo(self) -> dict | None:
        with _lock:
            log = self._log()
            undone = {e["review_id"] for e in log if e.get("type") == "undo"}
            last = next((e for e in reversed(log) if e.get("type") == "review" and e["review_id"] not in undone), None)
            if not last:
                return None
            if last["before"]:
                self.state["cards"][last["card"]] = last["before"]
            else:
                self.state["cards"].pop(last["card"], None)
            self._append({"type": "undo", "review_id": last["review_id"], "ts": self.now().isoformat()})
            self._save()
            return last

    def set_flag(self, cid: str, **flags):
        with _lock:
            self.state["cards"].setdefault(cid, {}).update(flags)
            self._append({"type": "flag", "card": cid, "flags": flags, "ts": self.now().isoformat()})
            self._save()

    # ------------------------------------------------------------ stats (calm, no streaks)
    def stats(self) -> dict:
        now = self.now()
        cards = self.scan()
        info = [self.info(c) | c for c in cards]
        undone = {e["review_id"] for e in self._log() if e.get("type") == "undo"}
        month = (now - dt.timedelta(days=30)).isoformat()
        recent = [e for e in self._log() if e.get("type") == "review" and e["review_id"] not in undone and e["ts"] >= month and not e.get("was_new")]
        retained = [e for e in recent if (e.get("before", {}).get("fsrs") or {}).get("state") == State.Review.value]
        forecast = [0] * 7
        for i in info:
            if i["due"] and i["status"] != "suspended":
                d = (dt.datetime.fromisoformat(i["due"]) - now).days
                forecast[max(0, d)] += 1 if d < 7 else 0
        by_concept: dict[str, int] = {}
        for e in recent:
            if e["grade"] == "again":
                by_concept[e["after"]["path"]] = by_concept.get(e["after"]["path"], 0) + 1
        return {"total": len(cards), "new": sum(i["status"] == "new" for i in info),
                "suspended": sum(i["status"] == "suspended" for i in info),
                "retention": round(100 * sum(e["grade"] != "again" for e in retained) / len(retained)) if retained else None,
                "retention_n": len(retained), "forecast": forecast,
                "leeches": [{"q": i["q"], "concept": i["concept"], "path": i["path"], "id": i["id"]} for i in info if i["leech"]],
                "hardest": sorted(by_concept.items(), key=lambda kv: -kv[1])[:5]}

    # ------------------------------------------------------------ storage
    def _log(self) -> list[dict]:
        if not self.log_f.exists():
            return []
        return [json.loads(l) for l in self.log_f.read_text(encoding="utf-8").splitlines() if l.strip()]

    def _append(self, entry: dict):
        with self.log_f.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")

    def _save(self):
        tmp = self.state_f.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=1), encoding="utf-8")
        tmp.replace(self.state_f)  # atomic: a crash never leaves half-written state


def human(td: dt.timedelta) -> str:
    s = td.total_seconds()
    if s < 3600:
        return f"{max(1, round(s / 60))}m"
    if s < 86400:
        return f"{round(s / 3600)}h"
    if s < 86400 * 30:
        return f"{round(s / 86400)}d"
    return f"{s / 86400 / 30:.1f}mo"
