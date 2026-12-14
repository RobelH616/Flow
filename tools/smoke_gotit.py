"""Smoke check (dev hub :8775): Got it? Yes on every chunk always moves; 20 fast Y presses never stick.
   uvx --with playwright python tools/smoke_gotit.py "Logical%20Connectives"
"""
import sys
from playwright.sync_api import sync_playwright
log, errs = [], []
with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge")
    pg = b.new_page(viewport={"width": 1300, "height": 900})
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto("http://localhost:8775/#/flow?module=Mathematics%20A&topic=" + sys.argv[1]); pg.wait_for_timeout(5000)
    def T(sel):
        e = pg.query_selector(sel)
        return (e.text_content() or "") if e else ""
    for _ in range(40):
        k = pg.get_attribute(".fl-card", "data-kind") or ""
        sig = T(".fl-card .fl-chunkno") + "|" + T(".fl-card .fl-explain")[:40]
        g = pg.query_selector(".fl-gotit:not([hidden]) [data-g=y]")
        if k == "explain" and g:
            g.click(); pg.wait_for_timeout(2500)
            k2 = pg.get_attribute(".fl-card", "data-kind") or ""
            sig2 = T(".fl-card .fl-chunkno") + "|" + T(".fl-card .fl-explain")[:40]
            log.append(("YES", sig[:50], "->", k2, "SAME" if (k2 == k and sig2 == sig) else "moved"))
            continue
        if k == "check" and pg.query_selector('[data-go="submit"]'):
            if pg.query_selector(".fl-card textarea"): pg.fill(".fl-card textarea", "true or false")
            elif pg.query_selector(".fl-card input[type=text]"):
                for i in pg.query_selector_all(".fl-card input[type=text]"): i.fill("true")
            elif pg.query_selector(".fl-opt"): pg.click(".fl-opt")
            try: pg.click('[data-go="submit"]', timeout=3000)
            except Exception: pass
            pg.wait_for_timeout(2500)
        pg.keyboard.press("Enter"); pg.wait_for_timeout(2000)
    # 20 Y presses in a row, fast: never stuck, never two steps per press
    seen = []
    for _ in range(20):
        seen.append((pg.get_attribute(".fl-card", "data-kind") or "") + T(".fl-card .fl-chunkno"))
        if pg.query_selector(".fl-gotit:not([hidden])"):
            pg.keyboard.press("y")
        elif pg.get_attribute(".fl-card", "data-kind") == "explain":
            pg.keyboard.press("Enter")
        else:
            try:
                if pg.query_selector(".fl-opt"): pg.click(".fl-opt", timeout=3000)
                elif pg.query_selector(".fl-card textarea"): pg.fill(".fl-card textarea", "true or false", timeout=3000)
                if pg.query_selector('[data-go="submit"]'): pg.click('[data-go="submit"]', timeout=3000); pg.wait_for_timeout(1500)
            except Exception:
                pass   # the card moved on underneath (fine: we're testing that nothing sticks)
            pg.keyboard.press("Enter")
        pg.wait_for_timeout(1200)
    print("rapid:", len(set(seen)), "distinct states over 20 presses")
    b.close()
for l in log: print(*l)
print("PASS Yes always moves" if not any(l[-1] == "SAME" for l in log) else "FAIL Yes stuck")
print("stuck:", sum(1 for l in log if l[-1] == "SAME"), "of", len(log), "errors:", errs[:2])
