"""National Diet Library (国立国会図書館) Digital Collection IIIF extraction."""

from __future__ import annotations

import logging
import re
from functools import partial
from pathlib import Path
from typing import Any

from convmd.constants import DEFAULT_TIMEOUT
from convmd.core.http import get_response
from convmd.core.iiif import process_iiif_manifest
from convmd.core.utils import generate_frontmatter
from convmd.parsers.media._iiif_common import (
    fetch_iiif_images,
    source_with_pages,
    write_item_markdown,
)

logger = logging.getLogger(__name__)

_OCR_PROMPT = (
    "これは日本の古典籍や近代書籍の画像です。"
    "画像に書かれているテキストを正確に文字起こし（翻刻）してください。"
    "【重要な指示】\n"
    "1. 挨拶や「翻刻しました」等の会話文は一切出力しないでください。\n"
    "2. レイアウトの解説や状態の注記は絶対に書かないでください。\n"
    "3. 純粋な平文として出力してください。"
)


def convert_ndl(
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
    **kwargs: Any,
) -> Path | None:
    """Fetch NDL Digital Collection entry and IIIF images."""
    # Extract PID from url (e.g. https://dl.ndl.go.jp/pid/1234567 or info:ndljp/pid/1234567)
    match = re.search(r'pid/(\d+)', url)
    if not match:
        logger.error(f"Could not extract PID from NDL URL: {url}")
        return None

    pid = match.group(1)
    logger.info(f"Processing NDL PID: {pid}")

    manifest_api = f"https://dl.ndl.go.jp/api/iiif/{pid}/manifest.json"

    try:
        res = get_response(manifest_api, timeout=DEFAULT_TIMEOUT)
        if res.status_code == 404:
            logger.error(f"IIIF Manifest not found for PID {pid}. This item might not be public or does not support IIIF.")
            return None
        res.raise_for_status()
        manifest_data = res.json()
    except Exception as e:
        logger.error(f"Failed to fetch NDL manifest: {e}")
        return None

    def _stringify_iiif_value(val: Any, default: str = "") -> str:
        if isinstance(val, str):
            return val
        if isinstance(val, list):
            parts = [_stringify_iiif_value(x) for x in val if x is not None]
            return " ".join(p for p in parts if p) or default
        if isinstance(val, dict):
            if "@value" in val:
                return _stringify_iiif_value(val["@value"], default)
            for k in ("ja", "none", "en"):
                if k in val:
                    s = _stringify_iiif_value(val[k], "")
                    if s:
                        return s
            for v in val.values():
                s = _stringify_iiif_value(v, "")
                if s:
                    return s
            return default
        return str(val) if val is not None else default

    # Extract title from manifest
    title = _stringify_iiif_value(manifest_data.get("label"), default=f"NDL_{pid}") or f"NDL_{pid}"

    # Extract author and other metadata if available
    metadata_list = manifest_data.get("metadata", [])
    author = "不明"
    published = "不明"
    if isinstance(metadata_list, list):
        for item in metadata_list:
            if not isinstance(item, dict):
                continue
            label = _stringify_iiif_value(item.get("label", ""))
            value = _stringify_iiif_value(item.get("value", ""))
            if not value:
                continue
            if "著者" in label or "Creator" in label:
                author = value
            elif "出版年月日" in label or "Date" in label:
                published = value

    source = source_with_pages(url, pages)
    item_dir, images_markdown, extra = fetch_iiif_images(
        partial(process_iiif_manifest, manifest_api),
        source,
        output_dir,
        title,
        ocr_prompt=_OCR_PROMPT,
        ocr=ocr,
        bilingual=bilingual,
        workers=workers,
        ocr_engine=ocr_engine,
        ocr_model=ocr_model,
        pages=pages,
        ocr_compare=ocr_compare,
    )

    frontmatter = generate_frontmatter(
        str(title),
        source,
        tags=["ndl", "iiif", "web_clip"],
        author=str(author),
        extra={"pid": pid, **extra},
    )

    body = [
        f"# {title}\n\n",
        "## 書誌情報\n",
        f"- **著者**: {author}\n",
        f"- **出版年月日**: {published}\n",
        f"- **URL**: {url}\n\n",
    ]

    if images_markdown:
        body.append("## 画像および翻刻\n")
        body.append(images_markdown)

    md_content = frontmatter + "".join(body)

    return write_item_markdown(output_dir, item_dir, source, md_content)
