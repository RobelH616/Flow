"""The worksheet block after a lecture's quiz: hand-picked questions (tools/config/worksheet_picks.json), one at a time.

  sheets(vault, module)                virtual per-lecture sheets [{id, lecture, name, picks: True}] for lectures with picks
  items(vault, module, sheet)          [{n, id, stars, text, solution, optional, note, qimgs, simgs}] in sheet order
  image(vault, spec, i)                PNG bytes of crop i of a question / solution region of a sheet PDF
  explain_method(vault, module, it)    a short plain-words method note, generated once per question and cached ([generated])

The question text comes from the worksheet PDF (Maths A) or is shown as a crop of its page (IFP, whose extracted text loses
its spaces); a figure is cropped from the page. Solutions never leave the server until the card is revealed.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
PICKS = TOOLS / "config" / "worksheet_picks.json"
IFP = "Imperative and Functional Programming"
_memo: dict = {}


ALT: dict = {}   # spec -> its text from pypdfium2 (for search / screen readers), filled by prewarm
_PICKS: dict = {}
_ITEMS: dict = {}
_DOCS: dict = {}   # open PDFs (a few at once: one per worksheet in use)
import functools as _ft
import threading as _th
_PDF_LOCK = _th.RLock()   # pdfium is not thread-safe: requests and the background cropper take turns


def _locked(fn):
    @_ft.wraps(fn)
    def inner(*a, **k):
        with _PDF_LOCK:
            return fn(*a, **k)
    return inner


def load_picks() -> dict:
    try:
        mt = PICKS.stat().st_mtime_ns
    except OSError:
        return {}
    hit = _PICKS.get("v")
    if hit and hit[0] == mt:
        return hit[1]
    try:
        d = json.loads(PICKS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    _PICKS["v"] = (mt, d)
    return d


def lecture_code(module: str, lecture: str) -> str:
    """'11-induction Induction' -> '11'; 'F01 Types and Functions' -> 'F01'."""
    m = re.match(r"(\d+)", lecture) if module != IFP else re.match(r"([FC]\d+)", lecture)
    return m.group(1) if m else ""


def parse_pick(spec: str, default_sheet: str) -> dict:
    optional = spec.endswith("?")
    parts = spec.rstrip("?").split(":")
    if re.match(r"(sheet|w)\d", parts[0]) and not re.fullmatch(r"\d+", parts[0]):
        sheet, rest = parts[0], parts[1:]
    else:
        sheet, rest = default_sheet, parts
    return {"sheet": sheet, "q": rest[0], "parts": [p for p in (rest[1].split(",") if len(rest) > 1 else []) if p],
            "optional": optional}


def sheets(vault: Path, module: str, lectures: list[str]) -> list[dict]:
    """One virtual sheet per lecture that has picks (lectures = the module's lecture names)."""
    picks = load_picks().get(module) or {}
    out = []
    for lec in lectures:
        code = lecture_code(module, lec)
        if code in picks and picks[code]:
            out.append({"lecture": lec, "name": f"Worksheet · {lec.split(' ', 1)[-1] if module == IFP else lec}", "id": f"pick-{code}",
                        "file": "", "solutions": "", "picks": True, "code": code})
    return out


def has_picks(module: str, lecture: str) -> bool:
    return bool((load_picks().get(module) or {}).get(lecture_code(module, lecture)))


# ---------------------------------------------------------------- the sheet files
def _maths_files(vault: Path, code: str) -> tuple[Path | None, Path | None]:
    d = vault / "Modules" / "Mathematics A" / "Sources" / "Worksheets"
    q = next(iter(sorted(d.glob(f"w{code}-*_questions.pdf"))), None)
    s = next(iter(sorted(d.glob(f"w{code}-*_solutions.pdf"))), None)
    return q, s


def _ifp_files(vault: Path, sheet: str) -> tuple[Path | None, Path | None]:
    d = vault / "Modules" / IFP / "Sources" / "Functional" / "Code"
    n = re.sub(r"\D", "", sheet)
    q, s = d / f"sheet{n}.pdf", d / f"answer{n}.pdf"
    return (q if q.exists() else None), (s if s.exists() else None)


# ---------------------------------------------------------------- parts of a question
_PM = re.compile(r"(?m)^\(?([0-9]{1,2}|[a-z])\)(?=\s|$)")


def split_parts(body: str) -> tuple[str, list[tuple[str, str]]]:
    """(stem, [(part key, its text)]): the top-level parts are the numbered ones if the question uses (1) (2), else letters."""
    ms = list(_PM.finditer(body))
    if not ms:
        return body.strip(), []
    top = "num" if ms[0].group(1).isdigit() else "let"
    ms = [m for m in ms if m.group(1).isdigit() == (top == "num")]
    if not ms:
        return body.strip(), []
    out = []
    for k, m in enumerate(ms):
        end = ms[k + 1].start() if k + 1 < len(ms) else len(body)
        out.append((m.group(1), body[m.start():end].strip()))
    return body[:ms[0].start()].strip(), out


def select(body: str, parts: list[str]) -> str:
    stem, ps = split_parts(body)
    if not parts or not ps:
        return body.strip()
    keep = [t for k, t in ps if k in parts]
    return "\n\n".join(x for x in [stem, *keep] if x) or body.strip()


def _clean(s: str) -> str:
    return re.sub(r"\n(?!\(?[0-9a-z]{1,2}\)\s)", " ", s.strip())


def _maths_items(vault: Path, code: str, picks: list[dict], notes: dict) -> list[dict]:
    from . import worksheets
    qf, sf = _maths_files(vault, code)
    if not qf:
        return []
    qs = worksheets._split(worksheets._text(qf))
    ss = worksheets._split(worksheets._text(sf)) if sf else {}
    sheet_id = qf.stem.replace("_questions", "")
    out = []
    for p in picks:
        n = int(re.sub(r"\D", "", p["q"]) or 0)
        if n not in qs:
            continue
        stars, body = qs[n]
        sol = ""
        if n in ss:
            sb = ss[n][1]
            sol = sb.split("Solution:", 1)[1].strip() if "Solution:" in sb else sb
        head = rf"(?m)^(?:[^\w\s]{{1,3}}[ \t]*)?{n}\.\s"   # "** 5." / "5." at a line start (the stars never span a line)
        nxt = rf"(?m)^(?:[^\w\s]{{1,3}}[ \t]*)?{n + 1}\.\s"
        # the question is ALWAYS shown as its crop from the PDF page (the stem + the parts picked); text only for search
        qspec = {"pdf": qf.relative_to(vault).as_posix(), "start": head, "end": nxt, "figure": False, "parts": p["parts"]}
        alt = _clean_parts(select(body, p["parts"]))   # replaced by pdfium's text (spaces kept) once the crop is prepared
        out.append({"id": f"{sheet_id}:{n}", "n": str(n), "sheet": sheet_id, "stars": len(stars) or 1, "optional": p["optional"],
                    "parts": p["parts"], "text": "", "alt": alt, "solution": _clean_parts(select(sol, p["parts"])) if sol else "",
                    "solution_full": sol, "note": notes.get(f"{sheet_id.split('-')[0]}:{n}", ""),
                    "qspec": qspec,
                    "sspec": {"pdf": sf.relative_to(vault).as_posix(), "start": head, "after": r"Solution:", "end": nxt, "figure": False,
                              "parts": p["parts"]} if sf else None})
    return out


def _clean_parts(s: str) -> str:
    return "\n\n".join(_clean(x) for x in re.split(r"\n(?=\(?[0-9a-z]{1,2}\)\s)", s.strip()) if x.strip())


def _ifp_items(vault: Path, picks: list[dict], answers: dict) -> list[dict]:
    out = []
    for p in picks:
        qf, sf = _ifp_files(vault, p["sheet"])
        if not qf:
            continue
        q = p["q"]
        head = rf"(?m)^(?:[^\w\s]{{1,3}}[ \t]*)?{re.escape(q)}\.\s*\S"
        nxt = r"(?m)^(?:(?:[^\w\s]{1,3}[ \t]*)?\d+\.\d+\.\s*\S|\d+\s+[A-Z][a-z])"
        key = f"{p['sheet']}:{q}"
        has_sol = bool(sf) and key not in answers
        out.append({"id": key, "n": q, "sheet": p["sheet"], "stars": 2, "optional": p["optional"], "parts": p["parts"],
                    "text": "", "solution": answers.get(key, ""), "solution_full": answers.get(key, ""), "note": "",
                    "tag": "[generated ✓ run]" if key in answers else "",
                    "qspec": {"pdf": qf.relative_to(vault).as_posix(), "start": head, "end": nxt, "figure": False, "stop_at_solution": True,
                              "parts": p["parts"]},
                    "sspec": {"pdf": sf.relative_to(vault).as_posix(), "start": head, "after": r"Solution", "end": nxt, "figure": False} if has_sol else None})
    return out


def items(vault: Path, module: str, sheet: dict) -> list[dict]:
    """The lecture's picked questions (cached until the picks file or a sheet PDF changes)."""
    code = sheet.get("code", "")
    try:
        mts = tuple(f.stat().st_mtime_ns for f in sorted((vault / "Modules" / module / "Sources").rglob("*.pdf"))
                    if re.match(rf"(w{code}-|sheet|answer)", f.name)) if module != IFP or code else ()
    except OSError:
        mts = ()
    key = (str(vault), module, code, PICKS.stat().st_mtime_ns if PICKS.exists() else 0, mts)
    hit = _ITEMS.get(key)
    if hit is not None:
        return hit
    out = _items(vault, module, sheet)
    _ITEMS[key] = out
    return out


def prewarm(vault: Path, specs: list[dict]) -> None:
    """Crop these regions in a background thread (the current and the next question), so no card waits for a PDF."""
    import threading
    specs = [x for x in specs if x]
    if not specs:
        return

    def run():
        for sp in specs:
            try:
                if count(vault, sp):
                    image(vault, sp, 0)
                    ALT[json.dumps(sp, sort_keys=True)] = region_text(vault, sp)
            except Exception as e:
                print("flow: ws prewarm:", e)
    threading.Thread(target=run, daemon=True, name="ws-crops").start()


@_locked
def _items(vault: Path, module: str, sheet: dict) -> list[dict]:
    cfg = load_picks()
    picks = [parse_pick(x, "") for x in (cfg.get(module) or {}).get(sheet.get("code", ""), [])]
    notes = cfg.get("notes") or {}
    if module == IFP:
        its = _ifp_items(vault, picks, cfg.get("answers") or {})
    else:
        for p in picks:
            p["sheet"] = ""
        its = _maths_items(vault, sheet["code"], picks, notes)
    return its


# ---------------------------------------------------------------- crops from the PDF page
def _pages(vault: Path, rel: str):
    import pypdfium2 as pdfium
    f = vault / rel
    key = (str(f), f.stat().st_mtime_ns)
    hit = _DOCS.get(key)
    if hit:
        return hit
    pdf = pdfium.PdfDocument(str(f))
    pages = []
    for i in range(len(pdf)):
        p = pdf[i]
        tp = p.get_textpage()
        pages.append((p, tp, _chars(tp), p.get_height(), p.get_width()))
    while len(_DOCS) >= 6:
        _DOCS.pop(next(iter(_DOCS)))
    _DOCS[key] = (pdf, pages)
    return _DOCS[key]


def _chars(tp) -> str:
    """The page's text with exactly one character per pdfium character, so a match's index is its charbox index
    (get_text_range can be shorter than count_chars, which made every position on such a page wrong)."""
    import pypdfium2.raw as raw
    out = []
    for i in range(tp.count_chars()):
        u = raw.FPDFText_GetUnicode(tp.raw, i)
        out.append(chr(u) if 0 < u < 0x110000 and not 0xD800 <= u < 0xE000 else "\ufffd")
    return "".join(out)


def _find(pages, pat, p0, i0):
    rx = re.compile(pat)
    for pi in range(p0, len(pages)):
        txt = pages[pi][2]
        m = rx.search(txt, i0 if pi == p0 else 0)
        if m:
            return pi, m.start(), m.end()
    return None


def _top(pages, pi, idx):
    p, tp, txt, H, W = pages[pi]
    try:
        return tp.get_charbox(min(idx, len(txt) - 1))[3]
    except Exception:
        return H


_FOOT = re.compile(r"(?m)^(?:\d{1,3}|\d[A-Z].*)\s*$")   # a page number line, or a footnote ("1D.M. Eddy, ...")


def _content(pages, pi: int, lo: int, hi: int) -> tuple[float, float] | None:
    """(top, bottom) of the visible characters of page pi between two indexes, leaving out the page number and footnotes."""
    p, tp, txt, H, W = pages[pi]
    seg = txt[lo:hi]
    cut = len(seg)
    lines = list(re.finditer(r"[^\r\n]+", seg))
    while lines and re.fullmatch(r"\d{1,3}", lines[-1].group(0).strip()):   # the page number
        cut = lines[-1].start()
        lines = lines[:-1]
    for m in lines[-4:]:   # a footnote block at the foot of the page: "1D.M. Eddy, ..." and the lines after it
        if re.match(r"^\d{1,2}[A-Z]", m.group(0).strip()):
            cut = m.start()
            break
    tops, bots = [], []
    for k in range(lo, lo + cut):
        if txt[k].strip():
            b = tp.get_charbox(k)
            tops.append(b[3]); bots.append(b[1])
    return (max(tops), min(bots)) if tops else None


def _span(pages, pa: int, ia: int, pb: int | None, ib: int | None) -> list[tuple[int, float, float]]:
    """[(page, y_top, y_bottom)] from character (pa, ia) to (pb, ib) (exclusive; None = to the end of the document).
    A piece that runs to the end of a page stops at its last line of content (no page number, footnote or blank space);
    a piece that starts a page starts at its first line (no header)."""
    out = []
    last = pb if pb is not None else len(pages) - 1
    for k in range(pa, last + 1):
        txt = pages[k][2]
        lo = ia if k == pa else 0
        hi = ib if (pb is not None and k == pb) else len(txt)
        if hi <= lo:
            continue
        c = _content(pages, k, lo, hi)
        if not c:
            continue
        top = _top(pages, k, ia) if k == pa else c[0] + 2
        bot = _top(pages, k, ib) if (pb is not None and k == pb) else c[1] - 2
        out.append((k, top, bot))
    return out


_PART = re.compile(r"(?m)^\(?([0-9]{1,2}|[a-z])\)(?=\s)")


def _parts(pages, pa: int, ia: int, pb: int | None, ib: int | None, want_num: bool | None = None) -> list[tuple[str, int, int]]:
    """The top-level part labels between two points: [(key, page, index)], numbered ones if any, else letters."""
    hits = []
    last = pb if pb is not None else len(pages) - 1
    for k in range(pa, last + 1):
        txt = pages[k][2]
        lo = ia if k == pa else 0
        hi = ib if (pb is not None and k == pb) else len(txt)
        for m in _PART.finditer(txt, lo, hi):
            hits.append((m.group(1), k, m.start()))
    if not hits:
        return []
    num = want_num if want_num is not None else hits[0][0].isdigit()
    seq = [str(k) for k in range(1, 40)] if num else list("abcdefghijklmnopqrstuvwxyz")
    out, nxt = [], 0
    for h in hits:   # in order only: 1, 2, 3 or a, b, c (so "(i)" inside part c, or a stray "(1)", is not a part)
        if nxt < len(seq) and h[0] == seq[nxt]:
            out.append(h)
            nxt += 1
    return out


def _bounds(vault: Path, spec: dict):
    pdf, pages = _pages(vault, spec["pdf"])
    s = _find(pages, spec["start"], 0, 0)
    if not s:
        return pages, None, None
    pi, a, b = s
    if spec.get("after"):
        s2 = _find(pages, spec["after"], pi, b)
        if s2:
            pi, a, b = s2
    e = _find(pages, spec["end"], pi, b)
    if spec.get("stop_at_solution"):
        so = _find(pages, r"Solution", pi, b)
        if so and (not e or (so[0], so[1]) < (e[0], e[1])):
            e = so
    return pages, (pi, a), ((e[0], e[1]) if e else (None, None))


def spec_regions(vault: Path, spec: dict) -> list[tuple[int, float, float]]:
    """[(page, y_top, y_bottom)] in PDF points for the region a spec names: from its label to the next question's label;
    with "parts", only the stem and those parts."""
    pages, st, en = _bounds(vault, spec)
    if not st:
        return []
    want = [str(x) for x in (spec.get("parts") or [])]
    ps = _parts(pages, st[0], st[1], en[0], en[1], want[0].isdigit()) if want else []
    if not ps or not any(k in want for k, _, _ in ps):
        out = _span(pages, st[0], st[1], en[0], en[1])
    else:
        out = _span(pages, st[0], st[1], ps[0][1], ps[0][2])   # the stem
        for j, (k, pg, ix) in enumerate(ps):
            if k in want:
                nx = ps[j + 1] if j + 1 < len(ps) else (None, en[0], en[1])
                out += _span(pages, pg, ix, nx[1], nx[2])
    return [(p, t, b) for p, t, b in out if t - b > 6]


@_locked
def region_text(vault: Path, spec: dict | None) -> str:
    """The region's text from pypdfium2 (keeps the sheet's spacing): only for search and screen readers, never shown."""
    if not spec:
        return ""
    try:
        pdf, pages = _pages(vault, spec["pdf"])
        out = []
        for pi, t, b in spec_regions(vault, spec):
            tp, W = pages[pi][1], pages[pi][4]
            out.append(tp.get_text_bounded(left=0, bottom=b, right=W, top=t))
        return re.sub(r"[ \t]+\n", "\n", "\n".join(out)).strip()
    except Exception as e:
        print("flow: wsblock text:", e)
        return ""


def _figure_box(page, y_top, y_bot):
    objs = list(page.get_objects())
    boxes = [o.get_bounds() for o in objs if o.type == 3]
    paths = [o.get_bounds() for o in objs if o.type == 2]
    if len(paths) > 40:
        boxes += paths
    boxes = [b for b in boxes if b[1] < y_top and b[3] > y_bot]
    if not boxes:
        return None
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


@_locked
def count(vault: Path, spec: dict | None) -> int:
    """How many images the spec gives: one (the whole region, stacked) when it can be found; figure specs: one per figure."""
    if not spec:
        return 0
    try:
        regs = spec_regions(vault, spec)
        if spec.get("figure"):
            pdf, pages = _pages(vault, spec["pdf"])
            return sum(1 for pi, t, b in regs if _figure_box(pages[pi][0], t, b))
        return 1 if regs else 0
    except Exception as e:
        print("flow: wsblock regions:", e)
        return 0


IMG_DIR = (".hub", "flow", "ws_img")
SCALE = 2.0


def _img_cache(vault: Path, spec: dict, i: int) -> Path:
    f = vault / spec["pdf"]
    key = json.dumps([spec, i, f.stat().st_mtime_ns, SCALE, 4], sort_keys=True)
    return vault.joinpath(*IMG_DIR) / (hashlib.sha1(key.encode()).hexdigest()[:16] + ".png")


@_locked
def image(vault: Path, spec: dict, i: int) -> bytes:
    """The region cropped from the PDF page at 2x, the pieces (stem + picked parts, or page by page) stacked into ONE image.
    Cached in .hub/flow/ws_img/."""
    cf = _img_cache(vault, spec, i)
    if cf.exists():
        return cf.read_bytes()
    from PIL import Image
    pdf, pages = _pages(vault, spec["pdf"])
    regs = spec_regions(vault, spec)
    sc = SCALE
    crops = []
    if spec.get("figure"):
        regs = [r for r in regs if _figure_box(pages[r[0]][0], r[1], r[2])]
        pi, t, b = regs[i]
        page, _, _, H, W = pages[pi]
        img = page.render(scale=sc).to_pil()
        l, bot, r, top = _figure_box(page, t, b)
        crops.append(img.crop((max(0, int((l - 8) * sc)), max(0, int((H - top - 8) * sc)), min(img.width, int((r + 8) * sc)), min(img.height, int((H - bot + 8) * sc)))))
    else:
        rendered = {}
        for pi, t, b in regs:
            page, _, _, H, W = pages[pi]
            img = rendered.get(pi) or rendered.setdefault(pi, page.render(scale=sc).to_pil())
            box = (0, max(0, int((H - t - 6) * sc)), img.width, min(img.height, int((H - b - 3) * sc)))
            crops.append(_trim(img.crop(box)))
    w = max(c.width for c in crops)
    out = Image.new("RGB", (w, sum(c.height for c in crops) + 8 * (len(crops) - 1)), "white")
    y = 0
    for c in crops:
        out.paste(c, (0, y))
        y += c.height + 8
    buf = io.BytesIO()
    out.save(buf, "PNG")
    cf.parent.mkdir(parents=True, exist_ok=True)
    cf.write_bytes(buf.getvalue())
    return buf.getvalue()


def _trim(img):
    """Cut the page's empty side margins (keeps 12px), so the question fills the width it is shown at."""
    from PIL import ImageChops, Image
    bg = Image.new(img.mode, img.size, (255, 255, 255) if img.mode == "RGB" else 255)
    box = ImageChops.difference(img.convert(bg.mode), bg).getbbox()
    if not box:
        return img
    return img.crop((max(0, box[0] - 12), max(0, box[1] - 6), min(img.width, box[2] + 12), min(img.height, box[3] + 6)))


# ---------------------------------------------------------------- the method note (generated once, cached)
def _cache(vault: Path, module: str, it: dict) -> Path:
    h = hashlib.sha1(f"{module}|{it['id']}|{it.get('solution_full', '')[:400]}".encode()).hexdigest()[:12]
    return vault / ".hub" / "flow" / "ws" / f"{re.sub(r'[^A-Za-z0-9]+', '-', it['id'])}-{h}.json"


def cached_method(vault: Path, module: str, it: dict) -> str:
    try:
        return json.loads(_cache(vault, module, it).read_text(encoding="utf-8")).get("text", "")
    except (OSError, ValueError):
        return ""


def explain_method(vault: Path, module: str, it: dict) -> str:
    """One short plain-words note on the METHOD of the official solution, in the lecturers' notation. Cached, tagged [generated].
    Needs a Claude call: if the usage guard says no, nothing is cached and the official solution stands alone."""
    got = cached_method(vault, module, it)
    if got or not (it.get("solution_full") or it.get("solution")):
        return got
    from . import explain
    system = ("You explain how a university exam-style worksheet question is solved, to the student who has just attempted it. "
              "Use the lecturers' notation. Plain words, at most 120 words, no new claims beyond the official solution given, "
              "no headings, no question at the end. First the idea behind the method, then the key steps.")
    prompt = f"QUESTION:\n{it['text'] or '(a figure/page crop)'}\n\nOFFICIAL SOLUTION (text extracted from the PDF; superscripts may be flattened):\n{(it.get('solution_full') or it['solution'])[:3000]}"
    text = ""
    try:
        for d in explain.stream_claude(system, prompt, timeout=120, model="claude-haiku-5-5"):
            if isinstance(d, str):
                text += d
            elif isinstance(d, dict) and d.get("result") and not text:
                text = str(d.get("result") or "")
    except Exception as e:
        print("flow: ws method note:", e)
        return ""
    text = text.strip()
    if text:
        f = _cache(vault, module, it)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"text": text, "id": it["id"]}, ensure_ascii=False), encoding="utf-8")
    return text
