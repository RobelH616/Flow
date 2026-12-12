# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright>=1.45"]
# ///
"""Download login-only course files (Blackboard + SharePoint) into the vault (and to NotebookLM only if .hub/notebooklm-on exists).

Opens a browser window. YOU sign in to Bristol there (the script never sees or types your password). It waits until
EVERY service it needs is confirmed signed in (a file we already have from it downloads), saves the session straight
away, then downloads everything in tools/uni_urls.json: each failure is retried and then listed with its reason.
Sign-in handling (one profile, silent renewal, honest checks) is in tools/uni_session.py.

    uv run tools/fetch_uni.py
    uv run tools/fetch_uni.py --check     # no window, no downloads: is the saved sign-in still good?
"""
import os
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import uni_session as us  # noqa: E402
from uni_session import PROFILE, subfolder  # noqa: E402,F401  (subfolder: the sync imports it from here too)

VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
URLS = {m: list(dict.fromkeys(v)) for m, v in json.loads((VAULT / "tools" / "uni_urls.json").read_text(encoding="utf-8")).items()}   # deduplicated
NLM = str(Path.home() / ".local" / "bin" / "notebooklm")
SIGN_IN_PAGES = {"Blackboard": "https://www.ole.bris.ac.uk/", "SharePoint": None}   # SharePoint: a file we have
WAIT_S = 1800


def needed() -> dict[str, list[str]]:
    """Per service: files we already have from it (the probe). Only services that some module downloads from."""
    probes = us.known_good(URLS, us.dest_for)
    used = {us.service_of(u) for lst in URLS.values() for u in lst} - {None}
    return {s: probes[s] for s in used}


def wait_for_sign_in(ctx, probes: dict[str, list[str]]) -> dict[str, tuple[bool, str]]:
    """Poll every needed service until each is ✓ (or WAIT_S passes). Returns {service: (ok, reason)}."""
    state: dict[str, tuple[bool, str]] = {s: (False, "not checked yet") for s in probes}
    deadline, last_line = time.time() + WAIT_S, ""
    while time.time() < deadline:
        for s in probes:
            if not state[s][0]:
                # the window's own tabs do the interactive sign-in; don't open extra headless pages while waiting
                state[s] = us.check(ctx, probes[s], s, try_renew=False)
                if not state[s][0] and probes[s]:
                    r = us.answer(ctx, probes[s][0])
                    state[s] = (False, r["reason"])
        line = "   waiting for sign-in… " + "  ".join(f"{s} {'✓' if ok else '…'}" for s, (ok, _) in state.items())
        if all(ok for ok, _ in state.values()):
            print(line, flush=True)
            break
        if line != last_line:
            print(line, flush=True)
            last_line = line
        time.sleep(6)
    return state


def check_only():
    from playwright.sync_api import sync_playwright
    probes = needed()
    with sync_playwright() as p:
        ctx = us.open_context(p, headless=True)
        for s, lst in probes.items():
            ok, why = us.check(ctx, lst, s)
            print(f"  {s}: {'✓' if ok else '✗'} {why}")
        us.save(ctx)
        ctx.close()


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if "--check" in sys.argv:
        return check_only()
    subprocess.run([sys.executable, "-m", "playwright", "install", "chromium", "chromium-headless-shell"], check=False)
    from playwright.sync_api import sync_playwright
    probes = needed()
    failures: list[tuple[str, str, str]] = []
    skipped: list[tuple[str, str, str]] = []
    with sync_playwright() as p:
        ctx = us.open_context(p, headless=False, accept_downloads=True)
        first = ctx.pages[0] if ctx.pages else ctx.new_page()
        tabs = []
        for k, s in enumerate(probes):
            url = SIGN_IN_PAGES.get(s) or (probes[s][0] if probes[s] else None)
            if not url:
                continue
            pg = first if k == 0 else ctx.new_page()
            try:
                pg.goto(url)
            except Exception:   # noqa: BLE001  (a PDF opens as a download/viewer: the sign-in still happens)
                pass
            tabs.append(s)
        print(f"👉 Sign in to Bristol in the window that just opened ({' and '.join(tabs)} tab{'s' if len(tabs) > 1 else ''}).")
        print("   When Microsoft asks 'Stay signed in?', tick 'Don't show this again' and press YES:")
        print("   that lets the hub renew the sign-in by itself for about 90 days.")
        print(f"   Waiting until every service shows ✓ (up to {WAIT_S // 60} minutes).")
        state = wait_for_sign_in(ctx, probes)
        n = us.save(ctx)   # straight after sign-in, before anything else can close the browser
        bad = {s: why for s, (ok, why) in state.items() if not ok}
        if bad:
            print("✗ Not signed in to: " + "; ".join(f"{s} ({why})" for s, why in bad.items()))
            skip = {v: k for k, v in us.MODULE_SERVICE.items()}
            for s in bad:
                if skip.get(s):
                    URLS.pop(skip[s], None)
            if not URLS:
                print("Nothing can be downloaded. Run 'Download Uni Files.bat' again when you're ready to sign in.")
                ctx.close()
                return
            print(f"Downloading what is signed in ({', '.join(URLS)}); run again later for the rest.")
        else:
            print(f"✓ Signed in to {' and '.join(state)} (session saved, {n} cookies). Downloading…")

        for module, urls in URLS.items():
            got = files = 0
            c_files = []
            for url in urls:
                dest = us.dest_for(module, url)
                why = us.skip_reason(module, url, urls)
                if why:
                    skipped.append((module, url, why))
                    continue
                files += 1
                if dest.exists():
                    got += 1
                    continue
                r = us.get(ctx, url, tries=3)
                if not r["ok"]:
                    why = r["reason"]
                    if r.get("status") in (401, 403) and state.get(us.service_of(url) or "", (False,))[0]:
                        why = f"{r['status']}: not released to students yet (you ARE signed in to {us.service_of(url)})"
                    failures.append((module, url, why))
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(r["body"])
                got += 1
                if dest.suffix in (".c", ".hs"):
                    c_files.append(dest)
            print(f"  {module}: {got}/{files} files")
            # NotebookLM won't take .c/.hs files: bundle code examples into one markdown source per folder
            for folder in {f.parent for f in (VAULT / "Modules" / module / "Sources").rglob("*") if f.suffix in (".c", ".hs")}:
                fs = sorted(f for f in folder.iterdir() if f.suffix in (".c", ".hs"))
                lang = "c" if fs[0].suffix == ".c" else "haskell"
                md = [f"# {module}: lecture code examples ({folder.name})\n"]
                md += [f"\n## {f.name}\n\n```{lang}\n{f.read_text(encoding='utf-8', errors='replace')}\n```\n" for f in fs]
                (folder.parent / f"{folder.parent.name} code examples.md").write_text("".join(md), encoding="utf-8")
        us.save(ctx)
        ctx.close()

    if failures:
        print(f"\nStill missing after 3 tries ({len(failures)}):")
        for module, url, why in failures:
            print(f"  - {module}: {unquote(url.rsplit('/', 1)[-1])}  →  {why}")
            print(f"      {url}")
        print("  (Blackboard answers 401 for files linked from the unit site but not released to students yet;"
              " they download by themselves once released.)")
    if skipped:
        print(f"\nSkipped, not files to download ({len(skipped)}):")
        by: dict[str, list[str]] = {}
        for module, u, why in skipped:
            by.setdefault(f"{module}: {why}", []).append(unquote(u.rstrip("/").rsplit("/", 2)[-2]) + "/" + unquote(u.rsplit("/", 1)[-1]))
        for k, v in by.items():
            print(f"  - {k}: {', '.join(sorted(v))}")

    # NotebookLM is off unless .hub/notebooklm-on exists (the same switch the sync uses): the local page index
    # is what fact checks and notes read, and the sync that runs after this adds the new files to it.
    if not (VAULT / ".hub" / "notebooklm-on").exists():
        print("Done. The new files are indexed for the hub by the sync that runs next.")
        return
    print("Adding to NotebookLM…")
    for module in URLS:
        ov = (VAULT / "Modules" / module / "_Overview.md").read_text(encoding="utf-8")
        nb = re.search(r"^notebooklm:\s*(\S+)", ov, re.M).group(1)
        listing = subprocess.run([NLM, "source", "list", "-n", nb, "--json"], capture_output=True, text=True,
                                 encoding="utf-8", errors="replace").stdout
        added = 0
        for f in sorted((VAULT / "Modules" / module / "Sources").rglob("*")):
            if f.suffix not in (".pdf", ".md") or f'"{f.stem}' in listing or f'"{f.name}' in listing:
                continue
            if subprocess.run([NLM, "source", "add", str(f), "-n", nb], capture_output=True).returncode == 0:
                added += 1
        print(f"  {module}: {added} new NotebookLM sources")
    print("Done. Tell Claude: 'uni files downloaded'.")


if __name__ == "__main__":
    main()
