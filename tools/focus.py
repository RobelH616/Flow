"""Study Mode: committed focus sessions, emergency exits and the record of both.

Everything is kept in .hub/focus/ (the hub's own data, never the vault's notes):
    settings.json   intervals, grace periods, alarm, sensitivity
    current.json    the session in progress, updated by the page's heartbeat
    sessions.jsonl  one line per finished session
    lock.json       "block app switching now", read by tools/hub/StudyHub.ahk; only honoured while fresh

A session ends in one of these ways:
    complete     the time ran out or every task was ticked
    emergency    the student held the exit button and gave a reason: uses one of the month's EXITS_PER_MONTH
    over_limit   the same with none left: always allowed (a real emergency must be possible), shown in the stats
    force_quit   the window was closed mid-session while the hub kept running: uses an exit, or is logged as
                 force_quit_over_limit when none are left
    interrupted  the hub itself stopped (crash, restart, power): nobody's fault, uses nothing

No video, image or audio ever reaches this module: the page sends counts and durations only.
"""
from __future__ import annotations

import datetime as dt
import json
import time
import uuid
from pathlib import Path

EXITS_PER_MONTH = 3
STALE_SECONDS = 90        # no heartbeat for this long = the page that held the session is gone
LOCK_FRESH = 15           # the key block is honoured only while the lock is this fresh (fails open)
DISTRACTIONS = ("left_app", "no_face", "looking_away", "looking_down", "phone", "late_from_break", "left_fullscreen", "glance", "camera_lost")
SETTINGS_VERSION = 2      # 2 (2026-11-11): the first defaults let phone scrolling through; sensitivity keys are reset once
USES_EXIT = ("emergency", "force_quit")
DEFAULTS = {
    "focus_min": 50, "break_min": 10,
    "grace_s": 5,                 # seconds of distraction before the alarm
    "back_grace_s": 60,           # seconds after a break ends before being late counts
    "alarm_sound": "siren", "volume": 0.8,
    "camera": True, "block_keys": True,
    "yaw_deg": 20,                # head + eyes turned further than this from the screen pose = looking away
    "pitch_deg": 12,              # looking up/down within this of the screen pose still counts as the screen
    "desk_margin_deg": 12,        # how far below the calibrated writing pose still counts as writing
    "phone_score": 0.3,           # detector confidence that counts as a phone in frame
    "writing": False,             # allow looking down at the desk to write by hand (otherwise looking down is a lapse)
    "show_readings": True,        # show what the camera check is reading (numbers only) in the session bar
    "glance_min": 0,              # >0: while "writing", a glance at the screen is required this often (minutes)
    "edge_deg": 6,                # with the screen's corners calibrated: degrees past its edge that still count as the screen
}
TRACES_KEPT = 10              # numeric readings (never pictures) of the last few sessions, for tuning the check
LIMITS = {"focus_min": (5, 180), "break_min": (0, 60), "grace_s": (1, 60), "back_grace_s": (10, 600), "volume": (0, 1),
          "yaw_deg": (10, 80), "pitch_deg": (5, 45), "desk_margin_deg": (0, 40), "phone_score": (0.2, 0.95), "glance_min": (0, 60), "edge_deg": (2, 30)}
SOUNDS = ("siren", "buzzer", "alarm", "beep")


def _dir(vault: Path) -> Path:
    d = vault / ".hub" / "focus"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _read(f: Path, default):
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(f: Path, data):
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)


# ---------------------------------------------------------------- settings
def settings(vault: Path) -> dict:
    saved = _read(_dir(vault) / "settings.json", {})
    if saved.get("v") != SETTINGS_VERSION:   # sensitivity saved under older, too-lenient defaults is dropped
        saved = {k: v for k, v in saved.items() if k not in ("yaw_deg", "pitch_deg", "phone_score")}
    return DEFAULTS | {k: v for k, v in saved.items() if k in DEFAULTS}


def save_settings(vault: Path, changes: dict) -> dict:
    s = settings(vault)
    for k, v in changes.items():
        if k not in DEFAULTS:
            continue
        if isinstance(DEFAULTS[k], bool):
            s[k] = bool(v)
        elif k == "alarm_sound":
            s[k] = v if v in SOUNDS else s[k]
        else:
            lo, hi = LIMITS[k]
            s[k] = max(lo, min(hi, float(v) if isinstance(DEFAULTS[k], float) else int(float(v))))
    _write(_dir(vault) / "settings.json", s | {"v": SETTINGS_VERSION})
    return s


# ---------------------------------------------------------------- history and exits
def sessions(vault: Path) -> list[dict]:
    f = _dir(vault) / "sessions.jsonl"
    if not f.exists():
        return []
    out = []
    for line in f.read_text(encoding="utf-8").splitlines():
        try:
            if line.strip():
                out.append(json.loads(line))
        except ValueError:
            pass
    return out


def exits(vault: Path, today: dt.date | None = None) -> dict:
    """This calendar month's emergency exits: used, left, and any taken beyond the limit."""
    month = (today or dt.date.today()).strftime("%Y-%m")
    mine = [s for s in sessions(vault) if s.get("ended", "")[:7] == month]
    used = sum(1 for s in mine if s["end"] in USES_EXIT)
    return {"month": month, "limit": EXITS_PER_MONTH, "used": used, "left": max(0, EXITS_PER_MONTH - used),
            "over_limit": sum(1 for s in mine if s["end"] in ("over_limit", "force_quit_over_limit"))}


# ---------------------------------------------------------------- the session in progress
def current(vault: Path) -> dict | None:
    return _read(_dir(vault) / "current.json", None)


def start(vault: Path, end: dict, page: str, tasks: list[dict] = (), now: float | None = None,
          calibration: dict | None = None, camera: bool = False) -> dict:
    """end = {"type": "duration", "minutes": N} or {"type": "tasks"}; tasks = [{"text", "plan_id"?}]."""
    if current(vault):
        raise ValueError("a session is already running")
    now = now or time.time()
    tasks = [{"text": str(t.get("text", "")).strip()[:200], "plan_id": str(t.get("plan_id", "")), "done": False}
             for t in tasks if str(t.get("text", "")).strip()]
    if end.get("type") == "tasks":
        if not tasks:
            raise ValueError("a checklist session needs at least one task")
        end = {"type": "tasks"}
    else:
        end = {"type": "duration", "minutes": max(5, min(600, int(end.get("minutes") or 50)))}
    s = settings(vault)
    cur = {"id": uuid.uuid4().hex[:10], "page": page, "started": now, "beat": now, "end": end, "tasks": tasks,
           "focus_min": s["focus_min"], "break_min": s["break_min"], "focus_s": 0, "break_s": 0, "phase": "focus",
           "distractions": {}, "distracted_s": 0, "camera": bool(camera), "calibration": calibration or {}}
    _write(_dir(vault) / "current.json", cur)
    _lock(vault, cur, s, now)
    return cur


def _lock(vault: Path, cur: dict | None, s: dict, now: float):
    """Tell the AutoHotkey helper whether to hold the window (only during focus, and only while this stays fresh)."""
    _write(_dir(vault) / "lock.json", {"block": bool(cur and cur["phase"] == "focus" and s["block_keys"]), "beat": int(now),
                                       "fresh_for": LOCK_FRESH})


def beat(vault: Path, page: str, focus_s: float, break_s: float, phase: str, now: float | None = None) -> dict | None:
    """The page's heartbeat (every few seconds): totals so far, and which phase it is in."""
    cur = current(vault)
    if not cur:
        return None
    now = now or time.time()
    cur |= {"page": page, "beat": now, "focus_s": round(max(cur["focus_s"], focus_s)), "break_s": round(max(cur["break_s"], break_s)),
            "phase": phase if phase in ("focus", "break") else cur["phase"]}
    _write(_dir(vault) / "current.json", cur)
    _lock(vault, cur, settings(vault), now)
    return cur


def distraction(vault: Path, kind: str, seconds: float) -> dict | None:
    """A lapse that set the alarm off, or a "glance": a short one that ended inside the grace period (counted so the
    record is honest, but it never alarmed and adds no distracted time)."""
    cur = current(vault)
    if not cur or kind not in DISTRACTIONS:
        return cur
    cur["distractions"][kind] = cur["distractions"].get(kind, 0) + 1
    if kind != "glance":
        cur["distracted_s"] = round(cur["distracted_s"] + max(0.0, min(3600.0, seconds)))
    _write(_dir(vault) / "current.json", cur)
    return cur


def trace(vault: Path, rows: list) -> int:
    """Keep what the camera check READ (numbers only: seconds, state, degrees off the screen, phone score) for the
    session in progress, in .hub/focus/traces/<id>.jsonl, so its thresholds can be tuned from real sessions. No
    picture ever reaches the hub. Only the last TRACES_KEPT sessions are kept."""
    cur = current(vault)
    if not cur or not isinstance(rows, list):
        return 0
    d = _dir(vault) / "traces"
    d.mkdir(exist_ok=True)
    good = [r for r in rows[:400] if isinstance(r, list) and len(r) <= 8
            and all(isinstance(x, (int, float, str)) and (not isinstance(x, str) or len(x) <= 20) for x in r)]
    with (d / f"{cur['id']}.jsonl").open("a", encoding="utf-8") as f:
        for r in good:
            f.write(json.dumps(r) + "\n")
    for old in sorted(d.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)[:-TRACES_KEPT]:
        old.unlink(missing_ok=True)
    return len(good)


def tick(vault: Path, index: int, done: bool = True) -> dict | None:
    cur = current(vault)
    if cur and 0 <= index < len(cur["tasks"]):
        cur["tasks"][index]["done"] = bool(done)
        _write(_dir(vault) / "current.json", cur)
    return cur


def finish(vault: Path, how: str, reason: str = "", now: float | None = None) -> dict | None:
    """Close the session. `how`: complete | emergency | force_quit | interrupted. An emergency or force-quit with no
    exits left is recorded as over_limit / force_quit_over_limit instead: never refused."""
    cur = current(vault)
    if not cur:
        return None
    now = now or time.time()
    today = dt.date.fromtimestamp(now)
    if how in USES_EXIT and exits(vault, today)["left"] == 0:
        how = "over_limit" if how == "emergency" else "force_quit_over_limit"
    planned = cur["end"].get("minutes") if cur["end"]["type"] == "duration" else None
    row = {"id": cur["id"], "started": dt.datetime.fromtimestamp(cur["started"]).isoformat(timespec="seconds"),
           "ended": dt.datetime.fromtimestamp(now).isoformat(timespec="seconds"), "end": how, "reason": reason.strip()[:300],
           "type": cur["end"]["type"], "planned_min": planned, "focus_min": round(cur["focus_s"] / 60, 1),
           "break_min": round(cur["break_s"] / 60, 1), "distractions": cur["distractions"], "distracted_s": cur["distracted_s"],
           "tasks": cur["tasks"], "tasks_done": sum(1 for t in cur["tasks"] if t["done"]), "camera": cur["camera"]}
    with (_dir(vault) / "sessions.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    (_dir(vault) / "current.json").unlink(missing_ok=True)
    _lock(vault, None, settings(vault), now)
    return row


def recover(vault: Path, page: str, hub_started: float, now: float | None = None) -> dict | None:
    """Called when a page opens. If another page held a session and has gone quiet, close that session: as
    `interrupted` when the hub itself restarted after the last heartbeat (a crash is not the student's doing),
    otherwise as a force-quit. A fresh heartbeat means the page was only reloaded: the session carries on."""
    cur = current(vault)
    now = now or time.time()
    if not cur or cur["page"] == page or now - cur["beat"] < STALE_SECONDS:
        return None
    if cur["phase"] == "break":
        return finish(vault, "interrupted", "window closed during a break", cur["beat"])
    return finish(vault, "interrupted" if hub_started > cur["beat"] else "force_quit",
                  "the hub stopped" if hub_started > cur["beat"] else "window closed mid-session", cur["beat"])


# ---------------------------------------------------------------- stats
def stats(vault: Path, today: dt.date | None = None, days: int = 28) -> dict:
    today = today or dt.date.today()
    since = (today - dt.timedelta(days=days - 1)).isoformat()
    rows = [s for s in sessions(vault) if s["ended"][:10] >= since]
    per_day: dict[str, float] = {}
    kinds: dict[str, int] = {}
    for s in rows:
        per_day[s["ended"][:10]] = round(per_day.get(s["ended"][:10], 0) + s["focus_min"], 1)
        for k, n in s["distractions"].items():
            kinds[k] = kinds.get(k, 0) + n
    focus = sum(s["focus_min"] for s in rows)
    planned = [s for s in rows if s["planned_min"]]
    week = (today - dt.timedelta(days=6)).isoformat()
    active = sorted(d for d in per_day if d >= week)
    return {"days": days, "sessions": len(rows), "focus_min": round(focus), "completed": sum(1 for s in rows if s["end"] == "complete"),
            "planned_min": round(sum(s["planned_min"] for s in planned)),
            "kept_pct": round(100 * sum(min(s["focus_min"], s["planned_min"]) for s in planned) / sum(s["planned_min"] for s in planned)) if planned else None,
            "distractions": dict(sorted(kinds.items(), key=lambda kv: -kv[1])),
            "per_hour": round(60 * sum(kinds.values()) / focus, 1) if focus else None,
            "tasks_done": sum(s["tasks_done"] for s in rows), "per_day": dict(sorted(per_day.items())),
            # what the planner may assume you really have: the average over days you studied this week
            "typical_day_min": round(sum(per_day[d] for d in active) / len(active)) if active else None,
            "exits": exits(vault, today), "recent": rows[-8:][::-1]}
