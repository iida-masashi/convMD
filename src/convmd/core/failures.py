"""Fetch-failure classification and recording.

Every outbound fetch that fails records *why* it failed (HTTP 403/404/429/5xx,
timeout, DNS, TLS, mojibake, empty extraction, ...) in a process-wide registry
keyed by URL. Callers use the category to decide the next step:

- ``http_403`` / ``http_5xx`` / ``timeout`` / ``mojibake`` / ``empty_extraction``
  are worth retrying through a different route (Parallel web_fetch fallback).
- ``http_404`` / ``http_410`` mean the source is gone; retrying elsewhere is
  unlikely to help, but the category is still recorded for the failure list.
- ``http_429`` means *stop* hitting that provider for the rest of the run.

The registry is intentionally simple (dict + lock): batch workers record from
threads, and the pipeline reads the record back when writing
``.convmd_failed.txt`` so each failed target carries its category.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

# Failure categories (stable strings; they are written to .convmd_failed.txt).
HTTP_403 = "http_403"
HTTP_404 = "http_404"
HTTP_410 = "http_410"
HTTP_429 = "http_429"
HTTP_4XX = "http_4xx"
HTTP_5XX = "http_5xx"
TIMEOUT = "timeout"
CONNECT_ERROR = "connect_error"
DNS_ERROR = "dns_error"
TLS_ERROR = "tls_error"
MOJIBAKE = "mojibake"
EMPTY_EXTRACTION = "empty_extraction"
SPA_SHELL = "spa_shell"
LOGIN_REQUIRED = "login_required"
UNSUPPORTED = "unsupported"
UNKNOWN = "unknown"

# Categories where a different fetch route (Parallel web_fetch) may succeed
# even though the direct fetch failed.
PARALLEL_RETRYABLE = frozenset(
    {
        HTTP_403,
        HTTP_429,  # direct host throttled us; Parallel fetches from elsewhere
        HTTP_5XX,
        TIMEOUT,
        CONNECT_ERROR,
        DNS_ERROR,
        TLS_ERROR,
        MOJIBAKE,
        EMPTY_EXTRACTION,
        SPA_SHELL,
        UNKNOWN,
    }
)

# Categories that are not worth any retry: the source itself is gone or gated.
NOT_RETRYABLE = frozenset({HTTP_404, HTTP_410, LOGIN_REQUIRED, UNSUPPORTED})


@dataclass(frozen=True)
class FailureRecord:
    url: str
    category: str
    detail: str = ""
    status_code: int | None = None

    @property
    def parallel_retryable(self) -> bool:
        return self.category in PARALLEL_RETRYABLE

    def to_line(self) -> str:
        """One ``.convmd_failed.txt`` line: ``url<TAB>category<TAB>detail``."""
        detail = " ".join(self.detail.split())[:200]
        return f"{self.url}\t{self.category}\t{detail}".rstrip("\t")


_LOCK = threading.Lock()
_REGISTRY: dict[str, FailureRecord] = {}


def record_failure(
    url: str,
    category: str,
    detail: str = "",
    status_code: int | None = None,
) -> FailureRecord:
    """Record (or replace) the failure for ``url`` and return the record."""
    record = FailureRecord(url=url, category=category, detail=detail, status_code=status_code)
    with _LOCK:
        _REGISTRY[url] = record
    return record


def get_failure(url: str) -> FailureRecord | None:
    with _LOCK:
        return _REGISTRY.get(url)


def pop_failure(url: str) -> FailureRecord | None:
    with _LOCK:
        return _REGISTRY.pop(url, None)


def clear_failures() -> None:
    with _LOCK:
        _REGISTRY.clear()


def all_failures() -> dict[str, FailureRecord]:
    with _LOCK:
        return dict(_REGISTRY)


def classify_status(status_code: int) -> str:
    if status_code == 403:
        return HTTP_403
    if status_code == 404:
        return HTTP_404
    if status_code == 410:
        return HTTP_410
    if status_code == 429:
        return HTTP_429
    if 400 <= status_code < 500:
        return HTTP_4XX
    if status_code >= 500:
        return HTTP_5XX
    return UNKNOWN


def classify_exception(exc: BaseException) -> str:
    """Map an httpx/transport exception to a failure category."""
    name = type(exc).__name__
    message = str(exc).lower()
    if "timeout" in name.lower() or "timed out" in message:
        return TIMEOUT
    if "certificate" in message or "ssl" in message or "tls" in message:
        return TLS_ERROR
    if (
        "name or service not known" in message
        or "nodename nor servname" in message
        or "getaddrinfo" in message
        or "name resolution" in message
    ):
        return DNS_ERROR
    if "connect" in name.lower() or "connection" in message:
        return CONNECT_ERROR
    return UNKNOWN


def is_mojibake(text: str) -> bool:
    """True when extracted text looks like mojibake (文字化け).

    Reuses the office parser's broken-font heuristic and adds a
    replacement-character density check for charset mis-decodes.
    """
    if not text:
        return False
    sample = text[:4000]
    if sample.count("�") >= 3 and sample.count("�") / max(len(sample), 1) > 0.005:
        return True
    try:
        from convmd.parsers.office import _is_garbled

        return bool(_is_garbled(text))
    except Exception:
        return False


def parse_failure_line(line: str) -> tuple[str, str, str]:
    """Parse a ``.convmd_failed.txt`` line into ``(url, category, detail)``.

    Legacy lines are a bare URL with no tabs; they parse as ``(url, "", "")``.
    """
    parts = line.rstrip("\n").split("\t")
    url = parts[0].strip()
    category = parts[1].strip() if len(parts) > 1 else ""
    detail = parts[2].strip() if len(parts) > 2 else ""
    return url, category, detail
