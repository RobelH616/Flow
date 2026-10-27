import datetime as dt

import roadmap

NOTE = """---
terms:
  - {heading: "Year 1, autumn", from: "2026-09-01", to: "2026-12-31"}
---
# Roadmap

## Plan

### Year 1, autumn (Oct to Dec 2026)

- [ ] Build micrograd
- [x] Join the AI society

```
- [ ] not a task (code)
```

### Summer 2027

* [ ] Train a GPT

## Reading

- [ ] Attention Is All You Need
"""


def test_tasks_follow_headings_and_skip_code():
    ts = roadmap.tasks(NOTE)
    assert [t["text"] for t in ts] == ["Build micrograd", "Join the AI society", "Train a GPT", "Attention Is All You Need"]
    assert ts[1]["done"] and ts[0]["h3"].startswith("Year 1, autumn") and ts[3]["h2"] == "Reading" and ts[3]["h3"] == ""


def test_sections_and_current_term():
    ts = roadmap.tasks(NOTE)
    assert roadmap.sections(ts)[0] == {"h2": "Plan", "h3": "Year 1, autumn (Oct to Dec 2026)", "done": 1, "total": 2}
    meta = [{"heading": "Year 1, autumn", "from": "2026-09-01", "to": "2026-12-31"}, {"heading": "Summer 2027", "from": "2027-07-01", "to": "2027-09-14"}]
    out, now = roadmap.terms(meta, ts, dt.date(2026, 10, 26))
    assert now == "Year 1, autumn" and out[0]["state"] == "now" and out[1]["state"] == "ahead"
    assert (out[0]["done"], out[0]["total"], out[1]["total"]) == (1, 2, 1)


def test_toggle_keeps_crlf_and_refuses_stale_text(tmp_path):
    p = tmp_path / "Roadmap.md"
    p.write_bytes(NOTE.replace("\n", "\r\n").encode())
    roadmap.toggle(p, 2, "Train a GPT", True)
    raw = p.read_bytes().decode()
    assert "* [x] Train a GPT\r\n" in raw and "\n- [ ]" not in raw.replace("\r\n", "")
    try:
        roadmap.toggle(p, 0, "Something else", True)
        assert False
    except roadmap.Conflict:
        pass
    roadmap.toggle(p, 1, "Join the AI society", False)
    assert "- [ ] Join the AI society" in p.read_text()
