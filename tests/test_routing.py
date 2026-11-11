"""Routing tests — patch at module level to bypass closure binding in routing._build_routes."""

from unittest.mock import patch

import convmd.routing as routing
from convmd.cli_args import RunConfig


def _cfg(tmp_path):
    return RunConfig(target="x", output_dir=tmp_path)


def setup_function(_func):
    # Reset cache between tests so patched handlers take effect.
    routing._routes_cache = None


def teardown_function(_func):
    routing._routes_cache = None


def test_route_for_github(tmp_path):
    with patch("convmd.parsers.sns.github.convert_github") as m:
        routing.dispatch_url("https://github.com/x/y", tmp_path, _cfg(tmp_path))
    m.assert_called_once()


def test_route_for_youtube(tmp_path):
    with patch("convmd.parsers.sns.youtube.convert_youtube") as m:
        routing.dispatch_url(
            "https://www.youtube.com/watch?v=abcdefghijk", tmp_path, _cfg(tmp_path)
        )
    m.assert_called_once()


def test_route_for_kokusho_passes_bilingual(tmp_path):
    cfg = RunConfig(target="x", output_dir=tmp_path, bilingual=True)
    with patch("convmd.parsers.media.kokusho.convert_kokusho") as m:
        routing.dispatch_url("https://kokusho.nijl.ac.jp/biblio/1/", tmp_path, cfg)
    assert m.called
    assert m.call_args.kwargs.get("bilingual") is True


def test_route_fallback(tmp_path):
    with patch("convmd.parsers.general.convert_general_website") as m:
        routing.dispatch_url("https://example.com/article", tmp_path, _cfg(tmp_path))
    m.assert_called_once()


def test_routes_buildable():
    routes = routing._build_routes()
    assert len(routes) > 5


def test_has_domain_is_not_substring_match():
    """'x.com' が vistex.com 等に誤一致して X(Grok) 経路へ流れた事故の回帰テスト。"""
    from urllib.parse import urlparse

    x = routing._has_domain("x.com", "twitter.com")
    for url in ("https://www.vistex.com/solutions/a", "https://assets.vistex.com/a.pdf", "https://latex.com/"):
        assert not x(urlparse(url)), url
    for url in ("https://x.com/foo", "https://www.x.com/foo", "https://mobile.twitter.com/a"):
        assert x(urlparse(url)), url


def test_non_html_routes_do_not_trigger_ai_fallback(tmp_path):
    """IIIF, multi-file note/qiita, YouTube, X, and Podcast must not trigger HTML LLM fallback."""
    cfg = _cfg(tmp_path)
    with (
        patch("convmd.parsers.media.ndl.convert_ndl", return_value=None),
        patch("convmd.parsers.sns.note.convert_note_com", return_value=tmp_path),
        patch("convmd.parsers.sns.youtube.convert_youtube", return_value=None),
        patch("convmd.core.llm_extractor.extract_with_llm") as mock_llm,
    ):
        routing.dispatch_url("https://dl.ndl.go.jp/pid/1234567", tmp_path, cfg)
        routing.dispatch_url("https://note.com/somecreator", tmp_path, cfg)
        routing.dispatch_url("https://www.youtube.com/watch?v=abcdefghijk", tmp_path, cfg)
    mock_llm.assert_not_called()


def test_twitter_reserved_and_status_routing(tmp_path):
    cfg = _cfg(tmp_path)
    with patch("convmd.parsers.sns.grok.convert_grok") as mock_grok:
        assert routing.dispatch_url("https://x.com/search?q=foo", tmp_path, cfg) is None
        mock_grok.assert_not_called()

        routing.dispatch_url("https://x.com/someuser/status/987654321", tmp_path, cfg)
        mock_grok.assert_called_once_with("someuser", tmp_path, status_id="987654321")


def test_extensionless_pdf_url_routes_to_office(tmp_path):
    from convmd.core.http import _DETECTED_PDF_BYTES

    url = "https://example.com/download?id=42"
    _DETECTED_PDF_BYTES[url] = b"%PDF-1.4 dummy"
    with (
        patch("convmd.parsers.general.fetch_html", return_value=None),
        patch("convmd.parsers.office.convert_office_file", return_value=tmp_path / "doc.md") as mock_office,
    ):
        out = routing.dispatch_url(url, tmp_path, _cfg(tmp_path))
    assert out == tmp_path / "doc.md"
    mock_office.assert_called_once()
