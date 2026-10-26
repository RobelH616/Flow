import vault_index


def make(vault, rel, text):
    f = vault / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")


def test_search_hides_schemes_and_uses_backlinks(tmp_path, monkeypatch):
    monkeypatch.setattr(vault_index, "VAULT", tmp_path)
    monkeypatch.setattr(vault_index, "DB", tmp_path / ".hub" / "v.sqlite")
    make(tmp_path, "Modules/CA/Concepts/Overflow.md", "Overflow happens when a signed addition leaves the range.")
    make(tmp_path, "Modules/CA/Concepts/Adders.md", "Adders can overflow. See [[Overflow]].")
    make(tmp_path, "Chats/2026-10-24 overflow chat.md", "**You:** what is overflow? [[Overflow]]")
    make(tmp_path, "Papers/CA/.schemes/Quiz 1 - Mark Scheme.md", "Q1 answer: overflow when carries differ")
    make(tmp_path, "Practice/CA/001-x/.tests/hidden.md", "overflow hidden case")
    make(tmp_path, "Modules/CA/Sources/lec.md", "overflow in the lecturer's own file")
    hits = vault_index.search("overflow", k=10)
    paths = [h["path"] for h in hits]
    assert not any(".schemes" in p or ".tests" in p or "Sources" in p for p in paths)
    over = next(h for h in hits if h["name"] == "Overflow")
    assert over["backlinks"] == 2 and over["kind"] == "topic"
    assert any(h["kind"] == "tutor chat" for h in hits)
    assert "[[Overflow]]" in vault_index.context("overflow")


def test_deleted_notes_drop_out(tmp_path, monkeypatch):
    monkeypatch.setattr(vault_index, "VAULT", tmp_path)
    monkeypatch.setattr(vault_index, "DB", tmp_path / ".hub" / "v.sqlite")
    make(tmp_path, "Saved/answer.md", "pointer arithmetic explained")
    assert vault_index.search("pointer")
    (tmp_path / "Saved" / "answer.md").unlink()
    assert vault_index.search("pointer") == []
