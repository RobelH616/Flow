"""Lessons: a topic played as timed scenes (narration + spotlight/laser + a structured board), checked by Flow's own cards.

Modelled on OpenMAIC's lesson DSL (@openmaic/dsl Stage/Scene/Action, MIT, https://github.com/THU-MAIC/OpenMAIC at
commit 36aa75ebbcfdaebda6627f2efe643299741493ea; see THIRD_PARTY/OpenMAIC-LICENSE), but slimmer and in Python:

    Lesson {v, module, topic, note, note_hash, made_by: note|ai, scenes[]}
    Scene  {id, kind: explain|check|worked, target: note_block|pdf_page|board, title, idea?, page? {file, page},
            generated?, actions[]}
    Action {type, ..., source? {quote, file, page, verified?}}

Element ids a spotlight/laser can point at: "b<N>" = block N of the note (sent with the lesson as `blocks`),
"w:<id>" = a board item, "r:x,y,w,h" = a region of the scene's slide page (fractions 0-1). Every text field is
plain text (the player escapes it and renders **bold**, *em* and `code` itself); LaTeX goes through KaTeX with
trust off. Nothing in a lesson is ever run.

Two makers: walkthrough() builds a free lesson from the note's own ideas (no AI; each idea is a scene that
spotlights its block, with the slide page it cites), and Phase 2's lesson_gen writes AI lessons, grounded and
quote-checked. Stored in .hub/flow/lessons/<hash of module|topic>.json; a stored lesson is used only while the
note's hash matches (so an edited note never plays a stale lesson).

    python tools/flow/lesson_dsl.py --module "Computer Architecture" --topic "Sequences"   # print the walkthrough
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

V = 1
KINDS = ("explain", "check", "worked")
TARGETS = ("note_block", "pdf_page", "board")
MAX_SCENES = 40
MAX_ACTIONS = 30
MAX_TEXT = 700
CHART_KINDS = ("bar", "line")
SHAPES = ("rect", "circle")
# OpenMAIC's reading-time estimate (lib/choreography/timing.ts): 240 ms a word, never under 2 s; divided by speed.
MS_PER_WORD = 240
MIN_SPEECH_MS = 2000
FX_MS = {"spotlight": 700, "laser": 600, "wb_text": 500, "wb_latex": 600, "wb_table": 700, "wb_code": 700,
         "wb_shape": 400, "wb_line": 400, "wb_chart": 800}
SKIP_SECTIONS = {"related", "gaps", "flashcards", "explanations", "practice problems", "my annotations",
                 "questions i still have", "sources"}
CITE = re.compile(r"\[([^\[\]\n]+?\.(?:pdf|md|txt|c|h|hs|v|sql|sh|py))\s+p\.?\s*(\d+)[^\]]*\]", re.I)
BAD = re.compile(r"<\s*/?\s*(script|iframe|object|embed|style|link|meta)\b|javascript:|on\w+\s*=", re.I)


class LessonError(ValueError):
    pass


def speech_ms(text: str, speed: float = 1.0) -> int:
    words = len((text or "").split())
    return int(max(MIN_SPEECH_MS, words * MS_PER_WORD) / max(0.5, min(2.0, speed or 1.0)))


def action_ms(a: dict, speed: float = 1.0) -> int:
    if a["type"] == "speech":
        return speech_ms(a["text"], speed)
    if a["type"] == "pause":
        return int(a["ms"] / max(0.5, min(2.0, speed or 1.0)))
    if a["type"] == "check":
        return 0
    return FX_MS.get(a["type"], 400)


# ---------------------------------------------------------------- validation
def _text(v, field: str, errs: list, mx: int = MAX_TEXT, need: bool = True) -> str:
    s = " ".join(str(v or "").split()) if field != "code" else str(v or "").replace("\r\n", "\n").rstrip()
    if need and not s:
        errs.append(f"{field} is empty")
        return ""
    if BAD.search(s):
        errs.append(f"{field} has markup that isn't allowed")
        return ""
    return s[:mx]


def _num(v, lo: float, hi: float, default: float) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, x))


def _source(src, errs: list) -> dict | None:
    if not isinstance(src, dict):
        return None
    q = _text(src.get("quote"), "source quote", [], 400, need=False)
    f = _text(src.get("file"), "source file", [], 200, need=False)
    if not (q and f):
        return None
    out = {"quote": q, "file": f, "page": int(_num(src.get("page"), 0, 5000, 0))}
    if src.get("verified") in (True, False):
        out["verified"] = src["verified"]
    return out


def _element(v) -> str:
    s = str(v or "").strip()
    if re.fullmatch(r"b\d{1,4}|w:[A-Za-z0-9_-]{1,40}", s):
        return s
    m = re.fullmatch(r"r:([\d.]+),([\d.]+),([\d.]+),([\d.]+)", s)
    if m:
        x, y, w, h = (max(0.0, min(1.0, float(t))) for t in m.groups())
        return f"r:{x:.3f},{y:.3f},{max(.01, min(1 - x, w)):.3f},{max(.01, min(1 - y, h)):.3f}"
    return ""


def clean_action(a, errs: list, where: str) -> dict | None:
    if not isinstance(a, dict):
        errs.append(f"{where}: not an object")
        return None
    t = a.get("type")
    e: list = []
    out: dict = {"type": t}
    if t == "speech":
        out["text"] = _text(a.get("text"), "text", e)
    elif t in ("spotlight", "laser"):
        el = _element(a.get("element"))
        if t == "laser" and not el and "x" in a and "y" in a:
            out["x"], out["y"] = _num(a["x"], 0, 1, .5), _num(a["y"], 0, 1, .5)
        elif not el:
            e.append("element is not a block (bN), board item (w:id) or region (r:x,y,w,h)")
        else:
            out["element"] = el
        if t == "spotlight":
            out["dim"] = _num(a.get("dim", .5), .1, .9, .5)
    elif t == "wb_text":
        out["text"] = _text(a.get("text"), "text", e)
    elif t == "wb_latex":
        out["latex"] = _text(a.get("latex"), "latex", e, 400)
    elif t == "wb_table":
        rows = a.get("rows")
        if not (isinstance(rows, list) and rows and all(isinstance(r, list) for r in rows)):
            e.append("rows must be a list of lists (first row = header)")
        else:
            width = min(8, max(len(r) for r in rows))
            out["rows"] = [[_text(c, "cell", e, 80, need=False) for c in (r + [""] * width)[:width]] for r in rows[:12]]
    elif t == "wb_code":
        out["code"] = _text(a.get("code"), "code", e, 2500)
        out["lang"] = re.sub(r"[^a-z0-9+#-]", "", str(a.get("lang", "")).lower())[:12]
        n = out["code"].count("\n") + 1 if out.get("code") else 0
        out["highlight"] = sorted({int(x) for x in (a.get("highlight") or []) if str(x).isdigit() and 1 <= int(x) <= n})[:20]
    elif t == "wb_shape":
        out["shape"] = a.get("shape") if a.get("shape") in SHAPES else "rect"
        for k, d in (("x", 10), ("y", 10), ("w", 20), ("h", 12)):
            out[k] = _num(a.get(k), 0, 100, d)
        out["label"] = _text(a.get("label"), "label", e, 60, need=False)
    elif t == "wb_line":
        for k, d in (("x1", 10), ("y1", 10), ("x2", 40), ("y2", 10)):
            out[k] = _num(a.get(k), 0, 100, d)
        out["arrow"] = bool(a.get("arrow", True))
    elif t == "wb_chart":
        labels, values = a.get("labels"), a.get("values")
        if not (isinstance(labels, list) and isinstance(values, list) and labels and len(labels) == len(values)):
            e.append("chart needs labels and values of the same length")
        else:
            out["kind"] = a.get("kind") if a.get("kind") in CHART_KINDS else "bar"
            out["labels"] = [_text(x, "label", e, 30, need=False) for x in labels[:20]]
            out["values"] = [_num(x, -1e9, 1e9, 0) for x in values[:20]]
            out["title"] = _text(a.get("title"), "title", e, 80, need=False)
    elif t == "pause":
        out["ms"] = int(_num(a.get("ms"), 200, 10000, 1000))
    elif t == "check":
        out["idea"] = re.sub(r"[^A-Za-z0-9_-]", "", str(a.get("idea", "")))[:20]
    else:
        errs.append(f"{where}: unknown action type {t!r}")
        return None
    if t.startswith("wb_"):
        wid = re.sub(r"[^A-Za-z0-9_-]", "", str(a.get("id", "")))[:40]
        if wid:
            out["id"] = wid
    src = _source(a.get("source"), e)
    if src:
        out["source"] = src
    elif a.get("tag") == "generated":   # made up by the model (an example) or a quote that failed the check
        out["tag"] = "generated"
    if e:
        errs.extend(f"{where}: {x}" for x in e)
        return None
    return out


def validate(obj) -> tuple[dict, list[str]]:
    """(the cleaned lesson, problems found). Bad actions are dropped with a reason; a lesson with no playable
    scene raises LessonError. Element references to board items that never appear are dropped too."""
    if not isinstance(obj, dict):
        raise LessonError("a lesson is an object")
    errs: list[str] = []
    lesson = {"v": V, "module": _text(obj.get("module"), "module", errs, 120), "topic": _text(obj.get("topic"), "topic", errs, 160),
              "note": str(obj.get("note", ""))[:300], "note_hash": str(obj.get("note_hash", ""))[:40],
              "made_by": obj.get("made_by") if obj.get("made_by") in ("note", "ai") else "note", "scenes": []}
    scenes = obj.get("scenes")
    if not isinstance(scenes, list):
        raise LessonError("scenes must be a list")
    seen_ids: set[str] = set()
    for si, s in enumerate(scenes[:MAX_SCENES]):
        where = f"scene {si + 1}"
        if not isinstance(s, dict):
            errs.append(f"{where}: not an object")
            continue
        kind = s.get("kind") if s.get("kind") in KINDS else "explain"
        target = s.get("target") if s.get("target") in TARGETS else "board"
        sid = re.sub(r"[^A-Za-z0-9_-]", "", str(s.get("id") or f"s{si + 1}"))[:30] or f"s{si + 1}"
        while sid in seen_ids:
            sid += "x"
        seen_ids.add(sid)
        scene = {"id": sid, "kind": kind, "target": target, "title": _text(s.get("title"), "title", [], 120, need=False),
                 "actions": []}
        if s.get("idea"):
            scene["idea"] = re.sub(r"[^A-Za-z0-9_-]", "", str(s["idea"]))[:20]
        if isinstance(s.get("ideas"), list):
            scene["ideas"] = [re.sub(r"[^A-Za-z0-9_-]", "", str(x))[:20] for x in s["ideas"][:6]]
        if s.get("generated") is True:
            scene["generated"] = True
        page = s.get("page")
        if isinstance(page, dict) and page.get("file"):
            scene["page"] = {"file": str(page["file"])[:300], "page": int(_num(page.get("page"), 1, 5000, 1))}
            if page.get("path") and not str(page["path"]).startswith(("/", "\\")) and ".." not in str(page["path"]):
                scene["page"]["path"] = str(page["path"])[:300]
        if target == "pdf_page" and "page" not in scene:
            errs.append(f"{where}: a pdf_page scene needs page {{file, page}}; shown on the board instead")
            scene["target"] = "board"
        board_ids: set[str] = set()
        for ai, a in enumerate((s.get("actions") or [])[:MAX_ACTIONS]):
            c = clean_action(a, errs, f"{where} action {ai + 1}")
            if not c:
                continue
            el = c.get("element", "")
            if el.startswith("w:") and el[2:] not in board_ids:
                errs.append(f"{where} action {ai + 1}: points at board item {el[2:]!r} before it is drawn")
                continue
            if el.startswith("r:") and scene["target"] != "pdf_page":
                errs.append(f"{where} action {ai + 1}: a page region needs a pdf_page scene")
                continue
            if c.get("id"):
                board_ids.add(c["id"])
            scene["actions"].append(c)
        if any(a["type"] != "pause" for a in scene["actions"]):
            lesson["scenes"].append(scene)
        else:
            errs.append(f"{where}: nothing to play")
    if not lesson["scenes"]:
        raise LessonError("no playable scene: " + "; ".join(errs[:5]))
    return lesson, errs


# ---------------------------------------------------------------- the note walkthrough (no AI)
def blocks(text: str) -> list[dict]:
    """The note's teaching body as blocks (heading / paragraph / list item / code / table), each with the 1-based
    line it starts on in the full file. Frontmatter and bookkeeping sections (Related, Gaps, Flashcards, ...) are left out."""
    lines = text.replace("\r\n", "\n").split("\n")
    i = 0
    if lines and lines[0].strip() == "---":
        i = next((k + 1 for k in range(1, len(lines)) if lines[k].strip() == "---"), 0)
    out: list[dict] = []
    cur: list[str] = []
    start = 0
    skip = False
    fence = False

    def flush():
        nonlocal cur
        if cur and not skip and "".join(cur).strip():
            out.append({"id": f"b{len(out)}", "md": "\n".join(cur).strip(), "line": start})
        cur = []

    for k in range(i, len(lines)):
        ln = lines[k]
        if ln.strip().startswith("```"):
            if not fence:
                flush()
                start = k + 1
            cur.append(ln)
            fence = not fence
            if not fence:
                flush()
            continue
        if fence:
            cur.append(ln)
            continue
        h = re.match(r"^(#{1,6})\s+(.*)", ln)
        if h:
            flush()
            skip = h.group(2).strip().lower().rstrip(":") in SKIP_SECTIONS if len(h.group(1)) <= 2 else skip
            start = k + 1
            cur = [ln]
            flush()
            continue
        if not ln.strip():
            flush()
            continue
        new_item = re.match(r"^\s{0,1}([-*+]|\d+[.)])\s+", ln)
        table = ln.lstrip().startswith("|")
        if cur and (new_item or (table and not cur[-1].lstrip().startswith("|")) or (not table and cur[-1].lstrip().startswith("|"))):
            flush()
        if not cur:
            start = k + 1
        cur.append(ln)
    flush()
    return out


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", plain(s).lower()).strip()


def _block_for(bl: list[dict], line: int, label: str = "") -> str:
    """The block an idea is written in: found by its words (idea lines aren't always counted from the file's top),
    else the last block starting at or before its line."""
    probe = _norm(label)[:40]
    if probe:
        hit = next((b["id"] for b in bl if probe in _norm(b["md"])), "")
        if hit:
            return hit
    best = ""
    for b in bl:
        if b["line"] <= line:
            best = b["id"]
        else:
            break
    return best


def plain(md: str) -> str:
    """A note line as speakable text: citations, links and markup taken out."""
    s = CITE.sub("", md)
    s = re.sub(r"\[\[([^\]|]+)\|([^\]]+)\]\]", r"\2", s)
    s = re.sub(r"\[\[([^\]]+)\]\]", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = re.sub(r"[*_`]+", "", s)
    s = re.sub(r"^\s*([-*+]|\d+[.)])\s+", "", s)
    s = re.sub(r"\s+([.,;:!?])", r"\1", " ".join(s.split()))
    return s.strip()


def short(text: str, n: int) -> str:
    """Cut at a word boundary and never inside $maths$ (an unclosed $ breaks the KaTeX rendering of the title)."""
    if len(text) <= n:
        return text
    cut = text[:n].rsplit(" ", 1)[0] if " " in text[:n] else text[:n]
    if cut.count("$") % 2:
        cut = cut[:cut.rindex("$")].rstrip()
    return cut.rstrip(" ,;:") + "…"


def walkthrough(vault: Path, module: str, topic: str) -> dict | None:
    """The topic's note played idea by idea: each idea's block is spotlit while its sentence is read, and the slide
    page it cites is offered. Nothing is added to the note's words, so nothing needs checking; scenes end with a
    check that hands over to Flow's own questions for that idea."""
    from flow import ideas as ideas_mod
    entry = ideas_mod.topic_entry(vault, module, topic)
    if not entry:
        return None
    try:
        text = (vault / entry["note"]).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    bl = blocks(text)
    scenes = []
    for n, idea in enumerate(entry["ideas"]):
        say = plain(idea.get("label", ""))
        if not say:
            continue
        b = _block_for(bl, int(idea.get("line") or 0), idea.get("label", ""))
        cite = CITE.search(idea.get("label", ""))
        acts: list[dict] = []
        if b:
            acts.append({"type": "spotlight", "element": b})
        acts.append({"type": "speech", "text": say[:MAX_TEXT],
                     **({"source": {"quote": say[:300], "file": entry["note"], "page": 0, "verified": True}})})
        acts.append({"type": "check", "idea": idea["id"]})
        sc = {"id": f"i{n + 1}", "kind": "explain", "target": "note_block", "idea": idea["id"],
              "title": short(say, 70), "actions": acts}
        if cite:
            sc["page"] = {"file": cite.group(1).strip(), "page": int(cite.group(2))}
        scenes.append(sc)
    if not scenes:
        return None
    lesson, _ = validate({"module": module, "topic": topic, "note": entry["note"], "note_hash": entry["hash"],
                          "made_by": "note", "scenes": scenes})
    return lesson


# ---------------------------------------------------------------- store
def store_dir(vault: Path) -> Path:
    return vault / ".hub" / "flow" / "lessons"


def key(module: str, topic: str) -> str:
    return hashlib.sha1(f"{module}|{topic}".encode()).hexdigest()[:12]


def save(vault: Path, lesson: dict) -> Path:
    lesson, _ = validate(lesson)
    d = store_dir(vault)
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{key(lesson['module'], lesson['topic'])}.json"
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(lesson, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)
    return f


def load(vault: Path, module: str, topic: str, note_hash: str = "") -> dict | None:
    """The stored (AI) lesson, only if it was made from the note as it is now."""
    f = store_dir(vault) / f"{key(module, topic)}.json"
    try:
        lesson = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if note_hash and lesson.get("note_hash") != note_hash:
        return None
    try:
        return validate(lesson)[0]
    except LessonError:
        return None


def source_path(vault: Path, module: str, name: str) -> str:
    """A cited file name (e.g. lec-03-2_n.pdf) as its vault path under the module's Sources/, or "" if not there."""
    name = Path(name.replace("\\", "/")).name
    if not name:
        return ""
    for base in (vault / "Modules" / module / "Sources", vault / "Past Papers" / module):
        if base.is_dir():
            hit = next(iter(sorted(base.rglob(name))), None)
            if hit:
                return hit.relative_to(vault).as_posix()
    return ""


def for_topic(vault: Path, module: str, topic: str) -> dict | None:
    """What "Watch it" plays: the stored AI lesson if it's current, else the free note walkthrough. Includes the
    note's blocks so the player can show and spotlight them."""
    from flow import ideas as ideas_mod
    if module == "Library":   # a book lesson (Tracks): no note, no walkthrough
        les = load(vault, module, topic)
        return les | {"blocks": []} if les else None
    entry = ideas_mod.topic_entry(vault, module, topic)
    if not entry:
        return None
    lesson = load(vault, module, topic, entry["hash"]) or walkthrough(vault, module, topic)
    if not lesson:
        return None
    try:
        text = (vault / entry["note"]).read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    paths: dict[str, str] = {}
    for sc in lesson["scenes"]:
        pg = sc.get("page")
        if pg and pg["file"].lower().endswith(".pdf"):
            f = pg["file"]
            if f not in paths:
                paths[f] = f if (vault / f).is_file() else source_path(vault, module, f)
            if paths[f]:
                pg["path"] = paths[f]
            elif sc["target"] == "pdf_page":
                sc["target"] = "board"
    return lesson | {"blocks": [{"id": b["id"], "md": b["md"]} for b in blocks(text)]}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--module", required=True)
    ap.add_argument("--topic", required=True)
    ap.add_argument("--vault", default=str(TOOLS.parent))
    a = ap.parse_args()
    out = for_topic(Path(a.vault), a.module, a.topic)
    print(json.dumps(out, ensure_ascii=False, indent=1) if out else "No such topic.")


if __name__ == "__main__":
    __package__ = "flow"
    main()
