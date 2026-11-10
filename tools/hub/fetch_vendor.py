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


if __name__ == "__main__":
    n = fetch("--force" in sys.argv)
    print(f"{n} file(s) downloaded" if n else "already present", f"in {DEST}")
