"""Minimal public release: local-first OCR, paid opt-in, schema v1."""

from pathlib import Path
from unittest.mock import patch

from convmd.cli_args import RunConfig, build_parser, to_run_config
from convmd.core import ndlocr_lite
from convmd.core.frontmatter import parse_frontmatter
from convmd.core.utils import generate_frontmatter


def test_defaults_are_local_first_and_paid_opt_in(tmp_path):
    cfg = RunConfig(target="x", output_dir=tmp_path)
    assert cfg.ocr_engine == "ndlocr-lite"
    assert cfg.parallel_fallback is False
    args = build_parser().parse_args(["https://example.com", "--parallel-fallback"])
    assert to_run_config(args, tmp_path).parallel_fallback is True
    args = build_parser().parse_args(
        ["x.pdf", "--ocr", "--ocr-engine", "honkoku"]
    )
    assert to_run_config(args, tmp_path).ocr_engine == "honkoku"


def test_schema_v1_core_keys_always_present():
    fm, _ = parse_frontmatter(generate_frontmatter("T", "https://e.com") + "body")
    assert fm["schema_version"] == 1
    assert fm["convmd_version"]
    assert fm["extraction"] == "direct"
    assert fm["evidence_type"] == "unspecified"
    assert fm["quality_score"] is None
    assert fm["quality_flags"] == []
    assert fm["ocr_engine"] is None
    assert fm["external_service"] is None
    assert fm["paid_service_used"] is False


def test_ndlocr_unconfigured_never_falls_back(monkeypatch, tmp_path):
    monkeypatch.delenv("CONVMD_NDLOCR_CMD", raising=False)
    with patch.object(ndlocr_lite, "_command", return_value=None):
        assert ndlocr_lite.is_configured() is False
        assert ndlocr_lite.transcribe_image_ndlocr(tmp_path / "a.png") == ""
    assert "convmd-cli[ndlocr]" in ndlocr_lite.INSTALL_HINT
    assert "will not fall back to Gemini" in ndlocr_lite.INSTALL_HINT


def test_ndlocr_image_via_external_command(tmp_path, monkeypatch):
    import sys

    img = tmp_path / "page.png"
    img.write_bytes(b"\x89PNG")
    # A Python fake invoked via the interpreter: a shell script is not an
    # executable format on Windows (WinError 193).
    fake = tmp_path / "fake_ndlocr.py"
    fake.write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "args = sys.argv[1:]\n"
        "out = Path(args[args.index('--output') + 1])\n"
        "(out / 'page.txt').write_text('OCR本文', encoding='utf-8')\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CONVMD_NDLOCR_CMD", f'"{sys.executable}" "{fake}"')
    assert ndlocr_lite.is_configured() is True
    assert ndlocr_lite.transcribe_image_ndlocr(img) == "OCR本文"


def test_image_without_explicit_ocr_is_not_sent_to_gemini(tmp_path):
    from convmd.parsers.local_formats import convert_local_file

    img = tmp_path / "shot.png"
    img.write_bytes(b"\x89PNG")
    with patch("convmd.core.ocr.transcribe_image_with_gemini") as mock_gemini:
        assert convert_local_file(img, tmp_path / "out") is None
    mock_gemini.assert_not_called()
    assert isinstance(Path(tmp_path), Path)
