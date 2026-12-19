"""Coverage tests for the Medium parser (public convert_medium only)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from convmd.parsers.media import medium

HTML = (
    "<html><head><title>My Post</title></head><body><article><h1>My Post</h1>"
    + "".join(f"<p>Paragraph number {i} with enough words to be extracted.</p>" for i in range(20))
    + "</article></body></html>"
)


def test_convert_medium_empty_html_returns_none(tmp_path: Path):
    with patch("convmd.parsers.media.medium.get_html", return_value=""):
        assert medium.convert_medium("https://medium.com/@a/x", tmp_path) is None
    assert list(tmp_path.iterdir()) == []


def test_convert_medium_none_html_returns_none(tmp_path: Path):
    with patch("convmd.parsers.media.medium.get_html", return_value=None):
        assert medium.convert_medium("https://medium.com/@a/x", tmp_path) is None


def test_convert_medium_saves_markdown_with_tags(tmp_path: Path):
    url = "https://medium.com/@a/my-post-123"
    with patch("convmd.parsers.media.medium.get_html", return_value=HTML):
        out = medium.convert_medium(url, tmp_path)
    assert out is not None and out.exists()
    assert out.suffix == ".md"
    text = out.read_text(encoding="utf-8")
    assert text.startswith("---")
    assert url in text
    assert "medium" in text and "blog" in text
    assert "Paragraph number 3" in text


def test_convert_medium_passes_extracted_body_through_image_processing(tmp_path: Path):
    url = "https://medium.com/@a/p"
    with (
        patch("convmd.parsers.media.medium.get_html", return_value="<p>x</p>"),
        patch("convmd.parsers.media.medium.extract_article", return_value=("RAW BODY", "Title X")),
        patch("convmd.parsers.media.medium.process_images", return_value="PROCESSED BODY") as pi,
    ):
        out = medium.convert_medium(url, tmp_path)
    pi.assert_called_once_with("RAW BODY", url, tmp_path)
    text = out.read_text(encoding="utf-8")
    assert "Title X" in text
    assert "PROCESSED BODY" in text
    assert "RAW BODY" not in text
