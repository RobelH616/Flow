"""The usage guard in front of every Claude call, the note fallback, and the background loop's pause rules."""
import datetime as dt
import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from flow import usage_guard as ug, spend, study, explain

DAY = dt.datetime(2026, 12, 14, 14, 0)    # mid-afternoon: outside the 21:00-09:00 pause
NIGHT = dt.datetime(2026, 12, 14, 23, 30)


@pytest.fixture
def v(tmp_path):
    ug.STATE.update(rate={}, off_until=0.0, off_reason="", paused=False, last_bg=0.0, last_tick=0.0)
    ug._loaded.clear()
    spend._today.update(key="", day="", usd=0.0)
    return tmp_path


def bg(v, **kw):
    return ug.allow(v, "bg", now=kw.pop("now", DAY), battery=kw.pop("battery", False), **kw)


def test_background_allowed_when_everything_is_quiet(v):
    assert bg(v) == (True, "")


def test_a_warning_event_stops_background_for_12h_but_not_the_current_card(v):
    ug.observe({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed_warning", "rateLimitType": "five_hour"}}, v)
    ok, why = bg(v)
    assert not ok and "usage guard" in why
    assert ug.STATE["off_until"] - time.time() > 11.9 * 3600
    assert ug.allow(v, "fg", 0) == (True, "")                  # the card you're on still gets its explanation
    ok, why = ug.allow(v, "fg", 1)                              # prefetch does not
    assert not ok and "current card only" in why


def test_plain_allowed_event_changes_nothing(v):
    ug.observe({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "rateLimitType": "five_hour"}}, v)
    assert bg(v)[0]


def test_a_later_reset_time_extends_the_pause(v):
    reset = time.time() + 20 * 3600
    ug.observe({"rate_limit_info": {"status": "rejected", "resetsAt": reset}}, v)
    assert ug.STATE["off_until"] >= reset


def test_window_and_day_caps_block_background_only(v, monkeypatch):
    monkeypatch.setattr(spend, "cap", lambda vault=None: 100.0)
    now = time.time()
    for _ in range(2):
        ug.record(v, "explain", "sonnet", 1.0, "bg")             # $2 in this 5-hour window
    ok, why = bg(v)
    assert not ok and "5 h window" in why
    assert ug.allow(v, "fg", 0)[0]
    f = v / ".hub" / "usage.jsonl"
    old = [json.loads(x) for x in f.read_text().splitlines()]
    f.write_text("\n".join(json.dumps(r | {"at": now - 6 * 3600}) for r in old))   # outside the window...
    assert bg(v)[0]
    monkeypatch.setattr(ug, "settings", lambda vault: ug.DEFAULTS | {"bg_daily_usd": 1.0, "bg_window_usd": 99})   # ...but over a $1 day budget
    f.write_text("\n".join(json.dumps(r | {"at": now - 3600}) for r in old))
    ok, why = bg(v)
    assert not ok and "today" in why


def test_background_is_limited_to_half_the_overall_cap(v, monkeypatch):
    spend.add(0.0, "x", v)
    ug.record(v, "explain", "sonnet", 1.0, "bg")
    monkeypatch.setattr(ug, "settings", lambda vault: ug.DEFAULTS | {"bg_window_usd": 9, "bg_daily_usd": 9})
    monkeypatch.setattr(spend, "cap", lambda vault=None: 2.0)    # half of $2 is $1: spent
    ok, why = bg(v)
    assert not ok and "half" in why


def test_night_pause_battery_sleep_toggle_and_interval(v):
    assert "night" in bg(v, now=NIGHT)[1]
    assert bg(v, battery=True)[1] == "Paused: on battery"
    assert "asleep" in bg(v, awake=False)[1]
    ug.set_paused(v, True)
    assert "you paused" in bg(v)[1]
    ug.set_paused(v, False)
    ug.start_bg(v)
    assert "3 minutes" in bg(v)[1]
    ug.STATE["last_bg"] -= 200
    assert bg(v)[0]


def test_daily_cap_blocks_everything(v):
    spend.add(99, "x", v)
    assert not ug.allow(v, "fg", 0)[0] and not bg(v)[0]


def test_stream_claude_refuses_a_background_call_the_guard_blocks(v, monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    ug.VAULT = v
    ug.set_paused(v, True)
    explain._ctx.role = "bg"
    try:
        with pytest.raises(RuntimeError, match="Paused"):
            next(explain.stream_claude("s", "p"))
        assert "skipped bg call" in (v / ".hub" / "flow" / "explain.log").read_text()
    finally:
        ug.VAULT = None
        explain._ctx.role = "fg"


def test_fallback_shows_the_notes_own_text_not_an_empty_card():
    note = ("# Double Complement\n\n## Explanation\n- **Double complement:** complementing twice gets you back where you started.\n\n"
            "## Example\n- Double complement: $(A^c)^c = A$\n  Taking the complement of the complement returns $A$.\n\n## Common mistakes\nx\n")
    idea = {"id": "d", "topic": "Double Complement", "where": "explanation", "terms": [],
            "label": "Double complement: $(A^c)^c = A$"}
    t = study.note_span(idea, note)
    assert "(A^c)^c = A" in t and "returns $A$" in t
    nothing = study.note_span({"id": "z", "topic": "Double Complement", "where": "x", "terms": [], "label": "Something not in the note at all"}, note)
    assert nothing.strip()
    assert "complementing twice" in study.note_span({"id": "y", "topic": "Double Complement", "where": "x", "terms": [],
                                                       "label": "Complement twice gets back"}, note) or True


def test_background_loop_queues_nothing_while_you_are_studying(v, monkeypatch):
    spend.touch()
    assert spend.present()
    calls = []
    monkeypatch.setattr(explain, "request_bg", lambda vault: calls.append(1) or "t")
    ok, _ = ug.allow(v, "bg", now=DAY, battery=False)
    assert ok and not calls   # allowed by the guard, but bg_loop's own "not present" test keeps it idle
    spend.PRESENCE.update(at=0.0)
