"""Characterization tests pinning extract_with_llm behaviour before refactoring."""

import logging
from unittest.mock import MagicMock, patch

from convmd.core.llm_extractor import extract_with_llm


def _client(text: str | None, parsed: object = None) -> MagicMock:
    client = MagicMock()
    response = MagicMock()
    response.parsed = parsed
    response.text = text
    client.models.generate_content.return_value = response
    return client


@patch("convmd.core.gemini.get_client", return_value=None)
def test_no_client_returns_none(_gc, tmp_path):
    assert extract_with_llm("x", tmp_path) is None
    assert list(tmp_path.iterdir()) == []


@patch("convmd.core.gemini.get_client")
def test_unparseable_response_returns_none(gc, tmp_path):
    gc.return_value = _client("not json at all")
    assert extract_with_llm("x", tmp_path) is None
    assert list(tmp_path.iterdir()) == []


@patch("convmd.core.gemini.get_client")
def test_empty_content_warns_and_returns_none(gc, tmp_path, caplog):
    gc.return_value = _client('{"title": "T", "content_markdown": ""}')
    with caplog.at_level(logging.WARNING):
        assert extract_with_llm("x", tmp_path) is None
    assert "LLM extraction returned empty content_markdown." in caplog.text
    assert list(tmp_path.iterdir()) == []


@patch("convmd.core.gemini.get_client")
def test_unverified_numbers_warning_caution_and_frontmatter(gc, tmp_path, caplog):
    gc.return_value = _client(
        '{"title": "N", "author": "A", "date": "2026-01-01", '
        '"content_markdown": "Value 98765 and 12345.", "tags": ["x", "", "ai_extract"], '
        '"custom": "v", "nothing": null, "source": "evil"}'
    )
    with caplog.at_level(logging.WARNING):
        path = extract_with_llm("source has 12345 only", tmp_path, url="http://e.com/a")
    assert path is not None
    text = path.read_text(encoding="utf-8")
    assert "1 number(s) in the AI extract were not found in the source: 98765" in caplog.text
    assert "unverified_numbers" in text and "98765" in text
    assert "> [!CAUTION] AI抽出\n> 本文中の数値1件が元ページに見つかりませんでした" in text
    assert "# N\n\n> [!CAUTION]" in text
    assert 'author: "A"' in text and "2026-01-01" in text
    assert "custom" in text and "nothing" not in text
    assert "evil" not in text
    assert text.count("ai_extract") >= 1
    assert text.rstrip().endswith("Value 98765 and 12345.")


@patch("convmd.core.gemini.get_client")
def test_verified_numbers_have_no_caution(gc, tmp_path):
    gc.return_value = _client('{"title": "V", "content_markdown": "Has 12345."}')
    path = extract_with_llm("12345", tmp_path)
    assert path is not None
    text = path.read_text(encoding="utf-8")
    assert "CAUTION" not in text and "unverified_numbers" not in text
    assert "Untitled" not in text


@patch("convmd.core.gemini.get_client")
def test_untitled_and_generate_exception(gc, tmp_path):
    gc.return_value = _client('{"content_markdown": "Body"}')
    path = extract_with_llm("s", tmp_path / "sub")
    assert path is not None and path.name == "Untitled AI Extract.md"
    gc.return_value.models.generate_content.side_effect = RuntimeError("boom")
    assert extract_with_llm("s", tmp_path) is None
