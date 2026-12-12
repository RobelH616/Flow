"""Senku's voice: a calm British male voice made on this PC (nothing is sent anywhere).

Piper (piper-tts 1.8.0, GPL-3.0, run as its own program through uv) with the "Alan" British English voice
(rhasspy/piper-voices, en_GB-alan-medium, 63 MB, in tools/.cache/piper/, downloaded on first use). Spoken a touch
quicker than the voice's natural pace (PACE). The voice is kept loaded by a small
server on this PC (port 8767, started on first use: about 8 s to load, then about a second a sentence, ~300 MB).

    python tools/senku_voice.py "Right then, let's have a look."  out.wav
"""
from __future__ import annotations
import os

import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
DIR = VAULT / "tools" / ".cache" / "piper"
VOICE = "en_GB-alan-medium"
BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_GB/alan/medium/"
PIPER = "piper-tts==1.8.0"
MAX_CHARS = 1500


def ensure_voice() -> Path:
    DIR.mkdir(parents=True, exist_ok=True)
    for name in (VOICE + ".onnx", VOICE + ".onnx.json"):
        f = DIR / name
        if not f.exists() or f.stat().st_size < 1000:
            req = urllib.request.Request(BASE + name, headers={"User-Agent": "study-hub-setup"})
            with urllib.request.urlopen(req, timeout=300) as r:
                data = r.read()
            tmp = f.with_suffix(f.suffix + ".part")
            tmp.write_bytes(data)
            tmp.replace(f)
    return DIR / (VOICE + ".onnx")


PORT = 8767
PACE = 0.88       # below 1 is faster than the voice's natural pace (the student found 1.08 too slow)
_starting = {"proc": None}


def _ask_server(text: str, timeout: float = 60) -> bytes:
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/speak", data=text.encode("utf-8"), method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def warm() -> bool:
    """Start the voice server if it isn't running (loading the voice takes about 8 seconds; after that a sentence
    takes about one). Returns True if it is already answering."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/ok", timeout=2):
            return True
    except OSError:
        pass
    p = _starting["proc"]
    if p is None or p.poll() is not None:
        ensure_voice()
        uv = shutil.which("uv") or str(Path.home() / ".local" / "bin" / "uv.exe")
        _starting["proc"] = subprocess.Popen([uv, "tool", "run", "--from", PIPER, "python", str(Path(__file__).resolve()), "--serve"],
                                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=str(VAULT),
                                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return False


def speak(text: str, wait: float = 30) -> bytes:
    """WAV audio of the text, from the voice server (started here if needed). Raises RuntimeError if the voice can't
    be made in time; the page then falls back to a voice installed on the PC."""
    import time
    text = " ".join(text.split())[:MAX_CHARS]
    if not text:
        raise RuntimeError("nothing to say")
    until = time.time() + wait
    while not warm():
        if time.time() > until:
            raise RuntimeError("the voice is still starting")
        time.sleep(1)
    try:
        return _ask_server(text)
    except OSError as e:
        raise RuntimeError(f"voice failed: {e}") from e


def serve():
    """The voice, loaded once and kept (run through `uv tool run --from piper-tts==1.8.0 python tools/senku_voice.py --serve`).
    Listens on this PC only."""
    import io
    import wave
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from piper import PiperVoice, SynthesisConfig
    voice = PiperVoice.load(str(ensure_voice()))
    cfg = SynthesisConfig(length_scale=PACE, noise_scale=0.5, noise_w_scale=0.7)

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(200); self.end_headers(); self.wfile.write(b"ok")

        def do_POST(self):
            text = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8", "replace")[:MAX_CHARS]
            buf = io.BytesIO()
            with wave.open(buf, "wb") as w:
                voice.synthesize_wav(text, w, syn_config=cfg)
            self.send_response(200); self.send_header("Content-Type", "audio/wav"); self.end_headers()
            self.wfile.write(buf.getvalue())

    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()


if __name__ == "__main__":
    if "--serve" in sys.argv:
        serve()
    else:
        data = speak(sys.argv[1])
        Path(sys.argv[2] if len(sys.argv) > 2 else "senku.wav").write_bytes(data)
        print(len(data) // 1024, "KB")
