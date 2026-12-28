"""Characterization tests pinning convert_office_file's observable behaviour."""

from pathlib import Path
from unittest.mock import patch

from convmd.parsers.office import convert_office_file

_CONV = "convmd.parsers.office._convert_to_markdown_text"


def _pdf(tmp_path: Path, name: str = "doc.pdf") -> Path:
    p = tmp_path / name
    p.write_bytes(b"%PDF-1.4")
    return p


def test_engine_called_without_pdf_engine_when_auto(tmp_path):
    src = _pdf(tmp_path)
    with patch(_CONV, return_value="body") as conv:
        assert convert_office_file(src, tmp_path) is not None
    conv.assert_called_once_with(src)


def test_engine_called_with_pdf_engine_when_not_auto(tmp_path):
    src = _pdf(tmp_path)
    with patch(_CONV, return_value="body") as conv:
        convert_office_file(src, tmp_path, pdf_engine="pypdf")
    conv.assert_called_once_with(src, "pypdf")


def test_none_text_returns_none_and_writes_nothing(tmp_path):
    src = _pdf(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    with patch(_CONV, return_value=None):
        assert convert_office_file(src, out_dir) is None
    assert list(out_dir.iterdir()) == []


def test_exception_in_conversion_returns_none(tmp_path):
    src = _pdf(tmp_path)
    with patch(_CONV, side_effect=RuntimeError("boom")):
        assert convert_office_file(src, tmp_path) is None


def test_ocr_not_attempted_for_non_pdf(tmp_path):
    src = tmp_path / "a.docx"
    src.write_bytes(b"\x00")
    with (
        patch(_CONV, return_value=None),
        patch("convmd.core.gemini.is_configured", return_value=True),
        patch("convmd.core.gemini.transcribe_pdf") as tr,
    ):
        assert convert_office_file(src, tmp_path, ocr=True) is None
    tr.assert_not_called()


def test_ocr_skipped_when_gemini_not_configured(tmp_path):
    src = _pdf(tmp_path)
    with (
        patch(_CONV, return_value=None),
        patch("convmd.core.gemini.is_configured", return_value=False),
        patch("convmd.core.gemini.transcribe_pdf") as tr,
    ):
        assert convert_office_file(src, tmp_path, ai_extract=True) is None
    tr.assert_not_called()


def test_ocr_not_attempted_without_flags(tmp_path):
    src = _pdf(tmp_path)
    with (
        patch(_CONV, return_value=None),
        patch("convmd.core.gemini.is_configured", return_value=True),
        patch("convmd.core.gemini.transcribe_pdf") as tr,
    ):
        assert convert_office_file(src, tmp_path) is None
    tr.assert_not_called()


def test_ocr_blank_result_returns_none(tmp_path):
    src = _pdf(tmp_path)
    with (
        patch(_CONV, return_value=None),
        patch("convmd.core.gemini.is_configured", return_value=True),
        patch("convmd.core.gemini.transcribe_pdf", return_value="  \n") as tr,
    ):
        assert convert_office_file(src, tmp_path, ocr=True, ocr_engine="gemini") is None
    tr.assert_called_once_with(src)


def test_ocr_custom_workers_passed_as_keyword(tmp_path):
    src = _pdf(tmp_path)
    with (
        patch(_CONV, return_value=None),
        patch("convmd.core.gemini.is_configured", return_value=True),
        patch("convmd.core.gemini.transcribe_pdf", return_value="# T") as tr,
    ):
        out = convert_office_file(src, tmp_path, ocr=True, ocr_engine="gemini", workers=2)
    assert out is not None
    tr.assert_called_once_with(src, max_workers=2)
    text = out.read_text(encoding="utf-8")
    assert "要検証（AI OCR文字起こし）" in text
    assert 'evidence_type: "ai_mediated"' in text or "evidence_type" in text
    assert '- "ocr"' in text


def test_extras_appended_for_known_suffix(tmp_path):
    src = tmp_path / "book.xlsx"
    src.write_bytes(b"\x00")
    with (
        patch(_CONV, return_value="body\n\n"),
        patch("convmd.parsers.xlsx_shapes.extract_mermaid_blocks", return_value="SHAPES"),
    ):
        out = convert_office_file(src, tmp_path)
    assert out is not None
    assert "body\n\nSHAPES\n" in out.read_text(encoding="utf-8")


def test_empty_extras_leave_body_untouched(tmp_path):
    src = tmp_path / "book.xlsx"
    src.write_bytes(b"\x00")
    with (
        patch(_CONV, return_value="body"),
        patch("convmd.parsers.xlsx_shapes.extract_mermaid_blocks", return_value=""),
    ):
        out = convert_office_file(src, tmp_path)
    assert out is not None
    assert out.read_text(encoding="utf-8").endswith("body")


def test_source_url_sets_tags_and_source(tmp_path):
    src = _pdf(tmp_path)
    with patch(_CONV, return_value="body"):
        out = convert_office_file(src, tmp_path, source_url="https://example.com/x.pdf")
    assert out is not None
    text = out.read_text(encoding="utf-8")
    assert '- "web_clip"' in text
    assert "https://example.com/x.pdf" in text
    assert "quality_score" in text


def test_quality_flags_written_for_empty_like_body(tmp_path):
    src = _pdf(tmp_path)
    with (
        patch(_CONV, return_value="x"),
        patch("convmd.core.quality.assess_conversion", return_value=(42, ["flag_a"])),
    ):
        out = convert_office_file(src, tmp_path)
    assert out is not None
    text = out.read_text(encoding="utf-8")
    assert "quality_score: 42" in text
    assert "flag_a" in text


def test_pages_ignored_for_non_pdf(tmp_path):
    src = tmp_path / "a.docx"
    src.write_bytes(b"\x00")
    with patch(_CONV, return_value="body") as conv:
        out = convert_office_file(src, tmp_path, pages="1-2")
    assert out is not None
    conv.assert_called_once_with(src)
    assert "_p1-2" not in out.name
    assert "#pages=" not in out.read_text(encoding="utf-8")


def test_pages_subset_names_output_and_source(tmp_path):
    src = _pdf(tmp_path)
    subset = tmp_path / "subset_dir_file.pdf"
    with (
        patch("convmd.parsers.pdf_pages.write_page_subset", return_value=subset) as wps,
        patch(_CONV, return_value="body") as conv,
    ):
        out = convert_office_file(src, tmp_path, pages="3-8,12")
    assert out is not None
    assert wps.call_args.args[0] == src
    assert wps.call_args.args[1] == "3-8,12"
    conv.assert_called_once_with(subset)
    assert "_p3-8,12" in out.name or "_p3-8_12" in out.name or "_p3-8" in out.name
    text = out.read_text(encoding="utf-8")
    assert "#pages=3-8,12" in text
    assert 'pages: "3-8,12"' in text or "pages:" in text


def test_pages_subset_failure_returns_none(tmp_path):
    src = _pdf(tmp_path)
    with (
        patch("convmd.parsers.pdf_pages.write_page_subset", side_effect=ValueError("bad")),
        patch(_CONV) as conv,
    ):
        assert convert_office_file(src, tmp_path, pages="99") is None
    conv.assert_not_called()


def test_ai_extract_without_ocr_returns_extractor_path(tmp_path):
    src = _pdf(tmp_path)
    fake = tmp_path / "extracted.md"
    fake.write_text("---\ntitle: t\n---\nbody\n", encoding="utf-8")
    with (
        patch(_CONV, return_value="body"),
        patch("convmd.core.llm_extractor.extract_with_llm", return_value=fake) as ex,
    ):
        out = convert_office_file(src, tmp_path, ai_extract=True, schema="s", source_url="u")
    assert out == fake
    assert ex.call_args.args == ("body", tmp_path)
    assert ex.call_args.kwargs == {"url": "u", "schema": "s"}
    assert fake.read_text(encoding="utf-8") == "---\ntitle: t\n---\nbody\n"


def test_ai_extract_after_ocr_without_schema_skips_extractor(tmp_path):
    src = _pdf(tmp_path)
    with (
        patch(_CONV, return_value=None),
        patch("convmd.core.gemini.is_configured", return_value=True),
        patch("convmd.core.gemini.transcribe_pdf", return_value="# T"),
        patch("convmd.core.llm_extractor.extract_with_llm") as ex,
    ):
        out = convert_office_file(src, tmp_path, ai_extract=True)
    assert out is not None
    ex.assert_not_called()
    assert '- "ocr"' in out.read_text(encoding="utf-8")


def test_ai_extract_after_ocr_with_schema_inserts_warning(tmp_path):
    src = _pdf(tmp_path)
    fake = tmp_path / "extracted.md"
    fake.write_text("---\ntitle: t\n---\n\n\nbody\n", encoding="utf-8")
    with (
        patch(_CONV, return_value=None),
        patch("convmd.core.gemini.is_configured", return_value=True),
        patch("convmd.core.gemini.transcribe_pdf", return_value="# T"),
        patch("convmd.core.llm_extractor.extract_with_llm", return_value=fake) as ex,
    ):
        out = convert_office_file(src, tmp_path, ai_extract=True, schema="s")
    assert out == fake
    assert ex.call_args.kwargs["url"] == str(src.resolve())
    text = fake.read_text(encoding="utf-8")
    assert text.startswith(
        "---\ntitle: t\n---\n\n> [!warning] 要検証（スキャンPDF OCR経由のAI構造化）"
    )
    assert text.endswith("確認してください。\n\nbody\n")


def test_ai_extract_after_ocr_warning_skipped_without_frontmatter(tmp_path):
    src = _pdf(tmp_path)
    fake = tmp_path / "extracted.md"
    fake.write_text("no frontmatter\n", encoding="utf-8")
    with (
        patch(_CONV, return_value=None),
        patch("convmd.core.gemini.is_configured", return_value=True),
        patch("convmd.core.gemini.transcribe_pdf", return_value="# T"),
        patch("convmd.core.llm_extractor.extract_with_llm", return_value=fake),
    ):
        out = convert_office_file(src, tmp_path, ai_extract=True, schema="s")
    assert out == fake
    assert fake.read_text(encoding="utf-8") == "no frontmatter\n"


def test_ai_extract_returning_none_passes_through(tmp_path):
    src = _pdf(tmp_path)
    with (
        patch(_CONV, return_value="body"),
        patch("convmd.core.llm_extractor.extract_with_llm", return_value=None),
    ):
        assert convert_office_file(src, tmp_path, ai_extract=True) is None
