"""Aggregate converted Markdown files into a single structured JSON array."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from convmd.core.frontmatter import parse_frontmatter

logger = logging.getLogger(__name__)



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
            fm, body = parse_frontmatter(text)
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
