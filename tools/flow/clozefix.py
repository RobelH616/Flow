"""Quick-recall (cloze) checks must be whole sentences with proper spacing.

The model sometimes copies a cut fragment from a PDF page ("... every element ofahas exactly one element inb, so we
can always"). After a check's filled sentence is found in the source, `extend` takes the FULL sentence from it (the
note's own wording first, since it has the $...$ maths and spaces), keeps the {{n}} gaps, and refuses anything that
still doesn't end a sentence or has letters glued to maths. `repair_cache` does the same for cached checks with no
AI calls."""
from __future__ import annotations

import json
import sys
import re
from pathlib import Path

from learner import bank

END = ".?!"
MD = re.compile(r"\*\*|__|(?<!\w)\*(?=\S)|(?<=\S)\*(?!\w)")


def _plain(s: str) -> str:
    return MD.sub("", s)


def split_sentences(block: str) -> list[str]:
    """A block's sentences, cut at . ? ! outside any maths (and at nothing else)."""
    from .cards import _sentence_end
    out, i, n = [], 0, len(block)
    while i < n:
        j = _sentence_end(block, i)
        out.append(block[i:j])
        i = j
    return [x.strip() for x in out if x.strip()]


def blocks(note_text: str) -> list[str]:
    """Paragraphs and bullets of a note, markers and frontmatter removed."""
    from note_items import MARKER
    t = MARKER.sub("", note_text)
    t = re.sub(r"^---\n.*?\n---\n", "", t, flags=re.S)
    out = []
    for para in re.split(r"\n\s*\n", t):
        for line in re.split(r"\n(?=\s*(?:[-*+]|\d+\.)\s)", para):
            line = re.sub(r"^\s*(?:[-*+]|\d+\.)\s+", "", line)
            line = re.sub(r"^#+\s.*$", "", line, flags=re.M)
            line = re.sub(r"\s+", " ", line).strip()
            if line:
                out.append(line)
    return out


def page_blocks(text: str) -> list[str]:
    """A PDF page as paragraphs: lines are joined, but a short unpunctuated line before a capital/number line is a
    heading and stays on its own."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    out, cur = [], []
    for k, l in enumerate(lines):
        nxt = lines[k + 1] if k + 1 < len(lines) else ""
        if len(l) <= 50 and l[-1] not in ".?!:,;)$" and nxt[:1].isupper() or (nxt[:1].isdigit() and len(l) <= 50 and l[-1] not in ".?!:,;)"):
            if cur:
                out.append(" ".join(cur))
                cur = []
            out.append(l)
            continue
        cur.append(l)
    if cur:
        out.append(" ".join(cur))
    return [re.sub(r"\s+", " ", b) for b in out]


def ends_sentence(s: str) -> bool:
    s = s.rstrip()
    s = re.sub(r"\$+$", "", s).rstrip() if re.search(r"[.?!]\s*\$+$", s) else s   # a full stop just inside closing maths
    s = s.rstrip("*_)\"'’” ")
    if s.endswith("$") and not glued_to_maths(s):   # a bullet that ends on its formula: "... reversing all pairs: $$R^{-1} = ...$$"
        return True
    return bool(s) and s[-1] in END


def glued_to_maths(s: str) -> bool:
    """A letter touching a $...$ span on either side ("ofa$x$has")."""
    spans, k, n = [], 0, len(s)
    while k < n:
        if s[k] == "$" and (k == 0 or s[k - 1] != "\\"):
            d = 2 if s.startswith("$$", k) else 1
            e = s.find("$" * d, k + d)
            if e < 0:
                return True   # a half-open maths span
            spans.append((k, e + d))
            k = e + d
        else:
            k += 1
    return any((a > 0 and s[a - 1].isalnum()) or (b < n and s[b].isalnum()) for a, b in spans)


def unglue(text: str, vocab: set[str]) -> str:
    """'ofahas' -> 'of a has': split a word that isn't a word around ONE single letter, only when both halves are
    words in the vocabulary (the note's own words plus a few function words)."""
    def fix(m):
        w = m.group(0)
        lw = w.lower()
        if len(w) < 3 or lw in vocab:
            return w
        if 3 <= len(w) <= 5 and lw[:-1] in vocab and lw[-1] in "ab":   # "inb" -> "in b", "ofa" -> "of a"
            return f"{w[:-1]} {w[-1]}"
        for i in range(1, len(w) - 1):
            if w[i].lower() in "ab" and lw[:i] in vocab and lw[i + 1:] in vocab and len(lw[:i]) >= 2 and len(lw[i + 1:]) >= 2:
                return f"{w[:i]} {w[i]} {w[i + 1:]}"
        return w
    parts = re.split(r"(\$\$.*?\$\$|\$.*?\$|\{\{\d\}\})", text, flags=re.S)   # never touch maths or gaps
    return "".join(p if k % 2 else re.sub(r"[A-Za-z]{3,}", fix, p) for k, p in enumerate(parts))


FUNCTION_WORDS = set("of in to the is a an and or for on at by as be it we so if no not are was that this with from has have each every "
                     "any all one two can may let then than into onto over under which what when where there their its only".split())


def _vocab(*texts: str) -> set[str]:
    v = set(FUNCTION_WORDS)
    for t in texts:
        v |= set(re.findall(r"[a-z]{2,}", re.sub(r"\$.*?\$", " ", t.lower(), flags=re.S)))
    return v


def _locate(filled: str, source_blocks: list[str]) -> str | None:
    """The whole sentence(s) of the source that the filled check sits in (letters-and-digits match, so spacing
    differences between the page and the note don't matter)."""
    q = bank.squash(_plain(filled))
    if len(q) < 12:
        return None
    for b in source_blocks:
        sq = bank.squash(_plain(b))
        at = sq.find(q)
        if at < 0:
            continue
        sents = split_sentences(b)
        pos, picked = 0, []
        for s in sents:
            ln = len(bank.squash(_plain(s)))
            if pos + ln > at and pos < at + len(q):
                picked.append(s)
            pos += ln
        if not picked:
            return None
        nxt = source_blocks[source_blocks.index(b) + 1:][:1]
        if picked[-1].rstrip().endswith(":") and nxt:   # "... defined by:" goes on to the formula that follows
            picked += split_sentences(nxt[0])[:1]
        return " ".join(picked)
    return None


def _regap(sentence: str, blanks: list[list[str]]) -> str | None:
    """Put {{1}}, {{2}} back into the sentence where the answers are."""
    out = sentence
    for i, alts in enumerate(blanks, 1):
        for a in sorted((x for x in alts if x), key=len, reverse=True):
            pat = re.escape(a)
            m = re.search(rf"(?<![A-Za-z]){pat}(?![A-Za-z])", out) or re.search(rf"(?<![A-Za-z]){pat}(?![A-Za-z])", out, re.I)
            if m:
                out = out[:m.start()] + "{{%d}}" % i + out[m.end():]
                break
        else:
            return None
    return out


def extend(text: str, blanks: list[list[str]], sources: list[str], vocab_extra: str = "") -> tuple[str, str] | None:
    """(whole sentence with gaps, which source: 'note'|'page') or None if no acceptable version exists.
    `sources` = [note_text, page_text...]; the note is preferred."""
    filled = text
    for i, alts in enumerate(blanks, 1):
        filled = filled.replace("{{%d}}" % i, alts[0] if alts else "")
    note = sources[0] if sources else ""
    vocab = _vocab(note, vocab_extra)
    for k, src in enumerate(sources):
        if not src:
            continue
        sent = _locate(filled, blocks(src) if k == 0 else page_blocks(src))
        if not sent:
            continue
        if k:   # page text: repair glued words from the note's vocabulary
            sent = unglue(sent, vocab)
        gap = _regap(sent, blanks)
        if gap and ends_sentence(gap) and not glued_to_maths(gap) and "{{" in gap:
            return gap, "note" if k == 0 else "page"
    return None


GARBLED = re.compile(r"\?\?|\w\?\w|[=)\]]\?|\?[(\[\d]|\ufffd")


def acceptable(text: str) -> bool:
    """A whole sentence, spaced properly, no PDF-symbol debris ("?" where a symbol was lost)."""
    plain = re.sub(r"\$\$.*?\$\$|\$.*?\$", " ", text, flags=re.S)
    return ends_sentence(text) and not glued_to_maths(text) and not GARBLED.search(plain)


def repair_cache(vault: Path, dry: bool = False) -> dict:
    """Re-extend every cached check; drop the ones that can't be made whole. No AI calls."""
    import course_index
    from . import cards, triage
    stats = {"checks": 0, "ok": 0, "extended": 0, "unglued": 0, "dropped": 0, "files": 0}
    root = vault / ".hub" / "flow" / "explain"
    page_files: dict[str, dict[str, str]] = {}
    for mdir in sorted(p for p in root.iterdir() if p.is_dir()):
        module = mdir.name
        try:
            ents = {cards.slug(e["topic"]): e for e in triage.entries(vault, module)}
        except Exception:
            ents = {}
        try:
            page_files[module] = {Path(p).name: p.relative_to(vault).as_posix() for p in course_index.source_files(module)}
        except Exception:
            page_files[module] = {}
        for tdir in sorted(p for p in mdir.iterdir() if p.is_dir()):
            e = ents.get(tdir.name)
            note = (vault / e["note"]).read_text(encoding="utf-8", errors="replace") if e and e.get("note") else ""
            for f in sorted(tdir.glob("*.json")):
                if f.name == "_topic.json":
                    continue
                try:
                    d = json.loads(f.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if not d.get("checks"):
                    continue
                keep, changed = [], False
                for c in d["checks"]:
                    stats["checks"] += 1
                    text, blanks = c.get("text", ""), c.get("blanks") or []
                    if acceptable(text):
                        fixed = unglue(text, _vocab(note)) if "[course" in c.get("tag", "") else text   # page wording: spaces back
                        stats["ok"] += 1
                        stats["unglued"] += fixed != text
                        changed |= fixed != text
                        keep.append(c | {"text": fixed})
                        continue
                    srcs = [note]
                    m = re.search(r"\[course ✓: (.+?) p\.(\d+)", c.get("tag", ""))
                    if m and page_files.get(module, {}).get(m.group(1)):
                        try:
                            srcs.append(course_index.page_text(page_files[module][m.group(1)], int(m.group(2))))
                        except Exception:
                            pass
                    got = extend(text, blanks, srcs)
                    if got:
                        stats["extended"] += 1
                        stats["unglued"] += got[1] == "page"
                        keep.append(c | {"text": got[0]})
                        changed = True
                    else:
                        stats["dropped"] += 1
                        changed = True
                if changed and not dry:
                    d["checks"] = keep
                    f.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
                stats["files"] += changed
    return stats


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    print(repair_cache(Path(__file__).resolve().parent.parent.parent, dry="--dry" in sys.argv))
