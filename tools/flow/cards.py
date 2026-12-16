"""Teach and check cards for one idea.

Where they come from, best first:
  1. check: a verified question-bank MCQ on the topic that names this idea (marked by bank.mark, no AI);
  2. teach + written checks from the topic's generated pack (.hub/flow/cards/<module>/<topic>.json), made in the
     background ahead of the student. Every pack idea carries a quote that must be found word-for-word on the
     lecture page it cites (bank.quote_found, the gate's own check): verified ideas get a [course ✓: file p.N]
     tag and keep their written checks; unverified ones keep only their teach lines, tagged [generated], and
     their checks are dropped (an unchecked expected answer is never marked against);
  3. the note itself: the idea's line as the teach card, and a written check whose expected answer is the
     note's own text (a flashcard's answer, or the bullet).

The page never sees an expected answer or a bank answer before it has answered (public()).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import sys
import threading
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from learner import bank  # noqa: E402

from . import answers, grade, ideas as ideas_mod  # noqa: E402

PACK_MODEL = os.environ.get("FLOW_PACK_MODEL", "sonnet")
PACK_VERSION = 3   # 2: typed checks (cloze, SQL, Parsons, maths, Boolean, truth table); 3: code, output, terminal
# which typed checks suit each module's exam (anything else falls back to short written answers)
TYPED_FOR = {"Software Tools": ["cloze", "sql", "parsons", "terminal", "output"],
             "Mathematics A": ["maths", "boolean", "truthtable", "cloze"],
             "Imperative and Functional Programming": ["cloze", "parsons", "output", "code"],
             "Computer Architecture": ["truthtable", "boolean", "cloze"]}
LANG_FOR = {"Software Tools": "bash", "Imperative and Functional Programming": "c or haskell (whichever the topic is in)"}
_running: dict[str, threading.Thread] = {}
_lock = threading.Lock()


def slug(s: str) -> str:
    return re.sub(r"[^\w\- ]+", "", s).strip()[:80] or "topic"


# ---------------------------------------------------------------- 1. question bank
def _overlap(idea: dict, text: str) -> float:
    """How well a bank question matches an idea: a shared term counts fully; otherwise at least two of the idea's
    own content words (compared on their first 5 letters, so 'matches' meets 'match') must appear."""
    low = text.lower()
    terms = [t.lower().strip("`") for t in idea.get("terms") or [] if len(t.strip("`")) >= 2]
    if any(t in low for t in terms):
        return 1.0 + sum(1 for t in terms if t in low) / len(terms)
    stems = {w[:5] for w in re.findall(r"[a-z]{3,}", low)}
    words = {w.lower()[:5] for w in (idea.get("words") or note_items_words(idea["label"])) if len(w) >= 4}
    hits = sum(1 for w in words if w in stems)
    return hits / max(1, len(words)) if hits >= 2 else 0.0


def _sentence_end(text: str, start: int, least: int = 0) -> int:
    """Index where the sentence ends: the first . ! ? followed by space/end, outside any $...$, $$...$$, \\[...\\] or
    \\(...\\) span. Maths that follows a colon belongs to the sentence."""
    k, n, inm = start, len(text), None
    while k < n:
        two = text[k:k + 2]
        if inm:
            if text.startswith(inm, k):
                closed = text[k - 1] in ".!?"   # a full stop inside the maths ends the sentence at its close
                k += len(inm)
                inm = None
                if closed and k >= least and (k >= n or text[k].isspace()):
                    return k
                continue
        elif two == "$$":
            inm = "$$"; k += 2; continue
        elif two == "\\[":
            inm = "\\]"; k += 2; continue
        elif two == "\\(":
            inm = "\\)"; k += 2; continue
        elif text[k] == "$" and (k == 0 or text[k - 1] != "\\"):
            inm = "$"; k += 1; continue
        elif k + 1 >= least and text[k] in ".!?" and (k + 1 >= n or text[k + 1].isspace()):
            return k + 1
        k += 1
    return n


def full_text(label: str, note_text: str) -> str:
    """An idea's label is cut at 160 characters (its id depends on it): the whole passage from the note, for showing and
    marking. The label may start mid-paragraph, so find it anywhere; never add "..." (if the note can't be found, the
    label is shown as it is, minus a half-open maths span)."""
    if len(label) < 155:
        return label
    from note_items import MARKER
    norm = lambda x: re.sub(r"\s+", " ", x)
    text = norm(MARKER.sub("", note_text))
    at = text.find(norm(label))
    if at >= 0:
        end = _sentence_end(text, at, at + len(norm(label)))
        return text[at:end].strip()
    opens = [m.start() for m in re.finditer(r"(?<!\\)\$", label)]
    if len(opens) % 2:   # the cut fell inside a maths span: stop before it
        label = label[:opens[-1]]
    return label.rstrip(" ,;:")


def note_items_words(label: str) -> list[str]:
    import note_items
    return note_items._words(re.sub(r"`[^`]*`", " ", label))


def bank_for(items: list[dict], topic: str, idea: dict) -> list[dict]:
    """Bank questions on the topic, best match for this idea first; ones that share nothing with it are left out."""
    scored = []
    for i in items:
        if topic not in i.get("concepts", []):
            continue
        s = _overlap(idea, " ".join([i["stem"], i.get("explain", ""), *i["options"].values()]))
        if s > 0:
            scored.append((s, i))
    return [i for s, i in sorted(scored, key=lambda x: -x[0])]


def mcq_card(item: dict, idea: dict) -> dict:
    return {"type": "mcq", "kind_of_q": "bank", "qid": item["id"], "idea": idea["id"], "topic": idea["topic"],
            "public": bank.public(item), "difficulty": item.get("difficulty", 2), "origin": item.get("origin", "")}


# ---------------------------------------------------------------- 3. the note itself
def note_teach(idea: dict, note_rel: str) -> dict:
    return {"type": "teach", "idea": idea["id"], "topic": idea["topic"], "lines": [idea["label"]],
            "tag": f"[from your note: {Path(note_rel).stem}]", "note": note_rel, "line": idea.get("line", 0),
            "from": "note"}


def note_check(idea: dict, note_text: str) -> dict | None:
    """A written check whose expected answer is the note's own words."""
    label = full_text(idea["label"], note_text)
    if idea["where"] == "flashcard":
        for q, a in ideas_mod.flashcards(note_text):
            if ideas_mod.norm(q)[:30] and ideas_mod.norm(q)[:30] in ideas_mod.norm(label):
                return {"type": "written", "prompt": q, "expected": a, "key_points": [a], "from": "note",
                        "idea": idea["id"], "topic": idea["topic"]}
    m = re.match(r"\*\*([^*]+)\*\*:?\s*(.+)", label)
    if m:   # "**Bracket Expressions `[...]`**: matches one character from ..." -> ask what the bold term does
        head, body = m.group(1).strip(), m.group(2).strip()
        if _is_label(head):   # "**Why it works:**", "**Example:**": a card label, not the concept: name the real one
            concept = _concept(idea)
            ask = (f"Why does {concept} work?" if head.lower().startswith("why")
                   else f"In a sentence or two: what does your note say about {concept} ({head.strip(' :').lower()})?")
        else:
            ask = f"In a sentence or two: what is {head}, and what does it do?"
        return {"type": "written", "prompt": ask,
                "expected": body, "key_points": [body], "from": "note", "idea": idea["id"], "topic": idea["topic"]}
    if idea["where"] == "example":   # a worked example: ask for one of its computed steps, givens shown above, never its opening words
        from . import selfcontained as sc
        ex = sc.example_parts(idea, note_text)
        st = (ex or {}).get("steps") or []
        if ex and st:
            a = st[0]
            ans = re.sub(r"\\([{}])", r"\1", a["answer"].replace("\\left", "").replace("\\right", ""))
            return {"type": "maths", "prompt": f"{idea['topic']}: using the worked example (givens above), what is ${a['ask']}$?",
                    "expected": ans, "key_points": [a["line"]], "from": "note", "idea": idea["id"], "topic": idea["topic"],
                    "ctx": {"earlier": ex["givens"]}}
        if ex:   # no computed step to ask: show the whole example above the question
            return {"type": "written", "prompt": f"{idea['topic']}: in one or two sentences, what does the worked example (shown above) show?",
                    "expected": ex["full"], "key_points": [ex["full"]], "from": "note", "idea": idea["id"], "topic": idea["topic"],
                    "ctx": {"earlier": ex["full"]}}
        return {"type": "written", "prompt": f"Explain {idea['topic']} in one sentence.", "expected": label, "key_points": [label],
                "from": "note", "idea": idea["id"], "topic": idea["topic"]}
    if idea["where"] == "common mistakes":
        return {"type": "written", "prompt": f"{idea['topic']}: what is a common mistake to avoid here, and why is it wrong?"
                if not idea.get("terms") else f"What goes wrong with {', '.join(idea['terms'][:2])} in {idea['topic']}?",
                "expected": label, "key_points": [label], "from": "note", "idea": idea["id"], "topic": idea["topic"]}
    if len(label) >= 25:
        return {"type": "written", "prompt": f"Explain in one or two sentences: {_cue(idea)}", "expected": label,
                "key_points": [label], "from": "note", "idea": idea["id"], "topic": idea["topic"]}
    return None


LABELS = {"why it works", "why", "example", "examples", "worked example", "note", "notes", "watch out", "key idea",
          "in the exam", "intuition", "common mistake", "common mistakes", "tip", "the idea", "definition", "in short",
          "how it works", "remember", "warning", "trap", "summary", "explanation", "how it's examined", "another way"}


def _is_label(head: str) -> bool:
    """A card/section label ("Why it works:", "Example") or a line fragment, not a concept name."""
    h = re.sub(r"[`*_]", "", head).strip()
    return (h.endswith(":") or h.lower().strip(" :.") in LABELS or not re.search(r"[A-Za-z]", h)
            or len(h.split()) > 8)


def _concept(idea: dict) -> str:
    """The real concept: the idea's own term, else the note's title (the topic)."""
    for t in idea.get("terms") or []:
        if t and not _is_label(t):
            return t
    return idea["topic"]


def _cue(idea: dict) -> str:
    """What to explain, named in full (never a cut fragment with "…")."""
    if idea.get("terms"):
        return f"{', '.join(idea['terms'][:2])} ({idea['topic']})"
    lab = re.sub(r"\*\*|`", "", idea["label"]).strip()
    m = re.match(r"(.{3,80}?)\s+(?:is|are|means|gives|returns|=)\s", lab)
    if m and not _is_label(m.group(1)):
        return f"{m.group(1).strip()} ({idea['topic']})"
    return f"the main point of {idea['topic']} in your note"


# ---------------------------------------------------------------- 2. generated packs
PACK_SCHEMA = {"type": "object", "required": ["ideas"], "properties": {"ideas": {"type": "array", "items": {
    "type": "object", "required": ["id", "teach", "reteach", "checks", "excerpt", "quote"],
    "properties": {
        "id": {"type": "string"},
        "teach": {"type": "array", "items": {"type": "string"}, "maxItems": 4},
        "predict": {"type": "object", "properties": {"question": {"type": "string"}, "answer": {"type": "string"}}},
        "reteach": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
        "checks": {"type": "array", "maxItems": 2, "items": {"type": "object",
                   "required": ["prompt", "expected", "key_points"],
                   "properties": {"prompt": {"type": "string"}, "expected": {"type": "string"},
                                  "key_points": {"type": "array", "items": {"type": "string"}}}}},
        "typed": {"type": "object", "description": "optional: one check in an exam-style answer format",
                  "properties": {"type": {"type": "string", "enum": list(answers.TYPES[:-1])},
                                 "prompt": {"type": "string"},
                                 "text": {"type": "string"}, "blanks": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}},
                                 "expected": {"type": "string"}, "form": {"type": "string"},
                                 "expression": {"type": "string"}, "vars": {"type": "array", "items": {"type": "string"}},
                                 "schema": {"type": "string"}, "expected_query": {"type": "string"},
                                 "order": {"type": "array", "items": {"type": "string"}},
                                 "lang": {"type": "string", "enum": ["c", "haskell", "python", "bash"]},
                                 "program": {"type": "string"}, "starter": {"type": "string"},
                                 "tests": {"type": "string"}, "solution": {"type": "string"},
                                 "setup": {"type": "string"}, "expected_command": {"type": "string"}}},
        "excerpt": {"type": "integer"},
        "quote": {"type": "string"}}}}}}

PACK_SYSTEM = (
    "You write short learning cards for ONE topic of a university Computer Science module. You get the student's "
    "concept note (already made from the lecture files), its list of ideas with ids, and excerpts of the lecture "
    "pages. For EVERY idea id, in order, return:\n"
    "- teach: at most 4 short lines (or one tiny worked example) teaching exactly that idea, from the excerpts and "
    "the note only. Plain text, `code` in backticks, no headings, no tags.\n"
    "- predict: optional, only where the idea allows it: a 'what does this output / what happens?' question the "
    "student can guess BEFORE being taught, with its answer.\n"
    "- reteach: at most 3 lines explaining the same idea from a DIFFERENT angle (for after a wrong answer).\n"
    "- checks: 2 different short-answer questions testing the idea (answerable in one or two sentences, not "
    "yes/no, not a copy of the teach text), each with the expected answer and its key points.\n"
    "- excerpt + quote: the number of the excerpt that supports the idea and 8-25 consecutive words copied EXACTLY "
    "from that excerpt (it is checked character by character). If no excerpt supports it, excerpt 0 and quote ''.\n"
    "- typed: optional, ONE check in another answer format, only where it fits the idea naturally. Allowed types "
    "for this module are listed in the prompt. Formats:\n"
    "  cloze: text = 1-2 sentences copied EXACTLY from the cited excerpt with 1-3 key words replaced by {{1}}, {{2}}..; "
    "blanks = for each, the exact word(s) removed first, then any equally right alternatives.\n"
    "  parsons: order = 3-8 lines (commands or code) copied EXACTLY from the cited excerpt, in the right order; prompt "
    "says what they do together.\n"
    "  sql: schema = a tiny SQLite script (CREATE TABLE + INSERT, at most 3 tables, 3-8 rows each) in the lecture's "
    "style; expected_query = one SELECT answering the prompt; it must return rows.\n"
    "  maths: expected = the exact answer (a number, expression or set), form optional (simplified_fraction, integer, "
    "expanded, factorised).\n"
    "  boolean: expected = an expression in the lectures' notation (a'b + c).\n"
    "  truthtable: expression in that notation with at most 4 variables, vars = their column order.\n"
    "  output: lang + program = a complete short program (at most 15 lines, in the lecture's style, only features "
    "the lecture shows) whose output tests the idea; prompt asks what it prints. Its output is computed by running it.\n"
    "  code: lang, prompt = write one small function; starter = the file the student starts from (Haskell: begins "
    "`module Solution where`); solution = a full correct file; tests = a test program printing one line `PASS <name>` "
    "or `FAIL <name>` per case, 3-5 cases (C: tests.c does #include \"solution.c\" and has main; Haskell: Tests.hs "
    "does import Solution; python: from solution import *; bash: tests.sh sources solution.sh). It is run: the "
    "solution must pass every test and the starter must not.\n"
    "  terminal: setup = a bash script making a few small files/folders to work on; prompt = a task the student "
    "solves with ONE command line as taught; expected_command = that command. Marked by comparing what both print.\n"
    "Typed answers are checked by computer: if you are not sure the key is right, leave typed out.\n"
    "Never add content that is not in the excerpts or the note.")


def pack_file(vault: Path, module: str, topic: str) -> Path:
    return vault / ".hub" / "flow" / "cards" / module / f"{slug(topic)}.json"


def load_pack(vault: Path, module: str, topic: str, note_hash: str = "") -> dict | None:
    try:
        p = json.loads(pack_file(vault, module, topic).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if note_hash and p.get("hash") != note_hash:
        return None   # the note changed since: the cards may not match it any more
    return p


def verify_pack(raw: dict, hits: list[dict], entry: dict, page_text=None) -> dict:
    """Check every idea's quote against its cited page and keep only what passed (see the module docstring)."""
    page_text = page_text or (lambda h: h["text"])
    known = {i["id"] for i in entry["ideas"]}
    out = {}
    for c in raw.get("ideas", []):
        if c.get("id") not in known:
            continue
        n = int(c.get("excerpt") or 0)
        hit = hits[n - 1] if 1 <= n <= len(hits) else None
        ok = bool(hit and c.get("quote") and bank.quote_found(c["quote"], page_text(hit)))
        out[c["id"]] = {
            "teach": [t for t in (c.get("teach") or [])[:4] if t.strip()],
            "reteach": [t for t in (c.get("reteach") or [])[:3] if t.strip()],
            "predict": c.get("predict") if (c.get("predict") or {}).get("question") else None,
            "checks": [k for k in (c.get("checks") or [])[:2] if k.get("prompt") and k.get("expected")] if ok else [],
            "typed": _typed(c.get("typed"), page_text(hit)) if ok else None,
            "verified": ok,
            "tag": f"[course ✓: {hit['file']} p.{hit['page']}]" if ok else "[generated]",
            "source": {"path": hit["path"], "file": hit["file"], "page": hit["page"]} if ok else None}
    return out


def _typed(t: dict | None, page: str) -> dict | None:
    """A generated typed check, kept only if answers.verify trusts its key (computed, or found on the page)."""
    if not t or t.get("type") not in answers.TYPES or not t.get("prompt"):
        return None
    keep = {k: v for k, v in t.items() if v not in (None, "", [])}
    return keep if answers.verify(keep, page) else None


def make_pack(vault: Path, module: str, entry: dict, caller=None, search=None) -> dict:
    """Write the topic's pack (one Claude call, then the quote check). Returns it."""
    if search is None:
        import course_index
        search = course_index.search
    hits, seen = [], set()
    for q in [entry["topic"]] + [i["label"][:80] for i in entry["ideas"]][:8]:
        for h in search(module, q, 2):
            if (h["path"], h["page"]) not in seen and len(hits) < 8:
                seen.add((h["path"], h["page"]))
                hits.append(h)
    note = (vault / entry["note"]).read_text(encoding="utf-8", errors="replace")
    note = re.sub(r"<!-- app:start [\w-]+ -->.*?<!-- app:end [\w-]+ -->", "", note, flags=re.S)   # app blocks aren't content
    note = re.sub(r"\n## (Gaps|Explanations|Related|My misconceptions|Exam traps)\n.*?(?=\n## |\Z)", "\n", note, flags=re.S)
    listing = "\n".join(f"- id {i['id']}: {i['label']}" for i in entry["ideas"])
    ex = "\n\n".join(f"<excerpt n={k}> {h['file']} p.{h['page']}\n{h['text'][:3000]}\n</excerpt>" for k, h in enumerate(hits, 1))
    allowed = ", ".join(TYPED_FOR.get(module, ["cloze"]))
    prompt = f"Topic: {entry['topic']} ({module})\nTyped checks allowed for this module: {allowed}\nCode language: {LANG_FOR.get(module, 'none')}\n\n<note>\n{note[:6000]}\n</note>\n\nIdeas:\n{listing}\n\n{ex}"
    raw = (caller or grade.claude_json)(PACK_SYSTEM, prompt, PACK_SCHEMA, PACK_MODEL, 600)
    pack = {"version": PACK_VERSION, "topic": entry["topic"], "module": module, "hash": entry["hash"], "made": f"{dt.datetime.now():%Y-%m-%d %H:%M}",
            "model": PACK_MODEL, "ideas": verify_pack(raw, hits, entry)}
    f = pack_file(vault, module, entry["topic"])
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(pack, ensure_ascii=False, indent=1), encoding="utf-8")
    return pack


def ensure_pack(vault: Path, module: str, entry: dict) -> str:
    """Start making the topic's pack in the background if there's no fresh one. 'ready' | 'making' | 'off'."""
    p = load_pack(vault, module, entry["topic"], entry["hash"])
    if p and p.get("version", 1) >= PACK_VERSION:
        return "ready"
    if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("FLOW_NO_GENERATE"):
        return "off"
    key = f"{module}|{entry['topic']}"
    with _lock:
        t = _running.get(key)
        if t and t.is_alive():
            return "making"

        def work():
            log = vault / ".hub" / "flow" / "packs.log"
            try:
                p = make_pack(vault, module, entry)
                msg = f"ok {sum(1 for i in p['ideas'].values() if i['verified'])}/{len(entry['ideas'])} verified"
            except Exception as e:   # the note's own cards still work; this is logged for a look later
                msg = f"failed: {str(e)[:200]}"
            log.parent.mkdir(parents=True, exist_ok=True)
            with log.open("a", encoding="utf-8") as fh:
                fh.write(f"{dt.datetime.now():%Y-%m-%d %H:%M} {module} / {entry['topic']}: {msg}\n")

        t = threading.Thread(target=work, daemon=True)
        _running[key] = t
        t.start()
    return "making"


# ---------------------------------------------------------------- putting it together
def teach_card(vault: Path, module: str, entry: dict, idea: dict) -> dict:
    p = load_pack(vault, module, entry["topic"], entry["hash"])
    c = (p or {}).get("ideas", {}).get(idea["id"])
    base = note_teach(idea, entry["note"])
    if c and c["teach"]:
        base |= {"lines": c["teach"], "tag": c["tag"], "from": "pack", "source": c.get("source"),
                 "predict": {"question": c["predict"]["question"]} if c.get("predict") else None}
    return base


def reteach_lines(vault: Path, module: str, entry: dict, idea: dict) -> tuple[list[str], str]:
    p = load_pack(vault, module, entry["topic"], entry["hash"])
    c = (p or {}).get("ideas", {}).get(idea["id"])
    if c and c["reteach"]:
        return c["reteach"], c["tag"]
    return [idea["label"]], f"[from your note: {Path(entry['note']).stem}]"


def predict_answer(vault: Path, module: str, entry: dict, idea_id: str) -> str:
    c = ((load_pack(vault, module, entry["topic"], entry["hash"]) or {}).get("ideas") or {}).get(idea_id) or {}
    return (c.get("predict") or {}).get("answer", "")


def checks_for(vault: Path, module: str, entry: dict, idea: dict, bank_items: list[dict]) -> list[dict]:
    """Every check available for an idea, best first (bank MCQs, verified pack questions, the note's own)."""
    out = []
    try:   # the explanation's own per-chunk gap-fills first: each targets one chunk, so no two ideas share one
        from . import explain
        ex = explain.load_idea(vault, module, entry, idea["id"]) or {}
        for k in ex.get("checks") or []:
            out.append({"type": "cloze", "text": k["text"], "blanks": k["blanks"], "from": "explain", "tag": k.get("tag", ""),
                        "chunk": k.get("chunk", 0), "idea": idea["id"], "topic": idea["topic"],
                        "prompt": "Fill in the gap: from what you just read."})
    except Exception:
        pass
    out += [mcq_card(i, idea) for i in bank_for(bank_items, entry["topic"], idea)]
    p = load_pack(vault, module, entry["topic"], entry["hash"])
    c = (p or {}).get("ideas", {}).get(idea["id"])
    t = (c or {}).get("typed")
    if t:
        out.append(typed_card(t, idea, c["tag"]))
    tr = trace_card(idea)
    if tr:
        out.append(tr)
    for k in (c or {}).get("checks", []):
        out.append({"type": "written", "prompt": k["prompt"], "expected": k["expected"], "key_points": k.get("key_points", []),
                    "from": "pack", "tag": c["tag"], "idea": idea["id"], "topic": idea["topic"]})
    try:
        nc = note_check(idea, (vault / entry["note"]).read_text(encoding="utf-8", errors="replace"))
    except OSError:
        nc = None
    if nc:
        out.append(nc)
    out = [k for k in out if answerable(k)]   # a card the page can't give an answer box for is never served
    try:   # every card names its idea, shows what it refers to, or becomes "Explain X in one sentence"
        from . import selfcontained
        ntext = (vault / entry["note"]).read_text(encoding="utf-8", errors="replace")
        out = [selfcontained.make_self_contained(k, idea, vault, module, entry, ntext, (c or {}).get("source")) for k in out]
    except Exception:
        pass
    for k in out:
        extra = f"|{k.get('text', '')}" if k.get("from") == "explain" else ""
        k["key"] = k.get("qid") or hashlib.sha1(f"{k['type']}|{k.get('prompt', '')}{extra}".encode()).hexdigest()[:10]
    return out


WIDGETS = {"mcq", "written", "cloze", "maths", "boolean", "truthtable", "sql", "parsons", "trace", "code", "output",
           "terminal", "whiteboard"}   # hub/static/flow/widgets/index.js


def answerable(c: dict) -> bool:
    """Does this check card render a working answer control? (a widget exists for its type, and the parts that
    widget needs are there: blanks for every gap, options for an MCQ, lines for put-in-order, a question to answer)"""
    import re as _re
    t = c.get("type")
    if t not in WIDGETS:
        return False
    if t == "cloze":
        n = len(c.get("blanks") or [])
        found = {int(x) for x in _re.findall(r"\{\{(\d+)\}\}", c.get("text") or "")}
        return n >= 1 and found == set(range(1, n + 1))
    if t == "mcq":
        opts = (c.get("public") or {}).get("options") or c.get("options") or []
        return len(opts) >= 2
    if t == "parsons":
        return len(c.get("lines") or c.get("order") or []) >= 2
    if t == "truthtable":
        return bool(c.get("expression") or c.get("rows"))
    return bool((c.get("prompt") or (c.get("public") or {}).get("stem") or "").strip())


def typed_card(t: dict, idea: dict, tag: str) -> dict:
    c = dict(t) | {"from": "pack", "tag": tag, "idea": idea["id"], "topic": idea["topic"]}
    if c["type"] == "parsons":   # shown shuffled, never in the right order
        import random
        lines = c["order"][:]
        rng = random.Random(hashlib.sha1("|".join(lines).encode()).hexdigest())
        while lines == c["order"]:
            rng.shuffle(lines)
        c["lines"] = lines
    if c["type"] == "truthtable":
        c["prompt"] = c.get("prompt") or f"Fill in the output column of {c['expression']}."
    c["expected"] = answers.expected_text(c)
    c["key_points"] = []
    return c


def trace_card(idea: dict) -> dict | None:
    """The lecture's own sorting/searching algorithms: a fresh trace, its key computed by running the lecture code."""
    import random
    import algo_practice as ap
    alg = next((a for a, cs in ap.CONCEPTS.items() if idea["topic"] in cs and a != "linear"), None)
    if not alg:
        return None
    rng = random.Random(f"{idea['id']}")
    if alg == "binary":
        letters = sorted(rng.sample("abcdefghijklmnopqrstuvwxyz", 9))
        data, target = letters, rng.choice(letters)
        text = f"Trace the lecture's binary search (search.c: start = 0, end = n, mid = start + (end - start) / 2) for '{target}' in {', '.join(data)}. Integer division."
    else:
        data, target = rng.sample(range(1, 30), 6), None
        text = f"Trace the lecture's {ap.NAMES[alg]} (sort.c) on [{', '.join(map(str, data))}]."
    c = {"type": "trace", "prompt": text, "alg": alg, "data": data, "target": target, "variant": "code",
         "step_help": ap.STEP_HELP[alg], "from": "lecture code", "tag": "[course: the lecture's code, run line for line]",
         "idea": idea["id"], "topic": idea["topic"], "key_points": []}
    import algo_check as ac
    c["steps_expected"] = len(ac.trace(alg, data, target, "code")["steps"])
    c["expected"] = answers.expected_text(c)
    return c


def public(card: dict) -> dict:
    """What the page may see before answering: never the expected answer or the bank's answer."""
    hidden = {"expected", "key_points", "qid", "srs_card", "idea_meta", "retest_of"} | answers.HIDDEN
    return {k: v for k, v in card.items() if k not in hidden}
