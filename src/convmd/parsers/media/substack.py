"""Substack newsletter fetcher (Trafilatura + bs4 fallback)."""

from __future__ import annotations

import logging
from pathlib import Path

from convmd.core.download import process_images
from convmd.core.http import get_html
from convmd.core.utils import generate_frontmatter, sanitize_filename, unique_output_path
from convmd.parsers.general import extract_article

logger = logging.getLogger(__name__)


def convert_substack(url: str, output_dir: Path) -> Path | None:
    html = get_html(url)
    if not html:
        return None

    md_body, title = extract_article(html, url)
    md_body = process_images(md_body, url, output_dir)
    frontmatter = generate_frontmatter(title, url, tags=["substack", "newsletter"])

    path = unique_output_path(output_dir, sanitize_filename(title), url)
    path.write_text(frontmatter + md_body, encoding="utf-8")
    logger.info(f"Saved Substack article to {path}")
    return path
