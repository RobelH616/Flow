"""Run: uvx pytest -q tools/test_senku_voice.py"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import senku_voice  # noqa: E402


def test_speak_tidies_the_text_and_asks_the_local_voice_server(monkeypatch):
    seen = {}

    def ask(text, timeout=60):
        seen["text"] = text
        return b"RIFFdata"
    monkeypatch.setattr(senku_voice, "warm", lambda: True)
    monkeypatch.setattr(senku_voice, "_ask_server", ask)
    assert senku_voice.speak("  Right   then,\nboss. " + "x" * 3000) == b"RIFFdata"
    assert seen["text"].startswith("Right then, boss.") and len(seen["text"]) == senku_voice.MAX_CHARS


def test_failures_raise_so_the_page_can_fall_back(monkeypatch):
    with pytest.raises(RuntimeError, match="nothing to say"):
        senku_voice.speak("   ")
    monkeypatch.setattr(senku_voice, "warm", lambda: False)
    with pytest.raises(RuntimeError, match="still starting"):
        senku_voice.speak("hello", wait=0)

    def down(text, timeout=60):
        raise OSError("connection refused")
    monkeypatch.setattr(senku_voice, "warm", lambda: True)
    monkeypatch.setattr(senku_voice, "_ask_server", down)
    with pytest.raises(RuntimeError, match="voice failed"):
        senku_voice.speak("hello")
