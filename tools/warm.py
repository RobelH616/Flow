# /// script
# requires-python = ">=3.11"
# dependencies = ["faster-whisper>=1.0", "av>=12", "numpy", "wordfreq>=3.0", "fastembed>=0.4"]
# ///
"""Keeps the local models loaded, so speech-to-text and meaning-based page search answer in a second or two instead
of reloading their models every time (the Whisper speech model, the page-embedding model and the reranker).

A small HTTP service on 127.0.0.1 only (port 8766), started and watched by the Study Hub. Callers fall back to
running tools/voice.py / tools/embed.py themselves when it isn't running, so nothing depends on it.

    POST /transcribe {"path", "hint", "verbatim", "best"}           -> what tools/voice.py transcribe prints
    POST /search     {"q", "module", "k", "keyword"}         -> what tools/embed.py search prints
    GET  /health
    uv run tools/warm.py
"""
from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import embed  # noqa: E402
import voice  # noqa: E402

PORT = 8766
_speech, _search = threading.Lock(), threading.Lock()   # one job per model at a time


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body) -> None:
        data = json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send(200 if self.path == "/health" else 404, {"ok": True, "loaded": sorted(embed._loaded) + sorted(voice._loaded)})

    def do_POST(self):
        try:
            b = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            if self.path == "/transcribe":
                with _speech:
                    return self._send(200, voice.transcribe(str(b["path"]), str(b.get("hint", "")), bool(b.get("verbatim")), bool(b.get("best"))))
            if self.path == "/search":
                with _search:
                    return self._send(200, embed.rank(str(b["q"]), str(b.get("module", "")), int(b.get("k", 8)), list(b.get("keyword") or [])))
            self._send(404, {"error": "unknown"})
        except Exception as e:  # noqa: BLE001
            self._send(500, {"error": str(e)[:300]})

    def log_message(self, *a):   # quiet
        pass


def warm_up():
    """Load the models now, in the background, so the first real request is quick too."""
    try:
        embed.model(); embed.reranker(); voice.whisper(voice.FAST_MODEL); voice.whisper(voice.MODEL)
    except Exception as e:  # noqa: BLE001
        print("warm-up:", e, flush=True)


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=warm_up, daemon=True).start()
    print(f"models service on http://127.0.0.1:{PORT}", flush=True)
    srv.serve_forever()
