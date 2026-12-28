"""Centralized HTTP helpers.

All outbound HTTP in convmd should funnel through here so that:
- TLS verification policy is configured in one place (env-toggle for legacy hosts).
- The User-Agent and timeout defaults are consistent.
- URL path encoding is applied uniformly.
"""

from __future__ import annotations

import codecs
import logging
import os
import random
import re
import ssl
import threading
import time
import urllib.parse
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Mapping, TypeVar

import httpx

from convmd.constants import DEFAULT_TIMEOUT, USER_AGENT
from convmd.core import failures, revalidate

logger = logging.getLogger(__name__)

# Internal reliability tuning, not user-facing (no CLI flags).
_DEFAULT_MAX_RETRIES = 3
_DEFAULT_BASE_DELAY = 0.5
_RETRYABLE_STATUS_CODES = {429}  # plus any 5xx, checked separately

_RETRYABLE_EXCEPTIONS = (httpx.TimeoutException, httpx.ConnectError, httpx.ConnectTimeout)

T = TypeVar("T")


# API keys passed as query parameters (EDINET's ``Subscription-Key``) must not reach logs;
# httpx error messages embed the full request URL, so whole log messages are redacted.
_SECRET_QUERY_RE = re.compile(r"(Subscription-Key=)[^&\s'\"]+", re.IGNORECASE)


def redact(text: str) -> str:
    return _SECRET_QUERY_RE.sub(r"\g<1>***", text)


class _RedactFilter(logging.Filter):
    """httpx logs every request URL at INFO; strip secrets from those records too."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if "Subscription-Key=" in message:
            record.msg, record.args = redact(message), ()
        return True


logging.getLogger("httpx").addFilter(_RedactFilter())


def _is_retryable_status_error(e: httpx.HTTPStatusError) -> bool:
    status = e.response.status_code
    return status in _RETRYABLE_STATUS_CODES or status >= 500


def _request_with_retry(
    attempt_fn: Callable[[], T],
    *,
    url: str,
    max_retries: int = _DEFAULT_MAX_RETRIES,
    base_delay: float = _DEFAULT_BASE_DELAY,
) -> T:
    """Run ``attempt_fn`` with exponential backoff on transient failures.

    Retries on network timeouts/connection errors and on 429/5xx HTTP status
    errors. Any other exception (including 4xx status errors) propagates
    immediately on the first attempt. On final failure, the last exception
    is re-raised so callers' existing except-blocks handle logging/return
    values unchanged.
    """
    for attempt in range(max_retries + 1):
        reason: Exception
        try:
            return attempt_fn()
        except _RETRYABLE_EXCEPTIONS as e:
            reason = e
        except httpx.HTTPStatusError as e:
            if not _is_retryable_status_error(e):
                raise
            reason = e

        if attempt == max_retries:
            raise reason

        delay = base_delay * (2**attempt) + random.uniform(0, base_delay * 0.1)
        logger.warning(redact(f"Retry {attempt + 1}/{max_retries} for {url} after error: {reason}"))
        time.sleep(delay)

    raise AssertionError("unreachable")  # loop always returns or raises above


def _verify_default() -> bool:
    """Return TLS verify policy. Default True, overridable via CONVMD_INSECURE_SSL=1."""
    return os.environ.get("CONVMD_INSECURE_SSL", "").lower() not in {"1", "true", "yes"}


@lru_cache(maxsize=1)
def _default_ssl_context() -> ssl.SSLContext:
    """Verifying TLS context shared by all clients (loading the CA bundle takes ~8ms)."""
    return httpx.create_ssl_context()


def get_client(
    *,
    timeout: float = DEFAULT_TIMEOUT,
    verify: bool | None = None,
    follow_redirects: bool = True,
) -> httpx.Client:
    """Build a configured httpx.Client. Caller is responsible for ``with`` lifecycle.

    A client is thread-safe: share one across several downloads to reuse connections.
    """
    if verify is None:
        verify = _verify_default()
    return httpx.Client(
        follow_redirects=follow_redirects,
        timeout=timeout,
        verify=_default_ssl_context() if verify else False,
    )


def get_response(url: str, *, timeout: float = DEFAULT_TIMEOUT) -> httpx.Response:
    """GET ``url`` with the shared retry policy and return the response unchecked.

    Callers decide what to do with the status (e.g. ``raise_for_status()`` or a
    special case for 404).
    """
    with get_client(timeout=timeout) as client:
        return _request_with_retry(lambda: client.get(url), url=url)


def _default_headers(extra: Mapping[str, str] | None = None) -> dict[str, str]:
    headers = {"User-Agent": USER_AGENT}
    if extra:
        headers.update(extra)
    return headers


def get_json(
    url: str,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    headers: Mapping[str, str] | None = None,
    max_retries: int = _DEFAULT_MAX_RETRIES,
    base_delay: float = _DEFAULT_BASE_DELAY,
) -> Any | None:
    """GET a URL and return parsed JSON, or None on any failure."""

    def _attempt() -> httpx.Response:
        with get_client(timeout=timeout) as client:
            response = client.get(url, headers=_default_headers(headers))
            response.raise_for_status()
            return response

    try:
        response = _request_with_retry(
            _attempt, url=url, max_retries=max_retries, base_delay=base_delay
        )
        return response.json()
    except httpx.HTTPStatusError as e:
        logger.error(redact(f"HTTP error {e.response.status_code} for {url}"))
        failures.record_failure(
            url, failures.classify_status(e.response.status_code),
            f"HTTP {e.response.status_code}", status_code=e.response.status_code,
        )
        return None
    except Exception as e:
        logger.error(redact(f"Failed to fetch JSON from {url}: {e}"))
        failures.record_failure(url, failures.classify_exception(e), redact(str(e)))
        return None


_CHARSET_RE = re.compile(r"""charset=["']?([\w-]+)""", re.IGNORECASE)


_KANA_RE = re.compile(r"[\u3041-\u3096\u30a1-\u30fa]")


def _is_valid_codec(name: str) -> bool:
    """Return True iff ``name`` resolves to a real Python codec."""
    try:
        codecs.lookup(name)
        return True
    except LookupError:
        return False


def _resolve_charset(content_type: str, body: bytes) -> str:
    """Resolve the response charset: HTTP header first, then <meta>, then the bytes.

    httpx defaults ``response.encoding`` to utf-8 when the header omits a charset,
    which mojibakes legacy pages that declare their charset only in a ``<meta>``
    tag (e.g. ISO-2022-JP). Honor the declared charset with standard precedence, skipping
    bogus names such as ``<meta charset="unicode">``. An undeclared body is utf-8 unless
    it only decodes as Japanese cp932 text.
    """
    head = body[:4096].decode("latin-1", errors="replace")
    for source in (content_type, head):
        m = _CHARSET_RE.search(source)
        if m and _is_valid_codec(m.group(1)):
            return m.group(1)
    try:
        body.decode("utf-8")
    except UnicodeDecodeError:
        try:
            # Requiring kana keeps undeclared Latin-1 pages from turning into kanji.
            if _KANA_RE.search(body.decode("cp932")):
                return "cp932"
        except UnicodeDecodeError:
            pass
    return "utf-8"


def encode_url_path(url: str) -> str:
    """Idempotently percent-encode the path component (used to be in download.fetch_html)."""
    parsed = urllib.parse.urlparse(url)
    unquoted_path = urllib.parse.unquote(parsed.path)
    encoded_path = urllib.parse.quote(unquoted_path)
    return parsed._replace(path=encoded_path).geturl()


def get_html_with_js(url: str, timeout: float = DEFAULT_TIMEOUT) -> str | None:
    """GET a URL and return fully rendered HTML using Playwright.

    Falls back to browser4-cli (a separately installed Node.js CLI, see
    ``core/browser4.py``) if Playwright is missing or fails to render the page.
    """
    try:
        from playwright.sync_api import sync_playwright

        encoded_url = encode_url_path(url)
        ua_headers = _with_sec_user_agent(encoded_url, None)
        ua = ua_headers.get("User-Agent", USER_AGENT) if ua_headers else USER_AGENT
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                user_agent=ua,
                ignore_https_errors=not _verify_default(),
            )
            page = context.new_page()
            page.goto(encoded_url, wait_until="networkidle", timeout=int(timeout * 1000))
            content = page.content()
            browser.close()
            return content
    except ImportError:
        logger.error("Playwright not installed. Falling back to browser4-cli if available.")
        return _get_html_with_browser4_fallback(url, timeout)
    except Exception as e:
        logger.error(
            redact(f"Playwright failed for {url}: {e}. Falling back to browser4-cli if available.")
        )
        return _get_html_with_browser4_fallback(url, timeout)


def _get_html_with_browser4_fallback(url: str, timeout: float) -> str | None:
    from convmd.core.browser4 import get_html_with_browser4, is_available

    if not is_available():
        logger.error("browser4-cli not found on PATH. Install via 'npm install -g browser4-cli'.")
        return _get_html_with_firecrawl_fallback(url, timeout)

    html = get_html_with_browser4(url, timeout=timeout)
    if html:
        return html
    return _get_html_with_firecrawl_fallback(url, timeout)


def _get_html_with_firecrawl_fallback(url: str, timeout: float) -> str | None:
    import os

    if os.environ.get("CONVMD_FIRECRAWL") != "1":
        # Firecrawl is a paid service with no locally determinable free-quota
        # boundary: explicit opt-in only.
        logger.error(
            "Firecrawl fallback is off by default; set CONVMD_FIRECRAWL=1 to opt in."
        )
        return None
    from convmd.core.firecrawl_fallback import get_html_with_firecrawl, is_available

    if not is_available():
        logger.error(f"FIRECRAWL_API_KEY not set; no rendering fallback left for {url}.")
        return None
    return get_html_with_firecrawl(url, timeout=timeout)


def is_spa_empty(html: str) -> bool:
    """Heuristic to detect if the HTML is an empty SPA shell or highly JS-dependent."""
    # Very short HTML is suspicious
    if len(html) < 1000:
        return True

    import re

    # Check for known SPA framework signatures
    if (
        re.search(r'id="__nuxt"', html)
        or re.search(r'id="__next"', html)
        or re.search(r"window\.__NUXT__", html)
    ):
        return True

    # Check for common SPA root tags with very little content inside
    body_content = re.search(r"<body[^>]*>(.*?)</body>", html, re.IGNORECASE | re.DOTALL)
    if body_content:
        # Strip script tags inside body to see real content length
        real_content = re.sub(
            r"<script[^>]*>.*?</script>", "", body_content.group(1), flags=re.IGNORECASE | re.DOTALL
        )
        # Strip noscript tags
        real_content = re.sub(
            r"<noscript[^>]*>.*?</noscript>", "", real_content, flags=re.IGNORECASE | re.DOTALL
        )
        # Strip generic div/span tags to see if there's actual text
        text_content = re.sub(r"<[^>]+>", "", real_content)
        if len(text_content.strip()) < 500:
            return True

    return False


# sec.gov rejects a bare UA with 403; fda.gov answers it with 404.
_DESCRIPTIVE_UA_HOSTS = ("sec.gov", "fda.gov")
# These serve a browser UA but 403 on the descriptive one.
_BROWSER_UA_HOSTS = ("labvantage.com", "technologynetworks.com")
_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


def _with_sec_user_agent(url: str, headers: Mapping[str, str] | None) -> Mapping[str, str] | None:
    """Hosts in _DESCRIPTIVE_UA_HOSTS reject a bare ``Mozilla/5.0`` UA (SEC's fair-access
    policy asks for contact info). Override via CONVMD_SEC_USER_AGENT."""
    host = urllib.parse.urlparse(url).hostname or ""
    if any(host == d or host.endswith("." + d) for d in _BROWSER_UA_HOSTS):
        return headers if headers and "User-Agent" in headers else {**(headers or {}), "User-Agent": _BROWSER_UA}
    if not any(host == d or host.endswith("." + d) for d in _DESCRIPTIVE_UA_HOSTS):
        return headers
    if headers and "User-Agent" in headers:
        return headers
    ua = os.environ.get("CONVMD_SEC_USER_AGENT", "convmd/0.1 (+https://github.com/iida-masashi/convMD)")
    return {**(headers or {}), "User-Agent": ua}


def _log_ua_hint(url: str, status: int) -> None:
    """Explain a 403 from hosts that require a descriptive User-Agent with contact info."""
    host = urllib.parse.urlparse(url).hostname or ""
    if status == 403 and any(host == d or host.endswith("." + d) for d in _DESCRIPTIVE_UA_HOSTS):
        logger.error(
            f"{host} requires a User-Agent that identifies you (name and contact). "
            "Set --sec-user-agent \"Your Name your@email\" or $CONVMD_SEC_USER_AGENT."
        )


_PDF_CACHE_LOCK = threading.Lock()
_DETECTED_PDF_BYTES: dict[str, bytes] = {}


def pop_detected_pdf(url: str) -> bytes | None:
    """Return and remove binary PDF bytes captured when ``get_html`` hit an ``application/pdf`` URL."""
    with _PDF_CACHE_LOCK:
        return _DETECTED_PDF_BYTES.pop(url, None)


def get_html(
    url: str,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    headers: Mapping[str, str] | None = None,
    render_js: bool = False,
    accept_markdown: bool = False,
    check_spa: bool = True,
    max_retries: int = _DEFAULT_MAX_RETRIES,
    base_delay: float = _DEFAULT_BASE_DELAY,
) -> str | None:
    """GET a URL and decode response text safely with charset fallback.

    Extra ``headers`` are merged into the default headers (notably overriding
    ``User-Agent`` for sites like Wikipedia that reject the default UA).
    """
    if render_js:
        logger.info(redact(f"Using Playwright for explicit JS rendering: {url}"))
        return get_html_with_js(url, timeout=timeout)

    encoded_url = encode_url_path(url)
    headers = _with_sec_user_agent(encoded_url, headers)
    accept_val = (
        "text/markdown, text/html;q=0.9, */*;q=0.8"
        if accept_markdown
        else "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
    )
    req_headers: dict[str, str] = {"Accept": accept_val}
    if headers:
        req_headers.update(headers)

    def _attempt() -> httpx.Response:
        with get_client(timeout=timeout) as client:
            response = client.get(encoded_url, headers=_default_headers(req_headers))
            response.raise_for_status()
            return response

    try:
        response = _request_with_retry(
            _attempt, url=url, max_retries=max_retries, base_delay=base_delay
        )
        content_type = response.headers.get("content-type", "")
        ct_lower = content_type.lower().lstrip()
        raw_bytes = response.content if isinstance(response.content, (bytes, bytearray)) else b""
        if ct_lower.startswith("application/pdf") or raw_bytes.startswith(b"%PDF-"):
            with _PDF_CACHE_LOCK:
                _DETECTED_PDF_BYTES[url] = bytes(raw_bytes)
            logger.info(redact(f"Detected application/pdf response for {url}"))
            return None

        charset = _resolve_charset(content_type, response.content)
        html = response.content.decode(charset, errors="replace")
        if failures.is_mojibake(html):
            failures.record_failure(url, failures.MOJIBAKE, f"charset={charset}")

        # Auto-detect SPA (skip when server returns direct Markdown via Content Negotiation)
        is_markdown = ct_lower.startswith("text/markdown")
        if check_spa and not is_markdown and is_spa_empty(html):
            logger.info(
                redact(f"Auto-detected SPA shell for {url}. Falling back to Playwright rendering...")
            )
            js_html = get_html_with_js(url, timeout=timeout)
            return js_html if js_html else html

        revalidate.note_validators(
            url, response.headers.get("etag"), response.headers.get("last-modified")
        )
        return html
    except httpx.HTTPStatusError as e:
        logger.error(redact(f"HTTP error {e.response.status_code} for {url}"))
        failures.record_failure(
            url, failures.classify_status(e.response.status_code),
            f"HTTP {e.response.status_code}", status_code=e.response.status_code,
        )
        _log_ua_hint(url, e.response.status_code)
        return None
    except Exception as e:
        logger.error(redact(f"Failed to request {url}: {e}"))
        failures.record_failure(url, failures.classify_exception(e), redact(str(e)))
        return None


def download_binary(
    url: str,
    dest: Path,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    max_retries: int = _DEFAULT_MAX_RETRIES,
    base_delay: float = _DEFAULT_BASE_DELAY,
) -> bool:
    """GET a URL and stream the body to ``dest``. Returns True on success."""
    encoded_url = encode_url_path(url)

    def _attempt() -> None:
        with get_client(timeout=timeout) as client:
            with client.stream(
                "GET", encoded_url, headers=_default_headers(_with_sec_user_agent(encoded_url, None))
            ) as response:
                response.raise_for_status()
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("wb") as fh:
                    for chunk in response.iter_bytes():
                        fh.write(chunk)

    try:
        _request_with_retry(_attempt, url=url, max_retries=max_retries, base_delay=base_delay)
        return True
    except httpx.HTTPStatusError as e:
        logger.error(redact(f"HTTP error {e.response.status_code} downloading {url}"))
        failures.record_failure(
            url, failures.classify_status(e.response.status_code),
            f"HTTP {e.response.status_code}", status_code=e.response.status_code,
        )
        _log_ua_hint(url, e.response.status_code)
        return False
    except Exception as e:
        logger.error(redact(f"Failed to download {url}: {e}"))
        failures.record_failure(url, failures.classify_exception(e), redact(str(e)))
        return False
