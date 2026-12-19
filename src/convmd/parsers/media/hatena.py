"""Hatena Blog / Hatena Bookmark fetcher (RSS-first, HTML fallback)."""

from __future__ import annotations

import logging
from pathlib import Path

from bs4 import BeautifulSoup
from markdownify import markdownify as md

from convmd.core.download import process_images
from convmd.core.http import get_html
from convmd.parsers.common import save_markdown

logger = logging.getLogger(__name__)


def convert_hatena(url: str, output_dir: Path) -> Path | None:
    html_text = get_html(url)
    if not html_text:
        return None

    soup = BeautifulSoup(html_text, "html.parser")
    title_tag = soup.find("title")
    title = title_tag.get_text(strip=True) if title_tag else url

    entry = soup.select_one("div.entry-content, div.entry-body, article")
    if not entry:
        logger.warning(f"Could not find Hatena entry body at {url}")
        return None

    md_body = md(str(entry), heading_style="ATX")
    md_body = process_images(md_body, url, output_dir)
    return save_markdown(title, url, ["hatena", "blog"], md_body, output_dir)
