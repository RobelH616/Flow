"""Run: uvx --with flask --with waitress --with python-frontmatter --with fsrs==6.3.2 pytest -q tools/hub/test_journal_daily_hub.py

Flashcard reviews and study time reach Obsidian: one line each in today's Journal note, updated as the day goes on."""
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import hub  # noqa: E402

client = hub.app.test_client()


def test_card_reviews_and_study_time_in_todays_journal(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    f = tmp_path / "Progress" / "flashcards" / "reviews.jsonl"
    f.parent.mkdir(parents=True)
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    rows = [{"type": "review", "review_id": f"r{i}", "card": "c", "grade": g, "ts": now,
             "after": {"path": f"Modules/M/Concepts/{t}.md"}} for i, (g, t) in enumerate([("good", "Sets"), ("again", "Sets"), ("good", "Truth Tables")])]
    rows += [{"type": "review", "review_id": "old", "card": "c", "grade": "good", "ts": "2026-01-01T10:00:00+00:00", "after": {}},
             {"type": "undo", "review_id": "r2", "ts": now}]
    f.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    hub.journal_cards_today()
    hub.journal_cards_today()                                   # updates the same line, doesn't add another
    note = (tmp_path / "Journal" / f"{dt.date.today()}.md").read_text(encoding="utf-8")
    assert note.count("**Flashcards**") == 1 and "Reviewed 2 flashcards (1 forgotten): [[Sets]]" in note
    for _ in range(3):
        client.post("/api/activity", json={"page": "topics"})
    note = (tmp_path / "Journal" / f"{dt.date.today()}.md").read_text(encoding="utf-8")
    assert note.count("**Study time**") == 1 and "Studied for" in note
