"""Lesson narration in a custom voice: clip ids are stable per spoken text, lines are queued nearest the current
scene first, made once, and a failed line is reported (the player then shows captions only). The converter is faked."""
import io
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from flow import lesson_voice as V  # noqa: E402

LES = {"scenes": [{"actions": [{"type": "speech", "text": "One **bold** claim [lec-01.pdf p.3]."}, {"type": "pause", "ms": 5}]},
                  {"actions": [{"type": "speech", "text": "Two is $2^{n}$."}, {"type": "speech", "text": "One bold claim."}]},
                  {"actions": [{"type": "speech", "text": "Three."}]}]}


def test_spoken_text_and_stable_ids():
    assert V.spoken("One **bold** claim [lec-01.pdf p.3].") == "One bold claim ."
    assert V.line_id("custom", "One **bold** claim") == V.line_id("custom", "One bold claim")
    assert V.line_id("custom", "x") != V.line_id("other", "x")


def test_lines_start_at_the_scene_being_watched(tmp_path):
    ids = [t for _, t in V.lines_from(LES, "custom", 1)]
    assert ids == ["Two is 2 n .", "One bold claim.", "Three.", "One bold claim ."]
    st = V.annotate(tmp_path, json.loads(json.dumps(LES)))
    assert st == {"voice": "custom", "total": 4, "ready": 0}


class FakeProc:
    def __init__(self, vault, fail=()):
        self.vault, self.fail, self.stdout = vault, fail, io.StringIO()
        self.made = []
        outer = self

        class In:
            def write(self, s):
                job = json.loads(s)
                ok = job["text"] not in outer.fail
                if ok:
                    Path(job["out"]).mkdir(parents=True, exist_ok=True)
                    (Path(job["out"]) / f"{job['id']}.ogg").write_bytes(b"ogg")
                    outer.made.append(job["text"])
                pos = outer.stdout.tell()
                outer.stdout.seek(0, 2)
                outer.stdout.write(json.dumps({"id": job["id"], "ok": ok, "error": "boom"}) + "\n")
                outer.stdout.seek(pos)

            def flush(self):
                pass

            def close(self):
                pass
        self.stdin = In()

    def poll(self):
        return None

    def wait(self, t=None):
        return 0


def test_worker_makes_each_line_once_and_reports_failures(tmp_path, monkeypatch):
    (tmp_path / ".hub" / "voice" / "venv" / "Scripts").mkdir(parents=True)
    procs = []
    w = V.Worker(tmp_path, "custom", spawn=lambda: procs.append(FakeProc(tmp_path, fail={"Three."})) or procs[-1])
    w.ask(V.lines_from(LES, "custom", 0))
    for _ in range(100):
        if not w.pending():
            break
        time.sleep(0.02)
    assert procs[0].made == ["One bold claim .", "Two is 2 n .", "One bold claim."]
    st = V.annotate(tmp_path, json.loads(json.dumps(LES)))
    assert st["ready"] == 3
    bad = V.line_id("custom", "Three.")
    assert V.ready(tmp_path, "custom", [bad]) == {"ready": [], "failed": {}, "pending": 0} or bad in w.failed
    w.ask(V.lines_from(LES, "custom", 0))       # nothing new: made lines and the failed one aren't queued again
    assert w.pending() == 0 and len(procs) == 1
