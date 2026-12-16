"""Cards show whole passages (no "..."), render all maths, fit 1366x768 and 1920x1080, and only a real refusal blocks a card."""
import re
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from flow import cards, usage_guard as ug, spend
from test_flow_fixes_1212 import _render

HERE = Path(__file__).parent
SENT = ("Given functions $f \\in A \\to B$ and $g \\in B \\to C$, the **composition** $g \\circ f \\in A \\to C$ is defined by: "
        "$$(g \\circ f)(a) = g(f(a)) \\quad \\forall a \\in A.$$")
LONG = SENT.replace("is defined by:", "is defined by " + "the rule that applies each function in turn, one after the other, " * 8 + ":")
NOTE = f"# T\n\n- Intro. {LONG} Next sentence.\n"


def _label():
    para = re.sub(r"\s+", " ", NOTE)
    return para[para.index("Given"):][:160]


def test_a_600_char_idea_is_whole_and_fully_rendered(tmp_path):
    assert len(LONG) > 500
    txt = cards.full_text(_label(), NOTE)
    assert txt == LONG and "…" not in txt and "..." not in txt
    out = _render(tmp_path, [{"text": txt}])[0]
    assert "$$" not in out and "\\quad" not in out and "\\forall" not in out and "\\circ" not in out
    assert "Next sentence" not in out and out.rstrip().endswith("a ∈ A.") or "∀" in out


def test_display_and_inline_forms_all_render(tmp_path):
    src = ["x $$a \\mid b \\ldots \\text{ for all } n$$ y", "x \\[ a \\qquad \\to b \\]", "so \\(a \\in B\\) and $a \\circ b$ ok"]
    for o in _render(tmp_path, [{"text": s} for s in src]):
        assert "$" not in o and "\\" not in o


def test_no_ellipsis_added_when_the_note_is_missing():
    assert "…" not in cards.full_text(_label(), "") and "..." not in cards.full_text(_label(), "")


@pytest.fixture
def v(tmp_path):
    ug.STATE.update(rate={}, hard_until=0.0, hard_reason="", off_until=0.0, off_reason="", paused=False, last_bg=0.0, last_tick=0.0)
    ug._loaded.clear()
    spend._today.update(key="", day="", usd=0.0)
    return tmp_path


def test_foreground_is_allowed_under_a_warning_and_a_background_pause(v):
    ug.observe({"rate_limit_info": {"rateLimitType": "seven_day", "status": "allowed_warning", "utilization": 30}}, v)
    assert ug.allow(v, "fg", 0)[0]
    assert not ug.allow(v, "bg", now=__import__("datetime").datetime(2026, 12, 14, 14, 0), battery=False)[0]


def test_a_hard_refusal_blocks_the_card_with_the_reset_time_then_lifts_at_the_reset(v):
    reset = time.time() + 3600
    ug.observe({"rate_limit_info": {"rateLimitType": "five_hour", "status": "rejected", "resetsAt": reset}}, v)
    ok, why = ug.allow(v, "fg", 0)
    assert not ok and why.startswith("AI paused until ") and "(usage limit" in why and re.search(r"\d\d:\d\d", why)
    ug.STATE["hard_until"] = time.time() - 1          # the 5-hour window has reset
    assert ug.allow(v, "fg", 0) == (True, "")          # foreground works again at once...
    ug.STATE["off_until"] = time.time() + 12 * 3600    # ...while the 12 h pause still holds for background
    assert not ug.allow(v, "bg", now=__import__("datetime").datetime(2026, 12, 14, 14, 0), battery=False)[0]


def test_a_later_allowed_event_clears_the_refusal(v):
    ug.observe({"rate_limit_info": {"rateLimitType": "five_hour", "status": "rejected", "resetsAt": time.time() + 3600}}, v)
    ug.observe({"rate_limit_info": {"rateLimitType": "five_hour", "status": "allowed"}}, v)
    assert ug.allow(v, "fg", 0) == (True, "")


def test_refusal_text_gives_the_reset_clock():
    t = ug.refusal_reset("5-hour limit reached ∙ resets 9:20am")
    assert t > time.time() and time.localtime(t).tm_hour == 9 and time.localtime(t).tm_min == 20


@pytest.mark.parametrize("w,h", [(1366, 768), (1920, 1080)])
def test_card_fits_the_screen_nothing_clipped(tmp_path, w, h):
    sync = pytest.importorskip("playwright.sync_api")
    static = HERE / "hub" / "static"
    html = f"""<!doctype html><meta charset=utf-8><link rel=stylesheet href="{(static / 'vendor/web/katex/katex.min.css').as_uri()}">
<link rel=stylesheet href="{(static / 'flow/flow.css').as_uri()}"><body class="flow-on"><div class="fl"><main class="fl-stage"><div class="fl-card" id=c>
<div class="fl-kind">Learn</div><div class="fl-body" id=b></div>{'<p class=fl-body>filler paragraph that makes the card taller than the screen. </p>' * 30}
<div class="fl-actions"><button class="fl-btn primary" id=ok>Got it</button></div></div></main></div>
<script src="{(static / 'vendor/web/katex/katex.min.js').as_uri()}"></script><script>
const b=document.getElementById('b');
b.innerHTML = 'Given $f$ and $g$: <span id=m1></span> then <div id=m2></div> text after';
katex.render({LONG!r}.slice(0,0)+'(g \\\\circ f)(a) = g(f(a)) \\\\quad \\\\forall a \\\\in A \\\\qquad ' + 'x_{{1}} + '.repeat(120) + 'z', document.getElementById('m2'), {{displayMode:true}});
</script>"""
    f = tmp_path / "card.html"
    f.write_text(html, encoding="utf-8")
    with sync.sync_playwright() as p:
        try:
            br = p.chromium.launch(channel="msedge")
        except Exception:
            pytest.skip("Edge not available for the headless check")
        pg = br.new_page(viewport={"width": w, "height": h})
        pg.goto(f.as_uri())
        r = pg.evaluate("""() => {
          const c = document.getElementById('c').getBoundingClientRect(), d = document.querySelector('.katex-display');
          const ok = document.getElementById('ok').getBoundingClientRect();
          return {cardW: c.width, vw: innerWidth, docX: document.documentElement.scrollWidth, dispScroll: d.scrollWidth > d.clientWidth,
                  dispOver: getComputedStyle(d).overflowX, okTop: ok.top, okBottom: ok.bottom, vh: innerHeight, pos: getComputedStyle(document.querySelector(".fl-actions")).position, okVisible: ok.top >= 0 && ok.bottom <= innerHeight, fs: getComputedStyle(document.getElementById('b')).fontSize,
                  ellipsis: document.body.innerText.includes('…')};
        }""")
        br.close()
    assert r["cardW"] <= 960.5 and r["cardW"] <= r["vw"]
    assert r["docX"] <= r["vw"], "the page must not scroll sideways: the formula scrolls inside the card"
    assert r["dispScroll"] and r["dispOver"] in ("auto", "scroll")
    assert r["okVisible"], f"the buttons stay in view while the card is taller than the screen: {r}"
    assert r["fs"] == "20px" and not r["ellipsis"]
