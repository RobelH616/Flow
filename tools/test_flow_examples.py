"""Phase D: code examples in explanations are run before they're shown (flow/explain.verify_examples)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from flow import explain, runner  # noqa: E402


def chunk(text, shows, code="main = print 1"):
    return {"k": "example", "text": text, "tag": "[generated example, not run]", "verified": False,
            "run": {"code": code, "lang": "haskell", "shows": shows}}


def test_examples_ran_corrected_or_hidden():
    r = {"chunks": [{"k": "claim", "text": "map applies f to each element", "tag": "[generated]"},
                    chunk("map (*2) [1,2,3] gives [2,4,6]", "[2,4,6]"),
                    chunk("7 `div` 2 gives 4", "4"),
                    chunk("head 3 gives 3", "3")],
         "reteach": []}
    explain.RUN_BATCH = lambda progs: [{"ok": True, "out": "[2,4,6]\n", "rc": 0}, {"ok": True, "out": "3\n", "rc": 0},
                                       {"ok": False, "out": "type error", "rc": 1}]
    try:
        out = explain.verify_examples(r)
    finally:
        explain.RUN_BATCH = None
    tags = [c["tag"] for c in out["chunks"]]
    assert tags == ["[generated]", "[generated: Example ✓ ran]", "[generated: Example ✓ ran, output corrected]"]
    assert out["chunks"][2]["text"] == "7 `div` 2 gives 3" and out["chunks"][2]["claimed"] == "4"
    assert len(out["hidden_examples"]) == 1 and "didn't run" in out["hidden_examples"][0]["hidden_reason"]
    assert all("run" not in c for c in out["chunks"])


def test_without_wsl_examples_stay_labelled_not_run():
    r = {"chunks": [{"k": "claim", "text": "x", "tag": "[generated]"}, chunk("print 1 gives 1", "1")], "reteach": []}
    explain.RUN_BATCH = lambda progs: [{"ok": False, "out": "", "rc": None, "unavailable": True}]
    try:
        out = explain.verify_examples(r)
    finally:
        explain.RUN_BATCH = None
    assert out["chunks"][1]["tag"] == "[generated example, not run]" and "hidden_examples" not in out


def test_run_batch_splits_outputs(monkeypatch):
    seen = {}

    def fake_run(files, cmd, timeout=20):
        seen["files"], seen["cmd"] = files, cmd
        return {"rc": 0, "ok": True, "out": "@@START 0\n[2,4,6]\n@@END 0 0\n@@START 1\nboom\n@@END 1 1\n"}
    monkeypatch.setattr(runner, "run", fake_run)
    out = runner.run_batch([("haskell", "main = print [2,4,6]"), ("c", "int main(){return 1;}")])
    assert out[0] == {"ok": True, "out": "[2,4,6]\n", "rc": 0} and out[1]["ok"] is False and out[1]["out"] == "boom\n"
    assert set(seen["files"]) == {"Ex0.hs", "ex1.c"} and "runghc Ex0.hs" in seen["cmd"]


def test_overnight_backfill_only_at_night_and_under_the_usage_guard(monkeypatch):
    import datetime as dt
    import time
    monkeypatch.setattr(explain, "_calls", [])
    monkeypatch.setattr(explain, "RATE", {})
    v = Path(".")
    real_night = explain.night
    monkeypatch.setattr(explain, "night", lambda t=None: False)
    assert not explain._budget_ok(v, 3)
    monkeypatch.setattr(explain, "night", lambda t=None: True)
    assert not explain._budget_ok(v, 3)   # 2026-12-12: no overnight backfill at all (it spent the weekly usage)
    explain._rate({"type": "rate_limit_event", "rate_limit_info": {"rateLimitType": "five_hour", "utilization": 0.62, "status": "allowed"}})
    assert not explain._budget_ok(v, 3) and explain._budget_ok(v, 0)   # P0 (the idea you're on) still runs
    explain.RATE.clear()
    explain._rate({"type": "rate_limit_event", "rate_limit_info": {"rateLimitType": "seven_day", "utilization": 30, "status": "allowed_warning"}})
    assert not explain._budget_ok(v, 3)
    explain.RATE.clear()
    explain._calls[:] = [time.time()] * 10                              # usage unknown: at most a quarter of the hourly cap
    assert not explain._budget_ok(v, 3)
    assert real_night(dt.datetime(2026, 12, 11, 23, 30)) and real_night(dt.datetime(2026, 12, 12, 6, 59))
    assert not real_night(dt.datetime(2026, 12, 12, 7, 0))
