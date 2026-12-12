"""A topic's concept note as ordered, atomic ideas with stable ids: the backbone that makes sure nothing is skipped.

Starts from note_items.items() (each ## Explanation bullet, each ## Common mistakes sentence, flashcards that name
something new). A note whose split is poor (fewer than MIN_IDEAS) falls back to the sentences of "In one sentence"
and the Explanation's paragraphs: still only the note's own text, nothing added. Cached per module in
.hub/flow/ideas/<module>.json and rebuilt for any note whose text changed.

    python tools/flow/ideas.py --module "Software Tools"            # every topic in teaching order, with its ideas
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import note_items  # noqa: E402
from learner import model, path as learn_path  # noqa: E402

MIN_IDEAS = 2


def norm(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", label.lower()).strip()


def idea_id(note_rel: str, label: str, where: str) -> str:
    return hashlib.sha1(f"{note_rel}|{norm(label)}|{where}".encode()).hexdigest()[:10]


def _line_of(text: str, label: str) -> int:
    """1-based line of the note where the idea is written (for citing it back), 0 if not found."""
    probe = norm(label)[:40]
    for i, line in enumerate(text.splitlines(), 1):
        if probe and probe in norm(line):
            return i
    return 0


def _fallback(text: str) -> list[dict]:
    out = []
    for sec in ("In one sentence", "Explanation"):
        body = note_items._section(text, sec)
        for para in re.split(r"\n\s*\n", body):
            para = re.sub(r"^\s*[-*]\s+", "", para.strip())
            if len(para) >= 20 and not para.startswith("```"):
                out.append({"label": re.sub(r"\s+", " ", para)[:160], "terms": note_items._terms(para),
                            "words": note_items._words(para), "where": "explanation" if sec == "Explanation" else "summary"})
    return out


def split(text: str, note_rel: str, topic: str) -> list[dict]:
    raw = []
    for i in note_items.items(text):   # note_items splits sentences after "e.g." too: join those halves back up
        prev = raw[-1] if raw else None
        if prev and prev["where"] == i["where"] == "common mistakes" and re.search(r"\b(e\.g|i\.e|etc|vs|cf)\.?$", prev["label"]):
            joined = f"{prev['label']} {i['label']}"
            raw[-1] = prev | {"label": joined[:160], "terms": note_items._terms(joined), "words": note_items._words(joined)}
        else:
            raw.append(dict(i))
    if len(raw) < MIN_IDEAS:
        have = {norm(i["label"]) for i in raw}
        raw += [i for i in _fallback(text) if norm(i["label"]) not in have]
    out, seen = [], set()
    for i in raw:
        iid = idea_id(note_rel, i["label"], i["where"])
        if iid in seen:
            continue
        seen.add(iid)
        out.append({"id": iid, "topic": topic, "label": i["label"], "where": i["where"], "terms": i["terms"],
                    "words": i.get("words", []), "line": _line_of(text, i["label"])})
    return out


def flashcards(text: str) -> list[tuple[str, str]]:
    """The note's own Q::A cards (course content from the lecture files)."""
    out = []
    for line in note_items._section(text, "Flashcards").splitlines():
        if "::" in line:
            q, a = line.split("::", 1)
            if q.strip() and a.strip() and a.strip() != ".":
                out.append((q.strip(), a.strip().replace("\\$", "$")))
    return out


VOLATILE = re.compile(r"\n## (Gaps|Explanations|Practice problems|My annotations)\n.*?(?=\n## |\Z)", re.S)


def content_hash(text: str) -> str:
    """A note's hash ignoring what the hub itself writes into it as you learn (frontmatter numbers, ## Gaps lines,
    explanation links), so recording a mistake doesn't throw away that topic's cached cards."""
    text = text.replace("\r\n", "\n")
    body = text.split("\n---", 1)[1] if text.startswith("---") and "\n---" in text[3:] else text
    return hashlib.sha1(" ".join(VOLATILE.sub("\n", body).split()).encode()).hexdigest()[:12]


def _cache(vault: Path, module: str) -> Path:
    return vault / ".hub" / "flow" / "ideas" / f"{module}.json"


_memo: dict = {}


def _stamp(vault: Path) -> tuple:
    """Changes whenever any concept or lecture note changes (cheap: file times only)."""
    ts = [p.stat().st_mtime_ns for p in vault.glob("Modules/*/Concepts/*.md")]
    ts += [p.stat().st_mtime_ns for p in vault.glob("Modules/*/Lectures/*.md")]
    return (len(ts), max(ts, default=0), sum(ts) % 1_000_003)


def module_ideas(vault: Path, module: str) -> list[dict]:
    """[{topic, lecture, note, prereqs, links, ideas: [...]}] in teaching order (learner/path.py's order).
    Kept in memory until a note changes (reading every note took ~0.8 s per card)."""
    key = (str(vault), module)
    stamp = _stamp(vault)
    hit = _memo.get(key)
    if hit and hit[0] == stamp:
        return hit[1]
    out = _build(vault, module)
    _memo[key] = (stamp, out)
    return out


def _build(vault: Path, module: str) -> list[dict]:
    graph = model.graph(vault)
    f = _cache(vault, module)
    try:
        cache = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    out, fresh = [], {}
    for topic, lecture in learn_path.ordered(vault, module, graph):
        node = graph[topic]
        p = vault / node["path"]
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        h = content_hash(text)
        hit = cache.get(node["path"])
        ideas = hit["ideas"] if hit and hit.get("hash") == h else split(text, node["path"], topic)
        fresh[node["path"]] = {"hash": h, "ideas": ideas}
        links = [n for n in dict.fromkeys(model.LINK.findall(text)) if n in graph and n != topic]
        out.append({"topic": topic, "lecture": lecture, "note": node["path"], "prereqs": node["prereqs"],
                    "links": links, "hash": h, "ideas": ideas})
    if fresh != cache:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(fresh, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def topic_entry(vault: Path, module: str, topic: str) -> dict | None:
    return next((t for t in module_ideas(vault, module) if t["topic"] == topic), None)


def main():
    import os
    ap = argparse.ArgumentParser()
    ap.add_argument("--module", required=True)
    a = ap.parse_args()
    vault = Path(os.environ.get("STUDY_VAULT") or TOOLS.parent)
    topics = module_ideas(vault, a.module)
    for t in topics:
        print(f"{t['topic']}  ({t['lecture']}, {len(t['ideas'])} ideas)")
        for i in t["ideas"]:
            print(f"   - [{i['where']}] {i['label'][:100]}")
    print(f"\n{len(topics)} topics, {sum(len(t['ideas']) for t in topics)} ideas")


if __name__ == "__main__":
    main()
