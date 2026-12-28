"""Characterization tests for ``routing.dispatch_url`` fallback chain.

These pin the externally visible behaviour (which fallback runs, what gets
deleted, what is returned) so the internals can be refactored safely.
"""

from pathlib import Path
from unittest.mock import patch

import convmd.routing as routing
from convmd.cli_args import RunConfig

URL = "https://example.com/article"
GENERAL = "convmd.parsers.general.convert_general_website"
PARALLEL = "convmd.core.parallel_fallback.convert_via_parallel"
LLM = "convmd.core.llm_extractor.extract_with_llm"
GET_HTML = "convmd.core.http.get_html"
POP_PDF = "convmd.core.http.pop_detected_pdf"
PDF_CONVERT = "convmd.routing._convert_detected_pdf_bytes"


def setup_function(_func):
    routing._routes_cache = None


def teardown_function(_func):
    routing._routes_cache = None


def _cfg(tmp_path, **kw):
    kw.setdefault("parallel_fallback", True)  # explicit opt-in for fallback tests
    return RunConfig(target="x", output_dir=tmp_path, **kw)


def _stub(tmp_path: Path, name: str = "stub.md") -> Path:
    p = tmp_path / name
    p.write_text("---\ntitle: t\n---\nshort", encoding="utf-8")
    return p


def _good(tmp_path: Path, name: str = "good.md") -> Path:
    p = tmp_path / name
    p.write_text("---\ntitle: t\n---\n" + "本文" * 100, encoding="utf-8")
    return p


# --- success path ---


def test_good_result_returned_without_fallbacks(tmp_path):
    good = _good(tmp_path)
    with (
        patch(GENERAL, return_value=good),
        patch(PARALLEL) as m_par,
        patch(LLM) as m_llm,
    ):
        assert routing.dispatch_url(URL, tmp_path, _cfg(tmp_path)) == good
    m_par.assert_not_called()
    m_llm.assert_not_called()


# --- --ai-extract shortcut ---


def test_ai_extract_uses_llm_when_html_available(tmp_path):
    out = tmp_path / "ai.md"
    with (
        patch(GET_HTML, return_value="<html/>"),
        patch(LLM, return_value=out) as m_llm,
        patch(GENERAL) as m_general,
    ):
        res = routing.dispatch_url(URL, tmp_path, _cfg(tmp_path, ai_extract=True, schema="s"))
    assert res == out
    m_general.assert_not_called()
    assert m_llm.call_args.kwargs["schema"] == "s"
    assert m_llm.call_args.kwargs["url"] == URL


def test_ai_extract_falls_back_to_detected_pdf(tmp_path):
    out = tmp_path / "pdf.md"
    with (
        patch(GET_HTML, return_value=None),
        patch(POP_PDF, return_value=b"%PDF"),
        patch(PDF_CONVERT, return_value=out) as m_pdf,
    ):
        res = routing.dispatch_url(URL, tmp_path, _cfg(tmp_path, ai_extract=True))
    assert res == out
    m_pdf.assert_called_once()


def test_ai_extract_returns_none_when_nothing_fetched(tmp_path):
    with patch(GET_HTML, return_value=None), patch(POP_PDF, return_value=None):
        assert routing.dispatch_url(URL, tmp_path, _cfg(tmp_path, ai_extract=True)) is None


def test_ai_extract_ignored_for_non_ai_routes(tmp_path):
    with (
        patch("convmd.parsers.sns.youtube.convert_youtube", return_value=None) as m_yt,
        patch(GET_HTML) as m_html,
        patch(PARALLEL, return_value=None),
    ):
        routing.dispatch_url(
            "https://www.youtube.com/watch?v=abcdefghijk", tmp_path, _cfg(tmp_path, ai_extract=True)
        )
    m_yt.assert_called_once()
    m_html.assert_not_called()


# --- empty / too-small result ---


def test_too_small_result_replaced_by_parallel_and_stub_deleted(tmp_path):
    stub = _stub(tmp_path)
    par = _good(tmp_path, "par.md")
    with patch(GENERAL, return_value=stub), patch(PARALLEL, return_value=par):
        assert routing.dispatch_url(URL, tmp_path, _cfg(tmp_path)) == par
    assert not stub.exists()


def test_too_small_result_does_not_auto_fall_to_paid_ai(tmp_path):
    stub = _stub(tmp_path)
    ai = _good(tmp_path, "ai.md")
    with (
        patch(GENERAL, return_value=stub),
        patch(PARALLEL, return_value=None),
        patch(GET_HTML, return_value="<html/>"),
        patch(LLM, return_value=ai) as m_llm,
    ):
        assert routing.dispatch_url(URL, tmp_path, _cfg(tmp_path, schema="sch")) == stub
    assert stub.exists()
    m_llm.assert_not_called()


def test_empty_result_without_ai_extract_returns_none(tmp_path):
    out = tmp_path / "pdf.md"
    with (
        patch(GENERAL, return_value=None),
        patch(PARALLEL, return_value=None),
        patch(GET_HTML, return_value=None),
        patch(POP_PDF, return_value=b"%PDF"),
        patch(PDF_CONVERT, return_value=out),
    ):
        assert routing.dispatch_url(URL, tmp_path, _cfg(tmp_path)) is None


def test_empty_result_everything_fails_returns_none(tmp_path):
    with (
        patch(GENERAL, return_value=None),
        patch(PARALLEL, return_value=None),
        patch(GET_HTML, return_value=None),
        patch(POP_PDF, return_value=None),
    ):
        assert routing.dispatch_url(URL, tmp_path, _cfg(tmp_path)) is None


def test_too_small_without_ai_route_keeps_stub(tmp_path):
    stub = tmp_path / "yt.md"
    stub.write_text("---\ntitle: t\n---\nshort", encoding="utf-8")
    with (
        patch("convmd.parsers.sns.youtube.convert_youtube", return_value=stub),
        patch(PARALLEL, return_value=None),
        patch(GET_HTML) as m_html,
    ):
        res = routing.dispatch_url(
            "https://www.youtube.com/watch?v=abcdefghijk", tmp_path, _cfg(tmp_path)
        )
    assert res == stub
    assert stub.exists()
    m_html.assert_not_called()


# --- mojibake ---


def test_mojibake_replaced_by_parallel_and_original_deleted(tmp_path):
    bad = _good(tmp_path, "bad.md")
    par = _good(tmp_path, "par.md")
    with (
        patch(GENERAL, return_value=bad),
        patch.object(routing, "_result_is_mojibake", return_value=True),
        patch(PARALLEL, return_value=par),
    ):
        assert routing.dispatch_url(URL, tmp_path, _cfg(tmp_path)) == par
    assert not bad.exists()


def test_mojibake_without_parallel_keeps_original_and_skips_ai(tmp_path):
    bad = _good(tmp_path, "bad.md")
    with (
        patch(GENERAL, return_value=bad),
        patch.object(routing, "_result_is_mojibake", return_value=True),
        patch(PARALLEL, return_value=None),
        patch(LLM) as m_llm,
    ):
        assert routing.dispatch_url(URL, tmp_path, _cfg(tmp_path)) == bad
    assert bad.exists()
    m_llm.assert_not_called()


def test_parallel_returning_same_path_does_not_delete_it(tmp_path):
    stub = _stub(tmp_path)
    with patch(GENERAL, return_value=stub), patch(PARALLEL, return_value=stub):
        assert routing.dispatch_url(URL, tmp_path, _cfg(tmp_path)) == stub
    assert stub.exists()


# --- handler exception ---


def test_exception_uses_parallel_first(tmp_path):
    par = _good(tmp_path, "par.md")
    with (
        patch(GENERAL, side_effect=RuntimeError("boom")),
        patch(PARALLEL, return_value=par),
        patch(LLM) as m_llm,
    ):
        assert routing.dispatch_url(URL, tmp_path, _cfg(tmp_path)) == par
    m_llm.assert_not_called()


def test_exception_without_ai_extract_does_not_call_paid_ai(tmp_path):
    ai = _good(tmp_path, "ai.md")
    with (
        patch(GENERAL, side_effect=RuntimeError("boom")),
        patch(PARALLEL, return_value=None),
        patch(GET_HTML, return_value="<html/>"),
        patch(LLM, return_value=ai) as m_llm,
    ):
        assert routing.dispatch_url(URL, tmp_path, _cfg(tmp_path)) is None
    m_llm.assert_not_called()


def test_exception_without_ai_extract_returns_none(tmp_path):
    out = tmp_path / "pdf.md"
    with (
        patch(GENERAL, side_effect=RuntimeError("boom")),
        patch(PARALLEL, return_value=None),
        patch(GET_HTML, return_value=None),
        patch(POP_PDF, return_value=b"%PDF"),
        patch(PDF_CONVERT, return_value=out),
    ):
        assert routing.dispatch_url(URL, tmp_path, _cfg(tmp_path)) is None


def test_exception_everything_fails_returns_none(tmp_path):
    with (
        patch(GENERAL, side_effect=RuntimeError("boom")),
        patch(PARALLEL, return_value=None),
        patch(GET_HTML, return_value=None),
        patch(POP_PDF, return_value=None),
    ):
        assert routing.dispatch_url(URL, tmp_path, _cfg(tmp_path)) is None


def test_exception_on_non_ai_route_returns_none_without_html_fetch(tmp_path):
    with (
        patch("convmd.parsers.sns.youtube.convert_youtube", side_effect=RuntimeError("boom")),
        patch(PARALLEL, return_value=None),
        patch(GET_HTML) as m_html,
    ):
        res = routing.dispatch_url(
            "https://www.youtube.com/watch?v=abcdefghijk", tmp_path, _cfg(tmp_path)
        )
    assert res is None
    m_html.assert_not_called()


# --- detected-PDF conversion helper ---


def test_convert_detected_pdf_bytes_passes_cfg_and_source_url(tmp_path):
    cfg = _cfg(tmp_path, ocr=True, pages="1-2")
    with patch("convmd.parsers.office.convert_office_file", return_value=tmp_path / "o.md") as m:
        out = routing._convert_detected_pdf_bytes(
            b"%PDF", "https://example.com/dl/report", tmp_path, cfg
        )
    assert out == tmp_path / "o.md"
    args, kwargs = m.call_args
    assert args[0].name == "report.pdf"
    assert kwargs["source_url"] == "https://example.com/dl/report"
    assert kwargs["ocr"] is True
    assert kwargs["pages"] == "1-2"


def test_too_small_stub_kept_without_paid_fallbacks(tmp_path):
    stub = _stub(tmp_path)
    with (
        patch(GENERAL, return_value=stub),
        patch(PARALLEL, return_value=None),
        patch(GET_HTML, return_value=None),
        patch(POP_PDF, return_value=None),
    ):
        assert routing.dispatch_url(URL, tmp_path, _cfg(tmp_path)) == stub
    assert stub.exists()
