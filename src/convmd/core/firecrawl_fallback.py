"""Thin wrapper around the Firecrawl API (https://github.com/firecrawl/firecrawl).

Used only as a last-resort fallback when Playwright and browser4-cli have both
failed or are unavailable — see ``core.http.get_html_with_js``. Not a
general-purpose Firecrawl client (no crawl/map/extract support here).
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)


def is_available() -> bool:
    """True iff a Firecrawl API key is configured."""
    return bool(os.environ.get("FIRECRAWL_API_KEY"))


def _use_os_trust_store() -> None:
    """Make TLS verification use the OS certificate store.

    The Firecrawl SDK verifies against certifi only, which can lack the API host's
    issuer (``CERTIFICATE_VERIFY_FAILED``) on some machines. Process-wide, but only
    reached when this last-resort fallback actually runs. No-op without ``truststore``.
    """
    try:
        import truststore
    except ImportError:
        return
    truststore.inject_into_ssl()


def get_html_with_firecrawl(url: str, timeout: float) -> str | None:
    """Render ``url`` via the Firecrawl API and return the raw HTML, or None on failure."""
    try:
        from firecrawl import Firecrawl  # type: ignore
    except ImportError:
        logger.error("firecrawl-py not installed. Install via 'uv sync --extra firecrawl'.")
        return None

    try:
        _use_os_trust_store()
        client = Firecrawl()
        doc = client.scrape(url, formats=["rawHtml"], timeout=int(timeout * 1000))
        if doc.raw_html:
            return str(doc.raw_html)
        logger.error(f"Firecrawl returned no HTML for {url}")
        return None
    except Exception as e:
        logger.error(f"Firecrawl failed for {url}: {e}")
        return None
