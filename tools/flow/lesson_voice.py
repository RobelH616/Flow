"""Lesson narration in a custom voice (the default is "custom", the student's choice, 2026-12-21): each speech line of
a lesson becomes one audio clip, made on this PC by tools/hub/rvc_voice.py (Piper reads it, RVC converts it; only the
converted clip is kept) inside the isolated environment .hub/voice/venv. No AI call and no spend: CPU only, at below
normal priority, about 14 s a line, so a worker runs in the background, nearest scene first, while the player waits
for a line that isn't ready (it never swaps to another voice).

Clips: .hub/voice/clips/<voice>/<id>.ogg, id = hash of the voice and the spoken text, so a line is made once and
shared by every lesson that says it. They are for the student's own listening: never in git or Obsidian.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
DEFAULT = "custom"
IDLE_S = 300            # the worker process closes after 5 idle minutes (the models take ~25 s to load again)
VOICE_RE = re.compile(r"^[a-z0-9_-]{1,40}$")


def root(vault: Path) -> Path:
    return vault / ".hub" / "voice"


def python(vault: Path) -> Path:
    return root(vault) / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def voices(vault: Path) -> list[str]:
    """Voices that can be made here: the environment is installed and the voice has a model."""
    if not python(vault).exists():
        return []
    d = root(vault) / "models"
    return sorted(x.name for x in d.iterdir() if x.is_dir() and VOICE_RE.match(x.name) and any(x.glob("*.pth"))) if d.exists() else []


def spoken(text: str) -> str:
    """What is read aloud: like the player's spoken() (maths in words-ish, no markup, no citations)."""
    t = re.sub(r"\$\$?([^$]+)\$\$?", lambda m: re.sub(r"[{}^_\\]", " ", re.sub(r"\\[a-zA-Z]+", " ", m.group(1))), str(text or ""))
    t = re.sub(r"\[[^\]]*\.(pdf|md)[^\]]*\]", "", t)
    t = re.sub(r"[*`#>]", "", t)
    return re.sub(r"\s+", " ", t).strip()


def line_id(voice: str, text: str) -> str:
    return hashlib.sha1(f"{voice}|{spoken(text)}".encode("utf-8")).hexdigest()[:16]


def clip(vault: Path, voice: str, lid: str) -> Path:
    return root(vault) / "clips" / voice / f"{lid}.ogg"


def annotate(vault: Path, lesson: dict, voice: str = DEFAULT) -> dict:
    """Give every speech action its clip id (`vid`) and whether it is ready; returns {voice, total, ready}."""
    total = ready = 0
    for sc in lesson.get("scenes", []):
        for a in sc.get("actions", []):
            if a.get("type") == "speech" and spoken(a.get("text", "")):
                a["vid"] = line_id(voice, a["text"])
                a["vready"] = clip(vault, voice, a["vid"]).exists()
                total += 1
                ready += a["vready"]
    return {"voice": voice, "total": total, "ready": ready}


def lines_from(lesson: dict, voice: str, scene: int = 0) -> list[tuple[str, str]]:
    """The lesson's speech lines from `scene` on, then the ones before it (what's watched next is made first)."""
    sc = lesson.get("scenes", [])
    order = list(range(scene, len(sc))) + list(range(0, min(scene, len(sc))))
    out, seen = [], set()
    for n in order:
        for a in sc[n].get("actions", []):
            if a.get("type") == "speech" and (t := spoken(a.get("text", ""))):
                lid = line_id(voice, a["text"])
                if lid not in seen:
                    seen.add(lid)
                    out.append((lid, t))
    return out


class Worker:
    """One background converter per voice: a long-lived rvc_voice.py --serve process fed one line at a time, so a
    newer request (another scene, another lesson) jumps the queue."""

    def __init__(self, vault: Path, voice: str, spawn=None):
        self.vault, self.voice = vault, voice
        self.queue: list[tuple[str, str]] = []
        self.failed: dict[str, str] = {}
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.proc = None
        self.thread = None
        self.current = ""
        self.spawn = spawn or self._spawn

    def _spawn(self):
        log = (root(self.vault) / "worker.log").open("a", encoding="utf-8")
        flags = 0x00004000 if os.name == "nt" else 0          # BELOW_NORMAL_PRIORITY_CLASS: marking stays quick
        p = subprocess.Popen([str(python(self.vault)), str(TOOLS / "hub" / "rvc_voice.py"), "--voice", self.voice, "--serve"],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, encoding="utf-8",
                             env={**os.environ, "STUDY_VAULT": str(self.vault), "PYTHONIOENCODING": "utf-8"}, creationflags=flags,
                             cwd=str(root(self.vault)))
        while True:   # wait for {"ready": true} (anything else on stdout is skipped)
            ln = p.stdout.readline()
            if not ln:
                raise RuntimeError("the voice worker stopped while loading (see .hub/voice/worker.log)")
            if ln.startswith("{") and '"ready"' in ln:
                return p

    def ask(self, lines: list[tuple[str, str]]):
        """Queue lines (front = most urgent), skipping ones already made or failed."""
        with self.lock:
            want = [(i, t) for i, t in lines if not clip(self.vault, self.voice, i).exists() and i not in self.failed]
            ids = {i for i, _ in want}
            self.queue = want + [q for q in self.queue if q[0] not in ids]
        if want:
            self.wake.set()
            if not self.thread or not self.thread.is_alive():
                self.thread = threading.Thread(target=self._run, daemon=True, name=f"voice-{self.voice}")
                self.thread.start()

    def pending(self) -> int:
        return len(self.queue) + (1 if self.current else 0)

    def _run(self):
        while True:
            with self.lock:
                job = self.queue.pop(0) if self.queue else None
                self.current = job[0] if job else ""
            if not job:
                self.wake.clear()
                if not self.wake.wait(IDLE_S):
                    self._close()
                    if not self.queue:
                        return
                continue
            lid, text = job
            if clip(self.vault, self.voice, lid).exists():
                continue
            try:
                if not self.proc or self.proc.poll() is not None:
                    self.proc = self.spawn()
                self.proc.stdin.write(json.dumps({"id": lid, "text": text, "out": str(clip(self.vault, self.voice, lid).parent)}) + "\n")
                self.proc.stdin.flush()
                while True:
                    ln = self.proc.stdout.readline()
                    if not ln:
                        raise RuntimeError("the voice worker stopped (see .hub/voice/worker.log)")
                    if ln.startswith("{"):
                        r = json.loads(ln)
                        if r.get("id") == lid:
                            break
                if not r.get("ok"):
                    self.failed[lid] = r.get("error", "failed")
            except Exception as e:   # noqa: BLE001
                self.failed[lid] = str(e)[:200]
                self._close()
            finally:
                self.current = ""

    def _close(self):
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            try:
                p.stdin.close()
                p.wait(10)
            except Exception:   # noqa: BLE001
                p.kill()


_workers: dict[str, Worker] = {}


def worker(vault: Path, voice: str) -> Worker:
    if voice not in _workers:
        _workers[voice] = Worker(vault, voice)
    return _workers[voice]


def ensure(vault: Path, lesson: dict, voice: str = DEFAULT, scene: int = 0) -> dict:
    """Queue the lesson's missing lines, nearest the given scene first. Returns counts."""
    if voice not in voices(vault):
        return {"voice": voice, "available": False}
    w = worker(vault, voice)
    w.ask(lines_from(lesson, voice, scene))
    st = annotate(vault, json.loads(json.dumps(lesson)), voice)
    return st | {"available": True, "pending": w.pending()}


def ready(vault: Path, voice: str, ids: list[str]) -> dict:
    w = _workers.get(voice)
    return {"ready": [i for i in ids if clip(vault, voice, i).exists()],
            "failed": {i: w.failed[i] for i in ids if w and i in w.failed}, "pending": w.pending() if w else 0}


if __name__ == "__main__":   # make a whole topic's narration now: python tools/flow/lesson_voice.py "<module>" "<topic>"
    sys.path.insert(0, str(TOOLS))
    from flow import lesson_dsl
    v = Path(os.environ.get("STUDY_VAULT") or TOOLS.parent)
    les = lesson_dsl.for_topic(v, sys.argv[1], sys.argv[2])
    print(ensure(v, les))
    while worker(v, DEFAULT).pending():
        time.sleep(5)
        print(annotate(v, json.loads(json.dumps(les))))
