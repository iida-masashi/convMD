"""Extra coverage for parsers/common.py (html_to_markdown, quote)."""

import pytest

from convmd.parsers import common


def test_html_to_markdown_basic_and_collapses_blank_lines():
    out = common.html_to_markdown("<p>one</p><p>two</p><p><strong>bold</strong></p>")
    assert "one" in out and "two" in out and "**bold**" in out
    assert "\n\n\n" not in out
    assert out == out.strip()


@pytest.mark.parametrize("empty", ["", None])
def test_html_to_markdown_empty(empty):
    assert common.html_to_markdown(empty) == ""


def test_html_to_markdown_link():
    assert "[x](https://e.test/)" in common.html_to_markdown('<a href="https://e.test/">x</a>')


def test_quote_depth_zero_is_identity():
    assert common.quote("a\nb") == "a\nb"


def test_quote_depth_prefixes_and_blank_lines_have_trimmed_prefix():
    assert common.quote("a\n\nb", depth=2) == "> > a\n> >\n> > b"


def test_quote_empty_text():
    assert common.quote("", depth=1) == ""


def test_save_markdown_creates_dir_and_strips_trailing_whitespace(tmp_path):
    out = tmp_path / "nested" / "dir"
    path = common.save_markdown("題名", "https://e.test/a", ["t1"], "body\n\n\n", out)
    text = path.read_text(encoding="utf-8")
    assert path.parent == out and path.suffix == ".md"
    assert text.startswith("---\n") and "https://e.test/a" in text
    assert text.endswith("body\n") and not text.endswith("\n\n")
