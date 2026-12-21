"""AI lessons, grounded in the lecture pages: page retrieval (course_index) -> an outline (scenes per idea, pages
attached) -> per scene, its content + actions in ONE call. About 1 + N Sonnet calls a topic, all under the daily AI
cap (flow/spend.py, kind "lesson"); interactive marking keeps priority because a build never starts once the cap is
at 80% (prefetch_ok) and stops between calls when it's reached.

Grounding is mandatory: every speech and board item carries source {quote, excerpt}; after the scenes are written,
ALL the lesson's quotes are checked word for word in one batch (ask_course.verify_quotes: the same check as a fact
check's citations). A quote that fails is dropped and its item labelled [generated]; a scene with no verified course
content is marked generated. Then the DSL validator, then .hub/flow/lessons/ (lesson_dsl.save), keyed to the note's
hash.

Only for the topic the student asked for (Make a lesson / Watch it) and the next topic in teaching order, and never
for finished units (practice.FINISHED_DEFAULT: Maths A, IFP, Software Tools TB1). Books (Tracks) use the same
pipeline over the book's Library pages (build_book), with no Flow checks.

Prompt structure adapted from OpenMAIC (MIT, @36aa75eb; THIRD_PARTY/OpenMAIC-LICENSE): flow/lesson_prompts/.

    python tools/flow/lesson_gen.py --module "Computer Architecture" --topic "Abstraction Stack"
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from flow import lesson_dsl as L  # noqa: E402
from flow import lesson_prompts as prompts  # noqa: E402

CLAUDE = shutil.which("claude") or "claude"
MODEL = os.environ.get("FLOW_LESSON_MODEL", "sonnet")
MAX_PAGES = 8
PAGE_CHARS = 2400
MAX_SCENES = 8

OUTLINE_SCHEMA = {"type": "object", "required": ["scenes"], "properties": {"scenes": {"type": "array", "items": {
    "type": "object", "required": ["title", "kind", "target", "ideas"],
    "properties": {"title": {"type": "string"}, "kind": {"type": "string", "enum": ["explain", "worked"]},
                   "target": {"type": "string", "enum": ["note_block", "pdf_page", "board"]},
                   "ideas": {"type": "array", "items": {"type": "string"}}, "page": {"type": "string"},
                   "excerpts": {"type": "array", "items": {"type": "string"}},
                   "key_points": {"type": "array", "items": {"type": "string"}}}}}}}
SCENE_SCHEMA = {"type": "object", "required": ["actions"], "properties": {"actions": {"type": "array", "items": {"type": "object"}}}}

_lock = threading.Lock()
_running: dict[str, threading.Thread] = {}


class Refused(RuntimeError):
    pass


# ---------------------------------------------------------------- the model call
def call(system: str, prompt: str, schema: dict, vault: Path, timeout: int = 600) -> dict:
    cmd = [CLAUDE, "-p", "--model", MODEL, "--output-format", "json", "--json-schema", json.dumps(schema),
           "--system-prompt", system, "--tools", "", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence"]
    r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout, cwd=tempfile.gettempdir())   # outside the vault: no CLAUDE.md, no skills
    out = json.loads(r.stdout)
    from flow import spend
    spend.add(out.get("total_cost_usd"), "lesson", vault)
    if out.get("is_error"):
        raise RuntimeError((out.get("result") or "Claude error")[:300])
    data = out.get("structured_output")
    if data is None:
        data = json.loads(re.search(r"\{.*\}", out.get("result", ""), re.S).group(0))
    return data


def _ask_course():
    """This checkout's ask_course, loaded by path: it puts STUDY_VAULT/tools first on sys.path, which in a separate
    checkout would otherwise shadow this one."""
    import importlib.util
    mod = sys.modules.get("ask_course")
    if mod and Path(mod.__file__).resolve() == TOOLS / "ask_course.py":
        return mod
    spec = importlib.util.spec_from_file_location("ask_course_lesson", TOOLS / "ask_course.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------- pages
def _index():
    import course_index
    return course_index


def pages(vault: Path, module: str, topic: str, ideas: list[dict], search=None, text_of=None) -> list[dict]:
    """The pages a topic's lesson may quote: every page its note cites first, then the best search hits.
    [{id: P1, path, file, page, text}]"""
    ci = None if (search and text_of) else _index()
    search = search or (lambda q, k: ci.search(module, q, k))
    text_of = text_of or ci.page_text
    out, seen = [], set()

    def add(path, page, text):
        if (path, page) in seen or not text or len(out) >= MAX_PAGES:
            return
        seen.add((path, page))
        out.append({"id": f"P{len(out) + 1}", "path": path, "file": Path(path).name, "page": int(page), "text": text[:PAGE_CHARS]})

    for i in ideas:
        for m in L.CITE.finditer(i.get("label", "")):
            path = L.source_path(vault, module, m.group(1).strip())
            if path:
                add(path, int(m.group(2)), text_of(path, int(m.group(2))))
    for h in search(topic, 6):
        add(h["path"], h["page"], h.get("text") or text_of(h["path"], h["page"]))
    return out


def _excerpts(ps: list[dict]) -> str:
    return "\n\n".join(f"<excerpt id={p['id']}> {p['file']} p.{p['page']}\n{p['text']}\n</excerpt>" for p in ps) or "(none)"


# ---------------------------------------------------------------- grounding
def ground(lesson: dict, ps: list[dict], note_text: str, note_path: str, verify=None) -> dict:
    """Map each action's source {quote, excerpt} to {quote, file, page}, check them all in one batch, re-tag failures.
    Returns stats {quotes, verified, dropped}."""
    by_id = {p["id"]: p for p in ps}
    items, where, unknown = [], [], 0
    for si, sc in enumerate(lesson["scenes"]):
        for ai, a in enumerate(sc["actions"]):
            src = a.get("source")
            if not isinstance(src, dict):
                continue
            ex = str(src.get("excerpt", "")).strip()
            q = str(src.get("quote", "")).strip()
            if ex.lower() == "note":
                items.append({"quote": q, "text": note_text})
                where.append((si, ai, {"quote": q, "file": note_path, "page": 0}))
            elif ex in by_id:
                p = by_id[ex]
                items.append({"quote": q, "path": p["path"], "page": p["page"], "text": p["text"]})
                where.append((si, ai, {"quote": q, "file": p["file"], "page": p["page"], "path": p["path"]}))
            else:   # cites an excerpt it wasn't given
                unknown += 1
                a.pop("source", None)
                a["tag"] = "generated"
    if verify is None:
        verify = _ask_course().verify_quotes
    ok = verify([{k: v for k, v in it.items() if k != "path"} if "text" in it else it for it in items]) if items else []
    stats = {"quotes": len(items) + unknown, "verified": sum(ok), "dropped": len(items) - sum(ok) + unknown}
    for (si, ai, src), good in zip(where, ok):
        a = lesson["scenes"][si]["actions"][ai]
        if good:
            a["source"] = {"quote": src["quote"][:400], "file": src["file"], "page": src["page"], "verified": True}
        else:
            a.pop("source", None)
            a["tag"] = "generated"
    for sc in lesson["scenes"]:
        if not any(a.get("source", {}).get("verified") for a in sc["actions"]):
            sc["generated"] = True
    for sc in lesson["scenes"]:   # actions that state things but had no source at all are labelled too
        for a in sc["actions"]:
            if a["type"] in ("speech", "wb_text", "wb_latex", "wb_table", "wb_code", "wb_chart") and "source" not in a:
                a["tag"] = "generated"
    return stats


# ---------------------------------------------------------------- build
def _log(vault: Path, row: dict):
    f = L.store_dir(vault) / "log.jsonl"
    f.parent.mkdir(parents=True, exist_ok=True)
    with f.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row | {"at": time.strftime("%Y-%m-%dT%H:%M:%S")}, ensure_ascii=False) + "\n")


def _guard(vault: Path, module: str):
    from flow import practice, spend
    if practice.FINISHED_DEFAULT.get(module) == "all":
        raise Refused(f"{module} is a finished unit: no new lessons are made for it (its walkthroughs still play).")
    if not spend.prefetch_ok(vault):
        raise Refused("Today's AI budget is nearly used (80%+): lessons wait until tomorrow so marking keeps priority.")


def _context(vault: Path, module: str, topic: str, search=None, text_of=None):
    from flow import ideas as ideas_mod
    entry = ideas_mod.topic_entry(vault, module, topic)
    if not entry:
        raise Refused("No such topic in this module.")
    note_text = (vault / entry["note"]).read_text(encoding="utf-8", errors="replace")
    idea_list = [i for i in entry["ideas"] if L.plain(i.get("label", ""))]
    return entry, note_text, idea_list, pages(vault, module, topic, idea_list, search, text_of)


def _outline(call_, module, topic, entry, idea_list, ps) -> list[dict]:
    ideas_txt = "\n".join(f"- {i['id']}: {L.plain(i['label'])}" for i in idea_list)
    sysm, user = prompts.build("outline", {"module": module, "topic": topic, "lecture": entry.get("lecture", ""),
                                           "ideas": ideas_txt, "excerpts": _excerpts(ps), "max_scenes": MAX_SCENES})
    outline = call_(sysm, user, OUTLINE_SCHEMA)
    known = {i["id"] for i in idea_list}
    plan = []
    for s in (outline.get("scenes") or [])[:MAX_SCENES]:
        ids = [x for x in s.get("ideas", []) if x in known]
        if ids:
            plan.append(s | {"ideas": ids})
    covered = {x for s in plan for x in s["ideas"]}
    missing = [i["id"] for i in idea_list if i["id"] not in covered]
    if missing:   # every idea is taught: leftovers become one more scene
        plan.append({"title": "The rest of the topic", "kind": "explain", "target": "note_block", "ideas": missing, "key_points": []})
    return plan


def clean_plan(plan, idea_ids: set[str], page_ids: set[str]) -> list[dict]:
    """A scene plan the student edited (dropped, reordered, retitled, added scenes): only known ideas and pages, the
    fields the scene step reads, at most MAX_SCENES. Dropped ideas stay dropped (their choice)."""
    out = []
    for s in plan if isinstance(plan, list) else []:
        if not isinstance(s, dict):
            continue
        ids = [x for x in s.get("ideas", []) if x in idea_ids][:6]
        if not ids:
            continue
        kind = s.get("kind") if s.get("kind") in ("explain", "worked") else "explain"
        target = s.get("target") if s.get("target") in ("note_block", "pdf_page", "board") else "note_block"
        row = {"title": re.sub(r"\s+", " ", str(s.get("title") or "Scene")).strip()[:120], "kind": kind, "target": target, "ideas": ids,
               "excerpts": [x for x in s.get("excerpts", []) if x in page_ids][:6],
               "key_points": [str(k)[:160] for k in (s.get("key_points") or [])][:5]}
        if s.get("page") in page_ids:
            row["page"] = s["page"]
        out.append(row)
        if len(out) >= MAX_SCENES:
            break
    return out


def plan(vault: Path, module: str, topic: str, calls=None, search=None, text_of=None) -> dict:
    """The proposed scenes (one Sonnet call), for the student to review before the expensive part."""
    _guard(vault, module)
    entry, _, idea_list, ps = _context(vault, module, topic, search, text_of)
    call_ = calls or (lambda system, prompt, schema: call(system, prompt, schema, vault))
    scenes = _outline(call_, module, topic, entry, idea_list, ps)
    out = {"module": module, "topic": topic, "scenes": scenes, "ideas": [{"id": i["id"], "label": L.plain(i["label"])[:160]} for i in idea_list],
           "pages": [{"id": p["id"], "file": p["file"], "page": p["page"]} for p in ps]}
    f = L.store_dir(vault) / f"{L.key(module, topic)}.plan.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def build(vault: Path, module: str, topic: str, calls=None, search=None, text_of=None, verify=None, force=False,
          scenes_plan: list | None = None) -> dict:
    """Make (or return the current) AI lesson for a topic. scenes_plan: the outline the student reviewed (skips the
    outline call). calls/search/text_of/verify are for tests."""
    from flow import spend
    _guard(vault, module)
    entry, note_text, idea_list, ps = _context(vault, module, topic, search, text_of)
    if not force and not scenes_plan and (have := L.load(vault, module, topic, entry["hash"])):
        return have
    call_ = calls or (lambda system, prompt, schema: call(system, prompt, schema, vault))
    bl = L.blocks(note_text)
    known = {i["id"]: i for i in idea_list}
    plan = clean_plan(scenes_plan, set(known), {p["id"] for p in ps}) if scenes_plan else _outline(call_, module, topic, entry, idea_list, ps)
    if not plan:
        raise Refused("The outline has no scenes left.")
    summary = [f"{n + 1}. {s['title']}" for n, s in enumerate(plan)]
    scenes = []
    for n, s in enumerate(plan):
        if spend.capped(vault):
            break
        sc_ideas = [known[x] for x in s["ideas"]]
        blocks_here = sorted({L._block_for(bl, int(i.get("line") or 0), i.get("label", "")) for i in sc_ideas} - {""},
                             key=lambda b: int(b[1:]))
        if blocks_here:   # the blocks around them too (a heading, the line after)
            lo, hi = int(blocks_here[0][1:]), int(blocks_here[-1][1:])
            blocks_here = [b["id"] for b in bl if lo - 1 <= int(b["id"][1:]) <= hi + 1]
        page = next((p for p in ps if p["id"] == s.get("page")), None)
        target = s.get("target", "note_block")
        if target == "pdf_page" and not page:
            target = "board"
        use = [p for p in ps if p["id"] in set(s.get("excerpts") or [])] or ps[:4]
        position = "the first scene" if n == 0 else "the last scene" if n == len(plan) - 1 else f"scene {n + 1} of {len(plan)}"
        sysm, user = prompts.build("scene", {
            "module": module, "topic": topic, "outline": "; ".join(summary), "title": s["title"], "kind": s.get("kind", "explain"),
            "target": {"note_block": "the student's note", "pdf_page": f"lecture page {page['file']} p.{page['page']}" if page else "", "board": "the board"}[target],
            "key_points": "; ".join(s.get("key_points") or []) or "(see the ideas)",
            "ideas": "\n".join(f"- {L.plain(i['label'])}" for i in sc_ideas),
            "blocks": "\n".join(f"{b['id']}: {L.plain(b['md'])[:300]}" for b in bl if b["id"] in blocks_here) if target == "note_block" else "",
            "excerpts": _excerpts(use), "pdf": target == "pdf_page", "position": position})
        out = call_(sysm, user, SCENE_SCHEMA)
        acts = [a for a in (out.get("actions") or []) if isinstance(a, dict)]
        if target != "note_block":   # nothing of the note on screen to point at
            acts = [a for a in acts if not str(a.get("element", "")).startswith("b")]
        acts.append({"type": "check", "idea": sc_ideas[0]["id"]})
        sc = {"id": f"s{n + 1}", "kind": s.get("kind", "explain"), "target": target, "title": s["title"], "idea": sc_ideas[0]["id"],
              "ideas": [i["id"] for i in sc_ideas], "actions": acts}
        if page:
            sc["page"] = {"file": page["file"], "page": page["page"]}
        scenes.append(sc)
    if not scenes:
        raise Refused("Stopped: the daily AI budget was reached before any scene was written.")
    lesson = {"module": module, "topic": topic, "note": entry["note"], "note_hash": entry["hash"], "made_by": "ai", "scenes": scenes}
    stats = ground(lesson, ps, note_text, entry["note"], verify)
    clean, problems = L.validate(lesson)
    L.save(vault, clean)
    _log(vault, {"module": module, "topic": topic, "scenes": len(clean["scenes"]), "planned": len(plan), **stats,
                 "problems": problems[:20], "pages": [f"{p['file']} p.{p['page']}" for p in ps]})
    return clean


def build_book(vault: Path, file: str, title: str, first: int, last: int, calls=None, text_of=None, verify=None) -> dict:
    """A lesson over a range of a Library book's pages (Tracks): same outline -> scene pipeline, grounded in those
    pages only, no Flow checks (a book isn't course material). Stored as module "Library", topic "<file>#<first>-<last>"."""
    from flow import spend
    if not spend.prefetch_ok(vault):
        raise Refused("Today's AI budget is nearly used (80%+): lessons wait until tomorrow.")
    topic = f"{file}#{first}-{last}"
    if (have := L.load(vault, "Library", topic)):
        return have
    call_ = calls or (lambda system, prompt, schema: call(system, prompt, schema, vault))
    path = f"Library/{file}"
    text_of = text_of or _index().page_text
    ps = []
    for pg in range(first, last + 1):
        t = text_of(path, pg)
        if t and len(ps) < MAX_PAGES:
            ps.append({"id": f"P{len(ps) + 1}", "path": path, "file": file, "page": pg, "text": t[:PAGE_CHARS]})
    if not ps:
        raise Refused("Those pages aren't in the index yet.")
    fake_ideas = [{"id": p["id"], "label": f"What {p['file']} p.{p['page']} says"} for p in ps]
    sysm, user = prompts.build("outline", {"module": "a book", "topic": title, "ideas": "\n".join(f"- {i['id']}: {i['label']}" for i in fake_ideas),
                                           "excerpts": _excerpts(ps), "max_scenes": min(MAX_SCENES, len(ps) + 2)})
    outline = call_(sysm, user, OUTLINE_SCHEMA)
    scenes = []
    for n, s in enumerate((outline.get("scenes") or [])[:MAX_SCENES]):
        if spend.capped(vault):
            break
        page = next((p for p in ps if p["id"] == s.get("page")), None)
        target = "pdf_page" if s.get("target") == "pdf_page" and page else "board"
        use = [p for p in ps if p["id"] in set(s.get("excerpts") or []) | set(s.get("ideas") or [])] or ps[:3]
        sysm, user = prompts.build("scene", {"module": "a book", "topic": title, "outline": "", "title": s.get("title", ""),
                                             "kind": s.get("kind", "explain"), "target": "the board" if target == "board" else f"page {page['page']}",
                                             "key_points": "; ".join(s.get("key_points") or []), "ideas": "", "blocks": "",
                                             "excerpts": _excerpts(use), "pdf": target == "pdf_page", "position": f"scene {n + 1}"})
        acts = [a for a in (call_(sysm, user, SCENE_SCHEMA).get("actions") or []) if isinstance(a, dict) and not str(a.get("element", "")).startswith("b")]
        sc = {"id": f"s{n + 1}", "kind": s.get("kind", "explain"), "target": target, "title": s.get("title", ""), "actions": acts}
        if page:
            sc["page"] = {"file": file, "page": page["page"], "path": path}
        scenes.append(sc)
    if not scenes:
        raise Refused("No scenes were written.")
    lesson = {"module": "Library", "topic": topic, "note": "", "note_hash": "", "made_by": "ai", "scenes": scenes}
    stats = ground(lesson, ps, "", "", verify)
    clean, problems = L.validate(lesson)
    L.save(vault, clean)
    _log(vault, {"module": "Library", "topic": topic, "scenes": len(clean["scenes"]), **stats, "problems": problems[:20]})
    return clean


# ---------------------------------------------------------------- background jobs (the hub)
def _jobs_file(vault: Path) -> Path:
    return L.store_dir(vault) / "jobs.json"


def _jobs(vault: Path) -> dict:
    try:
        return json.loads(_jobs_file(vault).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _set_job(vault: Path, k: str, row: dict):
    with _lock:
        j = _jobs(vault)
        j[k] = row | {"at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        _jobs_file(vault).parent.mkdir(parents=True, exist_ok=True)
        _jobs_file(vault).write_text(json.dumps(j, ensure_ascii=False, indent=1), encoding="utf-8")


def status(vault: Path, module: str, topic: str) -> dict:
    k = L.key(module, topic)
    row = _jobs(vault).get(k, {})
    if row.get("status") == "making" and k not in _running:
        row = {"status": "error", "error": "The hub restarted while it was being made: try again."}
    return row or {"status": "none"}


def _voice(vault: Path, module: str, topic: str):
    """Start narrating a new lesson in the default voice straight away (CPU, in the background), if it's set up."""
    try:
        from flow import lesson_voice
        les = L.for_topic(vault, module, topic)
        if les:
            lesson_voice.ensure(vault, les)
    except Exception:   # noqa: BLE001  (narration is optional)
        pass


def next_topic(vault: Path, module: str, topic: str) -> str:
    from flow import ideas as ideas_mod
    ts = [t["topic"] for t in ideas_mod.module_ideas(vault, module)]
    return ts[ts.index(topic) + 1] if topic in ts and ts.index(topic) + 1 < len(ts) else ""


def build_async(vault: Path, module: str, topic: str, also_next: bool = True, scenes_plan: list | None = None) -> dict:
    """Start building in a thread (one per topic); the next topic in teaching order follows if the budget allows."""
    k = L.key(module, topic)
    if k in _running and _running[k].is_alive():
        return {"status": "making"}
    try:
        _guard(vault, module)
    except Refused as e:
        return {"status": "refused", "error": str(e)}

    def run():
        try:
            _set_job(vault, k, {"status": "making", "module": module, "topic": topic})
            build(vault, module, topic, scenes_plan=scenes_plan, force=bool(scenes_plan))
            _set_job(vault, k, {"status": "ready", "module": module, "topic": topic})
            _voice(vault, module, topic)
            nxt = next_topic(vault, module, topic) if also_next else ""
            if nxt:
                from flow import ideas as ideas_mod, spend
                e = ideas_mod.topic_entry(vault, module, nxt)
                if e and spend.prefetch_ok(vault) and not L.load(vault, module, nxt, e["hash"]):
                    k2 = L.key(module, nxt)
                    _set_job(vault, k2, {"status": "making", "module": module, "topic": nxt})
                    _running[k2] = threading.current_thread()
                    try:
                        build(vault, module, nxt)
                        _set_job(vault, k2, {"status": "ready", "module": module, "topic": nxt})
                    except Exception as e2:   # noqa: BLE001
                        _set_job(vault, k2, {"status": "error", "error": str(e2)[:300], "module": module, "topic": nxt})
                    finally:
                        _running.pop(k2, None)
        except Exception as e:   # noqa: BLE001
            _set_job(vault, k, {"status": "refused" if isinstance(e, Refused) else "error", "error": str(e)[:300], "module": module, "topic": topic})
        finally:
            _running.pop(k, None)

    t = threading.Thread(target=run, daemon=True, name=f"lesson-{k}")
    _running[k] = t
    t.start()
    return {"status": "making"}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--module", required=True)
    ap.add_argument("--topic", required=True)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    vault = Path(os.environ.get("STUDY_VAULT") or TOOLS.parent)
    try:
        les = build(vault, a.module, a.topic, force=a.force)
    except Refused as e:
        sys.exit(str(e))
    print(json.dumps({"scenes": len(les["scenes"]), "generated": sum(1 for s in les["scenes"] if s.get("generated"))}))


if __name__ == "__main__":
    __package__ = "flow"
    main()
