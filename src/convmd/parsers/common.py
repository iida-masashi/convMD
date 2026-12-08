"""Small helpers shared by the API-based parsers (Bluesky, Mastodon, arXiv, e-Gov, Kokkai...)."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Mapping, Sequence

from convmd.core.utils import generate_frontmatter, sanitize_filename, unique_output_path

logger = logging.getLogger(__name__)


def save_markdown(
    title: str,
    url: str,
    tags: Sequence[str],
    body: str,
    output_dir: Path,
    *,
    extra: Mapping[str, Any] | None = None,
    author: str | None = None,
    published_at: str | None = None,
) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    fm = generate_frontmatter(title, url, tags=list(tags), extra=extra, author=author, published_at=published_at)
    path = unique_output_path(output_dir, sanitize_filename(title), url)
    path.write_text(fm + body.rstrip() + "\n", encoding="utf-8")
    logger.info(f"Saved {path}")
    return path


def html_to_markdown(html: str) -> str:
    """Post / toot bodies are small HTML fragments."""
    from markdownify import markdownify

    return re.sub(r"\n{3,}", "\n\n", markdownify(html or "")).strip()


def quote(text: str, depth: int = 0) -> str:
    """Indent a reply by ``depth`` levels using blockquote markers (renders as a thread in Obsidian)."""
    prefix = "> " * depth
    return "\n".join(prefix + line if line else prefix.rstrip() for line in text.splitlines())
