import zipfile

import pytest

from convmd.core.quality import assess_conversion, count_broken_tables
from convmd.parsers.office import convert_office_file
from convmd.parsers.pdf_pages import parse_page_spec, write_page_subset


def test_parse_page_spec():
    assert parse_page_spec("3-5,1,5", 10) == [1, 3, 4, 5]
    assert parse_page_spec(" 2 ", 3) == [2]
    for bad in ("", "a", "5-3", "0", "1-99", "1,,2"):
        with pytest.raises(ValueError):
            parse_page_spec(bad, 10)


def _pdf(path, n):
    pypdf = pytest.importorskip("pypdf")
    w = pypdf.PdfWriter()
    for _ in range(n):
        w.add_blank_page(200, 200)
    with path.open("wb") as fh:
        w.write(fh)


def test_write_page_subset_keeps_only_selected_pages(tmp_path):
    from pypdf import PdfReader

    src = tmp_path / "big.pdf"
    _pdf(src, 6)
    out = write_page_subset(src, "2-3,6", tmp_path)
    assert len(PdfReader(str(out)).pages) == 3
    with pytest.raises(ValueError):
        write_page_subset(src, "7", tmp_path)


def test_pages_option_names_output_and_marks_source(tmp_path, monkeypatch):
    from convmd.parsers import office

    src = tmp_path / "doc.pdf"
    _pdf(src, 5)
    seen = {}

    def fake(path, *a, **k):
        from pypdf import PdfReader

        seen["pages"] = len(PdfReader(str(path)).pages)
        return "# 本文\n\n" + "テキスト" * 40

    monkeypatch.setattr(office, "_convert_to_markdown_text", fake)
    out = convert_office_file(src, tmp_path / "out", pages="2-3")
    assert seen["pages"] == 2
    assert out.name == "doc_p2-3.md"
    text = out.read_text(encoding="utf-8")
    assert "#pages=2-3" in text and "pages: " in text and "quality_score:" in text
    assert convert_office_file(src, tmp_path / "out", pages="9") is None  # out of range


def test_broken_table_detection():
    ok = "| a | b |\n| --- | --- |\n| 1 | 2 |\n"
    ragged = "| a | b |\n| --- | --- |\n| 1 | 2 | 3 |\n"
    nosep = "| a | b |\n| 1 | 2 |\n"
    assert count_broken_tables(ok) == 0
    assert count_broken_tables(ragged) == 1
    assert count_broken_tables(nosep) == 1
    assert count_broken_tables("| a \\| b | c |\n| --- | --- |\n") == 0  # escaped pipe is not a column


def test_assess_flags_empty_garbled_and_scanned(tmp_path):
    assert assess_conversion("")[0] == 0
    score, flags = assess_conversion("正常な本文です。" * 20)
    assert score == 100 and flags == []
    score, flags = assess_conversion("本文" * 30 + "�" * 5)
    assert score < 100 and any("文字化け" in f for f in flags)
    pdf = tmp_path / "scan.pdf"
    _pdf(pdf, 10)
    score, flags = assess_conversion("短い本文です。" * 10, pdf)
    assert any("スキャンPDF" in f for f in flags) and score <= 80


def test_assess_flags_unrendered_shapes_in_pptx(tmp_path):
    p = tmp_path / "s.pptx"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("ppt/slides/slide1.xml", "<p:sld><p:cxnSp></p:cxnSp></p:sld>")
        z.writestr("ppt/media/image1.png", b"x")
    score, flags = assess_conversion("本文" * 30, p)
    assert any("図形・コネクタ 1 個" in f for f in flags) and any("画像 1 点" in f for f in flags)
    ok_score, ok_flags = assess_conversion("本文" * 30 + "\n```mermaid\nflowchart TD\n```", p)
    assert not any("図形" in f for f in ok_flags) and ok_score > score
