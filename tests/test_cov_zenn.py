"""Coverage tests for the Zenn parser."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from convmd.parsers.media import zenn


def _patch_api(data):
    return patch("convmd.parsers.media.zenn.get_json", return_value=data)


def test_fetch_zenn_api_builds_url():
    with patch("convmd.parsers.media.zenn.get_json", return_value={"ok": 1}) as m:
        assert zenn.fetch_zenn_api("articles/abc") == {"ok": 1}
    m.assert_called_once_with("https://zenn.dev/api/articles/abc")


def test_article_markdown_body_and_tags(tmp_path: Path):
    data = {
        "article": {
            "title": "テスト記事",
            "body_markdown": "# Hello\n\nbody text",
            "topics": [{"name": "python"}, {"name": ""}, {}],
        }
    }
    with _patch_api(data):
        out = zenn.convert_zenn_article("alice", "slug1", tmp_path)
    assert out is not None and out.exists()
    text = out.read_text(encoding="utf-8")
    assert "テスト記事" in text
    assert "https://zenn.dev/alice/articles/slug1" in text
    assert "body text" in text
    assert "python" in text and "zenn" in text


def test_article_falls_back_to_body_html(tmp_path: Path):
    data = {"article": {"title": "T", "body_markdown": "", "body_html": "<h2>Sec</h2><p>para</p>"}}
    with _patch_api(data):
        out = zenn.convert_zenn_article("u", "s", tmp_path)
    text = out.read_text(encoding="utf-8")
    assert "## Sec" in text
    assert "para" in text


def test_article_without_content_uses_placeholder(tmp_path: Path):
    with _patch_api({"article": {}}):
        out = zenn.convert_zenn_article("u", "s", tmp_path)
    text = out.read_text(encoding="utf-8")
    assert "No content could be extracted." in text
    assert "Untitled" in text


def test_article_api_failure_returns_none(tmp_path: Path):
    for bad in (None, {}, {"other": 1}):
        with _patch_api(bad):
            assert zenn.convert_zenn_article("u", "s", tmp_path) is None
    assert list(tmp_path.iterdir()) == []


def test_convert_zenn_routes_article_url_and_strips_query(tmp_path: Path):
    with patch.object(zenn, "convert_zenn_article", return_value=tmp_path / "x.md") as m:
        result = zenn.convert_zenn("https://zenn.dev/alice/articles/slug1/?a=1#frag", tmp_path)
    assert result == tmp_path / "x.md"
    m.assert_called_once_with("alice", "slug1", tmp_path)


def test_convert_zenn_unsupported_url_returns_none(tmp_path: Path):
    with patch.object(zenn, "convert_zenn_article") as m:
        assert zenn.convert_zenn("https://zenn.dev/alice", tmp_path) is None
        assert zenn.convert_zenn("https://zenn.dev/alice/books/x", tmp_path) is None
    m.assert_not_called()
