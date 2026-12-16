"""Per-request step timings for Flow's card endpoints, appended to .hub/flow/timing.log (one line per request:
total ms and the ms of each instrumented step). wrap() instruments a module function in place; request() collects."""
from __future__ import annotations

import functools
import json
import threading
import time
from contextlib import contextmanager
from pathlib import Path

_local = threading.local()


def wrap(mod, name: str, label: str | None = None) -> None:
    fn = getattr(mod, name, None)
    if fn is None or getattr(fn, "_timed", False):
        return
    label = label or f"{mod.__name__.split('.')[-1]}.{name}"

    @functools.wraps(fn)
    def inner(*a, **k):
        steps = getattr(_local, "steps", None)
        if steps is None or getattr(_local, "depth", 0):   # outside a request, or nested inside a timed step
            return fn(*a, **k)
        _local.depth = 1
        t = time.perf_counter()
        try:
            return fn(*a, **k)
        finally:
            _local.depth = 0
            steps[label] = steps.get(label, 0.0) + (time.perf_counter() - t) * 1000
    inner._timed = True
    setattr(mod, name, inner)


@contextmanager
def request(vault: Path, endpoint: str):
    _local.steps, _local.depth = {}, 0
    t = time.perf_counter()
    try:
        yield
    finally:
        total = (time.perf_counter() - t) * 1000
        steps, _local.steps = _local.steps, None
        try:
            f = vault / ".hub" / "flow" / "timing.log"
            f.parent.mkdir(parents=True, exist_ok=True)
            with f.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "endpoint": endpoint, "ms": round(total),
                                     "steps": {k: round(v) for k, v in sorted(steps.items(), key=lambda kv: -kv[1])}}) + "\n")
        except OSError:
            pass


def instrument() -> None:
    """The steps worth timing on Enter: state load/save, the day plan, the lecture plan (gather, dedupe, triage), card
    building, PDF crops and any AI call."""
    from . import explain, lecture, planner, study, triage, wsblock, worksheets, adapt
    for mod, names in ((study, ["load", "save", "chunks_for", "_ws_sheets", "_worksheet", "_lecturequiz", "_skim"]),
                       (planner, ["today", "settings"]), (triage, ["entries"]), (lecture, ["merge", "trim"]),
                       (wsblock, ["items", "image", "count", "region_text"]), (worksheets, ["_text"]),
                       (explain, ["stream_claude", "request"]), (adapt, ["tailor"])):
        for n in names:
            wrap(mod, n)


def begin() -> None:
    _local.steps, _local.depth, _local.t0 = {}, 0, time.perf_counter()


def end(vault: Path, endpoint: str) -> None:
    steps = getattr(_local, "steps", None)
    if steps is None:
        return
    total = (time.perf_counter() - _local.t0) * 1000
    _local.steps = None
    try:
        f = vault / ".hub" / "flow" / "timing.log"
        f.parent.mkdir(parents=True, exist_ok=True)
        with f.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "endpoint": endpoint, "ms": round(total),
                                 "steps": {k: round(v) for k, v in sorted(steps.items(), key=lambda kv: -kv[1]) if v >= 1}}) + "\n")
    except OSError:
        pass
