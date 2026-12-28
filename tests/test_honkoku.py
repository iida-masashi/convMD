"""honkoku-ocr integration: command resolution and PDF transcription (mocked CLI)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import patch

from convmd.core import honkoku


def test_command_env_override(monkeypatch):
    monkeypatch.setenv("CONVMD_HONKOKU_CMD", "/opt/venv/bin/honkoku-ocr")
    assert honkoku.honkoku_command() == ["/opt/venv/bin/honkoku-ocr"]


def test_transcribe_collects_pages(tmp_path, monkeypatch):
    monkeypatch.setenv("CONVMD_HONKOKU_CMD", "honkoku-ocr")
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-fake")

    def fake_run(run, capture_output, text):
        out_dir = Path(run[run.index("-o") + 1])
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "doc__abc__p0002.txt").write_text("二頁目", encoding="utf-8")
        (out_dir / "doc__abc__p0001.txt").write_text("一頁目", encoding="utf-8")
        return subprocess.CompletedProcess(run, 0, "", "")

    with patch.object(honkoku.subprocess, "run", side_effect=fake_run):
        result = honkoku.transcribe_pdf_honkoku(pdf)
    assert result == "<!-- p.1 -->\n\n一頁目\n\n<!-- p.2 -->\n\n二頁目"


def test_transcribe_pages_uses_frames(tmp_path, monkeypatch):
    monkeypatch.setenv("CONVMD_HONKOKU_CMD", "honkoku-ocr")
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-fake")
    calls = []

    def fake_run(run, capture_output, text):
        calls.append(run)
        out_dir = Path(run[run.index("-o") + 1])
        out_dir.mkdir(parents=True, exist_ok=True)
        frame = int(run[run.index("--frame") + 1])
        (out_dir / f"doc__abc__p{frame + 1:04d}.txt").write_text("本文", encoding="utf-8")
        return subprocess.CompletedProcess(run, 0, "", "")

    with (
        patch.object(honkoku, "_pdf_page_count", return_value=10),
        patch.object(honkoku.subprocess, "run", side_effect=fake_run),
    ):
        result = honkoku.transcribe_pdf_honkoku(pdf, pages="3,5-6")
    assert [c[c.index("--frame") + 1] for c in calls] == ["2", "4", "5"]
    assert "<!-- p.3 -->" in result and "<!-- p.6 -->" in result


def test_transcribe_unconfigured(monkeypatch, tmp_path):
    monkeypatch.delenv("CONVMD_HONKOKU_CMD", raising=False)
    with patch.object(honkoku.shutil, "which", return_value=None):
        # honkoku_ocr may be importable in some envs; force the miss either way.
        with patch.dict("sys.modules", {"honkoku_ocr": None}):
            assert honkoku.transcribe_pdf_honkoku(tmp_path / "x.pdf") == ""


def test_transcribe_image(tmp_path, monkeypatch):
    monkeypatch.setenv("CONVMD_HONKOKU_CMD", "honkoku-ocr")
    img = tmp_path / "page_0001.jpg"
    img.write_bytes(b"\xff\xd8fake")
    calls = []

    def fake_run(run, capture_output, text):
        calls.append(run)
        out_dir = Path(run[run.index("-o") + 1])
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "page_0001__abc.txt").write_text("くずし字本文", encoding="utf-8")
        return subprocess.CompletedProcess(run, 0, "", "")

    with patch.object(honkoku.subprocess, "run", side_effect=fake_run):
        result = honkoku.transcribe_image_honkoku(img)
    assert result == "くずし字本文"
    assert calls[0][1] == str(img)


def test_transcribe_image_unconfigured(monkeypatch, tmp_path):
    monkeypatch.delenv("CONVMD_HONKOKU_CMD", raising=False)
    with patch.object(honkoku.shutil, "which", return_value=None):
        with patch.dict("sys.modules", {"honkoku_ocr": None}):
            assert honkoku.transcribe_image_honkoku(tmp_path / "x.jpg") == ""
    assert "convmd-cli[honkoku]" in honkoku.INSTALL_HINT
