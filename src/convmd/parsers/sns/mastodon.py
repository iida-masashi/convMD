"""Mastodon-compatible status thread (``https://<instance>/@user/<id>``) via the public REST API.

Only public / unlisted posts are readable without authentication. Instances that
disable unauthenticated API access return an error and are reported as such.
"""

from __future__ import annotations

import logging
import re
import urllib.parse
from pathlib import Path

from convmd.core.http import get_json
from convmd.parsers.common import html_to_markdown, save_markdown

logger = logging.getLogger(__name__)

STATUS_PATH_RE = re.compile(r"^/(?:@[^/]+|users/[^/]+/statuses)/(\d{5,})/?$")


def is_mastodon_status_url(p: urllib.parse.ParseResult) -> bool:
    return bool(p.hostname) and bool(STATUS_PATH_RE.match(p.path))


def _render(st: dict) -> str:
    acct = st.get("account", {})
    head = f"**{acct.get('display_name') or acct.get('username', '?')}** (@{acct.get('acct', '?')}) {st.get('created_at', '')}"
    body = html_to_markdown(st.get("content", ""))
    if st.get("spoiler_text"):
        body = f"［CW: {st['spoiler_text']}］\n\n{body}"
    media = [f"（添付: {m.get('description') or m.get('type', 'media')}）" for m in st.get("media_attachments", [])]
    stats = f"★{st.get('favourites_count', 0)} 🔁{st.get('reblogs_count', 0)} 💬{st.get('replies_count', 0)}"
    return "\n".join([head, "", body, *media, "", stats]).strip()


def convert_mastodon(url: str, output_dir: Path) -> Path | None:
    p = urllib.parse.urlparse(url)
    m = STATUS_PATH_RE.match(p.path)
    if not m or not p.hostname:
        logger.warning(f"Unsupported Mastodon URL: {url}")
        return None
    base = f"https://{p.hostname}/api/v1/statuses/{m.group(1)}"
    st = get_json(base)
    if not st or "content" not in st:
        logger.error(f"Mastodon status not available (private, deleted, or API disabled): {url}")
        return None
    ctx = get_json(base + "/context") or {}
    ancestors = ctx.get("ancestors", [])
    descendants = ctx.get("descendants", [])

    depth: dict[str, int] = {st["id"]: 0}
    for d in descendants:
        depth[d["id"]] = depth.get(d.get("in_reply_to_id"), 0) + 1

    acct = st.get("account", {})
    text = html_to_markdown(st.get("content", ""))
    title = f"Mastodon @{acct.get('acct', '?')}: {text[:40].strip()}"
    parts: list[str] = []
    if ancestors:
        parts.append("## 返信先\n\n" + "\n\n".join(_render(a) for a in ancestors))
    parts.append("## 投稿\n\n" + _render(st))
    if descendants:
        blocks = []
        for d in descendants:
            pad = "  " * (depth.get(d["id"], 1) - 1)
            blocks.append("\n".join(pad + ln if ln else "" for ln in _render(d).splitlines()))
        parts.append("## 返信\n\n" + "\n\n".join(blocks))
    return save_markdown(
        title, st.get("url") or url, ["mastodon", "sns"], "\n\n".join(parts), output_dir,
        author=acct.get("acct"), published_at=st.get("created_at"),
    )
