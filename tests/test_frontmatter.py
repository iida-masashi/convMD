"""Tests for the shared frontmatter reader (core/frontmatter.py) and its callers."""

from convmd.core.frontmatter import parse_frontmatter, read_frontmatter_scalar
from convmd.core.utils import generate_frontmatter, unique_output_path


def test_parse_roundtrips_generate_frontmatter_block_tags():
    text = generate_frontmatter("題名: テスト", "https://e.com/a", tags=["x", "y z"]) + "body\n"
    fm, body = parse_frontmatter(text)
    assert fm["title"] == "題名: テスト"
    assert fm["source"] == "https://e.com/a"
    assert fm["tags"] == ["x", "y z"]
    assert body == "body\n"


def test_scalar_reads_quoted_and_unquoted_values(tmp_path):
    p = tmp_path / "a.md"
    p.write_text('---\ntitle: "Hello"\nsource: https://e.com/x\n---\nbody', encoding="utf-8")
    assert read_frontmatter_scalar(p, "title") == "Hello"
    assert read_frontmatter_scalar(p, "source") == "https://e.com/x"
    assert read_frontmatter_scalar(p, "missing") is None


def test_scalar_ignores_body_and_non_frontmatter_files(tmp_path):
    body_only = tmp_path / "b.md"
    body_only.write_text("title: not frontmatter\n", encoding="utf-8")
    assert read_frontmatter_scalar(body_only, "title") is None

    leak = tmp_path / "c.md"
    leak.write_text('---\ntitle: "T"\n---\nsource: https://in-body\n', encoding="utf-8")
    assert read_frontmatter_scalar(leak, "source") is None


def test_scalar_tolerates_truncated_frontmatter_and_missing_file(tmp_path):
    p = tmp_path / "t.md"
    p.write_text('---\ntitle: "Cut', encoding="utf-8")
    assert read_frontmatter_scalar(p, "title") == "Cut"
    assert read_frontmatter_scalar(tmp_path / "nope.md", "title") is None


def test_scalar_key_is_matched_literally(tmp_path):
    p = tmp_path / "k.md"
    p.write_text("---\nsource_x: no\nsource: yes\n---\n", encoding="utf-8")
    assert read_frontmatter_scalar(p, "source") == "yes"
    assert read_frontmatter_scalar(p, "s.urce") is None


def test_unique_output_path_still_keys_off_frontmatter_source(tmp_path):
    first = unique_output_path(tmp_path, "T", "https://a.com")
    first.write_text(generate_frontmatter("T", "https://a.com") + "x", encoding="utf-8")
    assert unique_output_path(tmp_path, "T", "https://a.com") == first
    assert unique_output_path(tmp_path, "T", "https://b.com") != first


def test_get_response_uses_shared_client_and_returns_response_unchecked():
    from unittest.mock import MagicMock, patch

    from convmd.core.http import get_response

    resp = MagicMock(status_code=404)
    client = MagicMock()
    client.get.return_value = resp
    with patch("convmd.core.http.httpx.Client") as m:
        m.return_value.__enter__.return_value = client
        assert get_response("https://e.com/x", timeout=5.0) is resp
    assert m.call_args.kwargs["timeout"] == 5.0
    assert m.call_args.kwargs["follow_redirects"] is True
    client.get.assert_called_once_with("https://e.com/x")
