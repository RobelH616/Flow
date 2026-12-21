"""Prompt templates for lesson generation (flow/lesson_gen.py), as Markdown files: <id>/system.md + <id>/user.md,
with {{snippet:name}} includes (snippets/<name>.md), {{#if var}}...{{/if}} blocks (not nested) and {{var}} values,
applied in that order. A port of OpenMAIC's prompt loader (packages/@openmaic/generation/src/prompts/loader.ts, MIT,
https://github.com/THU-MAIC/OpenMAIC @ 36aa75ebbcfdaebda6627f2efe643299741493ea; THIRD_PARTY/OpenMAIC-LICENSE)."""
from __future__ import annotations

import json
import re
from pathlib import Path

DIR = Path(__file__).resolve().parent


def snippet(name: str) -> str:
    f = DIR / "snippets" / f"{name}.md"
    if not f.exists():
        raise FileNotFoundError(f"Snippet not found: {name}")   # fail loud rather than send {{snippet:x}} to the model
    return _strip(f.read_text(encoding="utf-8")).strip()


def _strip(s: str) -> str:   # the files' own header comments aren't part of the prompt
    return re.sub(r"<!--.*?-->\s*", "", s, flags=re.S)


def fill(template: str, variables: dict) -> str:
    s = re.sub(r"\{\{snippet:(\w[\w-]*)\}\}", lambda m: snippet(m.group(1)), _strip(template))
    s = re.sub(r"\{\{#if (\w+)\}\}(.*?)\{\{/if\}\}", lambda m: m.group(2) if variables.get(m.group(1)) else "", s, flags=re.S)

    def val(m):
        v = variables.get(m.group(1))
        if v is None:
            return m.group(0)
        return json.dumps(v, ensure_ascii=False, indent=1) if isinstance(v, (dict, list)) else str(v)
    return re.sub(r"\{\{(\w+)\}\}", val, s)


def build(prompt_id: str, variables: dict) -> tuple[str, str]:
    d = DIR / prompt_id
    return (fill((d / "system.md").read_text(encoding="utf-8"), variables).strip(),
            fill((d / "user.md").read_text(encoding="utf-8"), variables).strip())
