"""The one gate in front of EVERY Claude call Flow makes (foreground explanations, variants, background generation).

Foreground (a card you are on): allowed unless the daily cap is reached; after a rate-limit warning only the CURRENT card
is served (no prefetch). Background (nothing is waiting for it): needs ALL of
  - not paused by you (toggle), not in the night pause (default 21:00-09:00), not on battery / just back from sleep;
  - no rate-limit warning: any status but plain "allowed" turns it off for 12 h or until the reported reset, whichever is later;
  - at most $bg_window_usd in the last 5 h and $bg_daily_usd today, and at most 50% of ai_daily_cap_usd (all AI);
  - at most one job every bg_interval_s (3 min).
Settings: cram.json study: bg_window_usd, bg_daily_usd, ai_daily_cap_usd, bg_share, bg_pause (["21:00","09:00"]), bg_interval_s.
Ledger: .hub/usage.jsonl (time, kind, model, cost, rate-limit status). Skips are written to .hub/flow/explain.log."""
from __future__ import annotations

import datetime as dt
import json
import re
import threading
import time
from pathlib import Path

DEFAULTS = {"bg_window_usd": 2.0, "bg_daily_usd": 8.0, "bg_share": 0.5, "bg_pause": ["21:00", "09:00"], "bg_interval_s": 180}
WARN_OFF_S = 12 * 3600
WINDOW_S = 5 * 3600
_lock = threading.RLock()
STATE: dict = {"rate": {}, "hard_until": 0.0, "hard_reason": "", "off_until": 0.0, "off_reason": "", "paused": False, "last_bg": 0.0, "last_tick": 0.0}
_loaded: set = set()
VAULT: Path | None = None


def _vault(vault):
    return vault or VAULT


def _state_file(vault: Path) -> Path:
    return vault / ".hub" / "flow" / "usage_state.json"


def _load(vault: Path):
    if str(vault) in _loaded:
        return
    _loaded.add(str(vault))
    try:
        d = json.loads(_state_file(vault).read_text(encoding="utf-8"))
        STATE.update({k: d[k] for k in ("off_until", "off_reason", "paused", "rate", "hard_until", "hard_reason") if k in d})
    except (OSError, ValueError):
        pass


def _save(vault: Path):
    try:
        f = _state_file(vault)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({k: STATE[k] for k in ("off_until", "off_reason", "paused", "rate", "hard_until", "hard_reason")}), encoding="utf-8")
    except OSError:
        pass


def settings(vault: Path) -> dict:
    s = dict(DEFAULTS)
    try:
        import cram
        s |= {k: v for k, v in (cram.load_settings(vault).get("study") or {}).items() if k in DEFAULTS}
    except Exception:
        pass
    return s


def log(vault: Path, msg: str):
    f = vault / ".hub" / "flow" / "explain.log"
    f.parent.mkdir(parents=True, exist_ok=True)
    with f.open("a", encoding="utf-8") as fh:
        fh.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")


# ---------------------------------------------------------------- what the stream tells us
def observe(ev: dict, vault: Path | None = None):
    """A `rate_limit_event` from a job's stream-json. Anything but plain "allowed" switches background off for 12 h or
    until the reported reset, whichever is later."""
    vault = _vault(vault)
    info = ev.get("rate_limit_info") or ev.get("rate_limit") or ev
    typ = str(info.get("rateLimitType") or info.get("type") or info.get("window") or "unknown")
    status = str(info.get("status") or "")
    reset = info.get("resetsAt")
    try:
        reset = float(reset)
        reset = reset / 1000 if reset > 1e11 else reset   # ms or s
    except (TypeError, ValueError):
        reset = 0.0
    with _lock:
        if vault:
            _load(vault)
        STATE["rate"][typ] = {"status": status, "resetsAt": reset or None, "at": time.time(), "utilization": info.get("utilization")}
        if status.startswith(("reject", "block", "denied", "exceed")):   # the API itself refuses: even the current card waits
            STATE["hard_until"] = max(reset or 0, time.time() + 300)
            STATE["hard_reason"] = f"usage limit ({typ})"
        elif status.startswith("allowed") and STATE["hard_until"]:   # it let a call through: the window has reset
            STATE["hard_until"] = 0.0
        if status and status != "allowed":
            until = max(time.time() + WARN_OFF_S, reset or 0)
            if until > STATE["off_until"]:
                STATE["off_until"] = until
                STATE["off_reason"] = f"rate limit {status} ({typ})"
            if vault:
                log(vault, f"usage guard: {status} on {typ}: background off until {dt.datetime.fromtimestamp(STATE['off_until']):%a %H:%M}")
        if vault:
            _save(vault)


def hard(reset: float = 0.0, reason: str = "usage limit", vault: Path | None = None):
    """A call was refused because the plan's usage limit is reached: block even the current card until the reset."""
    vault = _vault(vault)
    with _lock:
        if vault:
            _load(vault)
        STATE["hard_until"] = max(reset or 0, time.time() + 300) if reset else time.time() + 1800
        STATE["hard_reason"] = reason
        if vault:
            _save(vault)
            log(vault, f"usage guard: refused ({reason}); all AI off until {dt.datetime.fromtimestamp(STATE['hard_until']):%H:%M}")


def refusal_reset(text: str) -> float:
    """'... limit reached ∙ resets 9:20am' -> epoch seconds of the next such time (0 if none is named)."""
    m = re.search(r"resets?\s+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*([ap]m)?", text or "", re.I)
    if not m:
        return 0.0
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
    if ap == "pm" and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    now = dt.datetime.now()
    t = now.replace(hour=h % 24, minute=mi, second=0, microsecond=0)
    if t <= now:
        t += dt.timedelta(days=1)
    return t.timestamp()


def hard_message() -> str:
    with _lock:
        u = STATE["hard_until"]
    return f"AI paused until {dt.datetime.fromtimestamp(u):%H:%M} ({STATE['hard_reason'] or 'usage limit'})" if time.time() < u else ""


def last_status() -> str:
    with _lock:
        r = sorted(STATE["rate"].values(), key=lambda x: x.get("at", 0))
        return (r[-1]["status"] if r else "") or "no event yet"


def warned() -> bool:
    with _lock:
        return time.time() < STATE["off_until"]


def record(vault: Path, kind: str, model: str, cost, role: str = "fg", note: str = ""):
    """One line per job: .hub/usage.jsonl."""
    try:
        f = vault / ".hub" / "usage.jsonl"
        f.parent.mkdir(parents=True, exist_ok=True)
        with f.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at": round(time.time(), 1), "day": f"{dt.date.today()}", "role": role, "kind": kind, "model": model,
                                 "usd": round(float(cost or 0), 5), "rate": last_status(), "note": note}) + "\n")
    except OSError:
        pass


def _rows(vault: Path, since: float) -> list[dict]:
    out = []
    try:
        for line in (vault / ".hub" / "usage.jsonl").read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("at", 0) >= since:
                out.append(r)
    except OSError:
        pass
    return out


def spent(vault: Path, role: str | None, since: float) -> float:
    return sum(r.get("usd", 0) for r in _rows(vault, since) if role is None or r.get("role") == role)


def _midnight() -> float:
    return dt.datetime.combine(dt.date.today(), dt.time()).timestamp()


# ---------------------------------------------------------------- power
def on_battery() -> bool:
    try:
        import ctypes

        class S(ctypes.Structure):
            _fields_ = [("ac", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("pct", ctypes.c_ubyte), ("saver", ctypes.c_ubyte),
                        ("life", ctypes.c_ulong), ("full", ctypes.c_ulong)]
        s = S()
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)):
            return s.ac == 0
    except Exception:
        pass
    return False


def tick(vault: Path | None = None, every: float = 30) -> bool:
    """Called by the background loop each cycle. False when this cycle follows a long gap (the PC was asleep)."""
    now = time.time()
    with _lock:
        gap = now - STATE["last_tick"] if STATE["last_tick"] else 0
        STATE["last_tick"] = now
    return gap < max(120, every * 4)


def in_pause(settings_: dict, now: dt.datetime | None = None) -> bool:
    now = now or dt.datetime.now()
    a, b = settings_["bg_pause"]
    t = now.strftime("%H:%M")
    return (t >= a or t < b) if a > b else (a <= t < b)


# ---------------------------------------------------------------- the gate
def allow(vault: Path, role: str = "fg", prio: float = 0, now: dt.datetime | None = None, awake: bool = True,
          battery: bool | None = None) -> tuple[bool, str]:
    """(ok, why-not). role "fg": a card you're on (prio 0) or prefetch (prio >= 1); role "bg": nobody is waiting."""
    from . import spend
    with _lock:
        _load(vault)
    cap = spend.cap(vault)
    if spend.capped(vault):
        return False, "Paused: daily AI cap reached"
    if time.time() < STATE["hard_until"]:   # the only thing that blocks the current card besides the daily cap
        return False, hard_message()
    if role == "fg":
        if prio >= 1 and warned():
            return False, "Paused: usage guard (rate-limit warning: current card only)"
        if prio >= 1 and not spend.prefetch_ok(vault):
            return False, "Paused: usage guard (80% of today's cap)"
        return True, ""
    s = settings(vault)
    if STATE["paused"]:
        return False, "Paused: you paused background generation"
    if in_pause(s, now):
        return False, f"Paused: night ({s['bg_pause'][0]}-{s['bg_pause'][1]})"
    if warned():
        return False, f"Paused: usage guard ({STATE['off_reason'] or 'rate-limit warning'})"
    if not awake:
        return False, "Paused: PC was asleep"
    if (on_battery() if battery is None else battery):
        return False, "Paused: on battery"
    t = time.time()
    if spent(vault, "bg", t - WINDOW_S) >= s["bg_window_usd"]:
        return False, f"Paused: background budget for this 5 h window (${s['bg_window_usd']:.2f})"
    bg_day = spent(vault, "bg", _midnight())
    if bg_day >= s["bg_daily_usd"]:
        return False, f"Paused: background budget for today (${s['bg_daily_usd']:.2f})"
    if bg_day >= s["bg_share"] * cap:
        return False, "Paused: background is limited to half of today's cap"
    if t - STATE["last_bg"] < s["bg_interval_s"]:
        return False, "Waiting: one background job every 3 minutes"
    return True, ""


def start_bg(vault: Path):
    with _lock:
        STATE["last_bg"] = time.time()


def set_paused(vault: Path, paused: bool):
    with _lock:
        _load(vault)
        STATE["paused"] = bool(paused)
        _save(vault)


def status(vault: Path | None = None) -> dict:
    from . import spend
    vault = _vault(vault)
    with _lock:
        _load(vault)
    t = time.time()
    s = settings(vault)
    ok, why = allow(vault, "bg", awake=True)
    return {"today_usd": round(spend.today(vault), 2), "cap": spend.cap(vault),
            "today_fg": round(spent(vault, "fg", _midnight()), 2), "today_bg": round(spent(vault, "bg", _midnight()), 2),
            "window_usd": round(spent(vault, None, t - WINDOW_S), 2), "window_bg": round(spent(vault, "bg", t - WINDOW_S), 2),
            "rate": last_status(), "bg_running": ok, "bg_why": why or "running", "paused": STATE["paused"],
            "hard": hard_message(), "off_until": STATE["off_until"] if warned() else 0, "limits": {k: s[k] for k in ("bg_window_usd", "bg_daily_usd")}}
