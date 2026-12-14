"""What "learned" means (§8c.2): four stages per idea, each a timestamp or None, kept on the idea's record in
Progress/flow/study.json (st["ideas"][id]), next to the scheduler state (idea_srs stays the scheduler only).

  taught    a teach chunk was finished, or all the idea's note spans were read in Read mode
  checked   the first correct check after it was taught
  retained  a correct review on a LATER study day than `checked` (the day rolls over at 04:00)
  mixed     correct in a timed / mixed set spanning 2+ topics

A review graded wrong clears `retained` and `mixed`. An idea whose note text changed after it was checked has
`checked` onward treated as empty (kept `taught`), so a rewritten note gets checked again.
"""
from __future__ import annotations

import datetime as dt

STAGES = ("taught", "checked", "retained", "mixed")
DOTS = "○◔◑◕●"


def _ts(t: dt.datetime) -> str:
    return t.isoformat(timespec="minutes")


def study_day(ts: str) -> dt.date:
    d = dt.datetime.fromisoformat(ts)
    return (d - dt.timedelta(hours=4)).date()


def mark(rec: dict, stage: str, t: dt.datetime) -> bool:
    if rec.get(stage):
        return False
    # a check never makes an idea "taught" (that only happens when it is shown, or K earned by answering it)
    if stage == "retained" and (not rec.get("checked") or study_day(rec["checked"]) >= study_day(_ts(t))):
        return False
    rec[stage] = _ts(t)
    return True


def decay(rec: dict):
    rec.pop("retained", None)
    rec.pop("mixed", None)


def stages(rec: dict | None, idea: dict | None = None) -> dict:
    rec = rec or {}
    out = {k: rec.get(k) for k in STAGES}
    if rec.get("migrated") and not out["taught"]:   # carried over from Learn: cleared = taught + checked
        out["taught"] = out["checked"] = rec.get("learned_on") or "migrated"
    ch = (idea or {}).get("changed_at")
    if ch and out["checked"] and out["checked"][:10] < ch:
        out["checked"] = out["retained"] = out["mixed"] = None
    return out


def level(s: dict) -> int:
    n = 0
    for k in STAGES:
        if not s.get(k):
            break
        n += 1
    return n


def topic_status(entry: dict, st: dict, cov: dict | None = None, audit: dict | None = None) -> dict:
    """Counts over the topic's examinable, non-retired ideas; Fully learned only when nothing at all is missing."""
    recs = st.get("ideas", {})
    ss = [stages(recs.get(i["id"]), i) for i in entry["ideas"]]
    c = {k: sum(1 for s in ss if s[k]) for k in STAGES}
    n = len(ss)
    t = (cov or {}).get("topics", {}).get(entry["topic"], {}) if cov else {}
    pct = t.get("pct", 100) if cov else 100
    problems = 0
    if audit:
        for k in ("gaps", "no_teach", "no_check", "changed"):
            problems += sum(1 for x in audit.get(k, []) if x.get("topic") == entry["topic"])
    full = bool(n) and pct == 100 and problems == 0 and c["mixed"] == n and c["retained"] == n
    avg = sum(level(s) for s in ss) / (4 * n) if n else 0
    dot = DOTS[min(4, int(avg * 4 + 0.0001))] if n else DOTS[0]
    return {"ideas": n, **c, "pct": pct, "fully_learned": full, "dot": dot,
            "header": f"taught {c['taught']}/{n} · checked {c['checked']} · retained {c['retained']} · mixed {c['mixed']}"}
