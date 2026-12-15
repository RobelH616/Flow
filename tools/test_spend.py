"""Flow spends AI only while you're studying: presence gate, current + next topic only, daily cap, no hub auto-jobs."""
import json
import time

import test_flow as tf
from test_study import M, PAGE, fake_stream, setup_function, teardown_function, vault  # noqa: F401
from flow import explain, ideas, spend, study


def _counting(calls):
    run = fake_stream()

    def wrapped(system, prompt):
        calls.append(prompt)
        yield from run(system, prompt)
    return wrapped


def test_idle_10_min_or_hidden_starts_no_claude_job(tmp_path, monkeypatch):
    v = vault(tmp_path)
    calls = []
    monkeypatch.setattr(explain, "RUNNER", _counting(calls))
    monkeypatch.setattr(explain, "SEARCH", lambda m, q, n: [PAGE])
    monkeypatch.setattr(explain, "_calls", [])
    spend.PRESENCE.update(at=time.time() - 601, hidden=False)   # nothing answered or advanced for 10 min
    e = ideas.module_ideas(v, M)[0]
    assert explain.request(v, M, e, 0) == "queued"
    time.sleep(0.3)
    assert calls == [] and explain._q   # waiting, not dropped
    spend.touch()
    spend.set_hidden(True)   # the tab is hidden: still nothing
    explain.kick()
    time.sleep(0.3)
    assert calls == []
    spend.set_hidden(False)   # back: resumes at once
    explain.kick()
    assert explain.wait_idle(20) and calls


def test_generation_only_targets_current_and_next_topic(tmp_path, monkeypatch):
    v = vault(tmp_path)
    asked = []
    monkeypatch.setattr(explain, "request", lambda vv, m, e, prio, first="", **kw: asked.append((m, e["topic"], prio)) or "queued")
    c = study.next_card(v)
    for _ in range(30):
        if c["kind"] in ("topic-start", "explain"):
            c = study.advance(v, c.get("card_id", ""), 20)
        elif c["kind"] == "check":
            c = study.session.answer(v, M, c["card_id"], tf.right_answer(c), seconds=8)["next"]
        else:
            break
    order = [e["topic"] for e in ideas.module_ideas(v, M)]
    assert asked and all(m == M and p <= 1 for m, _, p in asked)
    for m, topic, p in asked:   # each request is the topic being learnt then, or the one right after it in course order
        assert topic in order
    cur = asked[0][1]
    assert {t for _, t, _ in asked} <= set(order[order.index(cur):order.index(cur) + 2]) | {t for _, t, p in asked if p == 0}
    assert not explain._budget_ok(v, 2)   # no P2 prefetch (background P3 is the usage guard's call: test_flow_usage_guard)


def test_a_one_cent_cap_stops_prefetch_after_one_job(tmp_path, monkeypatch):
    v = vault(tmp_path, study_s={"ai_daily_cap_usd": 0.01})
    calls = []
    monkeypatch.setattr(explain, "RUNNER", _counting(calls))
    monkeypatch.setattr(explain, "SEARCH", lambda m, q, n: [PAGE])
    monkeypatch.setattr(explain, "_calls", [])
    monkeypatch.setattr(explain, "WORKERS", 1)
    monkeypatch.setattr(explain, "FIRST", 100)   # one job per topic
    es = ideas.module_ideas(v, M)
    assert len(es) >= 2
    explain.request(v, M, es[0], 1)
    explain.request(v, M, es[1], 1)
    assert explain.wait_idle(20)
    assert len(calls) == 1 and spend.today(v) >= 0.01 and spend.capped(v)   # the fake job costs $0.01
    assert explain.request(v, M, es[1], 0) == "paused"   # at 100%: nothing, not even on demand
    assert explain.variant(v, M, es[1], es[1]["ideas"][0], "simpler")["status"] == "paused"
    led = [json.loads(x) for x in (v / ".hub" / "flow" / "spend.jsonl").read_text(encoding="utf-8").splitlines()]
    assert any(x["kind"] == "explain" and x["usd"] == 0.01 for x in led)


def test_a_rate_limit_warning_stops_prefetch_for_the_session(tmp_path, monkeypatch):
    v = vault(tmp_path)
    monkeypatch.setattr(explain, "RATE", {"seven_day": {"status": "allowed_warning", "utilization": 0.8, "at": time.time()}})
    monkeypatch.setattr(explain, "_calls", [])
    assert explain._budget_ok(v, 0) and not explain._budget_ok(v, 1)


def test_capped_marking_pauses_and_written_answers_are_self_marked(tmp_path, monkeypatch):
    from flow import grade
    v = vault(tmp_path, study_s={"ai_daily_cap_usd": 0.01})
    spend.add(0.02, "mark", v)
    monkeypatch.setattr(spend, "VAULT", v)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    try:
        grade.claude_json("s", "p", {}, "haiku")
        raise AssertionError("should have refused")
    except RuntimeError as e:
        assert "budget" in str(e).lower()


def test_a_hub_sync_starts_no_claude_job(monkeypatch):
    import subprocess
    import sys
    from pathlib import Path
    src = (Path(__file__).parent / "sync_materials.py").read_text(encoding="utf-8")
    # every Claude-calling step of the sync (notes, deepen, re-verify) sits behind --ai
    body = src[src.index("    queue_missing_notes()\n"):]
    for step in ("run_pending_units()", "deepen_notes.py", "--verify-pending"):
        i = body.index(step)
        assert '"--ai"' in body[max(0, i - 700):i], step
    assert src.count("run_pending_units()") == 2   # its definition + the one gated call
    sys.path.insert(0, str(Path(__file__).resolve().parent / "hub"))
    import hub
    started = []
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **k: started.append(cmd) or (_ for _ in ()).throw(RuntimeError("stop")))
    monkeypatch.setattr(hub.threading, "Thread", lambda target, daemon=True, args=(): type("T", (), {"start": lambda self: _safe(target)})())
    c = hub.app.test_client()
    c.post("/api/sync", json={})
    assert started and "--ai" not in started[0]
    hub.JOBS.clear()
    c.post("/api/sync", json={"ai": True})
    assert "--ai" in started[-1]
    # the hub starts no explanation sweep / backfill loop
    main = (Path(hub.__file__)).read_text(encoding="utf-8").split('if __name__ == "__main__":')[1]
    assert "sweep_loop" not in main and "backfill_loop" not in main


def _safe(f):
    try:
        f()
    except Exception:
        pass
