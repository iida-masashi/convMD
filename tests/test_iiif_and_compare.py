"""IIIF v3 / page selection / direct manifests, OCR review score and two-engine cross-check."""

from unittest.mock import MagicMock, patch
from urllib.parse import urlparse

import pytest

from convmd import routing
from convmd.cli_args import build_parser, to_run_config
from convmd.core import iiif, ocr_compare, ocr_engines
from convmd.core.frontmatter import parse_frontmatter
from convmd.core.quality import assess_ocr
from convmd.parsers import office
from convmd.parsers.local_formats import convert_local_file
from convmd.parsers.media.iiif_manifest import convert_iiif

URL = "https://example.org/iiif/book/manifest.json"


def _v3(count):
    return {
        "type": "Manifest",
        "label": {"ja": ["絵巻"]},
        "items": [
            {
                "type": "Canvas",
                "items": [
                    {
                        "type": "AnnotationPage",
                        "items": [
                            {
                                "motivation": "painting",
                                "body": {"type": "Image", "id": f"https://img/{n}.jpg"},
                            }
                        ],
                    }
                ],
            }
            for n in range(1, count + 1)
        ],
    }


def _v2(count):
    return {
        "sequences": [
            {
                "canvases": [
                    {"images": [{"resource": {"@id": f"https://img/{n}.jpg"}}]}
                    for n in range(1, count + 1)
                ]
            }
        ]
    }


def _run(tmp_path, manifest, texts=None, **kwargs):
    """Run convert_iiif with faked HTTP and OCR; ``texts`` maps (engine, file name) to text."""
    response = MagicMock()
    response.json.return_value = manifest
    downloaded = []

    def download(url, path, client):
        downloaded.append(url)
        path.write_bytes(b"x")

    def transcribe(engine, path, **_):
        return (texts or {}).get((engine, path.name), "")

    with (
        patch("convmd.parsers.media.iiif_manifest.get_response", return_value=response),
        patch.object(iiif, "get_response", return_value=response),
        patch.object(iiif, "download_image", side_effect=download),
        patch.object(ocr_engines, "transcribe_image", side_effect=transcribe),
    ):
        out = convert_iiif(URL, tmp_path, workers=1, **kwargs)
    return out, sorted(downloaded)


@pytest.mark.parametrize("manifest", [_v2(3), _v3(3)])
def test_v2_and_v3_images_are_downloaded(tmp_path, manifest):
    out, downloaded = _run(tmp_path, manifest)
    assert downloaded == [f"https://img/{n}.jpg" for n in (1, 2, 3)]
    assert "![[images/page_0003.jpg]]" in out.read_text(encoding="utf-8")


def test_pages_selects_canvases_without_overwriting_the_full_output(tmp_path):
    full, _ = _run(tmp_path, _v3(3))
    part, downloaded = _run(tmp_path, _v3(3), pages="2-3")
    assert downloaded == ["https://img/2.jpg", "https://img/3.jpg"]
    assert part != full and "_p2-3" in part.name
    fm, _ = parse_frontmatter(part.read_text(encoding="utf-8"))
    assert fm["source"] == f"{URL}#pages=2-3" and fm["pages"] == "2-3"


def test_pages_out_of_range_raises(tmp_path):
    with pytest.raises(ValueError):
        _run(tmp_path, _v3(2), pages="5")


def test_non_iiif_json_is_rejected(tmp_path):
    assert _run(tmp_path, {"name": "web app"})[0] is None


def test_ocr_score_and_compare(tmp_path):
    texts = {
        ("ndlocr-lite", "page_0001.jpg"): "廃棄率の目標は三パーセントである。",
        ("honkoku", "page_0001.jpg"): "廃棄率の目標は五パーセントである。",
    }
    out, _ = _run(tmp_path, _v3(2), texts, ocr=True, ocr_compare="honkoku")
    fm, body = parse_frontmatter(out.read_text(encoding="utf-8"))
    assert fm["extraction"] == "ocr" and fm["ocr_compare_engine"] == "honkoku"
    assert 0.9 < fm["ocr_agreement"] < 1
    assert fm["quality_score"] == 50  # page 2 unread
    assert "三" in body.split("## OCR突き合わせ")[1] and "五" in body


def test_local_image_gets_score_and_compare(tmp_path):
    image = tmp_path / "a.png"
    image.write_bytes(b"\x89PNG")
    readings = {"ndlocr-lite": "青果の需要予測", "honkoku": "青果の需要予想"}
    with (
        patch("convmd.core.ndlocr_lite.is_configured", return_value=True),
        patch("convmd.core.ndlocr_lite.transcribe_image_ndlocr", return_value=readings["ndlocr-lite"]),
        patch.object(ocr_engines, "second_reading", return_value=readings["honkoku"]),
    ):
        out = convert_local_file(image, tmp_path / "out", ocr=True, ocr_compare="honkoku")
    fm, body = parse_frontmatter(out.read_text(encoding="utf-8"))
    assert fm["ocr_agreement"] < 0.9 and fm["quality_score"] == 80
    assert "## OCR突き合わせ" in body


def test_scanned_pdf_pages_are_read_twice(tmp_path):
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(b"%PDF")
    primary = "<!-- p.1 -->\n\nあいうえおかきくけこ\n\n<!-- p.2 -->\n\nさしすせそたちつてと"
    asked = []

    def one_page(path, number, *, ocr_engine, **_):
        asked.append((number, ocr_engine))
        return "あいうえおかきくけこ"

    with (
        patch.object(office, "_convert_to_markdown_text", return_value=None),
        patch.object(office, "_local_pdf_fallback", return_value=primary),
        patch.object(office, "_ocr_one_page", side_effect=one_page),
    ):
        out = office.convert_office_file(pdf, tmp_path / "out", ocr=True, ocr_compare="honkoku")
    fm, body = parse_frontmatter(out.read_text(encoding="utf-8"))
    assert asked == [(1, "honkoku"), (2, "honkoku")]
    assert fm["ocr_agreement"] == 0.5
    assert "### p.2" in body


def test_compare_ignores_width_and_line_breaks():
    section, agreement = ocr_compare.compare_report([("p.1", "ＡＢ\n12", "AB 12")], "a", "b")
    assert agreement == 1.0 and "### p.1" not in section


def test_compare_needs_ocr_and_a_different_engine():
    assert ocr_compare.compare_engine(False, "ndlocr-lite", "honkoku") is None
    assert ocr_compare.compare_engine(True, "honkoku", "honkoku") is None
    assert ocr_compare.compare_engine(True, "ndlocr-lite", "honkoku") == "honkoku"


def test_assess_ocr_flags_unreadable_marks():
    score, flags = assess_ocr([("p.1", "〓〓〓あい")])
    assert score == 80 and "判読不能の記号が多い" in flags


def test_cli_passes_ocr_compare(tmp_path):
    args = build_parser().parse_args(["x", "--ocr", "--ocr-compare", "honkoku"])
    assert to_run_config(args, tmp_path).ocr_compare == "honkoku"


@pytest.mark.parametrize(
    "url, expected",
    [
        (URL, True),
        ("https://dl.ndl.go.jp/api/iiif/1/manifest.json", True),
        ("https://example.org/manifest.json", False),
        ("https://example.org/iiif/info", False),
    ],
)
def test_manifest_url_detection(url, expected):
    assert routing._is_iiif_manifest(urlparse(url)) is expected
    assert routing._allows_parallel_fallback(url, urlparse(url)) is not expected


def test_failing_second_engine_keeps_the_first_reading(tmp_path):
    def transcribe(engine, path, **_):
        if engine == "honkoku":
            raise RuntimeError("boom")
        return "本文"

    response = MagicMock()
    response.json.return_value = _v3(1)
    with (
        patch("convmd.parsers.media.iiif_manifest.get_response", return_value=response),
        patch.object(iiif, "get_response", return_value=response),
        patch.object(iiif, "download_image", side_effect=lambda u, p, c: p.write_bytes(b"x")),
        patch.object(ocr_engines, "transcribe_image", side_effect=transcribe),
    ):
        out = convert_iiif(URL, tmp_path, workers=1, ocr=True, ocr_compare="honkoku")
    body = out.read_text(encoding="utf-8")
    assert "> 本文" in body and "honkoku では読み取れませんでした" in body


def test_long_differences_are_clipped():
    section, _ = ocr_compare.compare_report([("p.1", "あ" * 10, "い" * 500)], "a", "b")
    assert len(section) < 500
