"""Smoke check (dev hub on :8775): run through Propositions; no question shown twice, no orphan "last time" card."""
import sys
from playwright.sync_api import sync_playwright
errs, qs, ends = [], [], 0
with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge")
    pg = b.new_page(viewport={"width": 1300, "height": 900})
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto("http://localhost:8775/#/flow?module=Mathematics%20A&topic=Propositions"); pg.wait_for_timeout(5000)
    orphan = 0
    for _ in range(70):
        k = pg.get_attribute(".fl-card", "data-kind") or ""
        if "last time you answered" in (pg.text_content(".fl-card") or "").lower():
            orphan += 1
        if k == "check" and pg.query_selector('[data-go="submit"]'):
            q = (pg.text_content(".fl-card .fl-stem, .fl-card .fl-prompt, .fl-card .fl-body") or "").strip()[:200]
            lab = (pg.text_content(".fl-card .fl-kind") or "")
            qs.append((lab[:30], q))
            if pg.query_selector(".fl-card textarea"): pg.fill(".fl-card textarea", "a statement that is either true or false")
            elif pg.query_selector(".fl-card input[type=text]"):
                for i in pg.query_selector_all(".fl-card input[type=text]"): i.fill("true")
            elif pg.query_selector(".fl-opt"): pg.click(".fl-opt")
            pg.click('[data-go="submit"]'); pg.wait_for_timeout(3000)
            pg.keyboard.press("Enter"); pg.wait_for_timeout(2000)
            continue
        if k == "endquiz-done":
            ends += 1; print("END QUIZ:", pg.text_content(".fl-card")[:120]); break
        if k in ("topic-done", "study-done"):
            break
        pg.keyboard.press("Enter"); pg.wait_for_timeout(2000)
    b.close()
first = {}
dups = []
for lab, q in qs:
    if q in first and "again" not in lab.lower():
        dups.append((lab, q[:80]))
    first.setdefault(q, lab)
print(f"{len(qs)} checks, {len(set(q for _, q in qs))} distinct, end quiz: {ends}")
print("PASS no duplicate question text" if not dups else f"FAIL duplicates: {dups[:3]}")
print("PASS no 'Last time you answered' card" if not orphan else f"FAIL {orphan} orphan answer cards")
print("PASS no console errors" if not errs else f"FAIL {errs[:2]}")
sys.exit(1 if dups or errs or orphan else 0)
