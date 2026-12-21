"""Finds buttons and links in the Study Hub that do nothing, without clicking anything (no jobs are started).

Run (hub must be running; uses the installed Microsoft Edge, nothing to download):
    uvx --with playwright python tools/hub/smoke_buttons.py [--base http://127.0.0.1:8765]

For every page it loads, each <button> must have a click listener on itself or on an ancestor inside the page
(delegation), be a form's submit button, or be a <summary>/label control; each <a> must have a real href or a
listener. Links to hub routes that don't exist are reported too. Exit code 1 if anything is dead."""
import argparse
import json
import sys
import urllib.parse
import urllib.request

from playwright.sync_api import sync_playwright

ap = argparse.ArgumentParser()
ap.add_argument("--base", default="http://127.0.0.1:8765")
args = ap.parse_args()
B = args.base


def get(path):
    with urllib.request.urlopen(B + path, timeout=20) as r:
        return json.load(r)


def q(v):
    return urllib.parse.quote(v, safe="")


# a sample of every kind of page, using whatever exists in this vault
pages = ["home", "topics", "slides", "mistakes", "drill", "path", "progress", "papers", "code", "tutor", "cards", "activity",
         "skills", "roadmap", "usage", "board", "session", "library", "cram", "schedule", "teachback", "careers", "careers?tab=tests", "read?path=Modules%2FMathematics%20A%2FSources%2FNotes%2F01-booleans.pdf", "code?tab=leetcode", "code?tab=codeforces", "code?tab=exercism", "code?tab=aoc", "code?tab=bandit", "code?tab=kaggle", "code?tab=tracker",
         "code?tab=github", "practice",
         "flow", "flow?module=Mathematics%20A&topic=Propositions&view=read", "flow?module=Mathematics%20A&view=source&file=Modules%2FMathematics%20A%2FSources%2FNotes%2F01-booleans.pdf&page=2"]
try:
    pages += [f"topic?path={q(c['path'])}" for c in get("/api/concepts")[:1]]
    pages += [f"project?dir={q(p['dir'])}" for p in get("/api/projects")[:2]]
    rm = get("/api/roadmap")
    pages += [f"project?dir={q('Coding/' + w)}" for w in get("/api/coding?sync=0")["workspaces"][:1]]
    pages += [f"rmtask?i={t['i']}" for t in rm["tasks"][:1] + [t for t in rm["tasks"] if t.get("guide")][:1]]
except Exception as e:  # noqa: BLE001
    print("couldn't list projects/roadmap:", e)

JS = """() => {
  const out = [];
  const label = (el) => (el.innerText || el.getAttribute('aria-label') || el.title || el.outerHTML.slice(0, 80)).trim().slice(0, 60);
  document.querySelectorAll('#view button, #view a, #view [role=button]').forEach((el, n) => {
    if (el.offsetParent === null) return;   // hidden
    el.dataset.smoke = n;
    out.push({ n, tag: el.tagName, text: label(el), href: el.getAttribute('href'), type: el.type || '',
               inForm: !!el.closest('form'), disabled: !!el.disabled });
  });
  return out;
}"""

dead = []
with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", headless=True)
    pg = browser.new_page(viewport={"width": 1400, "height": 1000})
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    cdp = pg.context.new_cdp_session(pg)
    pg.goto(B + "/")
    for path in pages:
        errors.clear()
        pg.goto(f"{B}/#/{path}")
        pg.wait_for_timeout(2500)
        known = set(pg.evaluate("() => Object.keys(routes)")) | {"flow"}   # the router mounts Flow itself (not in routes)
        crash = pg.evaluate("() => { const b = document.querySelector('#view b'); return b && b.textContent === 'Something went wrong.' ? (document.querySelector('#view pre') || {}).textContent || '?' : '' }")
        if crash:   # the page's own error card (route() catches the exception, so it never reaches pageerror)
            dead.append((path, "", f"page crashed: {crash[:160]}"))
        for el in pg.evaluate(JS):
            if el["disabled"]:
                continue
            h = el["href"]
            if el["tag"] == "A" and h and h not in ("#", "") and not h.startswith("javascript"):
                if h.startswith("#/") and h[2:].split("?")[0].removeprefix("legacy/") not in known:
                    dead.append((path, el["text"], f"link to unknown page {h}"))
                continue
            if el["type"] == "submit" and el["inForm"]:
                continue
            # click listeners on the element or any ancestor up to #view (delegated handlers)
            ok = pg.evaluate("""(n) => {
              let e = document.querySelector('[data-smoke="' + n + '"]');
              for (; e && e.id !== 'view'; e = e.parentElement) if (e.onclick || e.onchange) return true;
              return false; }""", el["n"])
            if not ok:
                r = cdp.send("Runtime.evaluate", {"expression": f'document.querySelector(\'[data-smoke="{el["n"]}"]\')'})
                cur = r["result"].get("objectId")
                for _ in range(30):
                    if not cur:
                        break
                    ls = cdp.send("DOMDebugger.getEventListeners", {"objectId": cur})["listeners"]
                    if any(x["type"] in ("click", "mousedown", "pointerdown", "change") for x in ls):
                        ok = True
                        break
                    par = cdp.send("Runtime.callFunctionOn", {"objectId": cur, "functionDeclaration":
                                   "function(){ const p = this.parentElement; return p && p.id !== 'view' ? p : null }"})
                    cur = par["result"].get("objectId")
            if not ok:
                dead.append((path, el["text"], f"{el['tag'].lower()} with no click handler"))
        for e in errors:
            dead.append((path, "", f"JS error: {e[:160]}"))
    browser.close()

for path, text, why in dead:
    print(f"#/{path:40} {text!r:45} {why}")
print(f"{len(dead)} problem(s) on {len(pages)} pages")
sys.exit(1 if dead else 0)
