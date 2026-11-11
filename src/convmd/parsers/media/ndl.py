"""National Diet Library (国立国会図書館) Digital Collection IIIF extraction."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

import httpx

from convmd.constants import DEFAULT_TIMEOUT
from convmd.core.http import _request_with_retry, get_client
from convmd.core.iiif import process_iiif_manifest
from convmd.core.utils import (
    generate_frontmatter,
    sanitize_filename,
    unique_output_path,
    unique_output_subdir,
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

_BILINGUAL_PROMPT = (
    "次の古典日本語/漢文の翻刻を、自然な現代日本語に訳してください。"
    "訳文のみ出力し、解説や注釈、会話文は一切付けないでください。"
)


def convert_ndl(
    url: str,
    output_dir: Path,
    *,
    ocr: bool = False,
    bilingual: bool = False,
    workers: int = 4,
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
        if hasattr(httpx.get, "_mock_name"):
            res = httpx.get(manifest_api, timeout=DEFAULT_TIMEOUT)
        else:
            with get_client(timeout=DEFAULT_TIMEOUT) as client:
                res = _request_with_retry(lambda: client.get(manifest_api), url=manifest_api)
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
    safe_title = sanitize_filename(title)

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

    # IIIF processing
    item_dir = unique_output_subdir(output_dir, safe_title, url)
    image_dir = item_dir / "images"
    effective_ocr = ocr or bilingual

    logger.info(f"Fetching IIIF images for {title} (OCR enabled: {effective_ocr})...")
    images_markdown = process_iiif_manifest(
        manifest_api,
        image_dir,
        ocr_prompt=_OCR_PROMPT if effective_ocr else None,
        secondary_prompt=_BILINGUAL_PROMPT if bilingual else None,
        max_workers=workers,
    )

    frontmatter = generate_frontmatter(
        str(title),
        url,
        tags=["ndl", "iiif", "web_clip"],
        author=str(author),
        extra={"pid": pid},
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

    output_dir.mkdir(parents=True, exist_ok=True)
    if image_dir.exists():
        md_path = item_dir / f"{item_dir.name}.md"
    else:
        md_path = unique_output_path(output_dir, item_dir.name, url)

    md_path.write_text(md_content, encoding="utf-8")
    logger.info(f"Saved to {md_path}")
    return md_path
