"""Aggregate converted Markdown files into a single structured JSON array."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger(__name__)


_FRONTMATTER_RE = re.compile(r"^---\r?\n(.*?)\r?\n---\r?\n+", re.DOTALL)
_FIELD_RE = re.compile(r'^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$', re.MULTILINE)


def _parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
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


class JsonExporter:
    name = "json"
    extension = "json"

    def export(self, md_paths: list[Path], output_dir: Path) -> Path | None:
        records: list[dict[str, Any]] = []
        for path in md_paths:
            try:
                text = path.read_text(encoding="utf-8")
            except OSError as e:
                logger.warning(f"Skipping {path}: {e}")
                continue
            fm, body = _parse_frontmatter(text)
            raw_tags = fm.get("tags")
            tags = [str(t) for t in raw_tags] if isinstance(raw_tags, list) else []
            date_val = fm.get("date") or fm.get("published_at") or fm.get("created_at")
            records.append(
                {
                    "file": str(path),
                    "title": fm.get("title", path.stem),
                    "source": fm.get("source"),
                    "date": str(date_val) if date_val is not None else None,
                    "tags": tags,
                    "body": body,
                }
            )

        out_path = output_dir / "export.json"
        out_path.write_text(
            json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        logger.info(f"Wrote JSON export with {len(records)} records to {out_path}")
        return out_path
