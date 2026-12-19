"""Extra coverage for the NDL Digital Collection parser."""

from unittest.mock import MagicMock, patch

import pytest

from convmd.parsers.media.ndl import convert_ndl

_R = "convmd.parsers.media.ndl.get_response"
_P = "convmd.parsers.media.ndl.process_iiif_manifest"
URL = "https://dl.ndl.go.jp/pid/1234567"


def _resp(data=None, status=200):
    r = MagicMock()
    r.status_code = status
    r.json.return_value = data
    return r


def test_ndl_no_pid(tmp_path):
    with patch(_R) as g:
        assert convert_ndl("https://dl.ndl.go.jp/ja/", tmp_path) is None
    g.assert_not_called()


def test_ndl_manifest_404(tmp_path):
    with patch(_R, return_value=_resp(status=404)), patch(_P) as p:
        assert convert_ndl(URL, tmp_path) is None
    p.assert_not_called()


def test_ndl_http_error(tmp_path):
    r = _resp({})
    r.raise_for_status.side_effect = RuntimeError("boom")
    with patch(_R, return_value=r):
        assert convert_ndl(URL, tmp_path) is None


def test_ndl_fetch_exception(tmp_path):
    with patch(_R, side_effect=ConnectionError("down")):
        assert convert_ndl(URL, tmp_path) is None


def test_ndl_bad_json(tmp_path):
    r = _resp()
    r.json.side_effect = ValueError("bad json")
    with patch(_R, return_value=r):
        assert convert_ndl(URL, tmp_path) is None


def test_ndl_metadata_and_flags(tmp_path):
    manifest = {
        "label": {"ja": ["源氏物語", "上"]},
        "metadata": [
            "not-a-dict",
            {"label": "著者", "value": ""},
            {"label": {"@value": "著者"}, "value": [{"@value": "紫式部"}, None, "校"]},
            {"label": [{"none": "Date"}], "value": {"en": "1700"}},
            {"label": "other", "value": "ignored"},
        ],
    }
    with patch(_R, return_value=_resp(manifest)), patch(_P, return_value="IMGS") as p:
        out = convert_ndl(URL, tmp_path, bilingual=True, workers=7)
    assert out is not None
    text = out.read_text(encoding="utf-8")
    assert "# 源氏物語 上" in text
    assert "- **著者**: 紫式部 校" in text
    assert "- **出版年月日**: 1700" in text
    assert "pid: " in text and "1234567" in text
    assert "## 画像および翻刻\nIMGS" in text
    kw = p.call_args.kwargs
    assert kw["ocr_prompt"] and kw["secondary_prompt"] and kw["max_workers"] == 7
    assert p.call_args.args[0].endswith("/1234567/manifest.json")


@pytest.mark.parametrize(
    "label, expected",
    [
        (None, "NDL_1234567"),
        ([], "NDL_1234567"),
        ({}, "NDL_1234567"),
        ({"fr": "Titre"}, "Titre"),
        ({"ja": "", "en": "English"}, "English"),
        (12345, "12345"),
        ([None, "A", ["B"]], "A B"),
    ],
)
def test_ndl_label_variants(label, expected, tmp_path):
    with patch(_R, return_value=_resp({"label": label})), patch(_P, return_value=""):
        out = convert_ndl(URL, tmp_path)
    assert out is not None
    text = out.read_text(encoding="utf-8")
    assert f"# {expected}\n" in text
    assert "不明" in text
    assert "## 画像および翻刻" not in text


def test_ndl_image_dir_exists(tmp_path):
    def fake(manifest_url, image_dir, **_):
        image_dir.mkdir(parents=True, exist_ok=True)
        return "IMG"

    with patch(_R, return_value=_resp({"label": "T"})), patch(_P, side_effect=fake):
        out = convert_ndl(URL, tmp_path, ocr=True)
    assert out is not None
    assert out.parent.name == out.stem
    assert "IMG" in out.read_text(encoding="utf-8")


def test_ndl_ocr_prompt_only(tmp_path):
    with patch(_R, return_value=_resp({"label": "T"})), patch(_P, return_value="") as p:
        convert_ndl("info:ndljp/pid/55", tmp_path, ocr=True)
    kw = p.call_args.kwargs
    assert kw["ocr_prompt"] and kw["secondary_prompt"] is None
