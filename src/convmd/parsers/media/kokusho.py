"""Kokusho (国書データベース) classical book metadata + IIIF image extraction."""

from __future__ import annotations

import logging
from functools import partial
from pathlib import Path

from convmd.constants import DEFAULT_TIMEOUT
from convmd.core.http import get_response
from convmd.core.iiif import process_iiif_manifest
from convmd.core.utils import generate_frontmatter
from convmd.parsers.media._iiif_common import (
    CLASSICAL_OCR_PROMPT,
    fetch_iiif_images,
    source_with_pages,
    write_item_markdown,
)

logger = logging.getLogger(__name__)



def convert_kokusho(
    url: str,
    output_dir: Path,
    *,
    bilingual: bool = False,
    ocr: bool = False,
    workers: int = 4,
    ocr_engine: str = "ndlocr-lite",
    ocr_model: str | None = None,
    pages: str | None = None,
    ocr_compare: str | None = None,
) -> Path | None:
    """Fetch a Kokusho biblio entry plus IIIF images (and optional OCR/translation)."""
    parts = [p for p in url.strip("/").split("/") if p]
    if "biblio" not in parts:
        logger.error(f"Invalid kokusho URL format: {url}")
        return None

    try:
        biblio_idx = parts.index("biblio")
        biblio_id = parts[biblio_idx + 1]
    except (ValueError, IndexError):
        logger.error(f"Could not extract biblio ID from: {url}")
        return None

    logger.info(f"Processing Kokusho Biblio ID: {biblio_id}")
    detail_api = f"https://kokusho.nijl.ac.jp/api/biblioDetail/{biblio_id}"
    manifest_api = f"https://kokusho.nijl.ac.jp/biblio/{biblio_id}/manifest"

    try:
        res = get_response(detail_api, timeout=DEFAULT_TIMEOUT)
        res.raise_for_status()
        detail_data = res.json()
    except Exception as e:
        logger.error(f"Failed to fetch detail data: {e}")
        return None

    title = detail_data.get("hshomeipdf", "") or detail_data.get(
        "hshomei", f"国書データベース_{biblio_id}"
    )
    author = " ".join(detail_data.get("author", [])) or "不明"
    published = " ".join(detail_data.get("bpublish", []))
    satsu = detail_data.get("satsu", "")
    collection = detail_data.get("collection", "")

    source = source_with_pages(url, pages)
    item_dir, images_markdown, extra = fetch_iiif_images(
        partial(process_iiif_manifest, manifest_api),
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

    frontmatter = generate_frontmatter(
        title,
        source,
        tags=["kokusho", "iiif", "web_clip"],
        author=author,
        extra={"biblio_id": biblio_id, **extra},
    )

    body = [
        f"# {title}\n\n",
        "## 書誌情報\n",
        f"- **著者**: {author}\n",
        f"- **出版/成立**: {published}\n",
        f"- **数量**: {satsu}\n",
        f"- **所蔵**: {collection}\n",
        f"- **URL**: {url}\n\n",
    ]

    if detail_data.get("chuki"):
        body.append("## 注記\n")
        for chuki in detail_data.get("chuki", []):
            body.append(f"- {chuki}\n")
        body.append("\n")

    if images_markdown:
        body.append("## 画像\n")
        body.append(images_markdown)

    md_content = frontmatter + "".join(body)

    return write_item_markdown(output_dir, item_dir, source, md_content)
