"""Lesson narration in a custom voice, made on this PC: Piper reads each line (a hidden first pass), then an RVC model
converts it to the chosen voice. Only the converted audio is kept. Runs inside the isolated environment
.hub/voice/venv (PyTorch CPU, rvc-python, Piper); the hub calls it as a subprocess (flow/lesson_voice.py).

Voices live in .hub/voice/models/<name>/ (one .pth + optional .index); settings per voice in voice.json there:
  {"piper": "<path under .hub/voice/piper>", "f0up_key": 0, "index_rate": 0.75, "protect": 0.33}

    .hub/voice/venv/Scripts/python.exe tools/hub/rvc_voice.py --voice custom --lines lines.json --out <dir>
lines.json: [{"id": "...", "text": "..."}]; writes <dir>/<id>.ogg (Opus) for each line and prints one JSON line each.
--serve: stay running and read one JSON line {"id", "text", "out"} at a time from stdin (the hub's worker: the
models load once), answering each with one JSON line.
The clips are for the student's own listening: they stay in .hub/ (not in git, not in Obsidian).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
VOICE = Path(os.environ.get("STUDY_VAULT") or HERE.parents[1]) / ".hub" / "voice"


def setup(voice: str):
    sys.path.insert(0, str(HERE / "rvc_shim"))          # fairseq stand-in (see rvc_shim/fairseq/__init__.py)
    os.environ.setdefault("RVC_HUBERT_DIR", str(VOICE / "base" / "hubert_base"))
    import contextlib
    import io
    from piper import PiperVoice
    from rvc_python.infer import RVCInference
    mdir = VOICE / "models" / voice
    cfg = {"piper": "piper/en/en_US/ryan/high/en_US-ryan-high.onnx", "f0up_key": 0, "index_rate": 0.75, "protect": 0.33,
           "f0method": "rmvpe"}
    if (mdir / "voice.json").exists():
        cfg |= json.loads((mdir / "voice.json").read_text(encoding="utf-8"))
    with contextlib.redirect_stdout(io.StringIO()):     # the library prints progress: keep stdout for our JSON lines
        rvc = RVCInference(models_dir=str(VOICE / "models"), device="cpu:0")
        rvc.load_model(voice)
        rvc.set_params(f0method=cfg["f0method"], f0up_key=cfg["f0up_key"], index_rate=cfg["index_rate"], protect=cfg["protect"])
    return PiperVoice.load(str(VOICE / cfg["piper"])), rvc


def to_ogg(wav_path: Path, out: Path):
    """16-bit wav -> Opus in Ogg (about a tenth of the size), with PyAV (already in the environment)."""
    import av
    with av.open(str(wav_path)) as src, av.open(str(out), "w", format="ogg") as dst:
        st = dst.add_stream("libopus", rate=48000)
        st.bit_rate = 48000
        st.layout = "mono"
        rs = av.AudioResampler(format="s16", layout="mono", rate=48000)
        for frame in src.decode(audio=0):
            for f in rs.resample(frame):
                for p in st.encode(f):
                    dst.mux(p)
        for f in rs.resample(None):
            for p in st.encode(f):
                dst.mux(p)
        for p in st.encode(None):
            dst.mux(p)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--voice", default="custom")
    ap.add_argument("--lines")
    ap.add_argument("--out")
    ap.add_argument("--serve", action="store_true")
    a = ap.parse_args()
    piper, rvc = setup(a.voice)
    tmp = Path(tempfile.mkdtemp(prefix="rvc-"))

    def one(line_id: str, text: str, out: Path) -> dict:
        target = out / f"{line_id}.ogg"
        if target.exists():
            return {"id": line_id, "ok": True, "cached": True}
        t0 = time.time()
        try:
            out.mkdir(parents=True, exist_ok=True)
            raw, conv = tmp / "raw.wav", tmp / "conv.wav"
            with wave.open(str(raw), "wb") as wf:
                piper.synthesize_wav(text, wf)
            import contextlib
            import io
            with contextlib.redirect_stdout(io.StringIO()):
                rvc.infer_file(str(raw), str(conv))
            to_ogg(conv, target.with_suffix(".part"))
            target.with_suffix(".part").replace(target)
            return {"id": line_id, "ok": True, "s": round(time.time() - t0, 1)}
        except Exception as e:   # noqa: BLE001  (one bad line mustn't stop the lesson)
            return {"id": line_id, "ok": False, "error": str(e)[:300]}

    if a.serve:
        print(json.dumps({"ready": True}), flush=True)
        for raw_line in sys.stdin:
            try:
                job = json.loads(raw_line)
            except ValueError:
                continue
            print(json.dumps(one(str(job["id"]), str(job["text"]), Path(job["out"]))), flush=True)
        return
    for ln in json.loads(Path(a.lines).read_text(encoding="utf-8")):
        print(json.dumps(one(ln["id"], ln["text"], Path(a.out))), flush=True)


if __name__ == "__main__":
    main()
