"""Scanned pages inside a text PDF are OCRed (with --ocr) or flagged, never dropped silently."""

from unittest.mock import patch

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

from convmd.core.frontmatter import parse_frontmatter
from convmd.parsers import office
from convmd.parsers.pdf_mixed import find_textless_pages


def _make_pdf(path, kinds):
    """'T' = text page, 'S' = image-only (scanned) page, 'B' = blank page."""
    writer = PdfWriter()
    for number, kind in enumerate(kinds, 1):
        page = writer.add_blank_page(width=300, height=300)
        content, resources = DecodedStreamObject(), DictionaryObject()
        if kind == "T":
            font = DictionaryObject(
                {
                    NameObject("/Type"): NameObject("/Font"),
                    NameObject("/Subtype"): NameObject("/Type1"),
                    NameObject("/BaseFont"): NameObject("/Helvetica"),
                }
            )
            resources[NameObject("/Font")] = DictionaryObject(
                {NameObject("/F1"): writer._add_object(font)}
            )
            content.set_data(
                f"BT /F1 12 Tf 20 200 Td (This is the text of page number {number}.) Tj ET".encode()
            )
        elif kind == "S":
            image = DecodedStreamObject()
            image.set_data(b"\x80" * 4)
            image.update(
                {
                    NameObject("/Type"): NameObject("/XObject"),
                    NameObject("/Subtype"): NameObject("/Image"),
                    NameObject("/Width"): NumberObject(2),
                    NameObject("/Height"): NumberObject(2),
                    NameObject("/ColorSpace"): NameObject("/DeviceGray"),
                    NameObject("/BitsPerComponent"): NumberObject(8),
                }
            )
            resources[NameObject("/XObject")] = DictionaryObject(
                {NameObject("/Im0"): writer._add_object(image)}
            )
            content.set_data(b"q 300 0 0 300 0 0 cm /Im0 Do Q")
        page[NameObject("/Resources")] = resources
        page[NameObject("/Contents")] = writer._add_object(content)
    with path.open("wb") as fh:
        writer.write(fh)
    return path


def _read(path):
    return parse_frontmatter(path.read_text(encoding="utf-8"))


def test_find_textless_pages(tmp_path):
    pdf = _make_pdf(tmp_path / "a.pdf", "TSBTS")
    assert find_textless_pages(pdf) == [2, 5]
    assert find_textless_pages(pdf, "1-3") == [2]


def test_unreadable_pdf_has_no_textless_pages(tmp_path):
    (tmp_path / "x.pdf").write_bytes(b"not a pdf")
    assert find_textless_pages(tmp_path / "x.pdf") == []


def test_ocr_reads_only_the_scanned_pages(tmp_path):
    pdf = _make_pdf(tmp_path / "a.pdf", "TSTS")
    calls = []

    def fake(file_path, pages, engine, model):
        calls.append(pages)
        return f"<!-- p.{pages} -->\n\nscanned {pages}" if pages == "2" else None

    with patch.object(office, "_local_pdf_fallback", side_effect=fake):
        out = office.convert_office_file(pdf, tmp_path / "out", ocr=True)
    fm, body = _read(out)
    assert calls == ["2", "4"]
    assert "page number 1" in body and "page number 3" in body
    assert "### p.2\n\nscanned 2" in body
    assert "### p.4\n\n（読み取れませんでした）" in body
    assert fm["ocr_pages"] == "2"
    assert fm["extraction"] == "direct+ocr"
    assert fm["paid_service_used"] is False
    assert any("p.4" in flag for flag in fm["quality_flags"])


def test_without_ocr_the_pages_are_flagged_not_read(tmp_path):
    pdf = _make_pdf(tmp_path / "a.pdf", "TS")
    with patch.object(office, "_local_pdf_fallback") as ocr:
        out = office.convert_office_file(pdf, tmp_path / "out")
    fm, body = _read(out)
    ocr.assert_not_called()
    assert "テキストのないページのOCR" not in body
    assert any("p.2" in flag for flag in fm["quality_flags"])


def test_gemini_engine_is_recorded_as_paid(tmp_path):
    pdf = _make_pdf(tmp_path / "a.pdf", "TS")
    with patch.object(office, "_gemini_pdf_fallback", return_value="from gemini") as gem:
        out = office.convert_office_file(pdf, tmp_path / "out", ocr=True, ocr_engine="gemini")
    fm, body = _read(out)
    gem.assert_called_once()
    assert "from gemini" in body
    assert fm["paid_service_used"] is True


def test_local_ocr_respects_pages_on_a_text_pdf(tmp_path):
    pdf = _make_pdf(tmp_path / "a.pdf", "TTT")
    out = office.convert_office_file(pdf, tmp_path / "out", ocr=True, pages="2")
    _, body = _read(out)
    assert "page number 2" in body
    assert "page number 1" not in body and "page number 3" not in body
