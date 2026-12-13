"""Playwright pass over Flow's states: screenshots of each card kind and any console errors.

    uvx --with playwright python tools/hub/flow_shots.py [--url http://127.0.0.1:8775] [--out <folder>] [--cards 12]

Run it against the DEV hub with a throwaway vault (STUDY_VAULT=.hub/flow-test-vault): it answers cards, and the
answers are recorded like real ones.
"""
import argparse
import re
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ap = argparse.ArgumentParser()
ap.add_argument("--url", default="http://127.0.0.1:8775")
ap.add_argument("--out", default=str(Path(__file__).resolve().parents[2] / ".hub" / "flow-shots"))
ap.add_argument("--cards", type=int, default=12)
ap.add_argument("--wrong-every", type=int, default=3, help="answer every Nth check wrongly")
a = ap.parse_args()
out = Path(a.out)
out.mkdir(parents=True, exist_ok=True)

errors, seen = [], {}
with sync_playwright() as pw:
    b = pw.chromium.launch(channel="msedge")
    pg = b.new_page(viewport={"width": 1280, "height": 860})
    pg.on("console", lambda m: m.type == "error" and errors.append(m.text))
    pg.on("pageerror", lambda e: errors.append(str(e)))
    t0 = time.time()
    pg.goto(a.url + "/#/flow")
    pg.wait_for_selector(".fl-card .fl-kind", timeout=20000)
    print(f"first card in {time.time() - t0:.1f} s")
    checks = 0

    def shot(name):
        n = seen.get(name, 0) + 1
        seen[name] = n
        p = out / f"{len(seen):02d}-{name}-{n}.png"
        pg.screenshot(path=str(p), full_page=True)
        return p

    for step in range(a.cards):
        card = pg.locator(".fl-card").first
        kind, typ = card.get_attribute("data-kind") or "", card.get_attribute("data-type") or ""
        label = f"{kind}-{typ}" if typ else kind
        handle = card.element_handle()
        shot(label or "card")
        t = time.time()
        if kind == "offer-testout":
            pg.keyboard.press("Enter")
        elif kind == "teach":
            if pg.locator(".fl-card .fl-pred").count():
                pg.locator(".fl-card textarea").fill("a guess")
                pg.keyboard.press("Enter")
                pg.wait_for_selector('[data-go="cont"]')
                shot("teach-after-predict")
            else:
                pg.wait_for_selector('[data-go="cont"]')
            pg.keyboard.press("Enter")
        elif kind == "check":
            checks += 1
            wrong = a.wrong_every and checks % a.wrong_every == 0
            if typ == "mcq":
                pg.wait_for_selector(".fl-card .fl-opt")
                pg.keyboard.press("4" if wrong else "1")
                pg.keyboard.press("Enter")
                pg.wait_for_selector(".fl-fb")
                shot("mcq-feedback")
                pg.keyboard.press("Enter")
            else:
                pg.wait_for_selector(".fl-card textarea")
                pg.locator(".fl-card textarea").fill("I don't know" if wrong else "It matches one character from the set.")
                pg.keyboard.press("Enter")
        elif kind in ("topic-start", "explain", "pretrain", "resume", "mock", "study-done", "break", "read"):   # Study mode cards
            pg.keyboard.press("Enter")
        elif kind == "writing":
            time.sleep(1)
            continue
        elif kind in ("cleared", "boss-failed"):
            pg.keyboard.press("Enter")
        else:
            time.sleep(2)
        try:
            pg.wait_for_function("(old) => { const c = document.querySelector('.fl-card'); return c && c !== old; }",
                                 arg=handle, timeout=15000)
        except Exception:
            pass
        print(f"{step + 1:2d}. {label:<22} next card after {time.time() - t:.2f} s")
    # let a background mark arrive, then capture the tray
    for _ in range(40):
        if pg.locator(".fl-mark.good, .fl-mark.bad").count():
            break
        time.sleep(1)
    shot("tray")
    pg.keyboard.press("/")
    time.sleep(0.8)
    shot("ask-open")
    pg.keyboard.press("Escape")
    pg.click('[data-act="settings"]')
    time.sleep(0.4)
    shot("settings")
    pg.keyboard.press("Escape")
    pg.goto(a.url + "/#/legacy/drill")
    time.sleep(1.5)
    shot("legacy-drill")
    # §8c: an old topic link lands in Flow's Read mode; O opens the Source drawer; Ctrl+K finds inside Flow
    pg.goto(a.url + "/#/flow")
    pg.wait_for_selector(".fl-card .fl-kind", timeout=20000)
    topic = pg.evaluate("() => (document.querySelector('.w-topic a') || {}).textContent || ''")
    href = pg.evaluate("() => (document.querySelector('.w-topic a') || {}).getAttribute && document.querySelector('.w-topic a').getAttribute('href')")
    if href:
        pg.goto(a.url + "/" + href)
        pg.wait_for_selector('.fl-card[data-kind="read"]', timeout=20000)
        pg.keyboard.press("Enter")
        time.sleep(1)
        shot("read")
    try:   # long expected answer: 4 lines, then "Show full answer" (the answer is forced wrong with a 750-character key)
        LONG = ("A proposition is a statement that can be evaluated to produce a truth value once its variables are fixed. " * 7).strip()
        def fake(route):
            r = route.fetch(); d = r.json()
            d["feedback"] = (d.get("feedback") or {}) | {"correct": False, "score": 0, "status": "done", "expected": LONG, "wait": False}
            route.fulfill(response=r, json=d)
        pg.goto(a.url + "/#/flow"); time.sleep(3)
        pg.route("**/api/flow/answer", fake)
        for _ in range(15):
            if pg.get_attribute(".fl-card", "data-kind") == "check" and pg.query_selector('[data-go="submit"]'):
                if pg.query_selector(".fl-card textarea"): pg.fill(".fl-card textarea", "not sure")
                elif pg.query_selector(".fl-opt"): pg.click(".fl-opt")
                pg.click('[data-go="submit"]'); time.sleep(2.5); break
            pg.keyboard.press("Enter"); time.sleep(2.5)
        shot("long-expected")
        if pg.query_selector("[data-expmore]"):
            pg.click("[data-expmore]"); time.sleep(0.3); shot("long-expected-open")
        pg.unroute_all(behavior="ignoreErrors")
    except Exception as e:
        print("long-expected shot skipped:", e)
    pg.keyboard.press("Control+k")
    time.sleep(0.3)
    pg.keyboard.type(topic.split()[0] if topic else "the")
    time.sleep(1.2)
    shot("find")
    pg.keyboard.press("Escape")
    b.close()

print(f"\n{sum(seen.values())} screenshots in {out}")
print("console errors:", errors or "none")
