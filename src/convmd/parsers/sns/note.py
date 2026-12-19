"""note.com fetcher: creator profile (all notes) and single article.

Single-article URLs (``https://note.com/<urlname>/n/<key>``) are fetched via
the same ``/api/v3/notes/<key>`` endpoint the creator listing uses, so the
body is the article HTML itself rather than a generic web extraction.
Paid/limited notes only expose the free part through this endpoint; that is
recorded in frontmatter (``note_price`` / ``note_limited``) and a banner line
so a truncated body is never mistaken for the full text.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

from markdownify import markdownify as md

from convmd.core.http import get_json
from convmd.core.utils import generate_frontmatter, sanitize_filename, unique_output_path

logger = logging.getLogger(__name__)

_NOTE_KEY_RE = re.compile(r"/n/(n[0-9a-zA-Z]+)")


def extract_note_key(url: str) -> str | None:
    """Return the note key from a single-article URL, or None."""
    m = _NOTE_KEY_RE.search(url)
    return m.group(1) if m else None


def _clean_body_html(html_body: str) -> str:
    """Normalize note-specific markup before Markdown conversion.

    - ``<table-of-contents>`` placeholders are dropped (headings remain).
    - Embedded-content figures (``data-src``) become plain links so the
      reference survives instead of vanishing.
    """
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        return html_body
    soup = BeautifulSoup(html_body, "html.parser")
    for toc in soup.find_all("table-of-contents"):
        toc.decompose()
    for figure in soup.find_all("figure"):
        src = figure.get("data-src")
        if src and not figure.find("img"):
            link = soup.new_tag("a", href=str(src))
            link.string = str(src)
            paragraph = soup.new_tag("p")
            paragraph.append(link)
            figure.replace_with(paragraph)
    return str(soup)


def _note_author(data: dict[str, Any], urlname: str) -> tuple[str, str | None]:
    user = data.get("user") or {}
    author_urlname = urlname or user.get("urlname") or ""
    return author_urlname, user.get("nickname") or author_urlname or None


def _note_url(data: dict[str, Any], author_urlname: str, key: str) -> str:
    url = data.get("note_url")
    if url:
        return str(url)
    return f"https://note.com/{author_urlname}/n/{key}" if author_urlname else f"https://note.com/n/{key}"


def _note_tags(data: dict[str, Any]) -> list[str]:
    hashtags = [
        str(h.get("hashtag", {}).get("name", "")).lstrip("#")
        for h in data.get("hashtag_notes") or []
        if isinstance(h, dict)
    ]
    return ["sns", "note"] + [t for t in hashtags if t]


def _note_extra(key: str, author_urlname: str, price: Any, limited: bool) -> dict[str, Any]:
    extra: dict[str, Any] = {"note_key": key}
    if author_urlname:
        extra["note_urlname"] = author_urlname
    if price:
        extra["note_price"] = price
    if limited:
        extra["note_limited"] = True
    return extra


def _note_stem(title: str, publish_at: Any) -> str:
    date_prefix = ""
    match = re.match(r"^(\d{4}-\d{2}-\d{2})", str(publish_at))
    if match:
        date_prefix = f"{match.group(1)}-"
    return f"{date_prefix}{sanitize_filename(title)}"


_PAID_BANNER = "> 有料・限定公開記事のため、取得できたのは無料公開部分のみの可能性があります。\n\n"


def _write_note(data: dict[str, Any], output_dir: Path, urlname: str = "") -> Path | None:
    """Write one note API payload (``data`` object) as a Markdown file."""
    key = data.get("key")
    title = data.get("name") or "Untitled"
    html_body = data.get("body") or ""
    if not key or not html_body:
        return None

    author_urlname, author = _note_author(data, urlname)
    note_url = _note_url(data, author_urlname, key)
    publish_at = data.get("publish_at") or data.get("publishAt") or ""
    price = data.get("price") or 0
    limited = bool(data.get("is_limited"))

    frontmatter = generate_frontmatter(
        title=title,
        url=note_url,
        tags=_note_tags(data),
        author=author,
        published_at=publish_at or None,
        cover=data.get("eyecatch") or None,
        extra=_note_extra(key, author_urlname, price, limited),
    )

    md_body = md(_clean_body_html(html_body), heading_style="ATX")
    banner = _PAID_BANNER if price or limited else ""

    file_path = unique_output_path(output_dir, _note_stem(title, publish_at), note_url)
    file_path.write_text(frontmatter + banner + md_body, encoding="utf-8")
    logger.info(f"Converted note: {file_path.name}")
    return file_path


def convert_note_article(url: str, output_dir: Path) -> Path | None:
    """Fetch a single note.com article URL and write it as Markdown."""
    key = extract_note_key(url)
    if not key:
        logger.warning(f"Not a note.com article URL (no /n/<key>): {url}")
        return None
    note_data = get_json(f"https://note.com/api/v3/notes/{key}")
    if not note_data or "data" not in note_data:
        logger.error(f"Failed to fetch note article {key} ({url})")
        return None
    return _write_note(note_data["data"], output_dir)


def convert_note_com(urlname: str, output_dir: Path) -> Path | None:
    """Fetch all notes from a note.com creator and write them as Markdown files."""
    user_dir = output_dir / f"note_{sanitize_filename(urlname)}"
    user_dir.mkdir(parents=True, exist_ok=True)

    page = 1
    all_notes: list[dict] = []

    logger.info(f"Fetching note list for {urlname}...")
    while True:
        url = f"https://note.com/api/v2/creators/{urlname}/contents?kind=note&page={page}"
        data = get_json(url)
        if not data or "data" not in data or "contents" not in data["data"]:
            logger.warning("Failed to fetch notes or reached the end.")
            break

        notes = data["data"]["contents"]
        if not notes:
            break
        all_notes.extend(notes)
        if data["data"].get("isLastPage"):
            break
        page += 1

    if not all_notes:
        logger.warning(f"No notes found for creator {urlname}.")
        return None

    logger.info(f"Found {len(all_notes)} notes. Starting conversion...")
    for note in all_notes:
        key = note.get("key")
        title = note.get("name", "Untitled")
        if not key:
            continue
        try:
            note_data = get_json(f"https://note.com/api/v3/notes/{key}")
            if not note_data or "data" not in note_data:
                continue
            payload = dict(note_data["data"])
            # Listing carries publishAt; detail carries publish_at. Keep both.
            payload.setdefault("publish_at", note.get("publishAt", ""))
            payload.setdefault("name", title)
            payload.setdefault("key", key)
            _write_note(payload, user_dir, urlname=urlname)
        except Exception as e:
            logger.error(f"Error converting note {key} ({title}): {e}")

    logger.info(f"Saved note articles to {user_dir}")
    return user_dir
