"""The note inside Flow (§8c.3): Read mode (the note span by span, each idea's check straight after its last span)
and the Source drawer (an idea's exact note lines + the slide pages it came from, slides rendered as images)."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from . import coverage, ideas, mastery, planner


def _entry(vault: Path, module: str, topic: str) -> dict | None:
    return ideas.topic_entry(vault, module, topic)


def read_view(vault: Path, module: str, topic: str) -> dict:
    from . import study
    e = _entry(vault, module, topic)
    if not e:
        return {"error": "no such topic"}
    text = (vault / e["note"]).read_text(encoding="utf-8", errors="replace")
    sps = coverage.spans(text)
    pos = {sp["sid"]: k for k, sp in enumerate(sps)}
    owner: dict[str, list[str]] = {}
    last: dict[int, list[str]] = {}
    for i in e["ideas"] + e.get("nonexam_ideas", []):
        ks = [pos[s] for s in i.get("spans", []) if s in pos]
        for k in ks:
            owner.setdefault(sps[k]["sid"], []).append(i["id"])
        if ks and not i.get("nonexam"):
            last.setdefault(max(ks), []).append(i["id"])
    st = study.load(vault)
    rd = ((st.get("topics") or {}).get(f"{module}|{topic}") or {}).get("read") or {}
    rows = []
    for k, sp in enumerate(sps):
        rows.append({"sid": sp["sid"], "kind": sp["kind"], "md": sp["text"], "nonexam": sp["nonexam"],
                     "ideas": owner.get(sp["sid"], []), "check_after": (last.get(k) or [None])[0], "checks": last.get(k) or [],
                     "seen": sp["sid"] in rd.get("seen", [])})
    return {"module": module, "topic": topic, "note": e["note"], "lecture": e["lecture"], "spans": rows,
            "cursor": rd.get("cursor", 0), "status": mastery.topic_status(e, st), "dots": study.dots(e, st)}


def seen(vault: Path, module: str, topic: str, sid: str) -> dict:
    """Mark a span read; an idea whose spans have all been read counts as taught."""
    from . import study
    e = _entry(vault, module, topic)
    if not e:
        return {"ok": False}
    t = planner.now()
    taught = []
    with study._lock:
        st = study.load(vault)
        tt = st.setdefault("topics", {}).setdefault(f"{module}|{topic}", {})
        rd = tt.setdefault("read", {"cursor": 0, "seen": []})
        if sid not in rd["seen"]:
            rd["seen"].append(sid)
        rd["cursor"] = max(rd.get("cursor", 0), len(rd["seen"]))
        have = set(rd["seen"])
        for i in e["ideas"]:
            if i.get("spans") and set(i["spans"]) <= have:
                rec = st["ideas"].setdefault(i["id"], study._idea_rec(module, topic))
                if mastery.mark(rec, "taught", t):
                    taught.append(i["id"])
                    if rec.get("state") in ("new", "pretested"):
                        rec["state"] = "taught"
        study.save(vault, st)
    return {"ok": True, "taught": taught, "seen": len(rd["seen"])}


def read_check(vault: Path, module: str, topic: str, iid: str) -> dict:
    """The check that follows an idea's last span in Read mode (recorded as source flow-read)."""
    from . import study
    e = _entry(vault, module, topic)
    idea = next((i for i in (e or {}).get("ideas", []) if i["id"] == iid), None)
    if not idea:
        return {"kind": "none"}
    with study._lock:
        st = study.load(vault)
        rec = st["ideas"].setdefault(iid, study._idea_rec(module, topic))
        items = study.bank.load(vault, module)
        c = study._check_card(vault, module, e, idea, items, rec.setdefault("seen", []))
        if not c:
            return {"kind": "none"}
        rec["seen"].append(c["key"])
        head = study._head(vault, module, topic, e, st)
        out = study._serve(c, module, "readcheck", head, {"iid": iid, "label": idea["label"]})
        study.save(vault, st)
    return out


# ---------------------------------------------------------------- the Source drawer
def _slide_ok(vault: Path, path: str) -> bool:
    return path.startswith("Modules/") and path.lower().endswith(".pdf") and (vault / path).is_file()


def source(vault: Path, module: str, iid: str = "", file: str = "", page: int = 0) -> dict:
    from . import explain
    if file:
        cov = _cov(vault, module)
        mapped = next((s for t in cov.get("topics", {}).values() for s in t.get("slides", [])
                       if s["path"] == file and s["page"] == page and s["ideas"] and s["ideas"] != ["manual"]), None)
        if mapped:
            iid = mapped["ideas"][0]
        else:
            return {"label": f"{Path(file).name} p.{page}", "note": None, "chunks": [], "mapped": False,
                    "slides": [_slide(file, page, 1.0)]}
    for e in ideas.module_ideas(vault, module):
        idea = next((i for i in e["ideas"] + e.get("nonexam_ideas", []) if i["id"] == iid), None)
        if not idea:
            continue
        text = (vault / e["note"]).read_text(encoding="utf-8", errors="replace")
        sps = coverage.spans(text)
        pos = {sp["sid"]: k for k, sp in enumerate(sps)}
        ks = sorted(pos[s] for s in idea.get("spans", []) if s in pos)
        rows = []
        if ks:
            lo, hi = max(0, ks[0] - 1), min(len(sps) - 1, ks[-1] + 1)
            rows = [{"sid": sps[k]["sid"], "md": sps[k]["text"], "highlight": k in ks, "line": sps[k]["line"]} for k in range(lo, hi + 1)]
        cov = _cov(vault, module)
        slides = [_slide(s["path"], s["page"], s.get("score", 0)) for s in cov.get("topics", {}).get(e["topic"], {}).get("slides", [])
                  if iid in s["ideas"]]
        slides += [_slide(r["path"], r["page"], 1.0) for r in idea.get("slide_refs", [])]
        v4 = explain.load_idea(vault, module, e, iid) or {}
        from . import cards
        return {"label": cards.full_text(idea["label"], text), "topic": e["topic"], "idea": iid, "mapped": True,
                "note": {"path": e["note"], "spans": rows}, "slides": slides[:6],
                "chunks": [{"text": c["text"], "tags": c.get("tag", "")} for c in v4.get("chunks", [])]}
    return {"error": "idea not found"}


def _slide(path: str, page: int, score: float) -> dict:
    from urllib.parse import quote
    return {"path": path, "page": page, "score": score,
            "png": f"/api/flow/slide.png?path={quote(path)}&page={page}&w=900", "pdf": f"/file/{quote(path)}#page={page}"}


_covmemo: dict = {}


def _cov(vault: Path, module: str) -> dict:
    import json
    f = coverage.cov_dir(vault) / f"{module}.json"
    try:
        mt = f.stat().st_mtime_ns
    except OSError:
        return coverage.build(vault, module)
    hit = _covmemo.get(str(f))
    if hit and hit[0] == mt:
        return hit[1]
    d = json.loads(f.read_text(encoding="utf-8"))
    _covmemo[str(f)] = (mt, d)
    return d


def _figure_box(pg):
    """Union of the page's image and path objects, when they cover 8-70% of the page (a figure, not text or a background)."""
    import pypdfium2.raw as raw
    W, H = pg.get_width(), pg.get_height()
    bs = [o.get_pos() for o in pg.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE, raw.FPDF_PAGEOBJ_PATH])
          if (o.get_pos()[2] - o.get_pos()[0]) * (o.get_pos()[3] - o.get_pos()[1]) < 0.9 * W * H]
    if not bs:
        return None
    box = (min(x[0] for x in bs), min(x[1] for x in bs), max(x[2] for x in bs), max(x[3] for x in bs))
    frac = (box[2] - box[0]) * (box[3] - box[1]) / (W * H)
    return box if 0.08 <= frac <= 0.7 else None


def slide_png(vault: Path, path: str, page: int, w: int = 900, crop: bool = False) -> Path | None:
    """A page of a lecturer's PDF as a PNG (pypdfium2), cached in .hub/flow/slides/<sha1(path)>/<page>-<w>.png."""
    if not _slide_ok(vault, path):
        return None
    w = max(200, min(1600, int(w)))
    out = vault / ".hub" / "flow" / "slides" / hashlib.sha1(path.encode()).hexdigest()[:16] / f"{page}-{w}{'c' if crop else ''}.png"
    if out.exists():
        return out
    try:
        import pypdfium2 as pdfium
        import PIL  # noqa: F401  (pypdfium2's to_pil needs it)
    except ImportError:
        return None   # the drawer then falls back to the PDF link
    pdf = pdfium.PdfDocument(str(vault / path))
    try:
        if not 1 <= page <= len(pdf):
            return None
        pg = pdf[page - 1]
        scale = w / pg.get_width()
        img = pg.render(scale=scale).to_pil()
        if crop:   # the figure's bounding box (images/vector paths), if there is one; else the whole page
            try:
                box = _figure_box(pg)
                if box:
                    l, b, r, t = box
                    H, pad = pg.get_height(), 8
                    img = img.crop((max(0, int(l * scale) - pad), max(0, int((H - t) * scale) - pad),
                                    min(img.width, int(r * scale) + pad), min(img.height, int((H - b) * scale) + pad)))
            except Exception:
                pass
        out.parent.mkdir(parents=True, exist_ok=True)
        img.save(out, "PNG", optimize=True)
    finally:
        pdf.close()
    return out


def resolve(vault: Path, hashpart: str) -> str:
    """An old Study Hub link -> its Flow equivalent (§8c.5)."""
    from urllib.parse import parse_qs, quote, unquote
    h = hashpart.lstrip("#").lstrip("/")
    name, _, qs = h.partition("?")
    q = {k: v[0] for k, v in parse_qs(qs).items()}
    if name in ("", "home"):
        return "#/flow"
    path = unquote(q.get("path", ""))
    anchor = ""
    if "#" in path:
        path, anchor = path.split("#", 1)

    def topic_of(p: str):
        p = p if p.endswith(".md") else p + ".md"
        m = re.match(r"Modules/([^/]+)/Concepts/(?:.*/)?([^/]+)\.md$", p)
        if not m:
            return None
        stem = m.group(2)
        for mod in planner_modules(vault):
            if ideas.topic_entry(vault, mod, stem):
                return mod, stem
        return m.group(1), stem
    if name == "topic" and path:
        t = topic_of(path)
        if t:
            return f"#/flow?module={quote(t[0])}&topic={quote(t[1])}&view=read"
    if name == "note" and path:
        if "/Concepts/" in path:
            t = topic_of(path)
            if t:
                line = int(q.get("line", "0") or 0)
                iid = _idea_at(vault, t[0], t[1], anchor, line)
                return (f"#/flow?module={quote(t[0])}&topic={quote(t[1])}" +
                        (f"&idea={iid}&view=source" if iid else "&view=read"))
        m = re.match(r"Modules/([^/]+)/Lectures/(.+?)(?:\.md)?$", path)
        if m:
            mod, lec = m.group(1), m.group(2)
            st = _study_state(vault)
            for e in ideas.module_ideas(vault, mod):
                if e["lecture"] == lec:
                    left = [i for i in e["ideas"] if (st.get(i["id"]) or {}).get("state") not in planner.LEARNED]
                    if left:
                        return f"#/flow?module={quote(mod)}&topic={quote(e['topic'])}&view=read"
            first = next((e for e in ideas.module_ideas(vault, mod) if e["lecture"] == lec), None)
            if first:
                return f"#/flow?module={quote(mod)}&topic={quote(first['topic'])}&view=read"
    if name == "read" and q.get("path"):
        p = unquote(q["path"])
        m = re.match(r"Modules/([^/]+)/", p)
        if m:
            return f"#/flow?module={quote(m.group(1))}&view=source&file={quote(p)}&page={q.get('page', '1')}"
    return "#/legacy/" + h


def planner_modules(vault: Path) -> list[str]:
    try:
        return planner.exam_modules(vault, planner.now()) + [m.name for m in (vault / "Modules").iterdir() if m.is_dir()]
    except OSError:
        return []


def _study_state(vault: Path) -> dict:
    from . import study
    return study.load(vault).get("ideas", {})


def _idea_at(vault: Path, module: str, topic: str, anchor: str, line: int) -> str:
    e = ideas.topic_entry(vault, module, topic)
    if not e:
        return ""
    text = (vault / e["note"]).read_text(encoding="utf-8", errors="replace")
    sps = coverage.spans(text)
    target = None
    if line:
        target = next((sp for sp in sps if sp["line"] >= line and sp["kind"] != "heading"), None)
    elif anchor:
        a = re.sub(r"[^a-z0-9]+", " ", anchor.lower()).strip()
        k = next((k for k, sp in enumerate(sps) if sp["kind"] == "heading" and re.sub(r"[^a-z0-9]+", " ", sp["text"].lower()).strip() == a), None)
        if k is not None:
            target = next((sp for sp in sps[k + 1:] if sp["kind"] != "heading"), None)
    if not target:
        return ""
    return next((i["id"] for i in e["ideas"] if target["sid"] in i.get("spans", [])), "")


def log_hit(vault: Path, old: str, new: str):
    import datetime as dt
    import json
    f = vault / ".hub" / "flow" / "legacy_hits.jsonl"
    f.parent.mkdir(parents=True, exist_ok=True)
    with f.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"at": dt.datetime.now().isoformat(timespec="seconds"), "old": old, "new": new}) + "\n")
