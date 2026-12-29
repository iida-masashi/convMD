"""Single reader for the YAML frontmatter that ``core.utils.generate_frontmatter`` writes."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml

_FRONTMATTER_RE = re.compile(r"^---\r?\n(.*?)\r?\n---\r?\n+", re.DOTALL)
_FIELD_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$", re.MULTILINE)


def frontmatter_end(text: str) -> int:
    """Index just past the closing ``---`` of a leading frontmatter block, or 0 if none.

    Looser than ``parse_frontmatter`` (no YAML parsing), for callers that slice the text.
    """
    if not text.startswith("---"):
        return 0
    end = text.find("\n---", 3)
    return end + 4 if end != -1 else 0


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Split ``text`` into ``(frontmatter dict, body)``.

    Uses YAML first (handles the block-style ``tags:`` lists that
    ``generate_frontmatter`` emits); on invalid or non-mapping YAML falls back to a
    line-based reader. Text without a frontmatter block returns ``({}, text)``.
    """
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return {}, text
    raw_block = m.group(1)
    body = text[m.end() :]
    try:
        loaded = yaml.safe_load(raw_block)
        if isinstance(loaded, dict):
            return loaded, body
    except yaml.YAMLError:
        pass

    fm: dict[str, Any] = {}
    for key, raw in _FIELD_RE.findall(raw_block):
        val: Any = raw.strip()
        if val.startswith('"') and val.endswith('"'):
            try:
                val = json.loads(val)
            except json.JSONDecodeError:
                val = val[1:-1]
        elif val.startswith("[") and val.endswith("]"):
            inner = val[1:-1].strip()
            val = [item.strip() for item in inner.split(",") if item.strip()] if inner else []
        fm[key] = val
    return fm, body


def read_frontmatter_scalar(path: Path, key: str, *, head_chars: int = 4000) -> str | None:
    """Return a single-line ``key:`` value from the file's frontmatter, or None.

    Reads only the first ``head_chars`` characters, so it stays cheap and tolerates
    files whose frontmatter is truncated or not valid YAML.
    """
    try:
        head = path.read_text(encoding="utf-8", errors="ignore")[:head_chars]
    except OSError:
        return None
    if not head.startswith("---"):
        return None
    end = head.find("\n---", 3)
    block = head[: end if end != -1 else len(head)]
    m = re.search(rf'^{re.escape(key)}:\s*"?(.*?)"?\s*$', block, re.MULTILINE)
    return m.group(1) if m else None
