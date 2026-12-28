"""Parallel MCP (web_fetch) fallback for URLs convMD cannot fetch directly.

When the direct fetch fails (403, 5xx, timeout, mojibake, empty extraction),
the same URL is retried through the keyless Parallel MCP server
(``https://mcp.parallel.ai/mcp``, Streamable HTTP, ``web_fetch`` tool with
``full_content=true``). This recovers primary sources that block convMD's
User-Agent or serve broken-font PDFs.

Provenance: Parallel text is *not* the original. Saved files carry
``extraction: "parallel_web_fetch"`` in frontmatter plus a banner line with
the original URL, so a reader can always trace back to the source.

Rate limits: an HTTP 429 from Parallel disables the fallback for the rest of
the process (no retry, no lower-rate continuation). Disable entirely with
``--no-parallel-fallback`` or ``$CONVMD_NO_PARALLEL=1``.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from convmd.constants import DEFAULT_TIMEOUT
from convmd.core import failures
from convmd.core.utils import generate_frontmatter, sanitize_filename, unique_output_path

logger = logging.getLogger(__name__)

ENDPOINT = "https://mcp.parallel.ai/mcp"
_PROTOCOL_VERSION = "2025-03-26"
_SUPPORTED_PROTOCOLS = {"2025-11-25", "2025-06-18", "2025-03-26"}

_LOCK = threading.Lock()
_DISABLED = False  # set on HTTP 429: stop Parallel use for this process


class ParallelRateLimited(RuntimeError):
    """Parallel returned HTTP 429; the fallback is disabled for this process."""


@dataclass(frozen=True)
class ParallelResult:
    url: str
    title: str
    markdown: str
    publish_date: str | None = None


def is_disabled() -> bool:
    if os.environ.get("CONVMD_NO_PARALLEL", "").lower() in {"1", "true", "yes"}:
        return True
    with _LOCK:
        return _DISABLED


def _disable() -> None:
    global _DISABLED
    with _LOCK:
        _DISABLED = True


def reset_disabled() -> None:
    """Test helper: clear the 429 latch."""
    global _DISABLED
    with _LOCK:
        _DISABLED = False


class _McpClient:
    """Minimal Streamable-HTTP MCP client for one tools/call."""

    def __init__(self, timeout: float) -> None:
        self.timeout = timeout
        self.session: str | None = None
        self.protocol = _PROTOCOL_VERSION
        self.sequence = 0

    def _send(
        self,
        client: httpx.Client,
        method: str,
        params: dict[str, Any],
        *,
        notification: bool = False,
    ) -> dict[str, Any] | None:
        self.sequence += 1
        request_id = None if notification else self.sequence
        body: dict[str, Any] = {"jsonrpc": "2.0", "method": method, "params": params}
        if request_id is not None:
            body["id"] = request_id
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": self.protocol,
        }
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        response = client.post(
            ENDPOINT, json=body, headers=headers, timeout=self.timeout, follow_redirects=False
        )
        if response.status_code == 429:
            _disable()
            raise ParallelRateLimited("Parallel MCP returned HTTP 429")
        if 300 <= response.status_code < 400:
            raise RuntimeError("Parallel MCP endpoint redirected; not following")
        if response.status_code >= 400:
            raise RuntimeError(f"Parallel MCP returned HTTP {response.status_code}")
        session = response.headers.get("Mcp-Session-Id")
        if session:
            self.session = session
        if notification:
            return None
        assert request_id is not None
        return self._read_result(response, request_id)

    @staticmethod
    def _decode(payload: bytes, request_id: int) -> dict[str, Any] | None:
        message = json.loads(payload)
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            raise RuntimeError("Parallel MCP returned an invalid JSON-RPC message")
        if message.get("id") != request_id:
            return None
        if "error" in message:
            raise RuntimeError(f"Parallel MCP JSON-RPC error: {message['error']}")
        result = message.get("result")
        if not isinstance(result, dict):
            raise RuntimeError("Parallel MCP returned no result object")
        return result

    @classmethod
    def _read_result(cls, response: httpx.Response, request_id: int) -> dict[str, Any]:
        content_type = response.headers.get("Content-Type", "").split(";")[0].strip()
        if content_type == "application/json":
            result = cls._decode(response.content, request_id)
            if result is None:
                raise RuntimeError("Parallel MCP returned the wrong request ID")
            return result
        if content_type != "text/event-stream":
            raise RuntimeError(f"Parallel MCP returned unsupported content type {content_type!r}")
        data: list[bytes] = []
        for raw_line in response.content.splitlines():
            line = raw_line.rstrip(b"\r")
            if line.startswith(b"data:"):
                data.append(line[5:].lstrip(b" "))
            elif not line and data:
                result = cls._decode(b"\n".join(data), request_id)
                data.clear()
                if result is not None:
                    return result
        if data:
            result = cls._decode(b"\n".join(data), request_id)
            if result is not None:
                return result
        raise RuntimeError("Parallel MCP event stream ended before the matching result")

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        with httpx.Client() as client:
            init = self._send(
                client,
                "initialize",
                {
                    "protocolVersion": self.protocol,
                    "capabilities": {},
                    "clientInfo": {"name": "convmd", "version": "0.1.0"},
                },
            )
            protocol = (init or {}).get("protocolVersion")
            if isinstance(protocol, str) and protocol in _SUPPORTED_PROTOCOLS:
                self.protocol = protocol
            self._send(client, "notifications/initialized", {}, notification=True)
            result = self._send(
                client, "tools/call", {"name": name, "arguments": arguments}
            )
            assert result is not None
            return result


def _first_text_item(content: Any) -> str:
    """Return the text of the first ``text`` item in an MCP ``content`` list ('' if none)."""
    if not isinstance(content, list):
        return ""
    for item in content:
        if isinstance(item, dict) and item.get("type") == "text":
            return str(item.get("text") or "")
    return ""


def _log_fetch_errors(url: str, errors: list[Any]) -> None:
    detail = "; ".join(str(e)[:200] for e in errors[:3])
    failures.record_failure(url, failures.UNKNOWN, f"Parallel web_fetch error: {detail}")
    logger.warning(f"Parallel web_fetch failed for {url}: {detail}")


def _result_markdown(first: dict[str, Any]) -> str:
    """Prefer ``full_content``; fall back to joined ``excerpts``."""
    markdown = first.get("full_content") or ""
    if not markdown:
        excerpts = first.get("excerpts") or []
        markdown = "\n\n".join(str(e) for e in excerpts if e)
    return str(markdown)


def _parse_web_fetch_result(url: str, result: dict[str, Any]) -> ParallelResult | None:
    content = result.get("content")
    if not isinstance(content, list) or not content:
        return None
    text = _first_text_item(content)
    if not text:
        return None
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        # Plain-text payload: treat the whole text as the page body.
        return ParallelResult(url=url, title="", markdown=text)
    if not isinstance(payload, dict):
        return None
    errors = payload.get("errors") or []
    results = payload.get("results") or []
    if not results:
        if errors:
            _log_fetch_errors(url, errors)
        return None
    first = results[0] if isinstance(results[0], dict) else {}
    markdown = _result_markdown(first)
    if not markdown.strip():
        return None
    return ParallelResult(
        url=str(first.get("url") or url),
        title=str(first.get("title") or ""),
        markdown=markdown,
        publish_date=first.get("publish_date"),
    )


def fetch_via_parallel(
    url: str, *, timeout: float = DEFAULT_TIMEOUT
) -> ParallelResult | None:
    """Fetch one URL through Parallel web_fetch (full content). None on failure."""
    if is_disabled():
        logger.info("Parallel fallback disabled; skipping.")
        return None
    try:
        result = _McpClient(timeout).call_tool(
            "web_fetch", {"urls": [url], "full_content": True}
        )
    except ParallelRateLimited:
        _disable()
        logger.error("Parallel MCP rate-limited (HTTP 429); disabling fallback for this run.")
        failures.record_failure(url, failures.HTTP_429, "Parallel MCP HTTP 429")
        return None
    except Exception as e:
        logger.warning(f"Parallel web_fetch failed for {url}: {e}")
        return None
    return _parse_web_fetch_result(url, result)


def convert_via_parallel(url: str, output_dir: Path) -> Path | None:
    """Fetch ``url`` via Parallel and save it as Markdown with provenance marks."""
    fetched = fetch_via_parallel(url)
    if fetched is None:
        return None
    title = fetched.title or url
    frontmatter = generate_frontmatter(
        title,
        url,
        tags=["web_clip", "parallel"],
        published_at=fetched.publish_date,
        extra={
            "extraction": "parallel_web_fetch",
            "external_service": "parallel",
            "paid_service_used": False,
            "evidence_note": "Parallel web_fetch経由（原典ではない）",
        },
    )
    banner = f"> Parallel web_fetch経由（原典ではない）。原典URL: {url}\n\n"
    file_path = unique_output_path(output_dir, sanitize_filename(title), url)
    file_path.write_text(frontmatter + banner + fetched.markdown.strip() + "\n", encoding="utf-8")
    logger.info(f"Saved Parallel fallback result to {file_path}")
    return file_path
