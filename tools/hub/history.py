"""Local version history of the vault so any Study Hub job can be undone.

A private git repository in the vault (never pushed anywhere) gets a checkpoint commit before and after each
job. Undo restores exactly the files that job changed, and skips any file edited since, so the student's own
later edits are never thrown away. Big binaries (slides/PDFs), caches and Obsidian's UI state are excluded.
"""
from __future__ import annotations

import subprocess
import threading
from pathlib import Path

_lock = threading.Lock()
IGNORE = """# Study Hub version history: notes, papers, practice and progress only
Modules/*/Sources/
.hub/
tools/.cache/
.obsidian/workspace*.json
.obsidian/cache
Whiteboards/.versions/
__pycache__/
.pytest_cache/
*.pyc
*.png
*.pdf
*.zip
"""


class History:
    def __init__(self, vault: Path):
        self.vault = vault
        self.ok = True
        try:
            if not (vault / ".git").exists():
                (vault / ".gitignore").write_text(IGNORE, encoding="utf-8")
                self._git("init", "-q")
                self._git("config", "user.name", "Study Hub")
                self._git("config", "user.email", "study-hub@localhost")
                self._git("config", "core.autocrlf", "false")
                self._git("config", "core.quotepath", "false")
                self.checkpoint("Start of version history")
        except Exception:
            self.ok = False

    def _git(self, *args: str, check: bool = True) -> str:
        r = subprocess.run(["git", "-C", str(self.vault), *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        if check and r.returncode != 0:
            raise RuntimeError(r.stderr.strip()[:300])
        return r.stdout

    def head(self) -> str | None:
        try:
            return self._git("rev-parse", "HEAD").strip()
        except RuntimeError:
            return None

    def checkpoint(self, message: str) -> str | None:
        """Commit whatever changed (by jobs, scripts or the student) and return the commit id."""
        if not self.ok:
            return None
        with _lock:
            try:
                self._git("add", "-A")
                if self._git("status", "--porcelain").strip():
                    self._git("commit", "-q", "--no-verify", "-m", message)
                return self.head()
            except RuntimeError:
                return self.head()

    def changed(self, before: str, after: str) -> list[str]:
        if not (before and after) or before == after:
            return []
        return [l for l in self._git("diff", "--name-only", before, after).splitlines() if l]

    def undo(self, before: str, after: str, label: str) -> dict:
        """Put back every file the job changed, unless it has been edited since the job finished."""
        with _lock:
            restored, skipped = [], []
            for path in self.changed(before, after):
                f = self.vault / path
                now = f.read_bytes() if f.exists() else None
                try:
                    at_end = subprocess.run(["git", "-C", str(self.vault), "show", f"{after}:{path}"], capture_output=True).stdout \
                        if self._exists(after, path) else None
                except Exception:
                    at_end = None
                if now != at_end:
                    skipped.append(path)          # edited after the job: keep the student's version
                    continue
                if self._exists(before, path):
                    f.parent.mkdir(parents=True, exist_ok=True)
                    f.write_bytes(subprocess.run(["git", "-C", str(self.vault), "show", f"{before}:{path}"], capture_output=True).stdout)
                elif f.exists():
                    f.unlink()                    # the job created it
                restored.append(path)
        self.checkpoint(f"Undo: {label}")
        return {"restored": restored, "skipped": skipped}

    def _exists(self, commit: str, path: str) -> bool:
        return subprocess.run(["git", "-C", str(self.vault), "cat-file", "-e", f"{commit}:{path}"],
                              capture_output=True).returncode == 0
