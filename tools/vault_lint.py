"""Vault health check: broken links, orphan notes and notes not touched for a long time. READ-ONLY.

It only reports. It never writes, renames or fixes anything in the vault (tools/test_vault_lint.py checks that every
file's bytes and modification time are unchanged after a run), so the student decides what to do about each item.

    python tools/vault_lint.py [--stale-days N] [--json]

broken   a [[wikilink]], ![[embed]] or [markdown](link.md) whose file doesn't exist (links in code and comments
         are ignored; links in frontmatter count, as they do in Obsidian)
orphans  topic notes, lecture notes, book notes and saved explanations that no other note links to
stale    topic and lecture notes not changed for more than --stale-days (default 120): the later of the file's
         modification time and its `updated:` / `last_tested:` / `studied:` date

The idea of a lint pass over a notes wiki is from the "LLM Wiki" pattern; written for this vault by Codex
(delegated) and reviewed, no code copied from anywhere.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path


EXCLUDED_TOP = {"tools", "node_modules", "Coding", "Projects", "Practice", "Templates", "00 Inbox"}
WIKI = re.compile(r"!?\[\[([^\[\]]*)\]\]")
MARKDOWN = re.compile(r"(?<!!)\[[^\]]*\]\(([^)]+)\)")
FENCE = re.compile(r"^\s*(```|~~~)")
INLINE = re.compile(r"`[^`]*`")
DATE = re.compile(r"^\s*(updated|last_tested|studied)\s*:\s*[\"']?(\d{4}-\d{2}-\d{2})", re.M)


def _visible(path: Path, vault: Path) -> bool:
    return not any(part.startswith(".") for part in path.relative_to(vault).parts[:-1])


def _notes(vault: Path) -> list[Path]:
    return [p for p in vault.rglob("*.md") if _visible(p, vault)
            and p.relative_to(vault).parts[0] not in EXCLUDED_TOP
            and p.relative_to(vault).as_posix() != "CLAUDE.md"]   # instructions for Claude, with example links


def _frontmatter(text: str) -> str:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return ""
    for index, line in enumerate(lines[1:], 1):
        if line.strip() in {"---", "..."}:
            return "\n".join(lines[1:index])
    return ""


def _links(text: str) -> list[tuple[str, int, bool]]:
    """Return link targets, retaining links in frontmatter but not code/comments."""
    result: list[tuple[str, int, bool]] = []
    fenced = False
    comment = False
    frontmatter = text.startswith("---\n") or text.startswith("---\r\n")
    for number, raw in enumerate(text.splitlines(), 1):
        if frontmatter and number > 1 and raw.strip() in {"---", "..."}:
            frontmatter = False
            continue
        if FENCE.match(raw):
            fenced = not fenced
            continue
        if fenced:
            continue
        line = raw
        if comment:
            if "-->" not in line:
                continue
            line = line.split("-->", 1)[1]
            comment = False
        while "<!--" in line:
            before, rest = line.split("<!--", 1)
            if "-->" not in rest:
                line = before
                comment = True
                break
            line = before + rest.split("-->", 1)[1]
        if not frontmatter:
            line = INLINE.sub("", line)
        result.extend((match.group(1), number, True) for match in WIKI.finditer(line))
        result.extend((match.group(1), number, False) for match in MARKDOWN.finditer(line))
    return result


def _target(value: str, wiki: bool) -> str:
    value = value.strip()
    if wiki:
        value = value.replace("\\|", "|").split("|", 1)[0].strip()   # in a table the alias bar is written \|
    else:
        value = value.split(maxsplit=1)[0]
    return value.split("#", 1)[0].strip().replace("\\", "/")


def lint(vault: Path, today: dt.date | None = None, stale_days: int = 120) -> dict:
    """Inspect *vault* without modifying it and return deterministic lint results."""
    vault = vault.resolve()
    today = today or dt.date.today()
    notes = _notes(vault)
    files = [p for p in vault.rglob("*") if p.is_file() and _visible(p, vault)]
    relative = {p: p.relative_to(vault).as_posix() for p in files}
    by_name: dict[str, list[Path]] = {}
    for p in files:   # a note answers to "Name.md" and to "Name" (names may contain dots: "Mealy vs. Moore ...")
        by_name.setdefault(p.name.casefold(), []).append(p)
        if p.suffix.casefold() == ".md":
            by_name.setdefault(p.stem.casefold(), []).append(p)
            if p.stem != p.stem.strip():   # "Title .md" (a title cut at a space): Obsidian trims the link, so match trimmed
                by_name.setdefault(p.stem.strip().casefold(), []).append(p)
                by_name.setdefault(p.stem.strip().casefold() + ".md", []).append(p)

    def resolve(raw: str, wiki: bool) -> Path | None:
        target = _target(raw, wiki)
        if not target or "{{" in target or "<" in target:
            return None
        low = target.casefold().lstrip("/")
        if low.startswith(("http://", "https://", "mailto:", "#/", "/file/", "/static/")):
            return None
        if "/" not in low:
            matches = by_name.get(low, [])
        else:
            matches = [p for p in by_name.get(low.rsplit("/", 1)[1], [])
                       if any(r == w or r.endswith("/" + w)
                              for r in (relative[p].casefold(), (relative[p][:-len(p.name)] + p.stem.strip() + p.suffix).casefold())
                              for w in (low, low + ".md"))]
        return sorted(matches, key=lambda p: relative[p].casefold())[0] if matches else None

    broken: list[dict] = []
    inbound: set[Path] = set()
    for note in notes:
        text = note.read_text(encoding="utf-8", errors="replace")
        for raw, line, wiki in _links(text):
            target = _target(raw, wiki)
            if target == "":
                continue
            found = resolve(raw, wiki)
            if found is None:
                ignored = ("{{" in target or "<" in target or
                           target.casefold().startswith(("http://", "https://", "mailto:", "#/", "/file/", "/static/")))
                if not ignored:
                    broken.append({"note": relative[note], "link": raw, "line": line})
            elif found in notes and found != note:
                inbound.add(found)

    def important(note: Path) -> bool:
        parts = Path(relative[note]).parts
        return ((len(parts) >= 3 and parts[0] == "Modules" and parts[2] in {"Concepts", "Lectures"}) or
                parts[:2] == ("Library", "Notes") or parts[:2] == ("Saved", "Explanations"))

    orphans = [{"note": relative[p]} for p in notes if important(p) and p not in inbound]
    stale: list[dict] = []
    for note in notes:
        parts = Path(relative[note]).parts
        if not (len(parts) >= 3 and parts[0] == "Modules" and parts[2] in {"Concepts", "Lectures"}):
            continue
        changed = dt.datetime.fromtimestamp(note.stat().st_mtime).date()
        for match in DATE.finditer(_frontmatter(note.read_text(encoding="utf-8", errors="replace"))):
            try:
                changed = max(changed, dt.date.fromisoformat(match.group(2)))
            except ValueError:
                pass
        days = (today - changed).days
        if days > stale_days:
            stale.append({"note": relative[note], "days": days, "updated": changed.isoformat()})
    broken.sort(key=lambda item: (item["note"], item["line"]))   # stable: within a line, in the order written
    orphans.sort(key=lambda item: item["note"])
    stale.sort(key=lambda item: (item["updated"], item["note"]))
    return {"notes": len(notes), "broken": broken, "orphans": orphans, "stale": stale,
            "checked": today.isoformat()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stale-days", type=int, default=120)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    result = lint(Path(__file__).resolve().parents[1], stale_days=args.stale_days)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    print(f"Checked {result['notes']} notes on {result['checked']}: {len(result['broken'])} broken, "
          f"{len(result['orphans'])} orphan, {len(result['stale'])} stale.")
    for label in ("broken", "orphans", "stale"):
        for item in result[label][:30]:
            print(f"{label}: {item}")


if __name__ == "__main__":
    main()
