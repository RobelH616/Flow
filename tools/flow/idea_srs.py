"""FSRS per idea: one card per Flow idea, scheduled like the flashcards (py-fsrs 6.3.2, default parameters, no fuzzing,
the day rolls over at 04:00), with its own state file and an append-only review log.

  Progress/flow/idea_state.json     {"version", "scheduler", "ideas": {idea_id: {fsrs, topic, module, label, reps, lapses}}}
  Progress/flow/idea_reviews.jsonl  one line per review: {review_id, idea, topic, module, grade, ts, logged}

An idea enters the schedule when Learn clears it (counted as a Good review that day). `logged` is true when the same
answer already wrote a results.jsonl row (a bank MCQ), so learner/events.py doesn't count it twice.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
from pathlib import Path

from fsrs import Card, Rating, Scheduler

SCHEDULER_VERSION = "fsrs-6.3.2/default-params"
DAY_STARTS_AT = 4
GRADES = {"again": Rating.Again, "hard": Rating.Hard, "good": Rating.Good, "easy": Rating.Easy}
# seconds: right and at most FAST = easy; right and over SLOW = hard (wrong is always again)
TIMES = {"mcq": (15, 45), "written": (35, 100)}
_lock = threading.Lock()


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def grade_for(correct: bool, seconds: float | None, qtype: str) -> str:
    """Response time goes into the grade: wrong = again, slow-right = hard, fast-right = easy, otherwise good."""
    if not correct:
        return "again"
    fast, slow = TIMES.get(qtype, TIMES["written"])
    if seconds is None:
        return "good"
    return "easy" if seconds <= fast else "hard" if seconds > slow else "good"


class Ideas:
    def __init__(self, vault: Path, now=utcnow):
        self.vault, self.now = vault, now
        self.dir = vault / "Progress" / "flow"
        self.state_f, self.log_f = self.dir / "idea_state.json", self.dir / "idea_reviews.jsonl"
        self.scheduler = Scheduler(enable_fuzzing=False)
        try:
            self.state = json.loads(self.state_f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.state = {"version": 1, "scheduler": SCHEDULER_VERSION, "ideas": {}}

    def _card(self, iid: str) -> Card:
        f = self.state["ideas"].get(iid, {}).get("fsrs")
        return Card.from_dict(f) if f else Card(due=self.now())

    def has(self, iid: str) -> bool:
        return iid in self.state["ideas"]

    def due(self, module: str = "") -> list[dict]:
        now = self.now()
        gone = set()
        try:   # ideas whose text left the note are retired: never due again
            from flow import ideas as _ideas
            for m in {v.get("module") for v in self.state["ideas"].values()} if not module else {module}:
                if m:
                    gone |= set(_ideas.retired(self.vault, m))
        except Exception:
            pass
        out = [{"idea": k} | v for k, v in self.state["ideas"].items() if k not in gone
               and (not module or v.get("module") == module) and dt.datetime.fromisoformat(v["fsrs"]["due"]) <= now]
        return sorted(out, key=lambda r: r["fsrs"]["due"])

    def review(self, idea: dict, grade: str, review_id: str, logged: bool = False) -> dict:
        """idea: {id, topic, module, label}."""
        with _lock:
            log = self._log()
            if any(e.get("review_id") == review_id for e in log):
                return {"duplicate": True}
            now = self.now()
            s = self.state["ideas"].setdefault(idea["id"], {})
            was = s.get("fsrs", {}).get("state")
            nxt, _ = self.scheduler.review_card(self._card(idea["id"]), GRADES[grade], now)
            s.update({"fsrs": nxt.to_dict(), "topic": idea["topic"], "module": idea.get("module", ""),
                      "label": idea.get("label", "")[:160], "reps": s.get("reps", 0) + 1,
                      "lapses": s.get("lapses", 0) + (1 if grade == "again" and was == 2 else 0)})
            self._append({"review_id": review_id, "idea": idea["id"], "topic": idea["topic"], "module": idea.get("module", ""),
                          "grade": grade, "ts": now.isoformat(), "logged": logged, "scheduler": SCHEDULER_VERSION})
            self._save()
            return {"due": s["fsrs"]["due"], "grade": grade}

    def _log(self) -> list[dict]:
        if not self.log_f.exists():
            return []
        return [json.loads(x) for x in self.log_f.read_text(encoding="utf-8").splitlines() if x.strip()]

    def _append(self, e: dict):
        self.dir.mkdir(parents=True, exist_ok=True)
        with self.log_f.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(e, ensure_ascii=False) + "\n")

    def _save(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.state_f.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.state_f)


def reviews(vault: Path) -> list[dict]:
    return Ideas(vault)._log()
