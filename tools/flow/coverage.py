"""Coverage map (§8c.1): every sentence, bullet, step, table row, code block, worked example and "how it's examined"
section of a concept note, and every page of its lecture's slides, is tied to an idea. Nothing in a note can be missed.

  spans(text)                         the note body as spans {sid, kind, section, start, end, line, h, nonexam, text}
  map_ideas(text, ideas, note, topic) item ideas -> their spans; every leftover span becomes its own idea (origin "span")
  match(old, new)                     stable ids on rebuild: same hash -> same; similar -> same id, status "changed"
  build(vault, module)                .hub/flow/coverage/<module>.json (spans, slides, gaps, pct per topic)
  audit(vault, module)                {gaps, no_teach, no_check, weak_check, changed, dups} -> <module>.audit.json
  fix(vault, module, topic, kind, ref)  a gap becomes a manual/slide idea; no_teach/no_check/changed regenerate

Spans never include the volatile sections (Gaps, Explanations, Practice problems, My annotations, Flashcards), the
Related list, or app-written marker blocks (<!-- app:start NAME --> ... <!-- app:end NAME -->).
"""
from __future__ import annotations

import datetime as dt
import difflib
import hashlib
import json
import re
import sqlite3
from pathlib import Path

VOLATILE_SECTIONS = {"gaps", "explanations", "practice problems", "my annotations", "flashcards", "related",
                     "my misconceptions", "exam traps", "see also", "explainers", "videos", "sources", "questions i still have"}
SUMMARY_SECTIONS = {"in one sentence", "summary", "tl;dr"}   # shown on the topic's first card, not an idea of its own
GROUP_CHARS = 320   # leftover sentences of one paragraph / rows of one table are taught together up to this size
NONEXAM = re.compile(r"non-?examinable|not examined|for interest|optional", re.I)
MARKER = re.compile(r"<!-- app:start [\w-]+ -->.*?<!-- app:end [\w-]+ -->", re.S)
STOP = {"the", "and", "for", "with", "from", "into", "that", "this", "what", "which", "does", "how", "why", "when",
        "are", "is", "of", "a", "an", "to", "in", "on", "or", "its", "their", "using", "use", "used", "be", "it", "as",
        "by", "can", "not", "if", "so", "you", "your", "we", "has", "have", "was", "were", "then", "than", "each", "only"}
JOIN_UNDER = 60
TRIVIAL_WORDS = 25


def _h(s: str) -> str:
    return hashlib.sha1(" ".join(s.split()).lower().encode()).hexdigest()[:10]


def words(s: str) -> set[str]:
    s = re.sub(r"[*_`$\\]", " ", s or "")
    return {w for w in re.findall(r"[a-z0-9][a-z0-9'+-]*", s.lower()) if w not in STOP and (len(w) > 2 or w.isdigit())}


def body_of(text: str) -> str:
    text = text.replace("\r\n", "\n")
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            nl = text.find("\n", end + 4)
            text = text[nl + 1:] if nl != -1 else ""
    return MARKER.sub(lambda m: " " * len(m.group(0)), text)   # same offsets, block blanked


def _sentences(para: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z`*$(\[])", para.strip())
    out: list[str] = []
    for p in parts:
        if out and re.search(r"\b(e\.g|i\.e|etc|vs|cf|Fig|Eq)\.$", out[-1]):
            out[-1] += " " + p
        else:
            out.append(p)
    return [p for p in out if p.strip()]


def spans(text: str) -> list[dict]:
    body = body_of(text)
    lines = body.split("\n")
    offs, o = [], 0
    for ln in lines:
        offs.append(o)
        o += len(ln) + 1
    out: list[dict] = []
    section, sec_nonexam, skip = "", False, False
    i = 0
    seen: dict[str, int] = {}

    def add(kind, start_line, end_line, txt, start=None, end=None):
        txt = txt.strip()
        if not txt:
            return
        h = _h(txt)
        n = seen.get(h, 0)
        seen[h] = n + 1
        s0 = offs[start_line] if start is None else start
        e0 = (offs[end_line] + len(lines[end_line])) if end is None else end
        nonexam = sec_nonexam or bool(re.search(r"\(non-?examinable\)|<!-- non-examinable -->", txt, re.I))
        out.append({"sid": h if not n else f"{h}-{n}", "kind": kind, "section": section, "start": s0, "end": e0,
                    "line": start_line + 1, "h": h, "nonexam": nonexam, "text": txt})

    while i < len(lines):
        ln = lines[i]
        m = re.match(r"^(#{1,6})\s+(.*)$", ln)
        if m:
            level, title = len(m.group(1)), m.group(2).strip()
            if level <= 2:
                section = title
                skip = title.lower() in VOLATILE_SECTIONS
                sec_nonexam = bool(NONEXAM.search(title))
            elif NONEXAM.search(title):
                sec_nonexam = True
            if not skip:
                add("heading", i, i, title)
            i += 1
            continue
        if skip or not ln.strip() or ln.strip() in ("-", "#flashcards") or ln.strip().startswith("<!--"):
            if "<!-- non-examinable -->" in ln:
                sec_nonexam = True
            i += 1
            continue
        low = section.lower()
        if low in SUMMARY_SECTIONS:
            j = i
            while j + 1 < len(lines) and not re.match(r"^#{1,2}\s", lines[j + 1]):
                j += 1
            add("summary", i, j, "\n".join(lines[i:j + 1]))
            i = j + 1
            continue
        if low.startswith("example") or low.startswith("worked example") or low.startswith("how it") and "examined" in low:
            j = i
            while j + 1 < len(lines) and not re.match(r"^#{1,2}\s", lines[j + 1]):
                j += 1
            kind = "examined" if "examined" in low else "example"
            add(kind, i, j, "\n".join(lines[i:j + 1]))
            i = j + 1
            continue
        if re.match(r"^\s*\*\*Example[^*]*\*\*", ln):   # a bold Example block runs to the next blank-line + heading/bullet
            j = i
            while j + 1 < len(lines) and not re.match(r"^#{1,6}\s|^\s*\*\*\w", lines[j + 1]) and not (not lines[j + 1].strip() and j + 2 < len(lines) and re.match(r"^#|^\s*[-*]\s", lines[j + 2] or "")):
                j += 1
            add("example", i, j, "\n".join(lines[i:j + 1]))
            i = j + 1
            continue
        if ln.lstrip().startswith("```"):
            j = i + 1
            while j < len(lines) and not lines[j].lstrip().startswith("```"):
                j += 1
            add("code", i, min(j, len(lines) - 1), "\n".join(lines[i:j + 1]))
            i = j + 1
            continue
        if ln.strip().startswith("$$"):
            j = i if ln.strip().count("$$") >= 2 and len(ln.strip()) > 2 else i + 1
            while j < len(lines) and j > i - 1 and "$$" not in lines[j][(0 if j > i else 2):]:
                j += 1
            j = min(j, len(lines) - 1)
            add("other", i, j, "\n".join(lines[i:j + 1]))
            i = j + 1
            continue
        if ln.lstrip().startswith(">") or ln.lstrip().startswith("![["):
            j = i
            if ln.lstrip().startswith(">"):
                while j + 1 < len(lines) and lines[j + 1].lstrip().startswith(">"):
                    j += 1
                if re.search(r"\[!note\]\s*non-?examinable", ln, re.I):
                    sec_nonexam = True
            add("other", i, j, "\n".join(lines[i:j + 1]))
            i = j + 1
            continue
        if ln.lstrip().startswith("|"):
            j = i
            while j + 1 < len(lines) and lines[j + 1].lstrip().startswith("|"):
                j += 1
            rows = list(range(i, j + 1))
            for r in rows[1:]:   # the first row is the header
                if re.fullmatch(r"\s*\|?[\s:|-]+\|?\s*", lines[r]):
                    continue
                add("table_row", r, r, lines[r])
                out[-1]["para"] = offs[i]
            i = j + 1
            continue
        mb = re.match(r"^(\s*)([-*+]|\d+[.)])\s+", ln)
        if mb:
            ind = len(mb.group(1))
            kind = "step" if mb.group(2)[0].isdigit() else "bullet"
            j = i
            while j + 1 < len(lines):   # sub-bullets and wrapped lines fold into the parent
                nxt = lines[j + 1]
                mn = re.match(r"^(\s*)([-*+]|\d+[.)])\s+", nxt)
                if not nxt.strip() or re.match(r"^#{1,6}\s", nxt) or nxt.lstrip().startswith("```") or nxt.lstrip().startswith("|"):
                    break
                if mn and len(mn.group(1)) <= ind:
                    break
                if not mn and len(nxt) - len(nxt.lstrip()) <= ind and not nxt.startswith(" "):
                    break
                j += 1
            add(kind, i, j, "\n".join(lines[i:j + 1]))
            i = j + 1
            continue
        # a paragraph: sentences
        j = i
        while j + 1 < len(lines) and lines[j + 1].strip() and not re.match(r"^(#{1,6}\s|\s*[-*+]\s|\s*\d+[.)]\s|\s*```|\s*\||\s*>|\s*\$\$)", lines[j + 1]):
            j += 1
        para_start = offs[i]
        para = "\n".join(lines[i:j + 1])
        pos = 0
        for s in _sentences(para):
            k = para.find(s.split()[0], pos) if s.split() else pos
            k = max(k, pos)
            st = para_start + k
            line_no = i + para[:k].count("\n")
            add("sentence", line_no, line_no, s, st, st + len(s))
            out[-1]["para"] = para_start
            pos = k + len(s)
        i = j + 1
    return out


AUTO = {"sentence", "bullet", "step", "table_row", "code", "example", "examined", "other"}


def _covers(idea: dict, sp: dict) -> bool:
    """Does this idea teach this span? (its label is in the span, or ≥60% of either one's words are in the other)"""
    lab = re.sub(r"[^a-z0-9]+", " ", idea["label"].lower()).strip()
    txt = re.sub(r"[^a-z0-9]+", " ", sp["text"].lower()).strip()
    if lab[:40] and lab[:40] in txt:
        return True
    a, b = words(idea["label"]), words(sp["text"])
    if not a or not b:
        return False
    inter = len(a & b)
    return inter / len(b) >= 0.6 or (inter / len(a) >= 0.6 and inter >= 3)


def label_for(sp: dict) -> str:
    t = sp["text"]
    if sp["kind"] == "code":
        body = [x for x in t.split("\n")[1:] if x.strip() and not x.strip().startswith("```")]
        return ("Code: " + (body[0].strip() if body else ""))[:160]
    if sp["kind"] == "example":
        return ("Worked example: " + " ".join(re.sub(r"[`*#]", "", t).split())[:140])[:160]
    if sp["kind"] == "examined":
        return ("How it's examined: " + " ".join(re.sub(r"[`*#]", "", t).split())[:140])[:160]
    t = re.sub(r"^\s*([-*+]|\d+[.)])\s+", "", t)
    if sp["kind"] == "table_row":
        t = " · ".join(c.strip() for c in t.strip().strip("|").split("|") if c.strip())
    return " ".join(t.split())[:160]


def span_idea_id(note: str, sp: dict, label: str) -> str:
    return "i" + hashlib.sha1(f"{note}|{sp['h']}|{label}".encode()).hexdigest()[:10]


def fold_host(out: list[dict], sp: dict, pos: dict, sps: list[dict]) -> dict | None:
    """The idea a leftover span folds into: the nearest earlier idea in the same section (else the nearest later one),
    so a table row, example line or code fragment is covered by, and shown inside, its neighbour's card. A span in a
    section with no idea at all (a new term) has no host and becomes an idea."""
    cur = pos[sp["sid"]]
    mine = [x for x in out if x.get("section") == sp["section"] and x["spans"]]
    if not mine:
        return None
    first = lambda x: min(pos.get(s, 10_000) for s in x["spans"])
    before = [x for x in mine if first(x) < cur]
    if before:
        return max(before, key=first)
    return min(mine, key=first)


def map_ideas(text: str, ideas: list[dict], note: str, topic: str) -> tuple[list[dict], list[dict]]:
    """(ideas with `spans`, `hash`, `nonexam`, `origin`; the note's spans with `ideas`). Leftover spans become ideas."""
    sps = spans(text)
    for sp in sps:
        sp["ideas"] = []
    out = []
    for idea in ideas:
        mine = [sp for sp in sps if sp["kind"] in AUTO and _covers(idea, sp)]
        if len(mine) > 1:   # the span the idea is actually written in comes first (it fixes the idea's place in the note)
            lab = re.sub(r"[^a-z0-9]+", " ", idea["label"].lower()).strip()[:40]
            a = words(idea["label"])
            prim = max(mine, key=lambda sp: (bool(lab) and lab in re.sub(r"[^a-z0-9]+", " ", sp["text"].lower()), len(a & words(sp["text"]))))
            mine = [prim] + [sp for sp in mine if sp is not prim]
        idea = dict(idea, spans=[sp["sid"] for sp in mine], origin=idea.get("origin") or "item",
                    section=mine[0]["section"] if mine else idea.get("where", ""))
        for sp in mine:
            sp["ideas"].append(idea["id"])
        out.append(idea)
    pos = {sp["sid"]: k for k, sp in enumerate(sps)}
    for sp in sps:
        if sp["kind"] not in AUTO or sp["ideas"]:
            continue
        if sp["kind"] == "examined" or re.search(r"examined|exam tip", sp.get("section") or "", re.I):
            if out:   # "How it's examined" / exam tips: a part of the idea they're about, never an idea alone
                w = words(sp["text"])
                host = max(out, key=lambda x: (len(w & words(x["label"])), -abs(pos.get((x["spans"] or ["?"])[0], 0) - pos[sp["sid"]])))
                host["spans"].append(sp["sid"])
                host.setdefault("exam_tips", []).append(sp["text"].strip())
                sp["ideas"].append(host["id"])
            continue
        prev = next((x for x in reversed(out) if x.get("origin") == "span" and x.get("section") == sp["section"]
                     and x["spans"] and pos.get(x["spans"][-1], -9) == pos[sp["sid"]] - 1), None)
        last = sps[pos[prev["spans"][-1]]] if prev else None
        same_block = bool(last) and last.get("para") is not None and last.get("para") == sp.get("para")
        lead_in = bool(last) and last["text"].rstrip().endswith(":")   # "... as follows:" + the list/table after it
        size = sum(len(sps[pos[s]]["text"]) for s in prev["spans"]) if prev else 0
        if sp["kind"] == "other" and not any(x.get("section") == sp["section"] or sp["sid"] in x["spans"] for x in out
                                              if x["spans"] and pos.get(x["spans"][0], 10_000) < pos[sp["sid"]]):
            continue   # display maths / a callout / an embed with nothing before it in its section: a gap (fix: /api/flow/fix)
        if sp["kind"] == "other":   # belongs to the idea just before it
            cur = pos[sp["sid"]]
            before = [x for x in out if any(-1 < pos.get(s, -1) < cur for s in x["spans"])]
            if not before:
                continue   # nothing before it at all: a gap
            host = max(before, key=lambda x: max(p for p in (pos.get(s, -1) for s in x["spans"]) if p < cur))
            host["spans"].append(sp["sid"])
            sp["ideas"].append(host["id"])
            continue
        if prev is not None and (len(sp["text"]) < JOIN_UNDER or lead_in or (same_block and size + len(sp["text"]) <= GROUP_CHARS)):
            prev["spans"].append(sp["sid"])
            sp["ideas"].append(prev["id"])
            continue
        host = fold_host(out, sp, pos, sps)   # B1: a leftover span is detail of the nearest idea in its section
        if host is not None:
            host["spans"].append(sp["sid"])
            host.setdefault("folded", 0)
            host["folded"] += 1
            host.setdefault("fold_terms", []).append({"terms": re.findall(r"`([^`]+)`", sp["text"])[:4], "words": sorted(words(label_for(sp)))[:4]})
            sp["ideas"].append(host["id"])
            continue
        label = label_for(sp)
        iid = span_idea_id(note, sp, label)
        idea = {"id": iid, "topic": topic, "label": label, "where": sp["kind"], "terms": re.findall(r"`([^`]+)`", sp["text"])[:4],
                "words": sorted(words(label))[:4], "line": sp["line"], "spans": [sp["sid"]], "origin": "span", "section": sp["section"]}
        sp["ideas"].append(iid)
        out.append(idea)
    by = {sp["sid"]: sp for sp in sps}
    for idea in out:
        mine = [by[s] for s in idea["spans"] if s in by]
        if idea.get("origin") == "span" and len(mine) > 1:
            idea["label"] = " ".join(label_for(sp) for sp in mine)[:160]
        idea["hash"] = _h(" ".join(sp["text"] for sp in mine) or idea["label"])
        idea["nonexam"] = bool(mine) and all(sp["nonexam"] for sp in mine)
    out.sort(key=lambda x: pos.get((x["spans"] or ["?"])[0], 10_000) if x.get("origin") != "span" else min([pos.get(s, 10_000) for s in x["spans"]] or [10_000]))   # note order
    return out, sps


def similar(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio()


def match(old: list[dict], new: list[dict], today: str = "") -> tuple[list[dict], list[dict]]:
    """Keep ids stable when a note is rebuilt. Returns (new ideas with ids/status, retired old ideas)."""
    today = today or dt.date.today().isoformat()
    by_id = {o["id"]: o for o in old}
    used: set[str] = set()
    out = []
    for n in new:
        o = by_id.get(n["id"])
        if o and o["id"] not in used:
            used.add(o["id"])
            same = o.get("hash") in (None, n.get("hash"))
            out.append(n | {"status": "same" if same else "changed"} | ({} if same else {"prev_hash": o.get("hash"), "changed_at": today}))
            continue
        out.append(n)
    pairs = []   # greedy over the best pairs first, so a new neighbour can't take a reworded idea's id
    for k, n in enumerate(out):
        if "status" in n:
            continue
        for o in old:
            if o["id"] in used:
                continue
            if o.get("hash") and o.get("hash") == n.get("hash"):
                s = 2.0
            else:
                s = similar(o["label"], n["label"])
                ja = len(set(o.get("spans", [])) & set(n.get("spans", []))) / max(1, len(set(o.get("spans", [])) | set(n.get("spans", []))))
                s = max(s, ja + 0.25 if ja >= 0.5 else 0)
            if s >= 0.75:
                pairs.append((s, k, o))
    taken: set[int] = set()
    for s, k, o in sorted(pairs, key=lambda x: -x[0]):
        if k in taken or o["id"] in used:
            continue
        taken.add(k)
        used.add(o["id"])
        n = out[k]
        same = o.get("hash") == n.get("hash")
        out[k] = n | {"id": o["id"], "status": "same" if same else "changed"} | ({} if same else {"prev_hash": o.get("hash"), "changed_at": today})
    for k, n in enumerate(out):
        if "status" not in n:
            out[k] = n | {"status": "new"}
    retired = [o | {"retired": today} for o in old if o["id"] not in used]
    return out, retired


# ---------------------------------------------------------------- slides
def _db(vault: Path):
    f = vault / ".hub" / "course_index.sqlite"
    if not f.exists():
        return None
    try:
        return sqlite3.connect(f)
    except sqlite3.Error:
        return None


def _dups(vault: Path) -> set[str]:
    try:
        return set(json.loads((Path(__file__).resolve().parents[1] / "duplicates.json").read_text(encoding="utf-8")).get("duplicates", []))
    except (OSError, ValueError):
        return set()


def slide_pages(vault: Path, module: str, lecture: str) -> list[dict]:
    import lecture_sources
    note = next(iter(vault.glob(f"Modules/*/Lectures/{glob_escape(lecture)}.md")), None)
    if not note:
        return []
    fs = [f for f in lecture_sources.for_lecture(vault, module, note) if f["path"].lower().endswith(".pdf")
          and f["kind"] in ("slides", "notes", "chapter") and f["path"] not in _dups(vault)]
    c = _db(vault)
    if not c or not fs:
        return []
    out = []
    try:
        for f in fs:
            for page, text in c.execute("SELECT page, text FROM pages WHERE path=?", (f["path"],)):
                out.append({"path": f["path"], "page": int(page), "text": text or ""})
    except sqlite3.Error:
        return []
    finally:
        c.close()
    return sorted(out, key=lambda x: (x["path"], x["page"]))


def glob_escape(s: str) -> str:
    return re.sub(r"([\[\]*?])", r"[\1]", s)


def idea_terms(idea: dict) -> set[str]:
    t = {x.lower() for x in idea.get("terms", []) if len(x) > 1} | {w.lower() for w in idea.get("words", [])}
    return t or set(list(words(idea["label"]))[:6])


def anchor_slides(pages: list[dict], ideas: list[dict]) -> list[dict]:
    out = []
    for p in pages:
        pw = words(p["text"])
        low = p["text"].lower()
        best, score, shared = None, 0.0, 0
        cands = [idea for idea in ideas] + [{"id": i["id"], "topic": i["topic"], "label": i["label"], "fold": 1, **ft} for i in ideas for ft in ([{"terms": [], "words": sorted(words(i["label"]))[:6]}] if i.get("folded") else []) + i.get("fold_terms", [])]   # a folded span still anchors its slide, to its host
        for idea in cands:
            terms = idea_terms(idea)
            if not terms:
                continue
            hit = {t for t in terms if t in pw or (len(t) > 3 and t in low)}
            s = len(hit) / len(terms)
            if "fold" in idea and (len(hit) < 3 or s < 0.75):   # a folded fragment's few words must match closely to anchor a page
                continue
            if s > score or (s == score and len(hit) > shared):
                best, score, shared = idea, s, len(hit)
        nwords = len(p["text"].split())
        trivial = nwords < TRIVIAL_WORDS or bool(re.search(r"\b(outline|agenda|contents|overview|questions\?|thank you|summary)\b", low[:120]))
        nonexam = bool(re.search(r"not examinable|non-?examinable", low))
        anchored = bool(best) and shared >= 2 and score >= 0.5
        out.append({"path": p["path"], "page": p["page"], "ideas": [best["id"]] if anchored else [],
                    "topic": best["topic"] if anchored else "", "score": round(score, 2), "trivial": trivial and not anchored,
                    "nonexam": nonexam})
    return out


# ---------------------------------------------------------------- the coverage file, audit and fixes
def cov_dir(vault: Path) -> Path:
    return vault / ".hub" / "flow" / "coverage"


def extra_file(vault: Path, module: str) -> Path:
    return cov_dir(vault) / f"{module}.extra.json"


def load_extra(vault: Path, module: str) -> dict:
    try:
        return json.loads(extra_file(vault, module).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def build(vault: Path, module: str, with_slides: bool = True) -> dict:
    from . import ideas as ideas_mod
    entries = ideas_mod.module_ideas(vault, module)
    topics: dict[str, dict] = {}
    by_lecture: dict[str, list[dict]] = {}
    for e in entries:
        by_lecture.setdefault(e["lecture"] or "", []).append(e)
        try:
            text = (vault / e["note"]).read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        sps = spans(text)
        cov = {}
        for i in e["ideas"] + e.get("nonexam_ideas", []):
            for s in i.get("spans", []):
                cov.setdefault(s, []).append(i["id"])
        rows = [{k: sp[k] for k in ("sid", "kind", "line", "start", "end", "h", "nonexam")} | {"ideas": cov.get(sp["sid"], [])} for sp in sps]
        gaps = [r["sid"] for r in rows if r["kind"] in AUTO and not r["ideas"] and not r["nonexam"]]
        topics[e["topic"]] = {"note": e["note"], "hash": e["hash"], "spans": rows, "slides": [], "gaps": gaps}
    if with_slides:
        for lec, es in by_lecture.items():
            if not lec:
                continue
            pages = slide_pages(vault, module, lec)
            if not pages:
                continue
            all_ideas = [i for e in es for i in e["ideas"]]
            fixed = {(x.get("path"), x.get("page")) for e in es for x in e.get("slide_refs", [])}
            for a in anchor_slides(pages, all_ideas):
                t = a["topic"] or es[0]["topic"]
                if (a["path"], a["page"]) in fixed:
                    a["ideas"] = a["ideas"] or ["manual"]
                topics[t]["slides"].append({k: a[k] for k in ("path", "page", "ideas", "trivial", "nonexam", "score")})
                if not a["ideas"] and not a["trivial"] and not a["nonexam"]:
                    topics[t]["gaps"].append(f"{a['path']}#p={a['page']}")
    if with_slides:
        try:   # the AI check's verdicts on pages word matching couldn't place (flow/slide_check.py)
            from . import slide_check
            slide_check.apply(vault, module, topics)
        except Exception as e:
            print("coverage: slide check:", e)
    for t in topics.values():
        n = sum(1 for r in t["spans"] if r["kind"] in AUTO and not r["nonexam"]) + sum(1 for s in t["slides"] if not s["trivial"] and not s["nonexam"])
        t["pct"] = round(100 * (n - len(t["gaps"])) / n) if n else 100
    out = {"version": 1, "built": dt.datetime.now().isoformat(timespec="minutes"), "topics": topics,
           "retired": ideas_mod.retired(vault, module), "extra_ideas": [i["id"] for v in load_extra(vault, module).values() for i in v]}
    f = cov_dir(vault) / f"{module}.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def audit(vault: Path, module: str, cov: dict | None = None, write: bool = True) -> dict:
    from . import cards, explain, ideas as ideas_mod
    from learner import bank
    cov = cov or build(vault, module)
    out = {"module": module, "gaps": [], "no_teach": [], "no_check": [], "weak_check": [], "changed": [], "dups": []}
    try:
        items = bank.load(vault, module) if hasattr(bank, "load") else []
    except Exception:
        items = []
    for e in ideas_mod.module_ideas(vault, module):
        t = cov["topics"].get(e["topic"]) or {}
        for g in t.get("gaps", []):
            out["gaps"].append({"topic": e["topic"], "ref": g})
        for i in e["ideas"]:
            if not explain.load_idea(vault, module, e, i["id"]):
                out["no_teach"].append({"topic": e["topic"], "idea": i["id"]})
            try:
                checks = cards.checks_for(vault, module, e, i, items)
            except Exception:
                checks = []
            real = [c for c in checks if c.get("from") != "note"]
            if not checks:
                out["no_check"].append({"topic": e["topic"], "idea": i["id"]})
            elif not real:
                out["weak_check"].append({"topic": e["topic"], "idea": i["id"]})
            if i.get("status") == "changed":
                out["changed"].append({"topic": e["topic"], "idea": i["id"]})
        labs = [(i["id"], i["label"]) for i in e["ideas"]]
        for a in range(len(labs)):
            for b in range(a + 1, len(labs)):
                if abs(len(labs[a][1]) - len(labs[b][1])) < 40 and similar(labs[a][1], labs[b][1]) >= 0.85:
                    out["dups"].append({"topic": e["topic"], "ideas": [labs[a][0], labs[b][0]]})
    if write:
        f = cov_dir(vault) / f"{module}.audit.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def fix(vault: Path, module: str, topic: str, kind: str, ref: str) -> dict:
    """A gap becomes an idea of its own (from the note span or the slide page); the others regenerate the idea."""
    from . import explain, ideas as ideas_mod
    e = ideas_mod.topic_entry(vault, module, topic)
    if not e:
        return {"ok": False, "error": "no such topic"}
    if kind == "gap":
        extra = load_extra(vault, module)
        lst = extra.setdefault(topic, [])
        if "#p=" in ref:
            path, page = ref.split("#p=")
            c = _db(vault)
            text = ""
            if c:
                try:
                    row = c.execute("SELECT text FROM pages WHERE path=? AND page=?", (path, int(page))).fetchone()
                    text = (row or [""])[0] or ""
                finally:
                    c.close()
            first = next((ln.strip() for ln in text.splitlines() if len(ln.strip()) > 12), Path(path).name)
            label = f"{Path(path).name} p.{page}: {first}"[:160]
            idea = {"id": "i" + hashlib.sha1(f"{e['note']}|{ref}".encode()).hexdigest()[:10], "topic": topic, "label": label,
                    "where": "slide", "terms": [], "words": sorted(words(text))[:4], "line": 0, "spans": [], "origin": "slide",
                    "slide_refs": [{"path": path, "page": int(page)}], "hash": _h(text or label), "nonexam": False}
        else:
            text = (vault / e["note"]).read_text(encoding="utf-8", errors="replace")
            sp = next((s for s in spans(text) if s["sid"] == ref), None)
            if not sp:
                return {"ok": False, "error": "span not found (the note changed?)"}
            label = label_for(sp)
            idea = {"id": span_idea_id(e["note"], sp, label), "topic": topic, "label": label, "where": sp["kind"],
                    "terms": [], "words": sorted(words(label))[:4], "line": sp["line"], "spans": [sp["sid"]], "origin": "manual",
                    "hash": sp["h"], "nonexam": False}
        if idea["id"] not in [i["id"] for i in lst]:
            lst.append(idea)
        f = extra_file(vault, module)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(extra, ensure_ascii=False, indent=1), encoding="utf-8")
        ideas_mod._memo.clear()
        e = ideas_mod.topic_entry(vault, module, topic)
        st = explain.request(vault, module, e, 0, first=idea["id"])
        return {"ok": True, "idea": idea["id"], "generation": st}
    if kind in ("no_teach", "no_check", "changed"):
        d = explain.topic_dir(vault, module, topic)
        f = d / f"{ref}.json"
        if f.exists() and kind != "no_teach":
            f.unlink()
        return {"ok": True, "generation": explain.request(vault, module, e, 0, first=ref)}
    return {"ok": False, "error": f"unknown kind {kind}"}
