"""Worksheet cards: the real question as a crop of its PDF page, full screen, with the whiteboard filling the rest."""
import io
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from flow import wsblock

V = Path(__file__).resolve().parent.parent
M = "Mathematics A"
HERE = Path(__file__).parent
pytestmark = pytest.mark.skipif(not (V / "Modules" / M / "Sources" / "Worksheets").exists(), reason="needs the vault")


def _items(code):
    return wsblock.items(V, M, {"code": code})


def test_w11_q1_is_a_crop_of_the_page_with_its_maths_as_on_the_sheet():
    from PIL import Image
    it = next(i for i in _items("11") if i["n"] == "1")
    assert it["text"] == "" and it["qspec"]            # shown as the image, never the flattened text
    png = wsblock.image(V, it["qspec"], 0)
    im = Image.open(io.BytesIO(png))
    assert im.width > 600 and 150 < im.height < 600     # the whole question at 2x, nothing of the next one
    alt = wsblock.region_text(V, it["qspec"])
    assert alt.lstrip("* ").startswith("1.") and "∏" in alt and not re.search(r"(?m)^\W{0,4}2\.\s", alt)
    assert list((V / ".hub" / "flow" / "ws_img").glob("*.png"))   # cached


@pytest.mark.parametrize("code", [str(x) for x in range(11, 21)])
def test_every_maths_pick_crops_its_question_and_solution(code):
    for it in _items(code):
        n = int(it["n"])
        for spec in (it["qspec"], it["sspec"]):
            assert spec and wsblock.count(V, spec) == 1, (it["id"], spec and spec.get("after"))
            txt = wsblock.region_text(V, spec)
            assert not re.search(rf"(?m)^\W{{0,4}}{n + 1}\.\s", txt), (it["id"], "next question included")
            assert wsblock.image(V, spec, 0)
        q = wsblock.region_text(V, it["qspec"])
        assert re.match(rf"^\W{{0,4}}{n}\.", q.strip()), (it["id"], q[:40])
        for p in it["parts"]:
            assert re.search(rf"(?m)^\(?{p}\)\s", q), (it["id"], "part", p)


def test_parts_not_picked_are_left_out():
    it = next(i for i in _items("15") if i["n"] == "5")       # picks a, b of a-d
    s = wsblock.region_text(V, it["sspec"])
    assert re.search(r"(?m)^a\)", s) and re.search(r"(?m)^b\)", s) and not re.search(r"(?m)^[cd]\)", s)


@pytest.mark.parametrize("w,h", [(1366, 768), (1920, 1080)])
def test_full_screen_worksheet_layout(tmp_path, w, h):
    sync = pytest.importorskip("playwright.sync_api")
    from PIL import Image
    it = next(i for i in _items("11") if i["n"] == "1")
    q = tmp_path / "q.png"
    q.write_bytes(wsblock.image(V, it["qspec"], 0))
    s = tmp_path / "s.png"
    s.write_bytes(wsblock.image(V, it["sspec"], 0))
    static = HERE / "hub" / "static"
    html = f"""<!doctype html><meta charset=utf-8><link rel=stylesheet href="{(static / 'flow/flow.css').as_uri()}">
<body class="flow-on fl-fullon"><div class="fl"><main class="fl-stage"><div class="fl-card fl-ws fl-full" id=c>
<div class="fl-wsbar"><div class="fl-kind">Worksheet 11 · Q1</div><div class="fl-actions"><button class="fl-btn primary" id=show>Show answer</button>
<button class="fl-btn">Skip</button><button class="fl-btn">Later</button></div></div>
<div class="fl-wsq"><img class="fl-wsimg" id=qi src="{q.as_uri()}"><div class="fl-sr">alt</div></div>
<div class="fl-wsboard" id=wb><div class="fl-scratchhost"><div class="fl-xboard fill"><div class="fl-xbhead">board</div><div class="fl-xbbody" id=bb><div class="fl-xbmount"></div></div></div></div>
<aside class="fl-wsask" id=ask hidden><div class="fl-wsaskhead"><b>Ask</b></div><div class="fl-wsaskbox"><textarea></textarea></div></aside>
<aside class="fl-sol" id=sol hidden><div class="fl-solbody"><div class="fl-wsimgs"><img class="fl-wsimg" id=si src="{s.as_uri()}"></div></div></aside></div>
</div></main></div><script>document.getElementById('show').onclick=()=>document.getElementById('sol').hidden=false;</script>"""
    f = tmp_path / "ws.html"
    f.write_text(html, encoding="utf-8")
    with sync.sync_playwright() as p:
        try:
            br = p.chromium.launch(channel="msedge")
        except Exception:
            pytest.skip("Edge not available for the headless check")
        pg = br.new_page(viewport={"width": w, "height": h})
        pg.goto(f.as_uri())
        pg.wait_for_function("document.getElementById('qi').complete && document.getElementById('qi').naturalWidth > 0")
        r = pg.evaluate("""() => { const R = (id) => document.getElementById(id).getBoundingClientRect();
          const c = R('c'), q = R('qi'), b = R('bb'), wb = R('wb'), sh = R('show');
          return {c: [c.width, c.height], vw: innerWidth, vh: innerHeight, qTop: q.top, qBottom: q.bottom, qH: q.height, qW: q.width,
                  bTop: b.top, bBottom: b.bottom, wbBottom: wb.bottom, showOk: sh.top >= 0 && sh.bottom <= innerHeight,
                  docX: document.documentElement.scrollWidth, noScroll: getComputedStyle(document.body).overflow === 'hidden', cBottom: c.bottom};}""")
        pg.click("#show")
        pg.wait_for_function("document.getElementById('si').complete")
        pg.wait_for_timeout(350)   # the slide-in animation
        s_ = pg.evaluate("""() => { const s = document.getElementById('sol').getBoundingClientRect(), wb = document.getElementById('wb').getBoundingClientRect();
          return {dbg: [s.top, s.bottom, s.right, wb.top, wb.bottom, wb.right, wb.left, innerWidth], visible: !document.getElementById('sol').hidden, over: s.top >= wb.top - 1 && s.bottom <= wb.bottom + 1 && s.right <= innerWidth + 1, w: s.width}; }""")
        pg.evaluate("document.getElementById('ask').hidden = false")
        pg.wait_for_timeout(250)
        a_ = pg.evaluate("""() => { const a = document.getElementById('ask').getBoundingClientRect(), wb = document.getElementById('wb').getBoundingClientRect();
          return a.width > 280 && a.left >= wb.left - 1 && a.top >= wb.top - 1 && a.bottom <= wb.bottom + 1 && a.right <= innerWidth; }""")
        pg.screenshot(path=str(tmp_path / f"ws_{w}.png"))
        br.close()
    assert r["c"] == [w, h], r                                # the whole viewport
    assert r["qH"] <= 0.4 * h + 1 and r["qH"] > 100           # the question: at most 40% of the height, readable
    assert r["bTop"] >= r["qBottom"] - 1 and r["bBottom"] >= h - 24 and (r["bBottom"] - r["bTop"]) >= 0.45 * h   # the board fills the rest
    assert r["showOk"] and r["docX"] <= w and r["noScroll"] and r["cBottom"] <= h   # nothing clipped, the page behind never scrolls
    assert s_["visible"] and s_["over"] and s_["w"] > 300, s_      # the answer slides over the board
    assert a_                                                    # the Ask panel opens over the board, inside the screen
