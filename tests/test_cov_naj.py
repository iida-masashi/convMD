"""Extra coverage for the NAJ (National Archives of Japan) parser."""

from unittest.mock import patch

import pytest

from convmd.parsers.media.naj import convert_naj

_P = "convmd.parsers.media.naj.process_iiif_manifest"


@pytest.mark.parametrize(
    "url",
    [
        "https://www.digital.archives.go.jp/img/",
        "https://www.digital.archives.go.jp/other/123",
        "https://www.digital.archives.go.jp/iiif",
        "https://www.digital.archives.go.jp/img",
    ],
)
def test_naj_missing_item_id(url, tmp_path):
    with patch(_P) as m:
        assert convert_naj(url, tmp_path) is None
    m.assert_not_called()


def test_naj_iiif_url_and_bilingual(tmp_path):
    url = "https://www.digital.archives.go.jp/api/iiif/9999/manifest.json"
    with patch(_P, return_value="IMG") as m:
        out = convert_naj(url, tmp_path, bilingual=True, workers=2)
    assert out is not None and out.name == "NAJ_9999.md"
    kw = m.call_args.kwargs
    assert kw["manifest_url"].endswith("/api/iiif/9999/manifest.json")
    assert kw["ocr_prompt"] and "和古書" in kw["ocr_prompt"]
    assert kw["secondary_prompt"] and "現代日本語" in kw["secondary_prompt"]
    assert kw["max_workers"] == 2


def test_naj_no_ocr_passes_no_prompt(tmp_path):
    with patch(_P, return_value="IMG") as m:
        convert_naj("https://www.digital.archives.go.jp/img/42", tmp_path)
    kw = m.call_args.kwargs
    assert kw["ocr_prompt"] is None
    assert kw["secondary_prompt"] is None


def test_naj_empty_result_returns_none(tmp_path):
    with patch(_P, return_value=""):
        assert convert_naj("https://www.digital.archives.go.jp/img/42", tmp_path) is None
    assert not list(tmp_path.glob("*.md"))


def test_naj_image_dir_exists_writes_inside_item_dir(tmp_path):
    def fake(*, manifest_url, image_dir, **_):
        image_dir.mkdir(parents=True, exist_ok=True)
        return "IMG"

    with patch(_P, side_effect=fake):
        out = convert_naj("https://www.digital.archives.go.jp/img/77", tmp_path)
    assert out is not None
    assert out.parent.name == out.stem
    assert "IMG" in out.read_text(encoding="utf-8")
