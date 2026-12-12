"""Study mode's explanations (v4): every idea of a topic explained for a complete beginner, in small chunks.

One Claude call per topic part (up to PART ideas), streamed as NDJSON so the first idea is ready in seconds:
  line 1   {"kind":"topic","pretrain":[{term,means,excerpt,quote}],"prequestion":{question,answer}}
  then     {"kind":"idea","id":..,"chunks":[{k,text,excerpt,quote}],"reteach":[{k,text,excerpt,quote}]}
Each line is checked and written the moment it arrives:
  .hub/flow/explain/<module>/<topic>/_topic.json and <idea id>.json   (keyed by the note's hash)

Grounding (lexical, no NLI yet): a chunk's quote must be found word for word on the excerpt it cites
([course ✓: file p.N]) or in the student's note ([from your note: …]); otherwise it is tagged [generated]
(examples: [generated example, not run]). An idea whose first chunk is neither quoted nor mostly made of words
from the excerpts/note is dropped, and Study falls back to the note for it.

gen_queue: P0 (the idea you're on), P1 (the rest of today's topic), P2 (the next topic), P3 (overnight backfill,
later). A budget guard caps calls per hour/day (cram.json study.gen_per_hour / gen_per_day); P2+ only runs while
under half the hourly budget. Every call is logged with time to first idea, cost and cache reads (explain.log).
"""
from __future__ import annotations

import datetime as dt
import heapq
import itertools
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from . import cards, grade

VERSION = 4
MODEL = os.environ.get("FLOW_EXPLAIN_MODEL", "sonnet")
EFFORT = os.environ.get("FLOW_EXPLAIN_EFFORT", "low")
PART = 10
KINDS = ("claim", "example", "why", "trap", "exam", "reteach")
LIMITS = {"gen_per_hour": 40, "gen_per_day": 400}
CLOCK_FREE = False   # tests: count polls instead of seconds (the fake clock doesn't move)
WAIT_POLLS = 3
WAIT_S = 45   # Study waits (a "writing…" card) this long for an idea that's being written, then uses the note

SYSTEM = (
    "You explain ONE topic of a university Computer Science module to a student who knows NOTHING about it yet and "
    "has an exam in a few days. You get their concept note (made from the lecture files), its ideas with ids, and "
    "excerpts of the lecture pages. Teach exactly what the lecturers teach, in plain words, like a patient tutor "
    "sitting next to them.\n"
    "Output NDJSON ONLY: one JSON object per line, no prose, no code fences, nothing else.\n"
    "Line 1: {\"kind\":\"topic\",\"pretrain\":[...],\"prequestion\":{...}}\n"
    "  pretrain: 3-6 key words the topic uses, each {\"term\",\"means\" (one plain sentence),\"excerpt\",\"quote\"}.\n"
    "  prequestion: {\"question\",\"answer\"}: one question about the whole topic they can't answer yet but will "
    "be able to by the end (exam style, short answer).\n"
    "Then ONE line per idea, in the order given: {\"kind\":\"idea\",\"id\":...,\"chunks\":[...],\"reteach\":[...]}\n"
    "  chunks: 3-5 small chunks, each AT MOST 60 words, building up step by step, each {\"k\",\"text\",\"excerpt\",\"quote\"}:\n"
    "    k=claim first (the idea itself in simple words; define any new word), then any of: example (a tiny concrete "
    "worked example, every step shown), why (the intuition: why it works or why it matters), trap (the mistake "
    "students make and how to avoid it), exam (how an exam question tests it). Use example wherever there is one.\n"
    "  reteach: 1-2 chunks explaining the same idea from a DIFFERENT angle (an analogy or another example), "
    "k=reteach, for after a wrong answer.\n"
    "  Markdown allowed inside text: `code`, **bold**, short lists, LaTeX $...$ for maths. No headings.\n"
    "excerpt + quote (every chunk and term): the number of the excerpt that supports it and 8-25 consecutive words "
    "copied EXACTLY from that excerpt (checked character by character); excerpt -1 if the words are copied from the "
    "note instead; excerpt 0 and quote \"\" if nothing supports it (an example you made up).\n"
    "Never add content that isn't in the excerpts or the note. Never skip an idea.")


# ---------------------------------------------------------------- files
def topic_dir(vault: Path, module: str, topic: str) -> Path:
    return vault / ".hub" / "flow" / "explain" / module / cards.slug(topic)


def _read(f: Path) -> dict | None:
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write(f: Path, data: dict):
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)


def load_idea(vault: Path, module: str, entry: dict, iid: str) -> dict | None:
    d = _read(topic_dir(vault, module, entry["topic"]) / f"{iid}.json")
    if not d or d.get("hash") != entry["hash"] or d.get("version", 0) < VERSION or d.get("dropped"):
        return None
    return d


def load_topic(vault: Path, module: str, entry: dict) -> dict | None:
    d = _read(topic_dir(vault, module, entry["topic"]) / "_topic.json")
    if not d or d.get("hash") != entry["hash"]:
        return None
    return d


# ---------------------------------------------------------------- grounding
_W = re.compile(r"[a-z0-9_']{3,}")
STOP = set("the and for that this with from are was were has have had not but can its into than then them they "
           "their there which what when where will would could should also each such some only your you our more most "
           "very just like any all one two use used using does doesn way".split())


def _words(s: str) -> set[str]:
    return {w for w in _W.findall((s or "").lower()) if w not in STOP}


def lexical(text: str, source_words: set[str]) -> float:
    w = _words(re.sub(r"`[^`]*`|\$[^$]*\$", " ", text))
    return len(w & source_words) / len(w) if w else 1.0


def ground(c: dict, hits: list[dict], note_text: str, note_stem: str) -> dict:
    """One chunk (or term) with its tag: quote found on its page, in the note, or [generated]."""
    k = c.get("k", "")
    n = int(c.get("excerpt") or 0)
    q = (c.get("quote") or "").strip()
    out = {"k": k, "text": (c.get("text") or c.get("means") or "").strip()}
    if c.get("term"):
        out["term"] = c["term"].strip()
    hit = hits[n - 1] if 1 <= n <= len(hits) else None
    if q and hit and cards.bank.quote_found(q, hit["text"]):
        out |= {"tag": f"[course ✓: {hit['file']} p.{hit['page']}]", "verified": True,
                "source": {"path": hit["path"], "file": hit["file"], "page": hit["page"]}}
    elif q and cards.bank.quote_found(q, note_text):
        out |= {"tag": f"[from your note: {note_stem}]", "verified": True}
    else:
        out |= {"tag": "[generated example, not run]" if k == "example" else "[generated]", "verified": False}
    return out


def check_idea(raw: dict, hits: list[dict], note_text: str, note_stem: str, src_words: set[str]) -> dict:
    chunks = [ground(c, hits, note_text, note_stem) for c in (raw.get("chunks") or [])[:5]
              if (c.get("text") or "").strip() and c.get("k") in KINDS]
    chunks = [c | {"k": c["k"] if c["k"] != "reteach" else "why"} for c in chunks]
    re_ = [ground(c | {"k": "reteach"}, hits, note_text, note_stem) for c in (raw.get("reteach") or [])[:2]
           if (c.get("text") or "").strip()]
    if chunks and chunks[0]["k"] != "claim":
        first = next((k for k, c in enumerate(chunks) if c["k"] == "claim"), None)
        if first is not None:
            chunks.insert(0, chunks.pop(first))
    dropped = not chunks or (not chunks[0]["verified"] and lexical(chunks[0]["text"], src_words) < 0.6)
    for c in chunks + re_:   # an unquoted chunk mostly made of the lecture's own words is grounded enough to show plainly
        c["lexical"] = round(lexical(c["text"], src_words), 2)
    return {"chunks": chunks, "reteach": re_, "dropped": dropped}


# ---------------------------------------------------------------- one call
def _context(vault: Path, module: str, entry: dict, search=None) -> tuple[list[dict], str]:
    if search is None:
        import course_index
        search = course_index.search
    hits, seen = [], set()
    for q in [entry["topic"]] + [i["label"][:80] for i in entry["ideas"]][:10]:
        try:
            found = search(module, q, 2)
        except Exception:
            found = []
        for h in found:
            if (h["path"], h["page"]) not in seen and len(hits) < 8:
                seen.add((h["path"], h["page"]))
                hits.append(h)
    note = (vault / entry["note"]).read_text(encoding="utf-8", errors="replace")
    note = re.sub(r"\n## (Gaps|Explanations|Related|Flashcards)\n.*?(?=\n## |\Z)", "\n", note, flags=re.S)
    return hits, note


def stream_claude(system: str, prompt: str, timeout: int = 600, model: str = "", effort: str = ""):
    """Yield text deltas from `claude -p` as they arrive; the last item is the result dict (cost, usage)."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        raise RuntimeError("not run in tests")
    cmd = [grade.CLAUDE, "-p", "--model", model or MODEL, "--effort", effort or EFFORT, "--output-format", "stream-json", "--verbose",
           "--include-partial-messages", "--system-prompt", system, "--tools", "", "--strict-mcp-config",
           "--disable-slash-commands", "--no-session-persistence"]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                         encoding="utf-8", errors="replace", cwd=tempfile.gettempdir())
    p.stdin.write(prompt)
    p.stdin.close()
    killer = threading.Timer(timeout, p.kill)
    killer.start()
    try:
        for line in p.stdout:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("type") == "stream_event":
                d = (ev.get("event") or {}).get("delta") or {}
                if d.get("type") == "text_delta":
                    yield d.get("text", "")
            elif ev.get("type") == "result":
                yield ev
    finally:
        killer.cancel()
        p.wait()


def generate(vault: Path, module: str, entry: dict, ids: list[str], with_topic: bool, runner=None, search=None) -> dict:
    """Write explanations for `ids` (in that order) as they stream in. Returns stats for the log."""
    t0 = time.time()
    hits, note = _context(vault, module, entry, search)
    stem = Path(entry["note"]).stem
    src = _words(note) | set().union(*[_words(h["text"]) for h in hits]) if hits else _words(note)
    by = {i["id"]: i for i in entry["ideas"]}
    listing = "\n".join(f"- id {i}: {by[i]['label']}" for i in ids if i in by)
    ex = "\n\n".join(f"<excerpt n={k}> {h['file']} p.{h['page']}\n{h['text'][:3000]}\n</excerpt>" for k, h in enumerate(hits, 1))
    head = "Start with the topic line, then the ideas." if with_topic else "Skip the topic line: write only the idea lines."
    prompt = f"Topic: {entry['topic']} ({module})\n{head}\n\n<note>\n{note[:7000]}\n</note>\n\nIdeas (explain each, in this order):\n{listing}\n\n{ex}"
    d = topic_dir(vault, module, entry["topic"])
    stats = {"first_s": None, "ideas": 0, "dropped": 0, "cost": 0.0, "cache_read": 0, "input": 0, "output": 0}
    buf = ""

    def take(line: str):
        line = line.strip().strip("`")
        if not line.startswith("{"):
            return
        try:
            obj = json.loads(line)
        except ValueError:
            return
        made = f"{dt.datetime.now():%Y-%m-%d %H:%M}"
        if obj.get("kind") == "topic" and with_topic:
            pre = [ground(x, hits, note, stem) for x in (obj.get("pretrain") or [])[:6] if x.get("term")]
            pq = obj.get("prequestion") or {}
            _write(d / "_topic.json", {"version": VERSION, "hash": entry["hash"], "made": made, "pretrain": pre,
                                       "prequestion": pq if pq.get("question") else None})
        elif obj.get("kind") == "idea" and obj.get("id") in by:
            r = check_idea(obj, hits, note, stem, src)
            _write(d / f"{obj['id']}.json", {"version": VERSION, "hash": entry["hash"], "made": made, "model": MODEL} | r)
            stats["ideas"] += 1
            stats["dropped"] += 1 if r["dropped"] else 0
            if stats["first_s"] is None:
                stats["first_s"] = round(time.time() - t0, 1)

    for piece in (runner or stream_claude)(SYSTEM, prompt):
        if isinstance(piece, dict):   # the result event
            u = piece.get("usage") or {}
            stats |= {"cost": piece.get("total_cost_usd") or 0.0, "cache_read": u.get("cache_read_input_tokens", 0),
                      "input": u.get("input_tokens", 0), "output": u.get("output_tokens", 0)}
            if piece.get("result") and not stats["ideas"]:
                for line in piece["result"].splitlines():
                    take(line)
            continue
        buf += piece
        while "\n" in buf:
            line, buf = buf.split("\n", 1)
            take(line)
    if buf.strip():
        take(buf)
    stats["total_s"] = round(time.time() - t0, 1)
    return stats


# ---------------------------------------------------------------- the queue
_q: list = []
_seq = itertools.count()
_lock = threading.RLock()
_active: dict[str, float] = {}   # "module|topic|part" -> started
_calls: list[float] = []
_workers: list[threading.Thread] = []
WORKERS = 2
FIRST = 2   # a topic's first call writes only its first 2 ideas (fast); the rest + key words run alongside it
RUNNER = None   # tests: a fake stream
SEARCH = None


def _limits(vault: Path) -> dict:
    try:
        import cram
        return LIMITS | {k: v for k, v in (cram.load_settings(vault).get("study") or {}).items() if k in LIMITS}
    except Exception:
        return dict(LIMITS)


def _log(vault: Path, msg: str):
    f = vault / ".hub" / "flow" / "explain.log"
    f.parent.mkdir(parents=True, exist_ok=True)
    with f.open("a", encoding="utf-8") as fh:
        fh.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")


def off() -> bool:
    return bool(os.environ.get("FLOW_NO_GENERATE")) or (bool(os.environ.get("PYTEST_CURRENT_TEST")) and RUNNER is None)


def _dropped(vault: Path, module: str, entry: dict, iid: str) -> bool:
    d = _read(topic_dir(vault, module, entry["topic"]) / f"{iid}.json")
    return bool(d and d.get("hash") == entry["hash"] and d.get("dropped"))


def missing(vault: Path, module: str, entry: dict) -> list[str]:
    return [i["id"] for i in entry["ideas"]
            if not load_idea(vault, module, entry, i["id"]) and not _dropped(vault, module, entry, i["id"])]


def _busy(tkey: str) -> bool:
    return any(k.startswith(tkey + "|") for k in _active) or any(item[4] == tkey for item in _q)


def request(vault: Path, module: str, entry: dict, prio: int, first: str = "") -> str:
    """Queue the topic's missing explanations ('ready' | 'making' | 'queued' | 'off')."""
    todo = missing(vault, module, entry)
    if not todo:
        return "ready"
    if off():
        return "off"
    tkey = f"{module}|{entry['topic']}"
    with _lock:
        if any(k.startswith(tkey + "|") for k in _active):
            return "making"
        if first in todo:
            todo.remove(first)
            todo.insert(0, first)
        queued = [k for k, item in enumerate(_q) if item[4] == tkey]
        if queued:
            for k in queued:
                if prio < _q[k][0]:
                    _q[k] = (prio,) + _q[k][1:]
            heapq.heapify(_q)
            return "queued"
        need_topic = load_topic(vault, module, entry) is None
        parts = [todo[:FIRST], todo[FIRST:]] if len(todo) > FIRST else [todo]
        for n, ids in enumerate(parts):
            for k in range(0, len(ids), PART):
                chunk = ids[k:k + PART]
                with_topic = need_topic and n == len(parts) - 1 and k == 0
                heapq.heappush(_q, (prio + (0 if n == 0 and k == 0 else 0.1 * (1 + k // PART)), next(_seq), vault,
                                    f"{tkey}|{n}.{k}", tkey, module, entry, chunk, with_topic))
        _start()
    return "queued"


def status(vault: Path, module: str, entry: dict, iid: str) -> dict:
    if load_idea(vault, module, entry, iid):
        return {"status": "ready"}
    tkey = f"{module}|{entry['topic']}"
    with _lock:
        act = [v for k, v in _active.items() if k.startswith(tkey + "|")]
        if act:
            return {"status": "making", "since": round(time.time() - min(act), 1)}
        if any(item[4] == tkey for item in _q):
            return {"status": "queued"}
    return {"status": "off" if off() else "none"}


def _start():
    _workers[:] = [w for w in _workers if w.is_alive()]
    while len(_workers) < min(WORKERS, len(_q) + len(_workers)) and len(_workers) < WORKERS:
        w = threading.Thread(target=_run, daemon=True)
        _workers.append(w)
        w.start()


def _budget_ok(vault: Path, prio: float) -> bool:
    lim = _limits(vault)
    now = time.time()
    hour = sum(1 for c in _calls if now - c < 3600)
    day = sum(1 for c in _calls if now - c < 86400)
    if day >= lim["gen_per_day"]:
        return False
    if prio < 1:
        return True
    if prio >= 2:
        return hour < lim["gen_per_hour"] / 2
    return hour < lim["gen_per_hour"]


def _run():
    while True:
        with _lock:
            if not _q:
                return
            prio, _, vault, jkey, tkey, module, entry, ids, with_topic = heapq.heappop(_q)
            if not _budget_ok(vault, prio):
                _log(vault, f"budget: skipped P{int(prio)} {tkey}")
                continue
            _active[jkey] = time.time()
            _calls.append(time.time())
            del _calls[:-1000]
        try:
            st = generate(vault, module, entry, ids, with_topic=with_topic, runner=RUNNER, search=SEARCH)
            _log(vault, f"P{int(prio)} {tkey} [{len(ids)} ideas{', +key words' if with_topic else ''}]: {st['ideas']} written "
                        f"({st['dropped']} dropped), first idea {st['first_s']} s, all {st['total_s']} s, ${st['cost']:.4f}, "
                        f"cache read {st['cache_read']}, in {st['input']}, out {st['output']}")
        except Exception as e:   # Study falls back to the note; the next request retries
            _log(vault, f"P{int(prio)} {tkey}: failed: {str(e)[:200]}")
        finally:
            with _lock:
                _active.pop(jkey, None)


def wait_idle(timeout: float = 10):
    """Tests: until the queue is empty and nothing is being written."""
    end = time.time() + timeout
    while time.time() < end:
        with _lock:
            if not _q and not _active and not any(w.is_alive() for w in _workers):
                return True
        time.sleep(0.02)
    return False


# ---------------------------------------------------------------- variants on demand (S / E / W / D)
VARIANTS = {"simpler": "Explain it again more simply: fewer symbols, everyday words, one concrete case.",
            "example": "Give ONE new worked example not already given above, every step shown.",
            "why": "Explain WHY it is true or why it works: the intuition, in plain words.",
            "diagram": "Draw it as a small ASCII diagram (in a ``` code block, at most 15 lines, 60 columns) with one "
                       "sentence saying what it shows.",
            "deeper": "Go deeper: the formal definition or a proof sketch, as the lecture states it."}
VARIANT_MODEL = {"deeper": ("opus", "medium")}
VARIANT_DEFAULT = (os.environ.get("FLOW_VARIANT_MODEL", "haiku"), "low")
VARIANT_SYSTEM = (
    "You re-explain ONE idea of a university Computer Science topic for a student who didn't get it the first time. "
    "Use the lecture's notation. You get the note, lecture excerpts, the idea and the chunks already shown. Output "
    "NDJSON ONLY, one line per chunk, 1-3 lines: {\"k\":\"" + "variant" + "\",\"text\":...,\"excerpt\":n,\"quote\":...} "
    "where text is AT MOST 70 words (markdown allowed, `code`, $maths$), and excerpt + quote = 8-25 words copied "
    "EXACTLY from that excerpt (-1 if copied from the note, 0 and \"\" if nothing supports it). Never add content "
    "that isn't in the excerpts or the note.")
_vjobs: dict[str, dict] = {}


def variant_file(vault: Path, module: str, entry: dict, iid: str, kind: str, n: int = 0) -> Path:
    return topic_dir(vault, module, entry["topic"]) / f"{iid}.v-{kind}{'-' + str(n) if n else ''}.json"


def load_variant(vault: Path, module: str, entry: dict, iid: str, kind: str, n: int = 0) -> dict | None:
    d = _read(variant_file(vault, module, entry, iid, kind, n))
    return d if d and d.get("hash") == entry["hash"] else None


def make_variant(vault: Path, module: str, entry: dict, idea: dict, kind: str, n: int = 0, runner=None, search=None) -> dict:
    hits, note = _context(vault, module, entry, search)
    stem = Path(entry["note"]).stem
    src = _words(note) | (set().union(*[_words(h["text"]) for h in hits]) if hits else set())
    shown = load_idea(vault, module, entry, idea["id"]) or {"chunks": []}
    before = [c["text"] for c in shown["chunks"]]
    for k in range(n):   # earlier examples too, so a new one is new
        prev = load_variant(vault, module, entry, idea["id"], kind, k)
        before += [c["text"] for c in (prev or {}).get("chunks", [])]
    ex = "\n\n".join(f"<excerpt n={k}> {h['file']} p.{h['page']}\n{h['text'][:3000]}\n</excerpt>" for k, h in enumerate(hits, 1))
    already = "\n".join(f"- {b}" for b in before) or "(nothing yet)"
    prompt = (f"{ex}\n\n<note>\n{note[:6000]}\n</note>\n\nTopic: {entry['topic']} ({module})\n"
              f"Already shown:\n{already}\n\nIDEA: {idea['label']}\nVARIANT: {VARIANTS[kind]}")
    model, effort = VARIANT_MODEL.get(kind, VARIANT_DEFAULT)
    text = ""
    run = runner or (lambda s, p: _stream_with(s, p, model, effort))
    t0 = time.time()
    cost = 0.0
    for piece in run(VARIANT_SYSTEM, prompt):
        if isinstance(piece, dict):
            cost = piece.get("total_cost_usd") or 0.0
            if not text and piece.get("result"):
                text = piece["result"]
            continue
        text += piece
    chunks = []
    for line in text.splitlines():
        line = line.strip().strip("`")
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if (obj.get("text") or "").strip():
            g = ground(obj | {"k": "example" if kind == "example" else kind}, hits, note, stem)
            g["lexical"] = round(lexical(g["text"], src), 2)
            chunks.append(g)
    out = {"version": VERSION, "hash": entry["hash"], "kind": kind, "n": n, "model": model, "chunks": chunks[:3],
           "made": f"{dt.datetime.now():%Y-%m-%d %H:%M}"}
    if chunks:
        _write(variant_file(vault, module, entry, idea["id"], kind, n), out)
    _log(vault, f"variant {kind}{'-' + str(n) if n else ''} {module}|{entry['topic']}|{idea['id']}: {len(chunks)} chunks, "
                f"{time.time() - t0:.1f} s, ${cost:.4f}")
    return out


def _stream_with(system: str, prompt: str, model: str, effort: str):
    yield from stream_claude(system, prompt, timeout=240, model=model, effort=effort)


def variant(vault: Path, module: str, entry: dict, idea: dict, kind: str, n: int = 0) -> dict:
    """Start (or reuse) a variant: {'status': 'ready', 'chunks': [...]} | {'status': 'making', 'job': id}."""
    if kind not in VARIANTS:
        return {"status": "error", "error": f"unknown variant {kind}"}
    n = max(0, min(int(n), 2))
    have = load_variant(vault, module, entry, idea["id"], kind, n)
    if have:
        return {"status": "ready", "chunks": have["chunks"], "kind": kind, "n": n}
    if off():
        return {"status": "off"}
    job = f"{module}|{entry['topic']}|{idea['id']}|{kind}|{n}"
    with _lock:
        j = _vjobs.get(job)
        if j and j["status"] == "making":
            return {"status": "making", "job": job}
        _vjobs[job] = {"status": "making", "started": time.time()}

    def work():
        try:
            out = make_variant(vault, module, entry, idea, kind, n, runner=RUNNER, search=SEARCH)
            res = {"status": "ready", "chunks": out["chunks"], "kind": kind, "n": n} if out["chunks"] else \
                {"status": "error", "error": "Nothing usable came back; try again."}
        except Exception as e:
            res = {"status": "error", "error": str(e)[:200]}
        with _lock:
            _vjobs[job] = res
    threading.Thread(target=work, daemon=True).start()
    return {"status": "making", "job": job}


def variant_job(job: str) -> dict:
    with _lock:
        return dict(_vjobs.get(job) or {"status": "error", "error": "no such job"})
