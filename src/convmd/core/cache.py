"""SQLite-backed fetch cache for ETag / Last-Modified + content-hash diffing."""

from __future__ import annotations

import difflib
import hashlib
import logging
import re
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

logger = logging.getLogger(__name__)

_DB_NAME = ".convmd.db"

_SCHEMA = """\
CREATE TABLE IF NOT EXISTS fetches (
    url TEXT PRIMARY KEY,
    content_hash TEXT,
    etag TEXT,
    last_modified TEXT,
    fetched_at TEXT,
    output_path TEXT,
    body TEXT,
    processed_key TEXT
);
"""

# ``processed_key`` values for a file whose AI steps have not succeeded yet.
PENDING = "pending"  # new content, first attempt
RETRY = "retry"  # unchanged content, being attempted again

_LOCK = threading.Lock()  # batch workers share one database file


@dataclass(frozen=True)
class CachedPage:
    """What is needed to revalidate a page: its HTTP validators and where it was saved."""

    etag: str | None
    last_modified: str | None
    output_path: Path
    settings: str


def _db_path(output_dir: Path) -> Path:
    return output_dir / _DB_NAME


@contextmanager
def _conn(output_dir: Path) -> Iterator[sqlite3.Connection]:
    output_dir.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        conn = sqlite3.connect(_db_path(output_dir))
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(_SCHEMA)
            columns = {row[1] for row in conn.execute("PRAGMA table_info(fetches)")}
            if "processed_key" not in columns:  # database written by an older version
                conn.execute("ALTER TABLE fetches ADD COLUMN processed_key TEXT")
            yield conn
            conn.commit()
        finally:
            conn.close()


_CREATED_AT_RE = re.compile(r"^created_at:\s*.*?\r?\n", re.MULTILINE)


def normalize_for_hash(text: str) -> str:
    """Strip dynamic ``created_at:`` from leading YAML frontmatter before hashing/diffing."""
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            fm = _CREATED_AT_RE.sub("", text[: end + 4])
            return fm + text[end + 4 :]
    return text


def hash_text(text: str) -> str:
    return hashlib.sha256(normalize_for_hash(text).encode("utf-8")).hexdigest()


def get_page(output_dir: Path, url: str) -> CachedPage | None:
    """Return the validators saved by ``record_page`` for a page URL, or None."""
    if not _db_path(output_dir).exists():
        return None
    with _conn(output_dir) as c:
        row = c.execute(
            "SELECT etag, last_modified, output_path, processed_key FROM fetches WHERE url = ?",
            (url,),
        ).fetchone()
    if not row or not row[2]:
        return None
    return CachedPage(row[0], row[1], Path(row[2]), row[3] or "")


def record_page(output_dir: Path, url: str, page: CachedPage) -> None:
    """Save a page's validators, keyed by URL (file contents are keyed by path)."""
    record(
        output_dir,
        url,
        body="",
        output_path=page.output_path,
        etag=page.etag,
        last_modified=page.last_modified,
        processed_key=page.settings,
    )


def get_processed_key(output_dir: Path, url: str) -> str | None:
    """Return the AI-step state of a file; None for unknown files and pre-upgrade rows."""
    with _conn(output_dir) as c:
        row = c.execute("SELECT processed_key FROM fetches WHERE url = ?", (url,)).fetchone()
    return row[0] if row else None


def set_processed_key(output_dir: Path, url: str, key: str) -> None:
    with _conn(output_dir) as c:
        c.execute("UPDATE fetches SET processed_key = ? WHERE url = ?", (key, url))


def get_previous(output_dir: Path, url: str) -> tuple[str | None, str | None]:
    """Return ``(content_hash, body)`` for the last successful fetch of URL."""
    with _conn(output_dir) as c:
        row = c.execute(
            "SELECT content_hash, body FROM fetches WHERE url = ?", (url,)
        ).fetchone()
    if not row:
        return None, None
    return row[0], row[1]


def record(
    output_dir: Path,
    url: str,
    *,
    body: str,
    output_path: Path | None,
    etag: str | None,
    last_modified: str | None,
    processed_key: str = "",
) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with _conn(output_dir) as c:
        c.execute(
            "INSERT OR REPLACE INTO fetches "
            "(url, content_hash, etag, last_modified, fetched_at, output_path, body, "
            "processed_key) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                url,
                hash_text(body),
                etag,
                last_modified,
                now,
                str(output_path) if output_path else None,
                body,
                processed_key,
            ),
        )


def diff(previous_body: str, new_body: str, *, url: str) -> str | None:
    """Return a unified diff string, or None if the bodies are identical."""
    norm_prev = normalize_for_hash(previous_body)
    norm_new = normalize_for_hash(new_body)
    if norm_prev == norm_new:
        return None
    diff_lines = difflib.unified_diff(
        norm_prev.splitlines(),
        norm_new.splitlines(),
        fromfile=f"{url} (previous)",
        tofile=f"{url} (current)",
        lineterm="",
    )
    return "\n".join(diff_lines)
