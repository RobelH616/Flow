"""Study time vs build time, so building the hub never quietly replaces studying.

- Study: the hub page sends a heartbeat each minute the student is active on a study page (cards, papers,
  problems, tutor, session, notes, topics); each heartbeat = 1 minute (.hub/activity.jsonl).
- Build: commits in the vault's git that change the hub's own code or skills (tools/, .claude/), excluding the
  hub's automatic checkpoints. Commits less than 45 minutes apart count as one sitting (the gap is the time);
  a sitting's first commit counts 10 minutes.
"""
from __future__ import annotations

import datetime as dt
import json
import subprocess
import time
from pathlib import Path

GAP = 45 * 60
STUDY_PAGES = {"cards", "paper", "problem", "tutor", "session", "note", "topic", "worksheet", "board", "mistakes",
               "notes-sheet", "code", "papers", "topics", "slides"}
AUTO = ("Before:", "After:", "Mock marked:")


def log_activity(vault: Path, page: str, when: float | None = None):
    f = vault / ".hub" / "activity.jsonl"
    f.parent.mkdir(exist_ok=True)
    with f.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"t": round(when or dt.datetime.now().timestamp()), "page": page}) + "\n")


def study_minutes(vault: Path, since: float) -> int:
    f = vault / ".hub" / "activity.jsonl"
    if not f.exists():
        return 0
    minutes = set()
    for l in f.read_text(encoding="utf-8").splitlines():
        try:
            e = json.loads(l)
        except json.JSONDecodeError:
            continue
        if e["t"] >= since and e.get("page") in STUDY_PAGES:
            minutes.add(e["t"] // 60)       # several tabs in the same minute count once
    return len(minutes)


def build_minutes(times: list[float]) -> int:
    total, last = 0, None
    for t in sorted(times):
        total += 10 * 60 if last is None or t - last > GAP else t - last
        last = t
    return round(total / 60)


_commits: dict[tuple, tuple[float, list[float]]] = {}   # (vault, since) -> (when read, times): a minute is fresh enough


def build_commit_times(vault: Path, since: float) -> list[float]:
    key = (str(vault), int(since) // 3600)
    hit = _commits.get(key)
    if hit and time.time() - hit[0] < 60:
        return hit[1]
    out = _build_commit_times(vault, since)
    _commits[key] = (time.time(), out)
    return out


def _build_commit_times(vault: Path, since: float) -> list[float]:
    try:
        r = subprocess.run(["git", "-C", str(vault), "log", f"--since=@{int(since)}", "--format=%at|%s", "--", "tools", ".claude"],
                           capture_output=True, text=True, encoding="utf-8", timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [float(t) for t, _, msg in (l.partition("|") for l in r.stdout.splitlines()) if t and not msg.startswith(AUTO)]


def week(vault: Path, now: dt.datetime | None = None) -> dict:
    now = now or dt.datetime.now()
    start = (now - dt.timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    s, b = study_minutes(vault, start), build_minutes(build_commit_times(vault, start))
    return {"study": s, "build": b, "warning": b > s}
