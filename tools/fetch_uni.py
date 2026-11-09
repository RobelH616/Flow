# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright>=1.45"]
# ///
"""Download login-only course files (Blackboard + SharePoint) into the vault (and to NotebookLM only if .hub/notebooklm-on exists).

Opens a browser window. YOU sign in to Bristol there (the script never sees or types your password);
once both Blackboard and SharePoint files are reachable it downloads everything in tools/uni_urls.json.

    uv run tools/fetch_uni.py
"""
import json
import re
import subprocess
import time
from pathlib import Path
from urllib.parse import unquote

from playwright.sync_api import sync_playwright

VAULT = Path(__file__).resolve().parents[1]
PROFILE = Path.home() / ".uni-browser-profile"
URLS = json.loads((VAULT / "tools" / "uni_urls.json").read_text(encoding="utf-8"))
NLM = str(Path.home() / ".local" / "bin" / "notebooklm")
CHECKS = {
    "Blackboard": "https://www.ole.bris.ac.uk/bbcswebdav/courses/COMS10016_2026_TB-1/content/imperative/COMS10016_01.pdf",
    "SharePoint": URLS["Mathematics A"][0],
}


def subfolder(module: str, url: str) -> str:
    if module == "Mathematics A":
        return "Worksheets" if "/Worksheets/" in url else "Notes"
    if "/functional/coursework/" in url:
        return "Functional/Coursework"
    if "/functional/" in url:
        return "Functional/Code"
    return "Imperative/Code" if url.endswith(".c") else "Imperative"


def reachable(ctx, url: str) -> bool:
    try:
        r = ctx.request.get(url, max_redirects=5, timeout=20000)
        return r.ok and "html" not in r.headers.get("content-type", "")
    except Exception:
        return False


def main():
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=False)
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(str(PROFILE), headless=False, accept_downloads=True)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto("https://www.ole.bris.ac.uk/")
        sp = ctx.new_page()
        sp.goto(CHECKS["SharePoint"])
        print("👉 Sign in to Bristol in BOTH tabs of the window that just opened (Blackboard and SharePoint).")
        print("   When Microsoft asks 'Stay signed in?', tick 'Don't show this again' and press YES:")
        print("   that keeps the sign-in working for longer, so the hub can keep downloading new lectures.")
        print("   This window waits up to 30 minutes.")
        deadline = time.time() + 1800
        ok = {}
        while time.time() < deadline:
            ok = {k: reachable(ctx, u) for k, u in CHECKS.items()}
            if all(ok.values()):
                break
            print("   waiting for sign-in…", {k: "✓" if v else "…" for k, v in ok.items()}, flush=True)
            time.sleep(8)
        if not any(ok.values()):
            print("Timed out waiting for sign-in. Run again when ready.")
            return
        if not all(ok.values()):
            missing = [k for k, v in ok.items() if not v]
            print(f"Not signed in to {', '.join(missing)}: downloading the rest now. Run again later for those.")
            skip = {"Blackboard": "Imperative and Functional Programming", "SharePoint": "Mathematics A"}
            for k in missing:
                URLS.pop(skip[k], None)

        print("✓ Signed in. Downloading…")
        for module, urls in URLS.items():
            got = 0
            c_files = []
            for url in urls:
                name = unquote(url.split("?")[0].rsplit("/", 1)[-1])
                dest = VAULT / "Modules" / module / "Sources" / subfolder(module, url) / name
                if dest.exists():
                    got += 1
                    continue
                try:
                    r = ctx.request.get(url, timeout=60000)
                except Exception:
                    continue
                if not r.ok or "html" in r.headers.get("content-type", ""):
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(r.body())
                got += 1
                if dest.suffix in (".c", ".hs"):
                    c_files.append(dest)
            print(f"  {module}: {got}/{len(urls)} files")
            # NotebookLM won't take .c/.hs files: bundle code examples into one markdown source per folder
            for folder in {f.parent for f in (VAULT / "Modules" / module / "Sources").rglob("*") if f.suffix in (".c", ".hs")}:
                files = sorted(f for f in folder.iterdir() if f.suffix in (".c", ".hs"))
                lang = "c" if files[0].suffix == ".c" else "haskell"
                md = [f"# {module}: lecture code examples ({folder.name})\n"]
                md += [f"\n## {f.name}\n\n```{lang}\n{f.read_text(encoding='utf-8', errors='replace')}\n```\n" for f in files]
                (folder.parent / f"{folder.parent.name} code examples.md").write_text("".join(md), encoding="utf-8")
        ctx.close()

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
