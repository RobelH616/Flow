"""Smoke check (dev hub :8775): walk a pinned topic; every explain card is an AI chunk (no note fallback), every check
card has an answer control, the plan strip has no topic dots.
   uvx --with playwright python tools/smoke_spoonfeed.py "Mathematics%20A" "Propositions" [cards]"""
import sys
from playwright.sync_api import sync_playwright

mod, topic = sys.argv[1], sys.argv[2]
n = int(sys.argv[3]) if len(sys.argv) > 3 else 80
fallback, noinput, explains, errs, ideas_seen = [], [], 0, [], set()
with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge")
    pg = b.new_page(viewport={"width": 1300, "height": 900})
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(f"http://localhost:8775/#/flow?module={mod}&topic={topic}"); pg.wait_for_selector(".fl-card[data-kind]", timeout=60000); pg.wait_for_timeout(1500)
    dots = pg.query_selector_all(".fl-where .fl-dot, .fl-dots")
    pg.screenshot(path="spoonfeed-start.png")
    for _ in range(n):
        k = pg.get_attribute(".fl-card", "data-kind") or ""
        if k == "explain":
            explains += 1
            if pg.query_selector(".fl-card .fl-fallback"):
                fallback.append((pg.text_content(".fl-card .fl-chunkno") or "", (pg.text_content(".fl-card .fl-explain") or "")[:60]))
            pg.keyboard.press("Enter"); pg.wait_for_timeout(900)
            continue
        if k == "check":
            pg.wait_for_timeout(600)
            ctl = pg.query_selector(".fl-card .fl-w input, .fl-card .fl-w textarea, .fl-card .fl-w button, .fl-card .fl-w [contenteditable], .fl-card .fl-w .monaco-editor")
            if not ctl:
                noinput.append((pg.text_content(".fl-card") or "")[:80])
            try:
                if pg.query_selector(".fl-card .fl-opt"): pg.click(".fl-card .fl-opt", timeout=3000)
                elif pg.query_selector(".fl-card textarea"): pg.fill(".fl-card textarea", "a statement that is definitely true or false", timeout=3000)
                elif pg.query_selector(".fl-card input.fl-blank"):
                    for i in pg.query_selector_all(".fl-card input.fl-blank"): i.fill("true")
                pg.click('[data-go="submit"]', timeout=3000)
            except Exception:
                pass
            pg.wait_for_timeout(2500)
            pg.keyboard.press("Enter"); pg.wait_for_timeout(1200)
            continue
        if k in ("topic-done", "study-done", "endquiz-done"):
            break
        pg.keyboard.press("Enter"); pg.wait_for_timeout(1200)
    b.close()
print(f"{explains} explain cards")
print("PASS no topic dots in the plan strip" if not dots else f"FAIL {len(dots)} topic dots")
print("PASS every explain card is an AI chunk" if not fallback else f"FAIL {len(fallback)} fallback cards: {fallback[:3]}")
print("PASS every check has an answer control" if not noinput else f"FAIL {len(noinput)} with no input: {noinput[:2]}")
print("PASS no console errors" if not errs else f"FAIL {errs[:2]}")
sys.exit(1 if fallback or noinput or errs or dots else 0)
