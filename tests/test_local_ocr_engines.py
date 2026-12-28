"""ndl-koten / kraken optional OCR engines: resolution and transcription (mocked CLI)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import patch

from convmd.core import kraken_ocr, ndl_koten


# ------------------------------------------------------------------ ndl-koten
def test_ndl_missing_dependencies_hint(monkeypatch, tmp_path):
    monkeypatch.delenv("CONVMD_NDL_KOTEN_PYTHON", raising=False)
    with patch.object(ndl_koten, "missing_dependencies", return_value=["onnxruntime"]):
        assert not ndl_koten.is_configured()
        assert ndl_koten.transcribe_image_ndl_koten(tmp_path / "x.png") == ""
    assert "convmd-cli[ndl-koten]" in ndl_koten.INSTALL_HINT


def test_ndl_transcribe_image_collects_txt(tmp_path, monkeypatch):
    monkeypatch.setenv("CONVMD_NDL_KOTEN_PYTHON", "/opt/venv/bin/python")
    img = tmp_path / "page-0001.png"
    img.write_bytes(b"fake")
    src = tmp_path / "src"
    src.mkdir()
    (src / "ocr.py").write_text("", encoding="utf-8")
    calls = []

    def fake_run(run, capture_output, text, cwd):
        calls.append((run, cwd))
        out_dir = Path(run[run.index("--output") + 1])
        (out_dir / "page-0001.txt").write_text("忌部郷\n種野山村", encoding="utf-8")
        return subprocess.CompletedProcess(run, 0, "", "")

    with (
        patch.object(ndl_koten, "ensure_checkout", return_value=src),
        patch.object(ndl_koten.subprocess, "run", side_effect=fake_run),
    ):
        assert ndl_koten.transcribe_image_ndl_koten(img) == "忌部郷\n種野山村"
    assert calls[0][0][0] == "/opt/venv/bin/python"
    assert calls[0][1] == src


def test_ndl_checkout_env_home(tmp_path, monkeypatch):
    root = tmp_path / "ndlkotenocr-lite"
    (root / "src" / "model").mkdir(parents=True)
    (root / "src" / "ocr.py").write_text("", encoding="utf-8")
    monkeypatch.setenv("CONVMD_NDL_KOTEN_HOME", str(root))
    assert ndl_koten.ensure_checkout() == root / "src"


def test_ndl_transcribe_pdf_pages(tmp_path, monkeypatch):
    monkeypatch.setenv("CONVMD_NDL_KOTEN_PYTHON", "python3")
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-fake")
    rendered = [(3, tmp_path / "page-0003.png"), (5, tmp_path / "page-0005.png")]
    with (
        patch(
            "convmd.core.pdf_render.render_pdf_pages", return_value=rendered
        ) as render,
        patch.object(
            ndl_koten, "transcribe_image_ndl_koten", side_effect=["三頁", "五頁"]
        ),
    ):
        result = ndl_koten.transcribe_pdf_ndl_koten(pdf, pages="3,5")
    assert result == "<!-- p.3 -->\n\n三頁\n\n<!-- p.5 -->\n\n五頁"
    assert render.call_args.kwargs["pages"] == "3,5"


# --------------------------------------------------------------------- kraken
def test_kraken_command_env_override(monkeypatch):
    monkeypatch.setenv("CONVMD_KRAKEN_CMD", "/opt/venv/bin/kraken")
    assert kraken_ocr.kraken_command() == ["/opt/venv/bin/kraken"]


def test_kraken_unconfigured(monkeypatch, tmp_path):
    monkeypatch.delenv("CONVMD_KRAKEN_CMD", raising=False)
    with (
        patch.object(kraken_ocr.shutil, "which", return_value=None),
        patch.object(kraken_ocr.Path, "is_file", return_value=False),
    ):
        assert not kraken_ocr.is_configured()
        assert kraken_ocr.transcribe_image_kraken(tmp_path / "x.png", "german_print") == ""
    assert "convmd-cli[kraken]" in kraken_ocr.INSTALL_HINT


def test_kraken_model_aliases_and_doi(monkeypatch, tmp_path):
    downloaded = tmp_path / "model.mlmodel"
    with patch.object(
        kraken_ocr, "_download_zenodo_model", return_value=downloaded
    ) as dl:
        assert kraken_ocr.resolve_model("catmus-medieval") == str(downloaded)
        assert dl.call_args.args == ("15030337",)
        assert kraken_ocr.resolve_model("german_print") == str(downloaded)
        assert dl.call_args.args == ("10519596",)
        assert kraken_ocr.resolve_model("10.5281/zenodo.999") == str(downloaded)
        assert dl.call_args.args == ("999",)
    assert kraken_ocr.resolve_model(None) is None
    local = tmp_path / "mine.mlmodel"
    local.write_bytes(b"x")
    assert kraken_ocr.resolve_model(str(local)) == str(local)
    assert kraken_ocr.resolve_model("some-model.mlmodel") == "some-model.mlmodel"


def test_kraken_transcribe_image(tmp_path, monkeypatch):
    monkeypatch.setenv("CONVMD_KRAKEN_CMD", "kraken")
    img = tmp_path / "page.png"
    img.write_bytes(b"fake")
    calls = []

    def fake_run(run, capture_output, text):
        calls.append(run)
        Path(run[3]).write_text("In principio erat Verbum", encoding="utf-8")
        return subprocess.CompletedProcess(run, 0, "", "")

    with (
        patch.object(kraken_ocr, "resolve_model", return_value="/m/catmus.mlmodel"),
        patch.object(kraken_ocr.subprocess, "run", side_effect=fake_run),
    ):
        result = kraken_ocr.transcribe_image_kraken(img, model="catmus-medieval")
    assert result == "In principio erat Verbum"
    assert calls[0][4:] == ["segment", "-bl", "ocr", "-m", "/m/catmus.mlmodel"]


def test_kraken_transcribe_pdf_requires_model(tmp_path, monkeypatch):
    monkeypatch.setenv("CONVMD_KRAKEN_CMD", "kraken")
    assert kraken_ocr.transcribe_pdf_kraken(tmp_path / "x.pdf") == ""


# ------------------------------------------------------------------ CLI wiring
def test_cli_ocr_engine_choices():
    from convmd.cli_args import build_parser, to_run_config

    for engine, model in [("ndl-koten", None), ("kraken", "german_print")]:
        args = build_parser().parse_args(
            ["x.pdf", "--ocr", "--ocr-engine", engine]
            + (["--ocr-model", model] if model else [])
        )
        cfg = to_run_config(args, Path("out"))
        assert cfg.ocr_engine == engine
        assert cfg.ocr_model == model
