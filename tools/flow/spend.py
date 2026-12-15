"""Flow's own AI spend today, from each `claude -p` result's total_cost_usd, against a daily cap
(cram.json study.ai_daily_cap_usd, default 4.00). At 80% prefetch stops; at 100% generation and AI marking pause
until tomorrow. Also: presence (no generation unless a card was answered/advanced in the last 10 min and the tab
is visible). Ledger: .hub/flow/spend.jsonl, one line per call."""
from __future__ import annotations

import datetime as dt
import json
import re
import threading
import time
from pathlib import Path

DEFAULT_CAP = 4.00
IDLE_S = 600
VAULT: Path | None = None
_lock = threading.Lock()
_today: dict = {"key": "", "day": "", "usd": 0.0}
PRESENCE = {"at": 0.0, "hidden": False}


def _file(vault: Path) -> Path:
    return vault / ".hub" / "flow" / "spend.jsonl"


def _load(vault: Path) -> float:
    day = f"{dt.date.today()}"
    if _today["key"] == f"{vault}|{day}":
        return _today["usd"]
    usd = 0.0
    f = _file(vault)
    seeded = False
    try:
        for line in f.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            if r.get("day") == day:
                usd += float(r.get("usd") or 0)
                seeded = seeded or r.get("kind") == "seed"
    except (OSError, ValueError):
        pass
    if not seeded:   # first look today: count what explain.log already logged today (before this ledger existed)
        s = 0.0
        try:
            for line in (vault / ".hub" / "flow" / "explain.log").read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith(day):
                    m = re.search(r"\$(\d+\.\d+)", line)
                    s += float(m.group(1)) if m else 0
        except OSError:
            pass
        f.parent.mkdir(parents=True, exist_ok=True)
        with f.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"day": day, "at": time.time(), "usd": round(s, 4), "kind": "seed"}) + "\n")
        usd += s
    _today.update(key=f"{vault}|{day}", day=day, usd=usd)
    return usd


def add(usd, kind: str, vault: Path | None = None):
    vault = vault or VAULT
    if not vault or not usd:
        return
    with _lock:
        _load(vault)
        _today["usd"] += float(usd)
        f = _file(vault)
        f.parent.mkdir(parents=True, exist_ok=True)
        with f.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"day": _today["day"], "at": time.time(), "usd": round(float(usd), 5), "kind": kind}) + "\n")


def today(vault: Path | None = None) -> float:
    vault = vault or VAULT
    if not vault:
        return 0.0
    with _lock:
        return _load(vault)


def cap(vault: Path | None = None) -> float:
    vault = vault or VAULT
    try:
        import cram
        return float((cram.load_settings(vault).get("study") or {}).get("ai_daily_cap_usd", DEFAULT_CAP))
    except Exception:
        return DEFAULT_CAP


def capped(vault: Path | None = None) -> bool:
    """100% of the cap: no generation, no AI marking until tomorrow."""
    vault = vault or VAULT
    return bool(vault) and today(vault) >= cap(vault)


def prefetch_ok(vault: Path | None = None) -> bool:
    """Under 80% of the cap."""
    vault = vault or VAULT
    return not vault or today(vault) < 0.8 * cap(vault)


def touch():
    PRESENCE.update(at=time.time(), hidden=False)


def set_hidden(hidden: bool):
    PRESENCE["hidden"] = bool(hidden)
    if not hidden:
        PRESENCE["at"] = time.time()


def present() -> bool:
    return not PRESENCE["hidden"] and time.time() - PRESENCE["at"] < IDLE_S


def status(vault: Path | None = None) -> dict:
    vault = vault or VAULT
    t, c = today(vault), cap(vault)
    return {"usd": round(t, 2), "cap": c, "capped": t >= c, "prefetch": t < 0.8 * c, "present": present()}
