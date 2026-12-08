"""Bluesky post thread (``bsky.app/profile/<handle>/post/<rkey>``) via the public AppView API."""

from __future__ import annotations

import logging
import re
import urllib.parse
from pathlib import Path

from convmd.core.http import get_json
from convmd.parsers.common import save_markdown

logger = logging.getLogger(__name__)

_API = "https://public.api.bsky.app/xrpc"
_POST_RE = re.compile(r"^/profile/([^/]+)/post/([A-Za-z0-9]+)")
_MAX_REPLIES = 100


def _embed_lines(post: dict) -> list[str]:
    out: list[str] = []
    emb = post.get("embed") or {}
    kind = emb.get("$type", "")
    if kind.startswith("app.bsky.embed.images"):
        for img in emb.get("images", []):
            out.append(f"（画像: {img.get('alt') or '代替テキストなし'}）")
    elif kind.startswith("app.bsky.embed.external"):
        ext = emb.get("external", {})
        out.append(f"リンク: [{ext.get('title') or ext.get('uri')}]({ext.get('uri')})")
    elif kind.startswith("app.bsky.embed.record"):
        rec = emb.get("record", {})
        rec = rec.get("record", rec)  # recordWithMedia nests one level deeper
        val = rec.get("value") or {}
        who = (rec.get("author") or {}).get("handle")
        if val.get("text"):
            out.append(f"引用 @{who}: {val['text']}")
    return out


def _render_post(post: dict) -> str:
    a = post.get("author", {})
    rec = post.get("record", {})
    name = a.get("displayName") or a.get("handle", "?")
    head = f"**{name}** (@{a.get('handle', '?')}) {rec.get('createdAt', '')}"
    text = rec.get("text", "")
    stats = f"♥{post.get('likeCount', 0)} 🔁{post.get('repostCount', 0)} 💬{post.get('replyCount', 0)}"
    return "\n".join([head, "", text, *_embed_lines(post), "", stats]).strip()


def _walk_replies(node: dict, depth: int, out: list[tuple[int, dict]]) -> None:
    for r in node.get("replies") or []:
        if len(out) >= _MAX_REPLIES:
            return
        post = r.get("post")
        if post:  # blocked / not-found replies have no "post"
            out.append((depth, post))
            _walk_replies(r, depth + 1, out)


def convert_bluesky(url: str, output_dir: Path) -> Path | None:
    parsed = urllib.parse.urlparse(url)
    m = _POST_RE.match(parsed.path)
    if not m:
        logger.warning(f"Unsupported Bluesky URL (expected /profile/<handle>/post/<id>): {url}")
        return None
    actor, rkey = m.group(1), m.group(2)
    if actor.startswith("did:"):
        did = actor
    else:
        res = get_json(f"{_API}/com.atproto.identity.resolveHandle?handle={urllib.parse.quote(actor)}")
        did = (res or {}).get("did")
        if not did:
            logger.error(f"Could not resolve Bluesky handle: {actor}")
            return None
    uri = f"at://{did}/app.bsky.feed.post/{rkey}"
    data = get_json(f"{_API}/app.bsky.feed.getPostThread?uri={urllib.parse.quote(uri, safe='')}&depth=10&parentHeight=10")
    thread = (data or {}).get("thread") or {}
    post = thread.get("post")
    if not post:
        logger.error(f"Bluesky thread not available (deleted, blocked or private): {url}")
        return None

    parents: list[dict] = []
    p = thread.get("parent")
    while p and p.get("post"):
        parents.append(p["post"])
        p = p.get("parent")
    parents.reverse()
    replies: list[tuple[int, dict]] = []
    _walk_replies(thread, 0, replies)

    author = post.get("author", {})
    text = (post.get("record") or {}).get("text", "")
    title = f"Bluesky @{author.get('handle', actor)}: {text[:40].strip()}".strip()
    perma = f"https://bsky.app/profile/{author.get('handle', actor)}/post/{rkey}"
    parts: list[str] = []
    if parents:
        parts.append("## 返信先\n\n" + "\n\n".join(_render_post(x) for x in parents))
    parts.append("## 投稿\n\n" + _render_post(post))
    if replies:
        parts.append(
            "## 返信\n\n"
            + "\n\n".join("\n".join("  " * d + ln if ln else "" for ln in _render_post(r).splitlines()) for d, r in replies)
        )
    return save_markdown(title, perma, ["bluesky", "sns"], "\n\n".join(parts), output_dir, author=author.get("handle"))
