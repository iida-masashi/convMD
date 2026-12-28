"""The one-off scripts emit the shared provenance frontmatter (schema v1)."""

import importlib.util
from pathlib import Path

from convmd.core.frontmatter import parse_frontmatter

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "yt_subs_to_md.py"


def _load():
    spec = importlib.util.spec_from_file_location("yt_subs_to_md", _SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_caption_markdown_frontmatter():
    fm, body = parse_frontmatter(_load().build_md('A "B": C', "https://youtu.be/x", "text", "ch"))
    assert fm["schema_version"] == 1
    assert fm["title"] == 'A "B": C'
    assert fm["source"] == "https://youtu.be/x"
    assert fm["evidence_type"] == "auto_caption"
    assert fm["tags"] == ["youtube", "transcript", "自動字幕", "ch"]
    assert "text" in body


def test_stub_markdown_frontmatter():
    meta = {"title": "T", "webpage_url": "https://youtu.be/x", "upload_date": "20260102"}
    fm, _ = parse_frontmatter(_load().build_stub_md(meta, "ch"))
    assert fm["schema_version"] == 1
    assert fm["evidence_type"] == "metadata_only"
    assert str(fm["upload_date"]) == "2026-01-02"
    assert fm["created_at"]
