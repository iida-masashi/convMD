"""Any IIIF Presentation manifest (v2 or v3) given directly by its URL."""

from __future__ import annotations

import logging
from functools import partial
from pathlib import Path
from typing import Any

from convmd.constants import DEFAULT_TIMEOUT
from convmd.core.http import get_response
from convmd.core.iiif import iiif_text, process_iiif_manifest
from convmd.core.utils import generate_frontmatter
from convmd.parsers.media._iiif_common import (
    CLASSICAL_OCR_PROMPT,
    fetch_iiif_images,
    source_with_pages,
    write_item_markdown,
)

logger = logging.getLogger(__name__)


def convert_iiif(
    url: str,
    output_dir: Path,
    *,
    ocr: bool = False,
    bilingual: bool = False,
    workers: int = 4,
    ocr_engine: str = "ndlocr-lite",
    ocr_model: str | None = None,
    pages: str | None = None,
    ocr_compare: str | None = None,
) -> Path | None:
    try:
        response = get_response(url, timeout=DEFAULT_TIMEOUT)
        response.raise_for_status()
        manifest: Any = response.json()
    except Exception as e:
        logger.error(f"Failed to fetch IIIF manifest: {e}")
        return None
    if not isinstance(manifest, dict) or not ("sequences" in manifest or "items" in manifest):
        logger.error(f"Not an IIIF Presentation manifest: {url}")
        return None

    title = iiif_text(manifest.get("label")) or "IIIF"
    source = source_with_pages(url, pages)
    item_dir, images_markdown, extra = fetch_iiif_images(
        partial(process_iiif_manifest, url),
        source,
        output_dir,
        title,
        ocr_prompt=CLASSICAL_OCR_PROMPT,
        ocr=ocr,
        bilingual=bilingual,
        workers=workers,
        ocr_engine=ocr_engine,
        ocr_model=ocr_model,
        pages=pages,
        ocr_compare=ocr_compare,
    )
    if not images_markdown:
        logger.error(f"No images could be read from {url}")
        return None
    frontmatter = generate_frontmatter(title, source, ["iiif", "web_clip"], extra=extra)
    content = f"{frontmatter}# {title}\n\n## 画像\n{images_markdown}"
    return write_item_markdown(output_dir, item_dir, source, content)
