"""Skip re-downloading pages the server reports as unchanged (ETag / Last-Modified).

``http.get_html`` notes the validators of every plain HTML response. After a page was
converted, ``remember_page`` stores them; on the next run ``unchanged_output`` sends one
conditional request and, on ``304 Not Modified``, returns the existing Markdown file.
"""

from __future__ import annotations

import logging
import re
import threading
from pathlib import Path
from typing import Any

from convmd.core import cache, failures

logger = logging.getLogger(__name__)

_REVALIDATE_TIMEOUT = 15.0
_REMOTE_IMAGE_RE = re.compile(r"!\[[^\]]*\]\(https?://")

_LOCK = threading.Lock()
_VALIDATORS: dict[str, tuple[str | None, str | None]] = {}


def note_validators(url: str, etag: Any, last_modified: Any) -> None:
    """Note the validators of the latest response for ``url`` (kept in memory only)."""
    pair = (
        etag if isinstance(etag, str) and etag else None,
        last_modified if isinstance(last_modified, str) and last_modified else None,
    )
    with _LOCK:
        if any(pair):
            _VALIDATORS[url] = pair
        else:
            _VALIDATORS.pop(url, None)


def pop_validators(url: str) -> tuple[str | None, str | None] | None:
    with _LOCK:
        return _VALIDATORS.pop(url, None)


def _is_not_modified(url: str, page: cache.CachedPage) -> bool:
    from convmd.core.http import (
        _default_headers,
        _with_sec_user_agent,
        encode_url_path,
        get_client,
        redact,
    )

    encoded = encode_url_path(url)
    conditional = {"Accept": "text/markdown, text/html;q=0.9, */*;q=0.8"}
    if page.etag:
        conditional["If-None-Match"] = page.etag
    if page.last_modified:
        conditional["If-Modified-Since"] = page.last_modified
    headers = _default_headers(_with_sec_user_agent(encoded, conditional))
    try:
        # Streamed: when the page did change, its body is left to the parser's own fetch.
        with get_client(timeout=_REVALIDATE_TIMEOUT) as client:
            with client.stream("GET", encoded, headers=headers) as response:
                return response.status_code == 304
    except Exception as e:
        logger.debug(redact(f"Revalidation failed for {url}: {e}"))
        return False


def unchanged_output(url: str, output_dir: Path, settings: str) -> Path | None:
    """Return the existing Markdown for ``url`` if re-fetching it would change nothing."""
    page = cache.get_page(output_dir, url)
    if page is None or page.settings != settings or not page.output_path.is_file():
        return None
    saved_hash, _ = cache.get_previous(output_dir, str(page.output_path))
    if saved_hash != cache.hash_text(page.output_path.read_text(encoding="utf-8")):
        return None  # edited by hand, or an earlier run stopped before recording it
    return page.output_path if _is_not_modified(url, page) else None


def remember_page(url: str, output_dir: Path, settings: str, output_path: Path) -> None:
    """Store the validators of a cleanly converted page for the next run."""
    validators = pop_validators(url)
    if validators is None or failures.get_failure(url) is not None or not output_path.is_file():
        return
    if _REMOTE_IMAGE_RE.search(output_path.read_text(encoding="utf-8")):
        return  # an image download failed; let the next run try again
    cache.record_page(output_dir, url, cache.CachedPage(*validators, output_path, settings))
