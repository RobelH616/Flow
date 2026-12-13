"""Smoke check (dev hub on :8775, `uvx --with playwright python tools/smoke_back.py`): module switch, Topics drawer pin, ← back."""
import json, sys
from playwright.sync_api import sync_playwright
IFP = "Imperative and Functional Programming"
errs, cards, ok = [], [], []
def chk(name, cond, info=""):
    ok.append(cond); print(("PASS " if cond else "FAIL ") + name, info)
with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge")
    pg = b.new_page(viewport={"width": 1300, "height": 900})
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    def grab(r):
        if "/api/flow/study/next" in r.url or "/api/flow/study/advance" in r.url or "/api/flow/answer" in r.url:
            try:
                d = r.json(); d = d.get("next") or d
                if d.get("kind"): cards.append(d)
            except Exception: pass
    pg.on("response", grab)
    pg.goto("http://localhost:8775/#/flow"); pg.wait_for_timeout(4000)
    # 1. switch module
    n0 = len(cards)
    print("BEFORE:", [(c.get("kind"), c.get("module", "")[:6], c.get("scope")) for c in cards]); pg.select_option(".fl-mod", IFP); pg.wait_for_timeout(4000)
    for _ in range(3):
        pg.keyboard.press("Enter"); pg.wait_for_timeout(2500)
    print("AFTER SWITCH:", [(c.get("kind"), c.get("module", "")[:6], c.get("scope")) for c in cards[n0 - 2:]])
    got = [c.get("module") for c in cards[n0:] if c.get("kind") in ("check", "explain", "topic-start", "pretrain")]
    chk("after switching module, cards are IFP", got and all(m == IFP for m in got), str(got[:5]))
    chk("scope chip shows the module", "Module: IFP" in (pg.text_content(".fl-scope") or ""), pg.text_content(".fl-scope"))
    # 2. back: ← shows an earlier card, Enter returns live
    live = pg.inner_html(".fl-card")[:200]
    pg.mouse.click(5, 5)
    pg.keyboard.press("ArrowLeft"); pg.wait_for_timeout(400)
    t1 = pg.text_content(".fl-card") or ""
    pg.keyboard.press("ArrowLeft"); pg.wait_for_timeout(400)
    t2 = pg.text_content(".fl-card") or ""
    pg.keyboard.press("ArrowRight"); pg.wait_for_timeout(400)
    t3 = pg.text_content(".fl-card") or ""
    pg.keyboard.press("Enter"); pg.wait_for_timeout(400)
    chk("← shows an earlier card", "Earlier card (1 back)" in t1, t1[:60])
    chk("← again goes 2 back", "Earlier card (2 back)" in t2, t2[:60])
    chk("→ steps forward", "Earlier card (1 back)" in t3, t3[:60])
    chk("Enter returns to the live card", pg.inner_html(".fl-card")[:200] == live and "Earlier card" not in (pg.text_content(".fl-card") or ""))
    # 3. Topics drawer: pin a Maths A topic
    pg.keyboard.press("g"); pg.wait_for_timeout(2500)
    btns = pg.query_selector_all('[data-study^="Mathematics A|"]')
    target = btns[5].get_attribute("data-study").split("|", 1)[1]
    n1 = len(cards)
    btns[5].click(); pg.wait_for_timeout(5000)
    for _ in range(2):
        pg.keyboard.press("Enter"); pg.wait_for_timeout(2500)
    got = [c.get("topic") for c in cards[n1:] if c.get("kind") in ("check", "explain", "topic-start", "pretrain")]
    chk("drawer click: the cards are that topic", got and all(t == target for t in got), f"{target} vs {got[:4]}")
    chk("chip says Pinned", "Pinned" in (pg.text_content(".fl-scope") or ""), pg.text_content(".fl-scope"))
    chk("no console errors", not errs, str(errs[:3]))
    b.close()
sys.exit(0 if all(ok) else 1)
