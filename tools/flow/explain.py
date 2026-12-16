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

from . import cards, clozefix, grade, spend, usage_guard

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
    "  An example chunk that shows code in the course language (Haskell, C, Python or bash) ALSO gets \"code\" (a "
    "complete runnable program that prints exactly what the example claims: a main for Haskell/C), \"lang\" "
    "(haskell|c|python|bash) and \"shows\" (the exact output the text claims). It is run before you're shown it.\n"
    "  checks: ONE quick check per chunk, each {\"chunk\" (the chunk's index, 0-based),\"text\",\"blanks\",\"excerpt\"}: "
    "text = 1-2 sentences copied EXACTLY from the cited excerpt (or the note, excerpt -1) that state THAT chunk's specific "
    "claim, example or trap, with 1-2 key words replaced by {{1}}, {{2}}; blanks = [[\"answer\",\"accepted alternative\"..],..]. "
    "Every check in the topic must ask something different (never the same sentence twice).\n"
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
    if k in ("example", "reteach") and c.get("code") and c.get("lang"):
        out["run"] = {"code": str(c["code"])[:4000], "lang": str(c["lang"]).lower().strip(), "shows": str(c.get("shows") or "")[:1000]}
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
    checks = []
    for k in (raw.get("checks") or [])[:6]:   # one gap-fill per chunk, kept only if its filled sentence is on the page/note
        try:
            text, blanks, n = str(k.get("text") or ""), [[str(a) for a in b][:4] for b in (k.get("blanks") or [])], int(k.get("excerpt") or 0)
        except (TypeError, ValueError):
            continue
        filled = text
        for i, alts in enumerate(blanks, 1):
            filled = filled.replace("{{%d}}" % i, alts[0] if alts else "")
        if not (1 <= len(blanks) <= 2) or "{{" in filled or any(not b for b in blanks) \
                or any("{{%d}}" % i not in text for i in range(1, len(blanks) + 1)):   # every gap must be in the sentence
            continue
        hit = hits[n - 1] if 1 <= n <= len(hits) else None
        if hit and cards.bank.quote_found(filled, hit["text"]):
            tag = f"[course ✓: {hit['file']} p.{hit['page']}]"
        elif cards.bank.quote_found(filled, note_text):
            tag = f"[from your note: {note_stem}]"
        else:
            continue
        if "[course" in tag:
            text = clozefix.unglue(text, clozefix._vocab(note_text))
        if not clozefix.acceptable(text):   # a cut fragment or glued words: the whole sentence from the note (else the page), or nothing
            got = clozefix.extend(text, blanks, [note_text, hit["text"] if hit else ""])
            if not got:
                continue
            text = got[0]
        checks.append({"chunk": int(k.get("chunk") or 0), "type": "cloze", "text": text, "blanks": blanks, "tag": tag})
    for c in chunks + re_:   # an unquoted chunk mostly made of the lecture's own words is grounded enough to show plainly
        c["lexical"] = round(lexical(c["text"], src_words), 2)
    return {"chunks": chunks, "reteach": re_, "dropped": dropped, "checks": checks}


# ---------------------------------------------------------------- examples are run
RUN_BATCH = None   # tests: a fake runner.run_batch


def verify_examples(r: dict) -> dict:
    """Run every code example of one idea in ONE sandbox start. Output as claimed: [generated: Example ✓ ran]. It ran
    but printed something else: the claimed output in the text is replaced by the real one (✓ ran, output
    corrected) or, if it can't be found in the text, the example is hidden. It didn't compile/run: hidden. WSL
    unavailable: kept as "[generated example, not run]". The idea's checks never depend on its examples."""
    from . import runner
    pool = [c for c in r["chunks"] + r["reteach"] if c.get("run")]
    res = (RUN_BATCH or runner.run_batch)([(c["run"]["lang"], c["run"]["code"]) for c in pool])
    hide = set()
    for c, x in zip(pool, res):
        run = c.pop("run")
        if x.get("unavailable") or x.get("rc") is None and not x.get("out"):
            c["tag"] = "[generated example, not run]"
            continue
        got = (x.get("out") or "").strip()
        shows = run.get("shows", "").strip()
        if x.get("ok") and (not shows or runner.same_output(got, shows)):
            c |= {"tag": "[generated: Example ✓ ran]", "ran": True}
        elif x.get("ok") and shows and shows in c["text"] and got and len(got) < 300:
            c |= {"text": c["text"].replace(shows, got), "tag": "[generated: Example ✓ ran, output corrected]", "ran": True,
                  "claimed": shows}
        else:
            hide.add(id(c))
            c["hidden_reason"] = ("it printed something else" if x.get("ok") else "it didn't run") + f": {got[:200]}"
    hidden = [c for c in r["chunks"] + r["reteach"] if id(c) in hide]
    r["chunks"] = [c for c in r["chunks"] if id(c) not in hide] or r["chunks"][:1]
    r["reteach"] = [c for c in r["reteach"] if id(c) not in hide]
    if hidden:
        r["hidden_examples"] = hidden
    return r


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


_ctx = threading.local()   # per worker thread: role (fg|bg), prio, model, awake


def stream_claude(system: str, prompt: str, timeout: int = 600, model: str = "", effort: str = ""):
    """Yield text deltas from `claude -p` as they arrive; the last item is the result dict (cost, usage)."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        raise RuntimeError("not run in tests")
    role = getattr(_ctx, "role", "fg")
    vault = usage_guard.VAULT
    if vault:   # the one gate in front of every Claude call
        ok, why = usage_guard.allow(vault, role, getattr(_ctx, "prio", 0), awake=getattr(_ctx, "awake", True))
        if not ok:
            usage_guard.log(vault, f"skipped {role} call: {why}")
            raise RuntimeError(why)
    elif spend.capped():
        raise RuntimeError("Daily AI budget reached")
    model = model or getattr(_ctx, "model", "") or MODEL
    cmd = [grade.CLAUDE, "-p", "--model", model, "--effort", effort or EFFORT, "--output-format", "stream-json", "--verbose",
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
                if ev.get("is_error") and re.search(r"limit|quota|resets", str(ev.get("result", "")), re.I):   # the API refused
                    usage_guard.hard(usage_guard.refusal_reset(str(ev.get("result", ""))), "usage limit", vault)
                if vault:
                    usage_guard.record(vault, getattr(_ctx, "kind", "explain"), model, ev.get("total_cost_usd"), role)
                yield ev
            elif "rate_limit" in str(ev.get("type", "")):   # your plan's usage: the guard switches background off on a warning
                usage_guard.observe(ev, vault)
                _rate(ev)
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
            if any(c.get("run") for c in r["chunks"] + r["reteach"]):
                r = verify_examples(r)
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
WORKERS = 1   # one Claude job at a time, in the order you'll meet the ideas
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


WHY: dict[str, str] = {}   # topic key -> why generation was skipped (shown on the card, never "still generating" for ever)


def request(vault: Path, module: str, entry: dict, prio: int, first: str = "", limit: int = 0, ids: list[str] | None = None) -> str:
    """Queue the topic's missing explanations ('ready' | 'making' | 'queued' | 'off')."""
    todo = missing(vault, module, entry)
    if not todo:
        return "ready"
    if off():
        return "off"
    tkey = f"{module}|{entry['topic']}"
    ok, why = usage_guard.allow(vault, "fg", prio)
    if not ok or prio >= 2:
        WHY[tkey] = why or "Paused: usage guard"
        usage_guard.log(vault, f"skipped P{int(prio)} {tkey}: {WHY[tkey]}")
        return "paused"
    WHY.pop(tkey, None)
    if ids:
        todo = [i for i in ids if i in todo]
    if first in todo:
        todo.remove(first)
        todo.insert(0, first)
    if limit:
        todo = todo[:limit]
    with _lock:
        if any(k.startswith(tkey + "|") for k in _active):
            return "making"
        queued = [k for k, item in enumerate(_q) if item[4] == tkey]
        if queued:
            for k in queued:
                if prio < _q[k][0]:
                    _q[k] = (prio,) + _q[k][1:]
            heapq.heapify(_q)
            return "queued"
        need_topic = load_topic(vault, module, entry) is None
        parts = [todo[:FIRST], todo[FIRST:]] if len(todo) > FIRST else [todo]
        parts = [x for x in parts if x]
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
    if WHY.get(tkey):
        return {"status": "paused", "why": WHY[tkey]}
    return {"status": "off" if off() else "none"}


def _start():
    _workers[:] = [w for w in _workers if w.is_alive()]
    while len(_workers) < min(WORKERS, len(_q) + len(_workers)) and len(_workers) < WORKERS:
        w = threading.Thread(target=_run, daemon=True)
        _workers.append(w)
        w.start()


RATE: dict = {}   # the last rate-limit event seen per window type: {type: {status, utilization, resetsAt}}
NIGHT = (23, 7)   # P3 runs only between these hours


def _rate(ev: dict):
    """Read a rate_limit_event defensively (field names unverified: the first raw one is logged)."""
    info = ev.get("rate_limit_info") or ev.get("rate_limit") or ev
    typ = str(info.get("rateLimitType") or info.get("type") or info.get("window") or "unknown")
    if typ == "rate_limit_event":
        typ = "unknown"
    if not RATE:
        try:
            _log(VAULT_FOR_LOG or Path("."), "first rate-limit event: " + json.dumps(ev)[:500])
        except Exception:
            pass
    util = info.get("utilization")
    try:
        util = float(util) if util is not None else None
        if util is not None and util > 1.5:   # percent, not a fraction
            util /= 100
    except (TypeError, ValueError):
        util = None
    RATE[typ] = {"status": str(info.get("status") or ""), "utilization": util, "resetsAt": info.get("resetsAt"), "at": time.time()}


VAULT_FOR_LOG: Path | None = None


def night(t: dt.datetime | None = None) -> bool:
    h = (t or dt.datetime.now()).hour
    return h >= NIGHT[0] or h < NIGHT[1]


def usage_ok_for_backfill() -> bool:
    """P3 only while the 5-hour window is under 50% and the weekly one under 60%, and nothing warns or refuses."""
    for typ, r in RATE.items():
        if time.time() - r.get("at", 0) > 6 * 3600:
            continue
        if r.get("status") in ("allowed_warning", "rejected"):
            return False
        u = r.get("utilization")
        if u is None:
            continue
        if ("five" in typ or "5" in typ) and u >= 0.5:
            return False
        if ("seven" in typ or "week" in typ) and u >= 0.6:
            return False
    return True


def rejected() -> bool:
    """The usage guard says no right now (a recent rate-limit event with status rejected)."""
    return any(r.get("status") == "rejected" and time.time() - r.get("at", 0) < 6 * 3600
               and not (r.get("resetsAt") and float(r["resetsAt"]) < time.time()) for r in RATE.values())


def warned() -> bool:
    """A rate_limit_event said allowed_warning this session: no more prefetch until the hub restarts."""
    return any(r.get("status") == "allowed_warning" for r in RATE.values())


def kick():
    """Back at a card: restart the workers if work was left queued while away."""
    with _lock:
        if _q:
            _start()


def _budget_ok(vault: Path, prio: float) -> bool:
    if rejected() or spend.capped(vault):
        return False
    if 2 <= prio < 3:   # no next-but-one topics (spend only on what's about to be used)
        return False
    if prio >= 1 and prio < 3 and (warned() or not spend.prefetch_ok(vault)):
        return False
    lim = _limits(vault)
    now = time.time()
    if prio >= 3:   # background: the usage guard decides (caps, night pause, warnings, battery, 1 job / 3 min)
        return usage_guard.allow(vault, "bg")[0]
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
            item = heapq.heappop(_q)
            prio, _, vault, jkey, tkey, module, entry, ids, with_topic = item
            bg = prio >= 3
            if bg == spend.present():   # a card job waits for you to be studying; a background job waits for you NOT to be
                heapq.heappush(_q, item)
                return
            if not _budget_ok(vault, prio):
                _log(vault, f"budget: skipped P{int(prio)} {tkey}: {usage_guard.allow(vault, 'bg' if bg else 'fg', prio)[1] or 'budget'}")
                WHY[tkey] = usage_guard.allow(vault, "bg" if bg else "fg", prio)[1] or "Paused: usage guard"
                continue
            if bg:
                usage_guard.start_bg(vault)
            _active[jkey] = time.time()
            _calls.append(time.time())
            del _calls[:-1000]
        _ctx.role, _ctx.prio, _ctx.model = ("bg" if bg else "fg"), prio, _BGMODEL.pop(jkey, "")
        try:
            st = generate(vault, module, entry, ids, with_topic=with_topic, runner=RUNNER, search=SEARCH)
            spend.add(st.get("cost"), "explain", vault)
            _log(vault, f"P{int(prio)} {tkey} [{len(ids)} ideas{', +key words' if with_topic else ''}]: {st['ideas']} written "
                        f"({st['dropped']} dropped), first idea {st['first_s']} s, all {st['total_s']} s, ${st['cost']:.4f}, "
                        f"cache read {st['cache_read']}, in {st['input']}, out {st['output']}")
        except Exception as e:   # Study falls back to the note; the next request retries
            _log(vault, f"P{int(prio)} {tkey}: failed: {str(e)[:200]}")
            WHY[tkey] = str(e)[:120] if str(e).startswith(("Paused", "Waiting")) else "Couldn't write it just now; will retry"
        finally:
            with _lock:
                _active.pop(jkey, None)


_BGMODEL: dict[str, str] = {}


def plan_order(vault: Path) -> list[tuple[str, dict]]:
    """Upcoming topics in plan order: Mathematics A, then IFP Haskell (F lectures), then IFP C."""
    from . import ideas
    out = []
    for m in ("Mathematics A", "Imperative and Functional Programming"):
        es = list(ideas.module_ideas(vault, m))
        if m.startswith("Imperative"):
            es.sort(key=lambda e: 0 if str(e.get("lecture", "")).lstrip().upper().startswith("F") else 1)
        out += [(m, e) for e in es]
    return out


def request_bg(vault: Path) -> str:
    """Queue ONE background job: the next few missing ideas of the first topic in plan order that still has any."""
    for m, e in plan_order(vault):
        todo = missing(vault, m, e)
        tkey = f"{m}|{e['topic']}"
        if not todo or _busy(tkey):
            continue
        ids = todo[:5]
        low = e.get("band") == "low" or all(i.get("nonexam") for i in e["ideas"] if i["id"] in ids)
        with _lock:
            jkey = f"{tkey}|bg{next(_seq)}"
            _BGMODEL[jkey] = "haiku" if low else "sonnet"
            heapq.heappush(_q, (3, next(_seq), vault, jkey, tkey, m, e, ids, load_topic(vault, m, e) is None))
            _start()
        return tkey
    return ""


def bg_loop(vault: Path, every: int = 30):
    """Started with the hub. Nothing runs while you're studying; one job at most every 3 min when you're not, and only
    while the usage guard allows it. Every skip reason goes to explain.log (once per change)."""
    global VAULT_FOR_LOG
    VAULT_FOR_LOG = vault
    usage_guard.VAULT = vault
    last = ""
    while True:
        try:
            awake = usage_guard.tick(vault, every)
            if not off() and not spend.present() and not _q and not _active:
                ok, why = usage_guard.allow(vault, "bg", awake=awake)
                if ok:
                    t = request_bg(vault)
                    why = f"queued background job for {t}" if t else "nothing left to write"
                    if t:
                        usage_guard.log(vault, why)
                if (why or "") != last and not ok:
                    usage_guard.log(vault, f"background idle: {why}")
                last = why if not ok else ""
        except Exception as e:
            print("flow: bg:", e)
        time.sleep(every)


def backfill(vault: Path, days: int = 10) -> int:
    """P3: queue every idea still without an explanation, in modules whose exam is within `days`, in plan order
    (one topic's ideas together, so the prompt cache stays warm). Runs only at night; returns topics queued."""
    global VAULT_FOR_LOG
    VAULT_FOR_LOG = vault
    if off() or not night():
        return 0
    from . import ideas, planner
    n = 0
    t = planner.now()
    for m in planner.exam_modules(vault, t):
        e = planner.exam_dt(vault, m)
        if not e or (e - t).days > days:
            continue
        for entry in ideas.module_ideas(vault, m):
            if missing(vault, m, entry) and request(vault, m, entry, 3) == "queued":
                n += 1
    if n:
        _log(vault, f"P3 backfill: {n} topic(s) queued")
    return n


def sweep(vault: Path) -> int:
    """Every idea whose explanation is missing (never written, failed, skipped by the budget, or only the note
    fallback so far) is queued again: the current topic first (P0), then the upcoming ones in plan order (P1, P2).
    Nothing while usage is refused. Returns topics queued."""
    global VAULT_FOR_LOG
    VAULT_FOR_LOG = vault
    if off() or rejected():
        return 0
    from . import ideas, planner
    order: list[tuple[str, str]] = []
    try:
        st = json.loads((vault / "Progress" / "flow" / "study.json").read_text(encoding="utf-8"))
        cur = (st.get("session") or {}).get("current") or {}
        pin = (st.get("session") or {}).get("pin") or {}
        for x in (cur, pin):
            if x.get("module") and x.get("topic"):
                order.append((x["module"], x["topic"]))
    except (OSError, ValueError):
        pass
    t = planner.now()
    for m in planner.exam_modules(vault, t):
        for e in ideas.module_ideas(vault, m):
            order.append((m, e["topic"]))
    n, seen = 0, set()
    for k, (m, topic) in enumerate(dict.fromkeys(order)):
        e = ideas.topic_entry(vault, m, topic)
        if not e or (m, topic) in seen:
            continue
        seen.add((m, topic))
        if missing(vault, m, e):
            if request(vault, m, e, 0 if k == 0 else 1 if n < 3 else 2) in ("queued", "making"):
                n += 1
    if n:
        _log(vault, f"sweep: {n} topic(s) with missing explanations queued")
    return n


def sweep_loop(vault: Path, every: int = 600):
    """Started with the hub: a sweep at start, every 10 min, and straight away when usage comes back after a refusal."""
    was, last = False, 0.0
    while True:
        try:
            now_rej = rejected()
            if (was and not now_rej) or time.time() - last >= every:
                if was and not now_rej:
                    _log(vault, "usage back: resuming the explanation queue")
                if not now_rej:
                    sweep(vault)
                    last = time.time()
            was = now_rej
        except Exception as e:
            print("flow: sweep:", e)
        time.sleep(30)


def backfill_loop(vault: Path):
    """Started with the hub: every 30 min, at night only."""
    while True:
        try:
            if night() and not _q:
                backfill(vault)
        except Exception as e:
            print("flow: backfill:", e)
        time.sleep(1800)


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
    spend.add(cost, "variant", vault)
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
    if spend.capped(vault):
        return {"status": "paused", "error": "Daily AI budget reached: showing your notes."}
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
