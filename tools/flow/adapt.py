"""Explanations tailored to what I've actually done (§8f): the base explanation per idea stays cached and grounded;
on top of it a small just-in-time *delta* is written from my record.

  learner_context(vault, module, topic, idea)  what the record says (≤ ~450 tokens): my pretest, recent wrong answers
                                               (verbatim only: Flow mistakes < 7 days old, with their question), previous
                                               misconceptions (described generally), weak
                                               prerequisites, pace, struggling
  fingerprint(ctx)                             sha1 of the material fields only (a plain right answer doesn't change it)
  adapt_plan(chunks, ctx)                      free shaping: pretest right and fast -> skip claim + example (the check
                                               still comes); struggling -> full depth
  request_delta(...)                           Haiku, effort low: <=2 chunks that refute my misconception before the
                                               trap; cached per idea + fingerprint (3 days). No "last time" card.

Reasons shown on the "Tailored to you" pill come from the context, never from the model.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import threading
import time
from pathlib import Path

from . import explain, ideas

TOKENS = 450
TTL_DAYS = 3
DELTA_MODEL = ("haiku", "low")
_jobs: dict[str, str] = {}
_lock = threading.RLock()
RUNNER = None   # tests

DELTA_SYSTEM = (
    "You add at most TWO short chunks to an explanation a student is about to read again, tailored to their record. "
    "You get lecture excerpts, the explanation already written (base chunks), the student's CONTEXT (their own "
    "wrong answers and misconceptions) and the idea. Output NDJSON ONLY, one line per chunk:\n"
    "{\"kind\":\"delta\",\"slot\":\"before_trap|after_claim|bridge\",\"for\":\"what it targets\",\"k\":\"trap|bridge|example\","
    "\"type\":\"course_fact|learner|example\",\"text\":\"<=60 words\",\"excerpt\":n,\"quote\":\"8-25 words copied exactly\"}\n"
    "Rules: refute each open misconception BEFORE teaching it, inside a normal explanation chunk in plain words. Quote "
    "what they wrote ONLY from CONTEXT.known.recent, always together with its question (\"Asked <q>, you wrote -3; but "
    "...\"); a misconception marked previous is described generally (\"A common slip: thinking ...\"), never quoted and "
    "never as an answer fragment; "
    "write a one-chunk bridge for a weak prerequisite; never re-teach what CONTEXT shows they already have; use the "
    "lecture's notation; course facts must come from the excerpts (excerpt + quote), type learner = their own words "
    "only. CONTEXT.follow_up says why they got it wrong: misconception -> the first chunk refutes their answer "
    "(slot before_trap); procedural -> a short worked example of the step they got wrong (k example, slot after_claim); "
    "missing -> a plain re-statement of the idea. No prose outside the JSON lines.")


def _words(s: str, n: int) -> str:
    w = (s or "").split()
    return " ".join(w[:n]) + ("…" if len(w) > n else "")


def learner_context(vault: Path, module: str, topic: str, idea: dict, st: dict | None = None) -> dict:
    from . import study
    import mistakes
    from learner import events, model
    st = st or study.load(vault)
    rec = (st.get("ideas") or {}).get(idea["id"]) or {}
    sess = st.get("session") or {}
    pre = rec.get("pretest") or "none"
    open_m = [m for m in mistakes.load(vault) if m.get("concept") == topic and m.get("status", "open") != "fixed"
              and m.get("category") != "slip"]
    open_m.sort(key=lambda m: m.get("date", ""), reverse=True)
    # this idea's own mistakes first (by word overlap with the question), then the topic's
    open_m.sort(key=lambda m: -__import__("flow.cards", fromlist=["_overlap"])._overlap(idea, m.get("question", "")))
    open_m = [m for m in open_m if m.get("class") not in ("slip", "fragile")]
    # verbatim only for a Flow mistake from the last 7 days that has its full question; everything else (old, held,
    # imported) is a previous misconception, described in general and never quoted
    week = (dt.date.today() - dt.timedelta(days=7)).isoformat()
    fresh = [m for m in open_m if str(m.get("source", "")).lower().startswith("flow") and m.get("date", "") >= week
             and len((m.get("question") or "").strip()) >= 12 and real_answer(m.get("mine", "")) and not m.get("held")]
    recent = [{"q": m["question"].strip(), "mine": (m.get("mine") or "").strip(), "expected": (m.get("expected") or "").strip(),
               "id": m.get("id", ""), "why": m.get("class", "")} for m in fresh[:3]]
    mcs = []
    for m in open_m:
        slug = m.get("misconception") or ""
        if slug and slug not in [x["slug"] for x in mcs]:
            mine_ok = m in fresh
            mcs.append({"slug": slug, "said": (m.get("mine") or "").strip() if mine_ok else "", "label": clean_label(m),
                        "status": "relapse" if m.get("relapse") else "open", "previous": not mine_ok})
    prereqs = []
    try:
        entry = ideas.topic_entry(vault, module, topic) or {}
        mdl = model.build(vault, events.load(vault), dt.date.today())
        for p in entry.get("prereqs", []):
            now = (mdl["topics"].get(p) or {}).get("now")
            if now is not None and now < 0.6:
                prereqs.append({"topic": p, "now": round(now, 2)})
    except Exception:
        pass
    rt = sess.get("rt") or []
    base = sess.get("baseline")
    pace = "normal"
    if base and len(rt) >= 4:
        med = sorted(rt[-6:])[len(rt[-6:]) // 2]
        pace = "slow" if med > 1.3 * base else "fast" if med < 0.75 * base else "normal"
    ctx = {"v": 1, "idea": idea["id"], "topic": topic, "label": _words(idea.get("label", ""), 25),
           "known": {"pretest": pre, "ok": rec.get("ok", 0), "recent": recent},
           "misconceptions": mcs[:3], "prereqs": prereqs[:2], "pace": pace,
           "struggling": rec.get("halts", 0) >= 1 and rec.get("misses", 0) >= 2,
           "follow_up": recent[0]["why"] if recent else ""}
    while len(json.dumps(ctx)) / 4 > TOKENS:   # trim: reflections/pace first, misconceptions last
        if ctx["prereqs"]:
            ctx["prereqs"].pop()
        elif len(ctx["known"]["recent"]) > 1:
            ctx["known"]["recent"].pop()
        elif len(ctx["misconceptions"]) > 1:
            ctx["misconceptions"].pop()
        else:
            break
    ctx["fp"] = fingerprint(ctx)
    return ctx


def fingerprint(ctx: dict) -> str:
    mat = {"mc": sorted((m["slug"], m["status"]) for m in ctx.get("misconceptions", [])),
           "wrong": sorted(r["id"] for r in ctx.get("known", {}).get("recent", [])),
           "struggling": ctx.get("struggling"), "pace": ctx.get("pace"),
           "pre": sorted(("lo" if p["now"] < 0.5 else "mid") + p["topic"] for p in ctx.get("prereqs", [])),
           "pretest": ctx.get("known", {}).get("pretest")}
    return hashlib.sha1(json.dumps(mat, sort_keys=True).encode()).hexdigest()[:8]


def material(ctx: dict) -> bool:
    """Is there anything to tailor to? (no record -> the base explanation as it is)"""
    return bool(ctx["misconceptions"] or ctx["known"]["recent"] or ctx["prereqs"] or ctx["struggling"])


def real_answer(mine: str) -> bool:
    """Something they actually wrote (not a blank, "(no answer)" or "I don't know")."""
    m = re.sub(r"[^a-z ]", "", (mine or "").lower()).strip()
    return bool(m) and m not in ("no answer", "i dont know", "dont know", "idk", "not sure", "skipped", "skip")


def clean_label(m: dict) -> str:
    """A misconception as "you thought X" / "you mixed up X and Y", from the recorded misconception only (never raw
    grader feedback); "" if there is no clean one."""
    why = re.sub(r"\s+", " ", str(m.get("why") or "")).strip().rstrip(".")
    mm = re.match(r"^(?:(?:the )?(?:student|learner|you)\s+)?(thought|believed|assumed|mixed up|confused)\s+(.{6,90})$", why, re.I)
    if mm and not re.search(r"\b(does not|doesn't|answer|marks?|expected|the key point)\b", mm.group(2), re.I):
        verb = "mixed up" if mm.group(1).lower() in ("mixed up", "confused") else "thought"
        return f"you {verb} {mm.group(2)}"
    slug = str(m.get("misconception") or "")
    if re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+){2,7}", slug) and re.search(r"-(is|are|means?|has|have|equals?|vs|same|always|never)-", f"-{slug}-"):
        return "you thought " + slug.replace("-", " ").replace(" vs ", " and ") if "-vs-" not in slug else \
            "you mixed up " + slug.replace("-vs-", " and ").replace("-", " ")
    return ""


def reasons(ctx: dict) -> list[str]:
    out = [m["label"] for m in ctx["misconceptions"] if m.get("label")]
    for p in ctx["prereqs"]:
        out.append(f"{p['topic']} is shaky ({round(p['now'] * 100)}%)")
    if ctx["struggling"]:
        out.append("this one has been tricky, so you get the full explanation")
    if ctx["known"]["pretest"] == "right_fast":
        out.append("you aced the guess question, so the basics are skipped")
    return out


def adapt_plan(chunks: list[dict], ctx: dict) -> dict:
    skip = []
    if ctx["known"]["pretest"] == "right_fast" and not ctx["misconceptions"]:
        skip = [k for k, c in enumerate(chunks) if c.get("k") in ("claim", "example")][:2]
        if len(skip) >= len(chunks):
            skip = skip[:-1]
    return {"skip": skip, "full": bool(ctx["struggling"])}


# ---------------------------------------------------------------- the delta (Haiku)
def delta_file(vault: Path, module: str, entry: dict, iid: str, fp: str) -> Path:
    return explain.topic_dir(vault, module, entry["topic"]) / f"{iid}.delta-{fp}.json"


def load_delta(vault: Path, module: str, entry: dict, iid: str, fp: str) -> dict | None:
    f = delta_file(vault, module, entry, iid, fp)
    d = explain._read(f)
    if not d or d.get("hash") != entry["hash"]:
        return None
    if any("last time you answered" in (c.get("text") or "").lower() for c in d.get("chunks") or []):
        return None   # an old question-less "last time" chunk: made again
    if time.time() - f.stat().st_mtime > TTL_DAYS * 86400:
        return None
    return d


def make_delta(vault: Path, module: str, entry: dict, idea: dict, ctx: dict, runner=None, search=None) -> dict:
    hits, note = explain._context(vault, module, entry, search)
    stem = Path(entry["note"]).stem
    base = explain.load_idea(vault, module, entry, idea["id"]) or {"chunks": []}
    ex = "\n\n".join(f"<excerpt n={k}> {h['file']} p.{h['page']}\n{h['text'][:2500]}\n</excerpt>" for k, h in enumerate(hits, 1))
    chunks = "\n".join(f"- [{c['k']}] {c['text']}" for c in base["chunks"]) or "(none yet)"
    ctx_s = json.dumps({k: v for k, v in ctx.items() if k not in ("fp",)}, ensure_ascii=False)
    prompt = f"{ex}\n\nBase chunks:\n{chunks}\n\nCONTEXT: {ctx_s}\n\nIDEA: {idea['label']}"
    text, t0, cost = "", time.time(), 0.0
    run = runner or (lambda s, p: explain.stream_claude(s, p, timeout=120, model=DELTA_MODEL[0], effort=DELTA_MODEL[1]))
    for piece in run(DELTA_SYSTEM, prompt):
        if isinstance(piece, dict):
            cost = piece.get("total_cost_usd") or 0.0
            text = text or piece.get("result", "")
            continue
        text += piece
    explain.spend.add(cost, "tailor", vault)
    src = explain._words(note) | (set().union(*[explain._words(h["text"]) for h in hits]) if hits else set())
    out = []
    for line in text.splitlines():
        line = line.strip().strip("`")
        if not line.startswith("{"):
            continue
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if o.get("kind") != "delta" or not (o.get("text") or "").strip():
            continue
        typ = o.get("type", "course_fact")
        if typ == "learner":   # their own words only when CONTEXT had a recent Flow answer with its question
            c = {"k": o.get("k", "trap"), "text": o["text"].strip(), "tag": "[from your answers]" if ctx["known"]["recent"] else "",
                 "verified": False}
        else:
            c = explain.ground({"k": "example" if typ == "example" else o.get("k", "trap"), "text": o["text"],
                                "excerpt": o.get("excerpt"), "quote": o.get("quote")}, hits, note, stem)
            if typ == "course_fact" and not c["verified"] and explain.lexical(c["text"], src) < 0.6:
                continue   # an ungrounded course fact: dropped, the base chunks remain
        out.append(c | {"slot": o.get("slot", "before_trap"), "for": o.get("for", ""), "tailored": True})
        if len(out) >= 2:
            break
    d = {"hash": entry["hash"], "fp": ctx["fp"], "chunks": out, "made": f"{dt.datetime.now():%Y-%m-%d %H:%M}"}
    explain._write(delta_file(vault, module, entry, idea["id"], ctx["fp"]), d)
    explain._log(vault, f"delta {module}|{entry['topic']}|{idea['id']} fp {ctx['fp']}: {len(out)} chunks, "
                        f"{time.time() - t0:.1f} s, ${cost:.4f}")
    return d


def request_delta(vault: Path, module: str, entry: dict, idea: dict, ctx: dict) -> str:
    """'ready' | 'making' | 'none' (nothing to tailor) | 'off'. Never blocks."""
    if not material(ctx):
        return "none"
    if load_delta(vault, module, entry, idea["id"], ctx["fp"]):
        return "ready"
    if explain.off() and RUNNER is None:
        return "off"
    key = f"{module}|{entry['topic']}|{idea['id']}|{ctx['fp']}"
    with _lock:
        if _jobs.get(key) == "making":
            return "making"
        _jobs[key] = "making"

    def work():
        for attempt in range(2):   # one retry after 5 s, then give up (the base chunks are always there)
            try:
                make_delta(vault, module, entry, idea, ctx, runner=RUNNER, search=explain.SEARCH)
                break
            except Exception as e:
                explain._log(vault, f"delta {key}: failed: {str(e)[:160]}")
                time.sleep(5 if attempt == 0 and RUNNER is None else 0)
        with _lock:
            _jobs[key] = "done"
    threading.Thread(target=work, daemon=True).start()
    return "making"


def tailor(vault: Path, module: str, entry: dict, idea: dict, chunks: list[dict], st: dict | None = None) -> tuple[list[dict], dict | None]:
    """The chunks to show for this idea, adapted: plan shaping, a cached delta in its slot, or the free last-time
    chunk. Returns (chunks, tailored-info or None)."""
    try:
        ctx = learner_context(vault, module, entry["topic"], idea, st)
    except Exception:
        return chunks, None
    if not material(ctx) and ctx["known"]["pretest"] != "right_fast":
        return chunks, None
    plan = adapt_plan(chunks, ctx)
    shown = [c for k, c in enumerate(chunks) if k not in plan["skip"]]
    d = load_delta(vault, module, entry, idea["id"], ctx["fp"])
    if d is None:
        request_delta(vault, module, entry, idea, ctx)
    add = (d or {}).get("chunks") or []
    for c in add:
        slot = c.get("slot", "before_trap")
        if slot == "bridge":
            shown.insert(0, c)
        elif slot == "after_claim":
            shown.insert(1 if shown else 0, c)
        else:
            at = next((k for k, x in enumerate(shown) if x.get("k") == "trap"), len(shown) if len(shown) < 2 else 1)
            shown.insert(at, c)
    info = {"reasons": reasons(ctx), "skipped": plan["skip"], "full": plan["full"], "fp": ctx["fp"],
            "delta": "ready" if d else "none"}
    return shown, (info if info["reasons"] or add else None)
