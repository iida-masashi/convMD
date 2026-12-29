"""National Archives of Japan (国立公文書館) IIIF extraction."""

from __future__ import annotations

import logging
from functools import partial
from pathlib import Path

from convmd.core.iiif import process_iiif_manifest
from convmd.core.utils import generate_frontmatter
from convmd.parsers.media._iiif_common import (
    CLASSICAL_OCR_PROMPT,
    fetch_iiif_images,
    source_with_pages,
    write_item_markdown,
)

logger = logging.getLogger(__name__)


def convert_naj(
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
    parts = [p for p in url.strip("/").split("/") if p]
    item_id = None
    if "img" in parts:
        try:
            idx = parts.index("img")
            item_id = parts[idx + 1].split("#")[0]
        except (ValueError, IndexError):
            pass
    elif "iiif" in parts:
        try:
            idx = parts.index("iiif")
            item_id = parts[idx + 1]
        except (ValueError, IndexError):
            pass

    if not item_id:
        logger.error(f"Could not extract item ID from: {url}")
        return None

    logger.info(f"Processing NAJ Item ID: {item_id}")
    manifest_api = f"https://www.digital.archives.go.jp/api/iiif/{item_id}/manifest.json"

    title = f"NAJ_{item_id}"
    source = source_with_pages(url, pages)
    item_dir, images_markdown, extra = fetch_iiif_images(
        partial(process_iiif_manifest, manifest_url=manifest_api),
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
        logger.warning(f"Failed to process IIIF images for {url}")
        return None

    frontmatter = generate_frontmatter(
        title=title,
        url=source,
        tags=["naj", "iiif", "web_clip"],
        extra=extra,
    )

    markdown = f"{frontmatter}\n\n# {title}\n\n{images_markdown}"

    return write_item_markdown(output_dir, item_dir, source, markdown)
