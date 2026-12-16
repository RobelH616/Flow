"""A worksheet mid-way survives the 04:00 study-day rollover, and reopening one never returns the card that was on screen."""
import datetime as dt
from pathlib import Path

from flow import study


def test_rollover_keeps_the_place_in_the_course():
    st = {"session": {"day": "2026-12-14", "ws": "pick-12", "ws_parked": ["pick-9"], "last_topic": "Fuzzy Sets",
                      "lec_next": "abc", "lec_at": {"module": "Mathematics A", "lecture": "12-advanced"},
                      "current": {"iid": "x", "topic": "Fuzzy Sets"}, "requeue": [{"iid": "r"}], "n": 40, "recent": [1, 0]}}
    t = dt.datetime(2026, 12, 15, 4, 14)
    s = study._sess(st, t)
    assert s["day"] == study._day(t)
    assert s["ws_parked"] == ["pick-9"] and s["lec_next"] == "abc" and s["lec_at"]["lecture"] == "12-advanced"
    assert s["requeue"] == [{"iid": "r"}]
    assert s["ws"] == "pick-12" and s["last_topic"] == "Fuzzy Sets" and s["current"]["iid"] == "x"
    assert s["n"] == 0 and s["recent"] == []   # the day's counters still start fresh


def test_open_clears_the_card_on_screen(monkeypatch):
    saved = {}
    st = {"session": {"day": study._day(study.planner.now()), "live": {"card_id": "old", "card": {"kind": "explain"}}},
          "worksheets": {}}
    monkeypatch.setattr(study, "load", lambda v: st)
    monkeypatch.setattr(study, "save", lambda v, s: saved.update(s))
    monkeypatch.setattr(study, "next_card", lambda v, m: {"kind": "worksheet"})
    study.worksheet_open(Path("."), "Mathematics A", "pick-12")
    assert saved["session"]["live"] == {} and saved["session"]["ws"] == "pick-12"
