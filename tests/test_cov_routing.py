"""Additional branch coverage for ``convmd.routing`` (helpers, routes, fallbacks)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlparse

import pytest

import convmd.routing as routing
from convmd.cli_args import RunConfig

GENERAL = "convmd.parsers.general.convert_general_website"
PARALLEL = "convmd.core.parallel_fallback.convert_via_parallel"
LLM = "convmd.core.llm_extractor.extract_with_llm"
GET_HTML = "convmd.core.http.get_html"
POP_PDF = "convmd.core.http.pop_detected_pdf"


def setup_function(_func):
    routing._routes_cache = None


def teardown_function(_func):
    routing._routes_cache = None


def _cfg(tmp_path, **kw):
    kw.setdefault("parallel_fallback", True)
    return RunConfig(target="x", output_dir=tmp_path, **kw)


def _good(tmp_path: Path, name: str = "good.md") -> Path:
    p = tmp_path / name
    p.write_text("---\ntitle: t\n---\n" + "本文" * 100, encoding="utf-8")
    return p


# --- _is_too_small ---


def test_is_too_small_directory(tmp_path):
    d = tmp_path / "d"
    d.mkdir()
    assert routing._is_too_small(d) is True
    (d / "a.md").write_text("x", encoding="utf-8")
    assert routing._is_too_small(d) is False


def test_is_too_small_unreadable_file_counts_as_small(tmp_path):
    assert routing._is_too_small(tmp_path / "missing.md") is True


# --- _allows_*_fallback ---


@pytest.mark.parametrize(
    ("url", "ai", "parallel"),
    [
        ("https://note.com/someuser", False, False),
        ("https://note.com/someuser/n/n123", True, True),
        ("https://qiita.com/someuser", False, False),
        ("https://qiita.com/someuser/items/abc", True, True),
        ("https://example.com/feed", False, False),
        ("https://example.com/a.pdf", False, True),
        ("edinet:E12345", False, False),
        ("https://youtube.com/watch?v=1", False, False),
        ("https://example.com/post", True, True),
    ],
)
def test_fallback_scopes(url, ai, parallel):
    parsed = urlparse(url)
    assert routing._allows_ai_fallback(url, parsed) is ai
    assert routing._allows_parallel_fallback(url, parsed) is parallel


# --- note route handler ---


def test_note_creator_profile_route(tmp_path):
    with patch("convmd.parsers.sns.note.convert_note_com", return_value=_good(tmp_path)) as m:
        res = routing.dispatch_url("https://note.com/someuser", tmp_path)
    m.assert_called_once_with("someuser", tmp_path)
    assert res is not None


def test_note_article_route(tmp_path):
    url = "https://note.com/someuser/n/nabc"
    with patch("convmd.parsers.sns.note.convert_note_article", return_value=_good(tmp_path)) as m:
        res = routing.dispatch_url(url, tmp_path)
    m.assert_called_once_with(url, tmp_path)
    assert res is not None


def test_note_other_path_uses_general_with_cfg_kwargs(tmp_path):
    url = "https://note.com/hashtag/foo/bar"
    cfg = _cfg(tmp_path, render_js=True, workers=8)
    with patch(GENERAL, return_value=_good(tmp_path)) as m:
        routing.dispatch_url(url, tmp_path, cfg)
    m.assert_called_once_with(url, tmp_path, render_js=True, workers=8)


# --- twitter route ---


def test_twitter_status_url_passes_status_id(tmp_path):
    url = "https://x.com/alice/status/12345"
    with patch("convmd.parsers.sns.grok.convert_grok", return_value=_good(tmp_path)) as m:
        routing.dispatch_url(url, tmp_path)
    m.assert_called_once_with("alice", tmp_path, status_id="12345")


def test_twitter_account_url_without_status(tmp_path):
    with patch("convmd.parsers.sns.grok.convert_grok", return_value=_good(tmp_path)) as m:
        routing.dispatch_url("https://x.com/@alice", tmp_path)
    m.assert_called_once_with("alice", tmp_path)


def test_twitter_reserved_path_returns_none_without_fallbacks(tmp_path):
    with (
        patch("convmd.parsers.sns.grok.convert_grok") as grok,
        patch(PARALLEL, return_value=None),
        patch(LLM) as llm,
    ):
        res = routing.dispatch_url("https://x.com/home", tmp_path)
    assert res is None
    grok.assert_not_called()
    llm.assert_not_called()


# --- RSS and office routes ---


def test_rss_route_passes_podcast_limit(tmp_path):
    cfg = _cfg(tmp_path, podcast_limit=3)
    with patch("convmd.parsers.media.podcast.convert_podcast", return_value=_good(tmp_path)) as m:
        routing.dispatch_url("https://example.com/feed", tmp_path, cfg)
    m.assert_called_once_with("https://example.com/feed", tmp_path, limit=3)


def test_office_url_download_failure_returns_none(tmp_path):
    with (
        patch("convmd.core.http.download_binary", return_value=False),
        patch(PARALLEL, return_value=None),
        patch("convmd.parsers.office.convert_office_file") as conv,
    ):
        res = routing.dispatch_url("https://example.com/files/doc.docx", tmp_path)
    assert res is None
    conv.assert_not_called()


def test_office_url_success_forwards_options(tmp_path):
    out_file = _good(tmp_path)
    cfg = _cfg(tmp_path, ocr=True)
    with (
        patch("convmd.core.http.download_binary", return_value=True) as dl,
        patch("convmd.parsers.office.convert_office_file", return_value=out_file) as conv,
    ):
        res = routing.dispatch_url("https://example.com/files/my%20doc.docx", tmp_path, cfg)
    assert res == out_file
    assert dl.call_args.args[1].name == "my doc.docx"
    kwargs = conv.call_args.kwargs
    assert kwargs["ocr"] is True
    assert kwargs["source_url"] == "https://example.com/files/my%20doc.docx"


# --- fallback helpers ---


def test_try_parallel_fallback_disabled_by_cfg(tmp_path):
    cfg = _cfg(tmp_path)
    cfg.parallel_fallback = False
    url = "https://example.com/a"
    with patch(PARALLEL) as m:
        assert routing._try_parallel_fallback(url, tmp_path, cfg, urlparse(url)) is None
    m.assert_not_called()


def test_try_parallel_fallback_out_of_scope(tmp_path):
    url = "https://x.com/alice"
    with patch(PARALLEL) as m:
        assert routing._try_parallel_fallback(url, tmp_path, _cfg(tmp_path), urlparse(url)) is None
    m.assert_not_called()


def test_try_parallel_fallback_non_retryable_category_skipped(tmp_path):
    from convmd.core import failures

    url = "https://example.com/gone"
    failures.record_failure(url, failures.HTTP_404, "404")
    try:
        with patch(PARALLEL) as m:
            res = routing._try_parallel_fallback(url, tmp_path, _cfg(tmp_path), urlparse(url))
        assert res is None
        m.assert_not_called()
    finally:
        failures.clear_failures()


def test_try_parallel_fallback_exception_returns_none(tmp_path):
    url = "https://example.com/boom-parallel"
    with patch(PARALLEL, side_effect=RuntimeError("x")):
        assert routing._try_parallel_fallback(url, tmp_path, _cfg(tmp_path), urlparse(url)) is None


def test_result_is_mojibake_missing_file(tmp_path):
    assert routing._result_is_mojibake(tmp_path / "nope.md") is False


def test_result_is_mojibake_detects_garbage(tmp_path):
    p = tmp_path / "m.md"
    p.write_text("---\ntitle: t\n---\n" + "\ufffd" * 300, encoding="utf-8")
    assert routing._result_is_mojibake(p) is True


def test_ai_fallback_no_html_no_pdf_returns_none(tmp_path):
    url = "https://example.com/nothing"
    with patch(GET_HTML, return_value=""), patch(POP_PDF, return_value=None), patch(LLM) as llm:
        assert routing._ai_or_pdf_fallback(url, tmp_path, _cfg(tmp_path)) is None
    llm.assert_not_called()


def test_ai_fallback_html_goes_to_llm_with_schema(tmp_path):
    url = "https://example.com/ai"
    out = _good(tmp_path)
    cfg = _cfg(tmp_path, schema="S")
    with patch(GET_HTML, return_value="<p>x</p>"), patch(LLM, return_value=out) as llm:
        res = routing._ai_or_pdf_fallback(url, tmp_path, cfg, log_msg="retry")
    assert res == out
    assert llm.call_args.kwargs == {"url": url, "schema": "S"}


def test_remove_stub_handles_none_missing_and_oserror(tmp_path):
    routing._remove_stub(None)
    routing._remove_stub(tmp_path / "missing.md")
    f = tmp_path / "s.md"
    f.write_text("x", encoding="utf-8")
    with patch.object(Path, "unlink", side_effect=OSError("locked")):
        routing._remove_stub(f)
    assert f.exists()
    routing._remove_stub(f)
    assert not f.exists()


def test_dispatch_url_no_route_matched(tmp_path):
    with patch.object(routing, "_routes", return_value=[]):
        assert routing.dispatch_url("https://example.com/x", tmp_path) is None


def test_dispatch_url_force_ai_extract(tmp_path):
    url = "https://example.com/forced"
    out = _good(tmp_path)
    cfg = _cfg(tmp_path, ai_extract=True)
    with (
        patch(GET_HTML, return_value="<p>x</p>"),
        patch(LLM, return_value=out) as llm,
        patch(GENERAL) as general,
    ):
        assert routing.dispatch_url(url, tmp_path, cfg) == out
    llm.assert_called_once()
    general.assert_not_called()


def test_handler_exception_then_parallel_success(tmp_path):
    url = "https://example.com/err"
    out = _good(tmp_path)
    with patch(GENERAL, side_effect=RuntimeError("boom")), patch(PARALLEL, return_value=out):
        assert routing.dispatch_url(url, tmp_path, _cfg(tmp_path)) == out


def test_handler_exception_without_ai_scope_returns_none(tmp_path):
    with (
        patch("convmd.parsers.sns.grok.convert_grok", side_effect=RuntimeError("boom")),
        patch(PARALLEL, return_value=None),
        patch(LLM) as llm,
    ):
        assert routing.dispatch_url("https://x.com/alice", tmp_path) is None
    llm.assert_not_called()


def test_too_small_result_out_of_ai_scope_is_kept(tmp_path):
    stub = tmp_path / "stub.md"
    stub.write_text("---\ntitle: t\n---\nshort", encoding="utf-8")
    with (
        patch("convmd.parsers.sns.grok.convert_grok", return_value=stub),
        patch(PARALLEL, return_value=None),
        patch(LLM) as llm,
    ):
        res = routing.dispatch_url("https://x.com/alice", tmp_path)
    assert res == stub and stub.exists()
    llm.assert_not_called()


def test_unusable_result_replaced_by_parallel_removes_stub(tmp_path):
    stub = tmp_path / "stub.md"
    stub.write_text("---\ntitle: t\n---\nshort", encoding="utf-8")
    good = _good(tmp_path)
    with patch(GENERAL, return_value=stub), patch(PARALLEL, return_value=good):
        res = routing.dispatch_url("https://example.com/p", tmp_path, _cfg(tmp_path))
    assert res == good
    assert not stub.exists()
