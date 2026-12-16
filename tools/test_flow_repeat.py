"""Enter never brings back the card you just had (study and review)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from flow import study


def test_next_card_never_repeats_the_same_card(tmp_path, monkeypatch):
    st = {"ideas": {}, "session": {}, "topics": {}, "modules": {}, "days": {}}
    monkeypatch.setattr(study, "load", lambda v: st)
    monkeypatch.setattr(study, "save", lambda v, s: None)
    monkeypatch.setattr(study, "_inherit_merged", lambda v, s: None)
    seq = [{"kind": "explain", "iid": "a", "chunk": 1, "card_id": "1"}, {"kind": "explain", "iid": "a", "chunk": 1, "card_id": "2"},
           {"kind": "explain", "iid": "b", "chunk": 1, "card_id": "3"}]
    monkeypatch.setattr(study, "_choose", lambda v, st_, s, t: seq.pop(0))
    first = study.next_card(tmp_path, "")
    second = study.next_card(tmp_path, "")
    assert first["iid"] == "a" and second["iid"] == "b"
    assert st["ideas"]["a"]["taught"]                                   # the stuck idea was moved past
    assert "same card twice" in (tmp_path / ".hub" / "flow" / "repeat.log").read_text(encoding="utf-8")
