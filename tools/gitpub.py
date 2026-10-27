"""Put a project (Projects/<slug>/ or Coding/<site>/<slug>/) on GitHub: its own git repo, commits, push.

Each published project gets its own repository in its folder. The vault's own (private, never pushed) history then
ignores that folder, so the two repos don't nest. notes.md (mentor chats) and data/ stay out of the project's repo.
Sign-in is Git Credential Manager's (it comes with Git for Windows and opens a browser the first time you push):
the hub never sees a password or token. Creating the empty repository happens on github.com, in your browser.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from urllib.parse import quote

IGNORE = "notes.md\n.runs.log\ndata/\n__pycache__/\n.pytest_cache/\n*.pyc\n.starter.*\n"


def git(d: Path, *args: str, timeout: int = 60) -> subprocess.CompletedProcess:
    env = os.environ | {"GIT_TERMINAL_PROMPT": "0"}   # never hang waiting for a typed password
    return subprocess.run(["git", *args], cwd=d, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, env=env)


def status(d: Path) -> dict:
    if not (d / ".git").exists():
        return {"repo": False}
    remote = git(d, "remote", "get-url", "origin").stdout.strip()
    changes = [{"status": line[:2].strip(), "path": line[3:]} for line in git(d, "status", "--porcelain").stdout.splitlines()]
    log = git(d, "log", "-5", "--format=%h%x09%cr%x09%s").stdout.splitlines()
    ahead = git(d, "rev-list", "--count", "@{u}..HEAD").stdout.strip() if remote else ""
    m = re.match(r"https://github\.com/([^/]+)/([^/.]+)", remote)
    return {"repo": True, "remote": remote, "web": f"https://github.com/{m[1]}/{m[2]}" if m else "",
            "changes": changes, "log": [dict(zip(("hash", "when", "msg"), x.split("\t"))) for x in log],
            "ahead": int(ahead) if ahead.isdigit() else (None if not remote else len(log)), "pushed": bool(ahead.isdigit())}


def init(vault: Path, d: Path) -> dict:
    """Make the folder its own repo with a first commit, and stop the vault's history tracking it."""
    rel = d.relative_to(vault).as_posix()
    gi = vault / ".gitignore"
    text = gi.read_text(encoding="utf-8") if gi.exists() else ""
    if f"/{rel}/" not in text.splitlines():
        gi.write_text(text.rstrip("\n") + f"\n# published to GitHub as its own repo (tools/gitpub.py)\n/{rel}/\n", encoding="utf-8")
    git(vault, "rm", "-r", "--cached", "--quiet", "--ignore-unmatch", rel)
    if not (d / ".git").exists():
        git(d, "init", "-b", "main")
        own = d / ".gitignore"
        if not own.exists():
            own.write_text(IGNORE, encoding="utf-8")
        git(d, "add", "-A")
        r = git(d, "commit", "-m", "First commit")
        if r.returncode:
            raise RuntimeError(r.stderr.strip() or r.stdout.strip())
    return status(d)


def commit(d: Path, message: str) -> dict:
    message = message.strip() or "Update"
    git(d, "add", "-A")
    r = git(d, "commit", "-m", message)
    if r.returncode and "nothing to commit" not in r.stdout:
        raise RuntimeError(r.stderr.strip() or r.stdout.strip())
    return status(d)


def connect(d: Path, user: str, repo: str) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9-]{1,39}", user) or not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", repo):
        raise ValueError("Check the GitHub username and repository name.")
    url = f"https://github.com/{user}/{repo}.git"
    if git(d, "remote", "get-url", "origin").returncode == 0:
        git(d, "remote", "set-url", "origin", url)
    else:
        git(d, "remote", "add", "origin", url)
    return status(d)


def push(d: Path) -> dict:
    r = git(d, "push", "-u", "origin", "main", timeout=180)
    if r.returncode:
        err = (r.stderr or r.stdout).strip()
        if "Repository not found" in err or "does not exist" in err:
            err = "GitHub says that repository doesn't exist yet: create it first (the button opens the page), then push."
        elif "Authentication failed" in err or "could not read Username" in err:
            err = "GitHub sign-in didn't complete. Push again and sign in in the window that opens."
        raise RuntimeError(err[-600:])
    return status(d)


def new_repo_url(name: str, description: str = "") -> str:
    return f"https://github.com/new?name={quote(name)}&description={quote(description[:200])}&visibility=public"


def diff(d: Path, limit: int = 6000) -> str:
    """Uncommitted changes, for 'review my changes before I commit'."""
    if not (d / ".git").exists():
        return ""
    return (git(d, "diff", "HEAD").stdout + "\n".join(f"(new file) {x}" for x in
            git(d, "ls-files", "--others", "--exclude-standard").stdout.splitlines()))[:limit]
