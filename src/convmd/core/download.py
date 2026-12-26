"""Legacy facade for HTML fetching and image downloading.

The actual centralized helpers now live in ``convmd.core.http``. This module
remains so existing imports (and unit tests patching ``convmd.core.http.httpx.Client``)
continue to work without churn.
"""

from __future__ import annotations

import hashlib
import logging
import re
import urllib.parse
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx

from convmd.constants import DOWNLOAD_TIMEOUT, USER_AGENT
from convmd.core.http import (
    _default_headers,
    _request_with_retry,
    _with_sec_user_agent,
    get_client,
    redact,
)

logger = logging.getLogger(__name__)


def fetch_html(url: str, render_js: bool = False) -> str | None:
    """Fetch HTML content from a URL with safe path encoding and charset fallback."""
    from convmd.core.http import get_html
    return get_html(url, render_js=render_js, accept_markdown=True)


_IMG_PATTERN = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")


def _prepare_image_target(
    raw_url: str, base_url: str, image_dir: Path
) -> tuple[str, str, Path, str] | None:
    """Resolve a Markdown image URL to ``(resolved_url, filename, local_path, safe_url)``."""
    if raw_url.startswith("data:"):
        return None
    img_url = raw_url if raw_url.startswith("http") else urljoin(base_url, raw_url)
    parsed_url = urlparse(img_url)
    unquoted_path = urllib.parse.unquote(parsed_url.path)
    encoded_path = urllib.parse.quote(unquoted_path)
    safe_img_url = parsed_url._replace(path=encoded_path).geturl()
    url_hash = hashlib.sha256(safe_img_url.encode("utf-8")).hexdigest()[:8]

    raw_name = re.sub(r'[\\/*?:"<>|]', "", Path(unquoted_path).name)
    if not raw_name or "." not in raw_name:
        filename = f"image_{url_hash}.jpg"
    else:
        name_path = Path(raw_name)
        filename = f"{name_path.stem}_{url_hash}{name_path.suffix}"
    local_img_path = image_dir / filename
    return img_url, filename, local_img_path, safe_img_url


def _download_single_image(
    img_url: str, safe_img_url: str, local_img_path: Path, client: httpx.Client
) -> bool:
    if local_img_path.exists():
        return True

    def _attempt() -> None:
        headers = _default_headers(_with_sec_user_agent(safe_img_url, {"User-Agent": USER_AGENT}))
        response = client.get(safe_img_url, headers=headers)
        response.raise_for_status()
        local_img_path.write_bytes(response.content)

    try:
        _request_with_retry(_attempt, url=safe_img_url)
        return True
    except Exception as e:
        logger.warning(f"Failed to download image {redact(img_url)}: {redact(str(e))}")
        return False


def process_images(
    md_content: str, base_url: str, output_dir: Path, *, max_workers: int = 4
) -> str:
    """Replace remote Markdown image URLs with local downloads under ``output_dir/images``."""
    from concurrent.futures import ThreadPoolExecutor

    image_dir = output_dir / "images"

    # Deduplicate image targets across the document
    targets: dict[str, tuple[str, str, Path, str]] = {}
    for match in _IMG_PATTERN.finditer(md_content):
        raw_url = match.group(2)
        if raw_url not in targets:
            try:
                prepared = _prepare_image_target(raw_url, base_url, image_dir)
                if prepared is not None:
                    targets[raw_url] = prepared
            except Exception as e:
                logger.warning(f"Failed to download image {raw_url}: {e}")

    status_by_raw_url: dict[str, str] = {}
    items = list(targets.items())
    if items:
        image_dir.mkdir(parents=True, exist_ok=True)  # only when there is something to save
        # One client for the whole document, so images on the same host share connections.
        with get_client(timeout=DOWNLOAD_TIMEOUT) as client:

            def _download(target: tuple[str, str, Path, str]) -> bool:
                img_url, _filename, local_path, safe_url = target
                return _download_single_image(img_url, safe_url, local_path, client)

            if len(items) == 1 or max_workers <= 1:
                saved = [_download(target) for _, target in items]
            else:
                with ThreadPoolExecutor(max_workers=max_workers) as executor:
                    saved = list(executor.map(_download, [target for _, target in items]))
        for (raw_url, target), ok in zip(items, saved, strict=True):
            if ok:
                status_by_raw_url[raw_url] = target[1]

    def replace_img(match: re.Match[str]) -> str:
        alt_text = match.group(1)
        raw_url = match.group(2)
        filename = status_by_raw_url.get(raw_url)
        if filename is not None:
            return f"![{alt_text}](images/{filename})"
        return str(match.group(0))

    return _IMG_PATTERN.sub(replace_img, md_content)
