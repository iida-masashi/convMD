"""Truncated or failed PDF pages are flagged instead of passing silently."""

from unittest.mock import MagicMock, patch

from convmd.core import gemini


def _response(text, finish="STOP"):
    response = MagicMock()
    response.text = text
    response.candidates = [MagicMock(finish_reason=finish)]
    response.usage_metadata = None
    return response


def _run(tmp_path, responses):
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF")
    client = MagicMock()
    client.models.generate_content.side_effect = responses
    pages = [b"p"] * len(responses)
    with (
        patch.object(gemini, "get_client", return_value=client),
        patch.object(gemini, "split_pdf_pages", return_value=pages),
    ):
        return gemini.transcribe_pdf(pdf, max_workers=1)


def test_all_pages_ok_has_no_note(tmp_path):
    out = _run(tmp_path, [_response("one"), _response("two")])
    assert out == "<!-- p.1 -->\n\none\n\n<!-- p.2 -->\n\ntwo"


def test_truncated_and_failed_pages_are_noted(tmp_path, caplog):
    out = _run(
        tmp_path,
        [_response("one"), _response("cut", "MAX_TOKENS"), RuntimeError("boom"), _response("")],
    )
    assert "p.2の文字起こしは不完全です（finish_reason=MAX_TOKENS）" in out
    assert "cut" in out
    assert "p.3の文字起こしは不完全です（request failed: RuntimeError）" in out
    assert "p.4の文字起こしは不完全です（empty result）" in out
    assert "p.1の文字起こし" not in out
    assert "p.3: transcription incomplete" in caplog.text


def test_no_text_on_any_page_returns_empty(tmp_path):
    assert _run(tmp_path, [RuntimeError("boom"), _response("")]) == ""


def test_truncated_single_page_is_noted(tmp_path):
    out = _run(tmp_path, [_response("cut", "MAX_TOKENS")])
    assert out.startswith("> [!warning]") and out.endswith("cut")
