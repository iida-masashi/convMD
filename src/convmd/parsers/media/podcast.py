"""Podcast RSS fetcher — downloads each episode's MP3 and routes to the audio parser."""

from __future__ import annotations

import logging
import re
import tempfile
from pathlib import Path
from urllib.parse import urlparse
from xml.etree import ElementTree as ET

from convmd.core.http import download_binary, get_html
from convmd.core.utils import sanitize_filename

logger = logging.getLogger(__name__)

_AUDIO_SUFFIXES = {".mp3", ".m4a", ".wav", ".ogg", ".aac", ".flac", ".mp4"}


def _is_rss(text: str) -> bool:
    head = text.lstrip()[:200].lower()
    return "<rss" in head or "<feed" in head


def _local_tag(tag: str) -> str:
    return tag.split("}")[-1] if "}" in tag else tag


def _episode_entries(rss_text: str, limit: int) -> list[tuple[str, str]]:
    """Return ``[(episode_title, audio_url), ...]`` from an RSS or Atom feed."""
    try:
        root = ET.fromstring(rss_text)
    except ET.ParseError as e:
        logger.error(f"Failed to parse RSS: {e}")
        return []

    out: list[tuple[str, str]] = []
    for item in root.iter():
        if _local_tag(item.tag) not in ("item", "entry"):
            continue
        title = "episode"
        audio_url: str | None = None
        for child in item:
            ctag = _local_tag(child.tag)
            if ctag == "title" and child.text and child.text.strip():
                title = child.text.strip()
            elif ctag == "enclosure":
                audio_url = child.attrib.get("url") or audio_url
            elif ctag == "link" and child.attrib.get("rel") == "enclosure":
                audio_url = child.attrib.get("href") or audio_url
        if audio_url:
            out.append((title, audio_url))
        if len(out) >= limit:
            break
    return out


def convert_podcast(url: str, output_dir: Path, *, limit: int = 1) -> Path | None:
    """Fetch up to ``limit`` recent podcast episodes and transcribe them."""
    text = get_html(url)
    if not text or not _is_rss(text):
        logger.warning(f"URL does not appear to be an RSS feed: {url}")
        return None

    entries = _episode_entries(text, limit)
    if not entries:
        logger.warning(f"No episodes found in RSS at {url}")
        return None

    from convmd.parsers.media.audio import convert_audio_file

    last_path: Path | None = None
    for ep_title, mp3_url in entries:
        safe = sanitize_filename(ep_title)
        suffix = Path(urlparse(mp3_url).path).suffix.lower()
        if suffix not in _AUDIO_SUFFIXES:
            suffix = ".mp3"
        with tempfile.TemporaryDirectory() as tmp:
            local = Path(tmp) / re.sub(r'[\\/*?:"<>|]', "", safe + suffix)
            if not download_binary(mp3_url, local):
                logger.warning(f"Failed to download episode {ep_title}: {mp3_url}")
                continue
            result = convert_audio_file(
                local,
                output_dir,
                source_url=mp3_url,
                title=ep_title,
            )
            if result:
                last_path = result
    return last_path
