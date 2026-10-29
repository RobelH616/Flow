# /// script
# requires-python = ">=3.11"
# dependencies = ["faster-whisper>=1.0", "av>=12", "numpy", "wordfreq>=3.0"]
# ///
"""Speech to text on this PC, for speaking answers (flashcards, papers, the tutor) and teach-backs.

faster-whisper (MIT) runs OpenAI's Whisper model (MIT) locally on the CPU: the recording never leaves the PC and
costs no Claude usage. The model ("small.en", ~460 MB) downloads once from Hugging Face on first use, into the
normal Hugging Face cache. Course words (topic names) are given to it as a hint so technical terms come out right.

    uv run tools/voice.py transcribe recording.webm [--hint "Karnaugh Maps, two's complement"]   # prints JSON
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
MODEL = os.environ.get("HUB_WHISPER_MODEL", "small.en")


def decode(path: str):
    """Any recording (browser webm/ogg, phone m4a, wav) → 16 kHz mono float samples, with PyAV. faster-whisper's own
    decoder passes an option newer PyAV versions removed, so it isn't used."""
    import av
    import numpy as np
    chunks = []
    with av.open(path) as c:
        res = av.AudioResampler(format="s16", layout="mono", rate=16000)
        for frame in c.decode(audio=0):
            chunks += [f.to_ndarray() for f in res.resample(frame)]
        chunks += [f.to_ndarray() for f in res.resample(None)]
    return (np.concatenate(chunks, axis=1).flatten().astype(np.float32) / 32768.0) if chunks else np.zeros(0, np.float32)


def vocabulary(hint: str, limit: int = 600) -> str:
    """The words worth priming the model with. The hint is "<topic> || <topic name> | <topic name> | …" (or plain
    words): the topic first, then the rarest words in the course's topic names by everyday-English frequency
    (wordfreq, MIT): "Karnaugh", "Verilog", "malloc" are what gets misheard, "function" and "number" never are."""
    import re
    from wordfreq import zipf_frequency
    topic, _, pool = hint.partition(" || ") if " || " in hint else ("", "", hint)
    topic = topic.strip()
    words = {}
    for w in re.findall(r"[A-Za-z][A-Za-z'+#]{2,}", pool):
        words.setdefault(w.lower(), w)
    rare = sorted(words.values(), key=lambda w: zipf_frequency(w.lower(), "en"))
    out = topic
    for w in rare:
        if zipf_frequency(w.lower(), "en") > 4.2 or len(out) + len(w) > limit:
            break   # common English words don't need priming
        if w.lower() not in out.lower():
            out += (", " if out else "") + w
    return out


_loaded: dict = {}   # loads once per process (tools/warm.py keeps one running, so later recordings skip the load)


FAST_MODEL = os.environ.get("HUB_WHISPER_FAST", "base.en")   # dictation: 2x faster, still right on course words


def whisper(name: str = MODEL):
    """8 threads: more (this PC has 22, many are hyperthreads) measured slower."""
    if name not in _loaded:
        from faster_whisper import WhisperModel
        _loaded[name] = WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=min(8, os.cpu_count() or 4))
    return _loaded[name]


def transcribe(path: str, hint: str = "", verbatim: bool = False, best: bool = False) -> dict:
    """best (teach-backs, interviews): the more accurate small.en with a longer vocabulary hint. Otherwise (speaking
    an answer or a chat message) base.en with a short hint: ~2 s instead of ~6 s for a 12 s recording (measured)."""
    t = time.time()
    best = best or verbatim
    name = MODEL if best else FAST_MODEL
    vocab = vocabulary(hint, 600 if best else 300)
    model = whisper(name)
    # verbatim (interview practice): Whisper normally drops "um"/"uh"; a prompt written with fillers keeps them, so the
    # delivery feedback can count them honestly
    prompt = ("Umm, so, uh, I think, like, you know, I'd say, hmm, basically, sort of... " + (vocab or "")) if verbatim \
        else (f"A computer science student explaining: {vocab}." if vocab else None)
    segments, info = model.transcribe(decode(path), language="en", beam_size=5, vad_filter=not verbatim,
                                      initial_prompt=prompt)
    text = " ".join(s.text.strip() for s in segments).strip()
    return {"text": text, "seconds": round(info.duration, 1), "took": round(time.time() - t, 1), "model": name}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    tr = sub.add_parser("transcribe")
    tr.add_argument("path")
    tr.add_argument("--hint", default="")
    tr.add_argument("--verbatim", action="store_true", help="keep filler words (interview practice)")
    tr.add_argument("--best", action="store_true", help="the more accurate model (teach-backs, interviews)")
    a = ap.parse_args()
    print(json.dumps(transcribe(a.path, a.hint, a.verbatim, a.best)))
