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
CACHE_V = 3   # 3: exam-tip spans attach to an idea (exam_tips), never an idea alone; 2: 2: ideas carry their note spans; leftover spans are ideas too (coverage map, §8c)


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


VOLATILE = re.compile(r"\n## (Gaps|Explanations|Practice problems|My annotations|My misconceptions|Exam traps)\n.*?(?=\n## |\Z)", re.S)
APP_BLOCK = re.compile(r"<!-- app:start ([\w-]+) -->.*?<!-- app:end \1 -->", re.S)


def content_hash(text: str) -> str:
    """A note's hash ignoring what the hub itself writes into it as you learn (frontmatter numbers, ## Gaps lines,
    explanation links), so recording a mistake doesn't throw away that topic's cached cards."""
    text = text.replace("\r\n", "\n")
    body = text.split("\n---", 1)[1] if text.startswith("---") and "\n---" in text[3:] else text
    body = APP_BLOCK.sub("", body)   # the Obsidian layer's blocks (tools/obsidian_sync.py) aren't content either
    return hashlib.sha1(" ".join(VOLATILE.sub("\n", body).split()).encode()).hexdigest()[:12]


def _cache(vault: Path, module: str) -> Path:
    return vault / ".hub" / "flow" / "ideas" / f"{module}.json"


_memo: dict = {}


_stamps: dict = {}
STAMP_TTL = 2.0   # seconds a module's file-time stamp is trusted (tests set 0)


def _stamp(vault: Path, module: str = "") -> tuple:
    """Changes whenever a concept or lecture note changes (file times only), checked at most every 2 s per module."""
    import time
    key = (str(vault), module)
    hit = _stamps.get(key)
    if hit and time.monotonic() - hit[0] < STAMP_TTL:
        return hit[1]
    root = vault / "Modules"
    ts = [p.stat().st_mtime_ns for p in root.glob("*/Concepts/**/*.md")]   # topics may live in another module's folder
    ts += [p.stat().st_mtime_ns for p in root.glob("*/Lectures/*.md")]
    for f in (_cache(vault, module).with_name(f"{module}.extra.json"), vault / ".hub" / "flow" / "coverage" / f"{module}.extra.json"):
        if f.exists():
            ts.append(f.stat().st_mtime_ns)
    st = (len(ts), max(ts, default=0), sum(ts) % 1_000_003)
    _stamps[key] = (time.monotonic(), st)
    return st


def module_ideas(vault: Path, module: str) -> list[dict]:
    """[{topic, lecture, note, prereqs, links, ideas: [...]}] in teaching order (learner/path.py's order).
    Kept in memory until a note changes (reading every note took ~0.8 s per card)."""
    key = (str(vault), module)
    stamp = _stamp(vault, module)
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
    from flow import coverage
    extras = coverage.load_extra(vault, module)
    for topic, lecture in learn_path.ordered(vault, module, graph):
        node = graph[topic]
        p = vault / node["path"]
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        h = content_hash(text)
        hit = cache.get(node["path"])
        if hit and hit.get("hash") == h and hit.get("v") == CACHE_V:
            ideas, retired = hit["ideas"], hit.get("retired", [])
        else:
            from flow import coverage
            ideas, _ = coverage.map_ideas(text, split(text, node["path"], topic), node["path"], topic)
            old = (hit or {}).get("ideas") or []
            ideas, gone = coverage.match(old, ideas) if old else ([i | {"status": "same"} for i in ideas], [])
            if hit and hit.get("v") != CACHE_V:   # first build with spans: nothing really changed
                ideas = [dict(i, status="same") if i.get("status") == "changed" else i for i in ideas]
            new_by_span = {sid: i["id"] for i in ideas for sid in i.get("spans", []) if i.get("folded") or i.get("origin") != "span"}
            for o in gone:   # an old idea whose spans now sit inside another idea was folded into it
                host = next((new_by_span[s] for s in o.get("spans", []) if s in new_by_span), None)
                if host and host != o["id"]:
                    o["merged_into"] = host
            retired = ((hit or {}).get("retired") or []) + gone
        fresh[node["path"]] = {"hash": h, "v": CACHE_V, "ideas": ideas, "retired": retired}
        extra = extras.get(topic, [])
        have = {i["id"] for i in ideas}
        ideas = ideas + [dict(i, status="new") for i in extra if i["id"] not in have]
        links = [n for n in dict.fromkeys(model.LINK.findall(text)) if n in graph and n != topic]
        out.append({"topic": topic, "lecture": lecture, "note": node["path"], "prereqs": node["prereqs"],
                    "links": links, "hash": h, "ideas": [i for i in ideas if not i.get("nonexam")],
                    "nonexam_ideas": [i for i in ideas if i.get("nonexam")],
                    "slide_refs": [r for i in extra for r in i.get("slide_refs", [])]})
    if fresh != cache:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(fresh, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def merged_map(vault: Path, module: str) -> dict[str, str]:
    """{old idea id: the idea it was folded into}: kept so progress on old ids carries over."""
    try:
        cache = json.loads(_cache(vault, module).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {o["id"]: o["merged_into"] for hit in cache.values() for o in hit.get("retired", []) if o.get("merged_into")}


def sections(entry: dict, target: int = 4, mx: int = 5, mn: int = 3) -> list[list[dict]]:
    """The topic's ideas in runs for the section quiz: consecutive ideas of one note section, split into runs of
    about `target` (never over `mx`); a run under `mn` is merged into the next (the last one into the one before).
    The section quiz is the per-section check: the topic notes and the dots use the same sections."""
    groups: list[list[dict]] = []
    for i in entry["ideas"]:
        sec = i.get("section") or i.get("where") or ""
        if groups and (groups[-1][0].get("section") or groups[-1][0].get("where") or "") == sec:
            groups[-1].append(i)
        else:
            groups.append([i])
    runs: list[list[dict]] = []
    for g in groups:
        k = max(1, round(len(g) / target))
        while -(-len(g) // k) > mx:
            k += 1
        base, extra, pos = divmod(len(g), k)[0], len(g) % k, 0
        for n in range(k):
            size = base + (1 if n < extra else 0)
            runs.append(g[pos:pos + size])
            pos += size
    out: list[list[dict]] = []
    carry: list[dict] = []
    for r in runs:
        r = carry + r
        carry = []
        if len(r) < mn:
            carry = r
        else:
            out.append(r)
    if carry:
        if out:
            out[-1] = out[-1] + carry
        else:
            out.append(carry)
    return out


def retired(vault: Path, module: str) -> list[str]:
    """Ids of ideas whose text left the note (idea_srs skips them)."""
    try:
        cache = json.loads(_cache(vault, module).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [i["id"] for v in cache.values() for i in v.get("retired", [])]


def find(vault: Path, module: str, terms: str, k: int = 10) -> list[dict]:
    """Ideas matching some words, best first, with their Flow links (for the tutor's links)."""
    from urllib.parse import quote
    from flow import coverage
    q = coverage.words(terms)
    out = []
    for e in module_ideas(vault, module):
        for i in e["ideas"]:
            w = coverage.words(i["label"] + " " + e["topic"])
            s = len(q & w) / max(1, len(q))
            if s > 0:
                out.append((s, {"topic": e["topic"], "idea": i["id"], "label": i["label"],
                                "href": f"#/flow?module={quote(module)}&topic={quote(e['topic'])}&idea={i['id']}&view=study"}))
    return [x for _, x in sorted(out, key=lambda t: -t[0])[:k]]


def topic_entry(vault: Path, module: str, topic: str) -> dict | None:
    return next((t for t in module_ideas(vault, module) if t["topic"] == topic), None)


def main():
    import os
    ap = argparse.ArgumentParser()
    ap.add_argument("--module", default="")
    ap.add_argument("--audit", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--find", default="")
    a = ap.parse_args()
    vault = Path(os.environ.get("STUDY_VAULT") or TOOLS.parent)
    if a.find:
        for h in find(vault, a.module, a.find):
            print(f"{h['topic']} :: {h['label'][:90]}\n   {h['href']}")
        return
    if a.audit:
        from flow import coverage, planner
        mods = planner.exam_modules(vault, planner.now()) if a.all or not a.module else [a.module]
        bad = 0
        res = []
        for m in mods:
            cov = coverage.build(vault, m)
            r = coverage.audit(vault, m, cov)
            res.append(r)
            bad += len(r["gaps"])
            if not a.json:
                pcts = [t["pct"] for t in cov["topics"].values()]
                print(f"{m}: coverage {round(sum(pcts) / max(1, len(pcts)))}% · gaps {len(r['gaps'])} · no_teach {len(r['no_teach'])} · "
                      f"no_check {len(r['no_check'])} · weak_check {len(r['weak_check'])} · changed {len(r['changed'])} · dups {len(r['dups'])}")
                for g in r["gaps"][:30]:
                    print(f"   gap  {g['topic']}: {g['ref']}")
        if a.json:
            print(json.dumps(res, ensure_ascii=False, indent=1))
        sys.exit(1 if a.strict and bad else 0)
    topics = module_ideas(vault, a.module)
    for t in topics:
        print(f"{t['topic']}  ({t['lecture']}, {len(t['ideas'])} ideas)")
        for i in t["ideas"]:
            print(f"   - [{i['where']}] {i['label'][:100]}")
    print(f"\n{len(topics)} topics, {sum(len(t['ideas']) for t in topics)} ideas")


if __name__ == "__main__":
    main()
