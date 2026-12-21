"""Download the on-device vision library Study Mode's camera check uses, into tools/hub/static/vendor/mediapipe/.

    python tools/hub/fetch_vendor.py

MediaPipe Tasks Vision (Google, Apache-2.0), pinned. It is saved here so that nothing is fetched while studying and
the camera check works offline; the page loads it only when a Study Mode session with the camera starts. The files
are not kept in the vault's git history (see .gitignore): re-run this script to get them back.
"""
from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

VERSION = "0.10.14"
NPM = f"https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@{VERSION}"
MODELS = "https://storage.googleapis.com/mediapipe-models"
FILES = {
    "vision_bundle.mjs": f"{NPM}/vision_bundle.mjs",
    "wasm/vision_wasm_internal.js": f"{NPM}/wasm/vision_wasm_internal.js",
    "wasm/vision_wasm_internal.wasm": f"{NPM}/wasm/vision_wasm_internal.wasm",
    "wasm/vision_wasm_nosimd_internal.js": f"{NPM}/wasm/vision_wasm_nosimd_internal.js",
    "wasm/vision_wasm_nosimd_internal.wasm": f"{NPM}/wasm/vision_wasm_nosimd_internal.wasm",
    "face_landmarker.task": f"{MODELS}/face_landmarker/face_landmarker/float16/1/face_landmarker.task",
    "efficientdet_lite0.tflite": f"{MODELS}/object_detector/efficientdet_lite0/float16/1/efficientdet_lite0.tflite",
}
DEST = Path(__file__).resolve().parent / "static" / "vendor" / "mediapipe"


def present() -> bool:
    return all((DEST / name).exists() and (DEST / name).stat().st_size > 1000 for name in FILES)


def fetch(force: bool = False) -> int:
    got = 0
    for name, url in FILES.items():
        f = DEST / name
        if f.exists() and f.stat().st_size > 1000 and not force:
            continue
        f.parent.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(url, headers={"User-Agent": "study-hub-setup"})
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read()
        tmp = f.with_suffix(f.suffix + ".part")
        tmp.write_bytes(data)
        tmp.replace(f)
        got += 1
        print(f"  {name}: {len(data) // 1024} KB")
    (DEST / "VERSION.txt").write_text(f"@mediapipe/tasks-vision {VERSION} (Apache-2.0)\nface_landmarker float16/1, efficientdet_lite0 float16/1\n", encoding="utf-8")
    return got


# ---------------------------------------------------------------- the page's own libraries, for offline use
# (python tools/hub/fetch_vendor.py --web). Served at /vendor/web/<file>: the local copy when it's there, else a
# redirect to the same pinned file on the CDN, so the page works before and after this has run.
WEB_DEST = Path(__file__).resolve().parent / "static" / "vendor" / "web"
WEB = {   # local name -> pinned CDN URL (licences: marked MIT, KaTeX MIT, Inter + JetBrains Mono OFL-1.1)
    "marked.min.js": "https://cdn.jsdelivr.net/npm/marked@12.0.2/marked.min.js",
    "katex/katex.min.js": "https://cdn.jsdelivr.net/npm/katex@0.16.9/dist/katex.min.js",
    "katex/katex.min.css": "https://cdn.jsdelivr.net/npm/katex@0.16.9/dist/katex.min.css",
    "katex/contrib/auto-render.min.js": "https://cdn.jsdelivr.net/npm/katex@0.16.9/dist/contrib/auto-render.min.js",
}
KATEX_FONTS = "https://cdn.jsdelivr.net/npm/katex@0.16.9/dist/fonts/"
GOOGLE_FONTS = ("https://fonts.googleapis.com/css2?family=Inter:wght@100..900"   # the variable font: every weight
                "&family=JetBrains+Mono:wght@400;500&display=swap")


def cdn_for(name: str) -> str | None:
    """Where a /vendor/web/ file comes from (also the fallback while it isn't downloaded)."""
    if name in WEB:
        return WEB[name]
    if name.startswith("katex/fonts/"):
        return KATEX_FONTS + name.split("/")[-1]
    if name == "fonts.css":
        return GOOGLE_FONTS
    return None


def _get(url: str, ua: str = "study-hub-setup") -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def _save(name: str, data: bytes):
    f = WEB_DEST / name
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(f.suffix + ".part")
    tmp.write_bytes(data)
    tmp.replace(f)
    print(f"  {name}: {len(data) // 1024} KB")


def fetch_web(force: bool = False, fonts_only: bool = False) -> int:
    import re
    got = 0
    for name, url in ({} if fonts_only else WEB).items():
        if force or not (WEB_DEST / name).exists():
            _save(name, _get(url))
            got += 1
    css = "" if fonts_only else (WEB_DEST / "katex" / "katex.min.css").read_text(encoding="utf-8")
    for font in sorted(set(re.findall(r"url\(fonts/([^)]+\.woff2)\)", css))):
        if force or not (WEB_DEST / "katex" / "fonts" / font).exists():
            _save(f"katex/fonts/{font}", _get(KATEX_FONTS + font))
            got += 1
    if force or fonts_only or not (WEB_DEST / "fonts.css").exists():   # Google's CSS, with each font file saved beside it
        browser = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
        text = _get(GOOGLE_FONTS, browser).decode("utf-8")
        for i, url in enumerate(dict.fromkeys(re.findall(r"url\((https://[^)]+\.woff2)\)", text))):
            local = f"fonts/f{i}.woff2"
            _save(local, _get(url))
            text = text.replace(url, f"/vendor/web/{local}")
            got += 1
        _save("fonts.css", text.encode("utf-8"))
        got += 1
    (WEB_DEST / "VERSION.txt").write_text("marked 12.0.2 (MIT), katex 0.16.9 (MIT), Inter + JetBrains Mono (OFL-1.1)\n",
                                          encoding="utf-8")
    return got


if __name__ == "__main__":
    if "--web" in sys.argv:
        n = fetch_web("--force" in sys.argv, fonts_only="--fonts" in sys.argv)
        print(f"{n} file(s) downloaded" if n else "already present", f"in {WEB_DEST}")
    else:
        n = fetch("--force" in sys.argv)
        print(f"{n} file(s) downloaded" if n else "already present", f"in {DEST}")
