"""Frontmatter generation and filename sanitization helpers."""

from __future__ import annotations

import json
import re
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

from convmd.core.frontmatter import read_frontmatter_scalar


def _yaml_format(value: Any, indent: int = 0) -> str:
    """Helper to format values as basic YAML without external libraries."""
    padding = " " * indent
    if isinstance(value, Mapping):
        if not value:
            return "{}"
        lines: list[str] = []
        for k, v in value.items():
            if isinstance(v, (list, tuple, Mapping)) and v:
                lines.append(f"\n{padding}  {k}:{_yaml_format(v, indent + 2)}")
            else:
                lines.append(f"\n{padding}  {k}: {_yaml_format(v, indent + 2)}")
        return "".join(lines)
    if isinstance(value, (list, tuple)):
        if not value:
            return "[]"
        items = [
            f"\n{padding}  -{_yaml_format(v, indent + 2)}"
            if isinstance(v, Mapping) and v
            else f"\n{padding}  - {_yaml_format(v, indent + 2).strip()}"
            for v in value
        ]
        return "".join(items)
    elif isinstance(value, str):
        # Fall back to json.dumps for safe quote escaping
        return json.dumps(value, ensure_ascii=False)
    elif isinstance(value, bool):
        return "true" if value else "false"
    elif value is None:
        return "null"
    else:
        return str(value)

def _convmd_version() -> str:
    from importlib.metadata import PackageNotFoundError, version

    for dist in ("convmd-cli", "convmd"):
        try:
            return version(dist)
        except PackageNotFoundError:
            continue
    return "0.1.0"


def generate_frontmatter(
    title: str,
    url: str,
    tags: Sequence[str] | None = None,
    *,
    extra: Mapping[str, Any] | None = None,
    author: str | None = None,
    published_at: str | None = None,
    reading_time_min: int | None = None,
    excerpt: str | None = None,
    cover: str | None = None,
) -> str:
    """Generate Obsidian-compatible YAML frontmatter.

    Backwards-compatible signature: title/url/tags positional usage is preserved.
    Optional keyword-only metadata (author, published_at, reading_time_min, excerpt, cover,
    plus arbitrary ``extra`` dict) is appended when provided.
    """
    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    extra_map: dict[str, Any] = dict(extra) if extra else {}
    # Provenance/evidence schema v1: core keys are always emitted (existing
    # names preserved); callers may override values via ``extra`` and may add
    # arbitrary additional keys.
    core: dict[str, Any] = {
        "schema_version": 1,
        "convmd_version": _convmd_version(),
        "extraction": extra_map.pop("extraction", "direct"),
        "evidence_type": extra_map.pop("evidence_type", "unspecified"),
        "quality_score": extra_map.pop("quality_score", None),
        "quality_flags": extra_map.pop("quality_flags", []),
        "ocr_engine": extra_map.pop("ocr_engine", None),
        "external_service": extra_map.pop("external_service", None),
        "paid_service_used": extra_map.pop("paid_service_used", False),
    }

    lines = [
        "---",
        f"title: {_yaml_format(title)}",
        f"source: {_yaml_format(url)}",
        f"created_at: {_yaml_format(date_str)}",
    ]

    if tags:
        lines.append(f"tags:{_yaml_format(tags)}")
    else:
        lines.append("tags: []")

    emitted_keys = {"title", "source", "created_at", "tags"}
    if author:
        lines.append(f"author: {_yaml_format(author)}")
        emitted_keys.add("author")
    if published_at:
        lines.append(f"published_at: {_yaml_format(published_at)}")
        emitted_keys.add("published_at")
    if reading_time_min is not None:
        lines.append(f"reading_time_min: {reading_time_min}")
        emitted_keys.add("reading_time_min")
    if excerpt:
        lines.append(f"excerpt: {_yaml_format(excerpt)}")
        emitted_keys.add("excerpt")
    if cover:
        lines.append(f"cover: {_yaml_format(cover)}")
        emitted_keys.add("cover")

    for key, val in {**core, **extra_map}.items():
        if key in emitted_keys:
            continue
        emitted_keys.add(key)
        if isinstance(val, (list, tuple, Mapping)) and val:
            lines.append(f"{key}:{_yaml_format(val)}")
        else:
            lines.append(f"{key}: {_yaml_format(val)}")

    lines.append("---\n\n")
    return "\n".join(lines)


def sanitize_filename(title: str, max_bytes: int = 200) -> str:
    """Sanitize a string for use as a filename across Windows/Linux/macOS.

    Ensures the sanitized name does not exceed `max_bytes` in UTF-8 encoding
    to prevent filesystem errors on Linux (ext4 255-byte limit) while stripping
    invalid characters for Windows.
    """
    safe_title = re.sub(r'[\x00-\x1f\\/*?:"<>|]', "", title).strip(" .")
    if not safe_title:
        return "Untitled"

    encoded = safe_title.encode("utf-8")
    if len(encoded) > max_bytes:
        safe_title = encoded[:max_bytes].decode("utf-8", errors="ignore").rstrip(" .")

    return safe_title if safe_title else "Untitled"


_OUTPUT_PATH_LOCK = threading.Lock()
_RESERVED_PATHS: dict[Path, str] = {}
_RESERVED_SUBDIRS: dict[Path, str] = {}


_TRACKING = threading.local()


@contextmanager
def track_outputs() -> Iterator[list[Path]]:
    """Collect the paths ``unique_output_path`` hands out on this thread inside the block.

    Lets a parallel batch tell which target wrote a file when its parser returns None.
    """
    previous = getattr(_TRACKING, "paths", None)
    paths: list[Path] = []
    _TRACKING.paths = paths
    try:
        yield paths
    finally:
        _TRACKING.paths = previous


def unique_output_path(output_dir: Path, safe_title: str, source_url: str) -> Path:
    """Return ``output_dir/<safe_title>.md`` unless that file belongs to a different source.

    Different pages often share a title (e.g. every page of a stock-data site), and
    writing them to the same path silently overwrites earlier results. A file whose
    frontmatter ``source:`` equals ``source_url`` is reused (re-fetching updates it);
    otherwise a numbered suffix ``_2``, ``_3``, ... is appended.
    """
    with _OUTPUT_PATH_LOCK:
        output_dir.mkdir(parents=True, exist_ok=True)
        candidate = output_dir / f"{safe_title}.md"
        n = 2
        while True:
            resolved = candidate.resolve()
            if candidate.exists():
                if read_frontmatter_scalar(candidate, "source") == source_url:
                    break
            elif resolved in _RESERVED_PATHS:
                if _RESERVED_PATHS[resolved] == source_url:
                    break
            else:
                break
            candidate = output_dir / f"{safe_title}_{n}.md"
            n += 1
        _RESERVED_PATHS[candidate.resolve()] = source_url
        tracked = getattr(_TRACKING, "paths", None)
        if tracked is not None:
            tracked.append(candidate)
        return candidate


def _subdir_source(subdir: Path) -> str | None:
    """Return the ``source:`` of a per-item directory's Markdown file, or None."""
    md_inside = subdir / f"{subdir.name}.md"
    if md_inside.exists():
        return read_frontmatter_scalar(md_inside, "source")
    md_sibling = subdir.parent / f"{subdir.name}.md"
    if md_sibling.exists():
        return read_frontmatter_scalar(md_sibling, "source")
    return None


def unique_output_subdir(output_dir: Path, safe_title: str, source_url: str) -> Path:
    """Return ``output_dir/<safe_title>`` unless that folder belongs to a different source."""
    with _OUTPUT_PATH_LOCK:
        output_dir.mkdir(parents=True, exist_ok=True)
        candidate = output_dir / safe_title
        n = 2
        while True:
            resolved = candidate.resolve()
            sibling_md = output_dir / f"{candidate.name}.md"
            if candidate.exists() or sibling_md.exists():
                if _subdir_source(candidate) == source_url:
                    break
            elif resolved in _RESERVED_SUBDIRS:
                if _RESERVED_SUBDIRS[resolved] == source_url:
                    break
            else:
                break
            candidate = output_dir / f"{safe_title}_{n}"
            n += 1
        _RESERVED_SUBDIRS[candidate.resolve()] = source_url
        return candidate


def body_text(markdown: str) -> str:
    """Strip a leading YAML frontmatter block and surrounding whitespace."""
    if markdown.startswith("---"):
        end = markdown.find("\n---", 3)
        if end != -1:
            markdown = markdown[end + 4 :]
    return markdown.strip()


def estimate_reading_time(text: str, *, cjk_chars_per_min: int = 1000, latin_words_per_min: int = 250) -> int:
    """Rough reading-time estimator. CJK chars and non-CJK words are weighted separately."""
    cjk = sum(1 for c in text if "぀" <= c <= "ヿ" or "一" <= c <= "鿿")
    rest = re.findall(r"[A-Za-z0-9]+", text)
    minutes = cjk / cjk_chars_per_min + len(rest) / latin_words_per_min
    return max(1, int(round(minutes)))


def format_seconds_as_timestamp(seconds: float) -> str:
    """Format seconds as ``MM:SS`` or ``H:MM:SS`` for transcript/subtitle timestamps."""
    mins, secs = divmod(int(seconds), 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"
