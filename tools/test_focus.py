"""Run: uvx pytest -q tools/test_focus.py"""
import datetime as dt
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import focus  # noqa: E402


def ts(day, hour=10, minute=0, month=11):
    return dt.datetime(2026, month, day, hour, minute).timestamp()


def run(v, day, how="complete", month=11, focus_s=1800, reason=""):
    focus.start(v, {"type": "duration", "minutes": 50}, "p1", now=ts(day, month=month))
    focus.beat(v, "p1", focus_s, 0, "focus", now=ts(day, 10, 30, month))
    return focus.finish(v, how, reason, now=ts(day, 10, 31, month))


def test_three_exits_a_month_then_over_limit_is_allowed_but_recorded(tmp_path):
    assert focus.exits(tmp_path, dt.date(2026, 11, 3)) == {"month": "2026-11", "limit": 3, "used": 0, "left": 3, "over_limit": 0}
    assert [run(tmp_path, d, "emergency", reason="fire alarm")["end"] for d in (3, 4, 5)] == ["emergency"] * 3
    assert focus.exits(tmp_path, dt.date(2026, 11, 6))["left"] == 0
    assert run(tmp_path, 6, "emergency", reason="ill")["end"] == "over_limit"          # never refused
    assert focus.exits(tmp_path, dt.date(2026, 11, 7)) == {"month": "2026-11", "limit": 3, "used": 3, "left": 0, "over_limit": 1}
    assert run(tmp_path, 7)["end"] == "complete"                                        # finishing normally costs nothing


def test_exits_reset_on_the_first_of_the_month(tmp_path):
    for d in (28, 29, 30):
        run(tmp_path, d, "emergency")
    assert focus.exits(tmp_path, dt.date(2026, 11, 30))["left"] == 0
    assert focus.exits(tmp_path, dt.date(2026, 12, 1)) == {"month": "2026-12", "limit": 3, "used": 0, "left": 3, "over_limit": 0}
    assert run(tmp_path, 1, "emergency", month=12)["end"] == "emergency"


def test_force_quit_uses_an_exit_and_a_hub_crash_does_not(tmp_path):
    focus.start(tmp_path, {"type": "duration", "minutes": 50}, "p1", now=ts(3))
    focus.beat(tmp_path, "p1", 600, 0, "focus", now=ts(3, 10, 10))
    assert focus.recover(tmp_path, "p1", hub_started=ts(1), now=ts(3, 10, 30)) is None              # the same page: still its session
    assert focus.recover(tmp_path, "p2", hub_started=ts(1), now=ts(3, 10, 10) + 30) is None         # just reloaded: carries on
    row = focus.recover(tmp_path, "p2", hub_started=ts(1), now=ts(3, 10, 30))
    assert row["end"] == "force_quit" and row["focus_min"] == 10 and focus.current(tmp_path) is None
    assert focus.exits(tmp_path, dt.date(2026, 11, 3))["used"] == 1

    focus.start(tmp_path, {"type": "duration", "minutes": 50}, "p3", now=ts(4))
    assert focus.recover(tmp_path, "p4", hub_started=ts(4, 10, 20), now=ts(4, 10, 30))["end"] == "interrupted"
    focus.start(tmp_path, {"type": "duration", "minutes": 50}, "p5", now=ts(5))
    focus.beat(tmp_path, "p5", 3000, 60, "break", now=ts(5, 10, 51))
    assert focus.recover(tmp_path, "p6", hub_started=ts(1), now=ts(5, 12))["end"] == "interrupted"   # leaving in a break is allowed
    assert focus.exits(tmp_path, dt.date(2026, 11, 6))["used"] == 1


def test_force_quit_with_no_exits_left_is_a_logged_violation(tmp_path):
    for d in (3, 4, 5):
        run(tmp_path, d, "emergency")
    focus.start(tmp_path, {"type": "duration", "minutes": 50}, "p1", now=ts(6))
    assert focus.recover(tmp_path, "p2", hub_started=ts(1), now=ts(6, 11))["end"] == "force_quit_over_limit"
    assert focus.exits(tmp_path, dt.date(2026, 11, 7)) == {"month": "2026-11", "limit": 3, "used": 3, "left": 0, "over_limit": 1}


def test_checklist_sessions_distractions_and_one_session_at_a_time(tmp_path):
    with pytest.raises(ValueError, match="at least one task"):
        focus.start(tmp_path, {"type": "tasks"}, "p1", tasks=[{"text": "  "}])
    cur = focus.start(tmp_path, {"type": "tasks"}, "p1", tasks=[{"text": "Worksheet 3", "plan_id": "x"}, {"text": "Drill"}], now=ts(3))
    assert cur["end"] == {"type": "tasks"} and [t["done"] for t in cur["tasks"]] == [False, False]
    with pytest.raises(ValueError, match="already running"):
        focus.start(tmp_path, {"type": "duration", "minutes": 25}, "p1")
    focus.tick(tmp_path, 0)
    focus.tick(tmp_path, 9)                                                     # no such task: ignored
    focus.distraction(tmp_path, "phone", 12)
    focus.distraction(tmp_path, "phone", 8)
    focus.distraction(tmp_path, "left_app", 30)
    focus.distraction(tmp_path, "made_up", 30)                                  # unknown kinds are not recorded
    focus.beat(tmp_path, "p1", 1500, 0, "focus", now=ts(3, 10, 25))
    row = focus.finish(tmp_path, "complete", now=ts(3, 10, 26))
    assert row["tasks_done"] == 1 and row["distractions"] == {"phone": 2, "left_app": 1} and row["distracted_s"] == 50
    assert row["planned_min"] is None and row["focus_min"] == 25


def test_lock_file_only_blocks_during_focus_and_respects_the_setting(tmp_path):
    lock = lambda: json.loads((tmp_path / ".hub" / "focus" / "lock.json").read_text(encoding="utf-8"))  # noqa: E731
    focus.start(tmp_path, {"type": "duration", "minutes": 50}, "p1", now=ts(3))
    assert lock() == {"block": True, "beat": int(ts(3)), "fresh_for": 15}
    focus.beat(tmp_path, "p1", 3000, 5, "break", now=ts(3, 10, 50))
    assert lock()["block"] is False
    focus.save_settings(tmp_path, {"block_keys": False})
    focus.beat(tmp_path, "p1", 3000, 600, "focus", now=ts(3, 11))
    assert lock()["block"] is False
    focus.save_settings(tmp_path, {"block_keys": True})
    focus.beat(tmp_path, "p1", 3010, 600, "focus", now=ts(3, 11, 1))
    assert lock()["block"] is True
    focus.finish(tmp_path, "complete", now=ts(3, 11, 2))
    assert lock()["block"] is False


def test_settings_are_clamped_and_unknown_keys_ignored(tmp_path):
    s = focus.save_settings(tmp_path, {"focus_min": 999, "grace_s": 0, "volume": "0.3", "alarm_sound": "kazoo", "camera": 0, "nonsense": 1})
    assert (s["focus_min"], s["grace_s"], s["volume"], s["alarm_sound"], s["camera"]) == (180, 1, 0.3, "siren", False)
    assert "nonsense" not in s and focus.settings(tmp_path)["break_min"] == 10


def test_stats_planned_vs_actual_and_typical_day(tmp_path):
    run(tmp_path, 9, focus_s=3000)            # 50 of 50
    run(tmp_path, 10, "emergency", focus_s=900)   # 15 of 50
    focus.start(tmp_path, {"type": "duration", "minutes": 50}, "p1", now=ts(10, 14))
    focus.distraction(tmp_path, "phone", 20)
    focus.beat(tmp_path, "p1", 1500, 0, "focus", now=ts(10, 14, 25))
    focus.finish(tmp_path, "complete", now=ts(10, 14, 26))
    st = focus.stats(tmp_path, dt.date(2026, 11, 10))
    assert st["sessions"] == 3 and st["focus_min"] == 90 and st["planned_min"] == 150 and st["kept_pct"] == 60
    assert st["distractions"] == {"phone": 1} and st["per_day"] == {"2026-11-09": 50.0, "2026-11-10": 40.0}
    assert st["typical_day_min"] == 45 and st["exits"]["used"] == 1 and st["recent"][0]["focus_min"] == 25
    assert focus.stats(tmp_path / "empty")["typical_day_min"] is None


def test_old_lenient_sensitivity_is_reset_once_and_glances_add_no_distracted_time(tmp_path):
    d = tmp_path / ".hub" / "focus"
    d.mkdir(parents=True)
    (d / "settings.json").write_text(json.dumps({"yaw_deg": 30, "pitch_deg": 15, "phone_score": 0.5, "grace_s": 8}), encoding="utf-8")
    s = focus.settings(tmp_path)
    assert (s["yaw_deg"], s["pitch_deg"], s["phone_score"], s["grace_s"], s["writing"]) == (20, 12, 0.3, 8, False)
    focus.save_settings(tmp_path, {"yaw_deg": 35})
    assert focus.settings(tmp_path)["yaw_deg"] == 35                       # a choice made after the reset is kept
    focus.start(tmp_path, {"type": "duration", "minutes": 25}, "p1", now=ts(3))
    focus.distraction(tmp_path, "glance", 3)
    focus.distraction(tmp_path, "looking_down", 9)
    cur = focus.current(tmp_path)
    assert cur["distractions"] == {"glance": 1, "looking_down": 1} and cur["distracted_s"] == 9


def test_trace_keeps_numbers_only_for_the_session_in_progress(tmp_path):
    assert focus.trace(tmp_path, [[1.0, "screen", 0, 0, 0.1, 0.1]]) == 0          # no session: nothing kept
    cur = focus.start(tmp_path, {"type": "duration", "minutes": 5}, "p1", camera=True)
    kept = focus.trace(tmp_path, [[1.0, "screen", 0, 0, 0.1, 0.1], [1.5, "phone", "", "", 0.6, 0.7],
                                  {"image": "x"}, [2.0, "x" * 500], [3.0, ["nested"]], "text"])
    assert kept == 2
    f = tmp_path / ".hub" / "focus" / "traces" / f"{cur['id']}.jsonl"
    assert f.read_text(encoding="utf-8").splitlines() == ['[1.0, "screen", 0, 0, 0.1, 0.1]', '[1.5, "phone", "", "", 0.6, 0.7]']


def test_only_the_last_few_traces_are_kept(tmp_path):
    d = tmp_path / ".hub" / "focus" / "traces"
    d.mkdir(parents=True)
    import os
    for i in range(focus.TRACES_KEPT + 4):
        p = d / f"old{i}.jsonl"
        p.write_text("[]\n", encoding="utf-8")
        os.utime(p, (1000 + i, 1000 + i))
    focus.start(tmp_path, {"type": "duration", "minutes": 5}, "p1")
    focus.trace(tmp_path, [[0.5, "screen", 0, 0, 0, 0]])
    assert len(list(d.glob("*.jsonl"))) == focus.TRACES_KEPT and not (d / "old0.jsonl").exists()


def test_edge_setting_has_a_default_and_limits(tmp_path):
    assert focus.settings(tmp_path)["edge_deg"] == 6
    assert focus.save_settings(tmp_path, {"edge_deg": 99})["edge_deg"] == 30
