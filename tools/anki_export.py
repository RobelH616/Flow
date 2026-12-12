# /// script
# requires-python = ">=3.11"
# dependencies = ["genanki>=0.13", "fsrs==6.3.2"]
# ///
"""Export every flashcard in the vault to an Anki deck (.apkg), one sub-deck per module.

For reviewing on the phone (AnkiDroid / AnkiMobile) away from the hub's Wi-Fi. Each card keeps a stable id, so
importing a newer export updates cards instead of duplicating them. Reviews done in Anki stay in Anki: the hub's
FSRS schedule is separate.

    uv run tools/anki_export.py [out.apkg]        # default: Progress/flashcards/Uni Vault.apkg
"""
from __future__ import annotations
import os

import html
import re
import sys
from pathlib import Path

import genanki

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
sys.path.insert(0, str(VAULT / "tools" / "hub"))

MODEL = genanki.Model(
    1716102345, "Uni Vault card",
    fields=[{"name": "Front"}, {"name": "Back"}, {"name": "Topic"}, {"name": "Module"}, {"name": "Source"}],
    templates=[{"name": "Card", "qfmt": '<div class="topic">{{Module}} · {{Topic}}</div><div class="q">{{Front}}</div>',
                "afmt": '{{FrontSide}}<hr id="answer"><div class="a">{{Back}}</div><div class="src">{{Source}}</div>'}],
    css=".card{font-family:system-ui,sans-serif;font-size:19px;text-align:left;max-width:640px;margin:auto}"
        ".topic{font-size:12px;color:#888;margin-bottom:10px}.src{font-size:11px;color:#999;margin-top:14px}"
        "code{font-family:Consolas,monospace;background:#f2f2f2;padding:0 3px;border-radius:3px}",
)


def to_html(md: str) -> str:
    """Card text is one line of markdown: keep `code`, **bold** and $maths$ (Anki renders \\( \\) with MathJax)."""
    # Obsidian's rule for inline maths: no space just inside the $s, and no digit right after the closing $
    # (so Verilog's "$display ... $monitor" or prices like "$5 and $6" stay text)
    parts = re.split(r"(`[^`]+`|\$\$[^$]+\$\$|\$(?=\S)[^$]*?(?<=\S)\$(?!\d))", md)
    out = []
    for p in parts:
        if p.startswith("`") and p.endswith("`") and len(p) > 1:
            out.append(f"<code>{html.escape(p[1:-1])}</code>")
        elif p.startswith("$$"):
            out.append(r"\[" + html.escape(p[2:-2]) + r"\]")
        elif p.startswith("$") and len(p) > 1:
            out.append(r"\(" + html.escape(p[1:-1]) + r"\)")
        else:
            out.append(re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", html.escape(p)))
    return "".join(out)


def deck_id(name: str) -> int:
    return 1_900_000_000 + sum(ord(c) * (i + 1) for i, c in enumerate(name)) % 90_000_000


def main():
    import srs  # the hub's own card scanner, so Anki gets exactly the cards the hub reviews
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else VAULT / "Progress" / "flashcards" / "Uni Vault.apkg"
    cards = srs.Deck(VAULT).scan()
    decks: dict[str, genanki.Deck] = {}
    for c in cards:
        d = decks.setdefault(c["module"], genanki.Deck(deck_id(c["module"]), f"Uni Vault::{c['module']}"))
        tag = re.sub(r"[^A-Za-z0-9_-]+", "_", c["concept"])[:60]
        d.add_note(genanki.Note(model=MODEL, guid=c["id"], tags=[tag, "reverse"] if c["reverse"] else [tag],
                                fields=[to_html(c["q"]), to_html(c["a"]), html.escape(c["concept"]),
                                        html.escape(c["module"]), html.escape(c["path"])]))
    out.parent.mkdir(parents=True, exist_ok=True)
    genanki.Package(list(decks.values())).write_to_file(str(out))
    print(f"{len(cards)} cards in {len(decks)} decks → {out}")


if __name__ == "__main__":
    main()
