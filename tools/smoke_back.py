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
    for _ in range(3):
        pg.keyboard.press("Enter"); pg.wait_for_timeout(2000)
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
    import random
    pick = random.randrange(20, len(btns))   # a topic the earlier runs haven't finished
    target = btns[pick].get_attribute("data-study").split("|", 1)[1]
    n1 = len(cards)
    btns[pick].click(); pg.wait_for_timeout(5000)
    for _ in range(2):
        pg.keyboard.press("Enter"); pg.wait_for_timeout(2500)
    shown = pg.text_content(".w-topic") or ""
    got = [shown.split(" · ")[0]] if shown else []   # what's on screen (late replies from before the click are dropped)
    chk("drawer click: the cards are that topic", got and all(t == target for t in got), f"{target} vs {got[:4]}")
    chk("chip says Pinned", "Pinned" in (pg.text_content(".fl-scope") or ""), pg.text_content(".fl-scope"))
    # 4. dots: clicking a dot serves that section
    dots = pg.query_selector_all(".fl-dot")
    if len(dots) >= 4:
        want = dots[3].get_attribute("data-dot")
        n2 = len(cards)
        dots[3].click(); pg.wait_for_timeout(5000)
        for _ in range(3):
            if any((c.get("iid") or c.get("idea")) == want for c in cards[n2:]):
                break
            pg.keyboard.press("Enter"); pg.wait_for_timeout(2500)
        chk("dot 4 serves section 4", any((c.get("iid") or c.get("idea")) == want for c in cards[n2:]),
            str([(c.get("kind"), c.get("iid") or c.get("idea")) for c in cards[n2:]][:4]) + " want " + want)
        chk("the clicked dot is now current", pg.get_attribute(f'.fl-dot[data-dot="{want}"]', "class").find("cur") >= 0)
    else:
        chk("topic has 4+ dots", False, str(len(dots)))
    # 5. a long expected answer is complete (answer marked wrong, expected forced to 600+ chars)
    LONG = ("A proposition is a statement that can be evaluated to produce a truth value once its variables are fixed. " * 7).strip()
    hits = []
    def fake(route):
        r = route.fetch(); d = r.json(); hits.append(1)
        d["feedback"] = (d.get("feedback") or {}) | {"correct": False, "score": 0, "status": "done", "expected": LONG, "wait": False}
        route.fulfill(response=r, json=d)
    pg.route("**/api/flow/answer", fake)
    for _ in range(15):
        k = pg.get_attribute(".fl-card", "data-kind")
        if k == "check" and pg.query_selector('[data-go="submit"]'):
            if pg.query_selector(".fl-card textarea"): pg.fill(".fl-card textarea", "not sure")
            elif pg.query_selector(".fl-opt"): pg.click(".fl-opt")
            pg.click('[data-go="submit"]'); pg.wait_for_timeout(2500); break
        pg.keyboard.press("Enter"); pg.wait_for_timeout(2500)
    pg.wait_for_timeout(2000)
    if 0: print("KINDS/HITS:", pg.get_attribute(".fl-card", "data-kind"), len(hits), (pg.text_content(".fl-card") or "")[:200])
    btn = pg.query_selector("[data-expmore]")
    chk("long expected: 'Show full answer' shown", bool(btn))
    if btn:
        btn.click(); pg.wait_for_timeout(300)
        txt = pg.text_content(".fl-exp") or ""
        chk("full expected text on the card after the toggle", LONG[-80:] in txt and "open" in (pg.get_attribute(".fl-exp", "class") or ""), str(len(txt)))
        pg.screenshot(path="long_expected.png")
    pg.unroute_all(behavior="ignoreErrors")
    chk("no console errors", not errs, str(errs[:3]))
    b.close()
sys.exit(0 if all(ok) else 1)
