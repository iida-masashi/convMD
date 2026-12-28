"""Local kuzushiji OCR via honkoku-ocr-py (みんなで翻刻OCR), no Gemini/API key.

The heavy dependency (onnxruntime + ~289MB model) is optional: install with
``pip install "convmd-cli[honkoku]"`` or point ``$CONVMD_HONKOKU_CMD`` at a
``honkoku-ocr`` executable from a dedicated venv. Output is unreviewed OCR
transcription (Koji notation); callers must label it as such.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

_PAGE_TXT_RE = re.compile(r"__p(\d+)\.txt$")

INSTALL_HINT = (
    "honkoku-ocr not available; install convmd-cli[honkoku] or set "
    "CONVMD_HONKOKU_CMD to a honkoku-ocr executable"
)


def honkoku_command() -> list[str] | None:
    """Resolve how to invoke honkoku-ocr: env override, PATH, then this interpreter."""
    env_cmd = os.environ.get("CONVMD_HONKOKU_CMD")
    if env_cmd:
        return [env_cmd]
    found = shutil.which("honkoku-ocr")
    if found:
        return [found]
    try:
        import honkoku_ocr  # type: ignore[import-untyped, import-not-found]  # noqa: F401
    except ImportError:
        return None
    return [sys.executable, "-m", "honkoku_ocr.cli"]


def is_configured() -> bool:
    return honkoku_command() is not None


def transcribe_pdf_honkoku(pdf_path: Path, pages: str | None = None) -> str:
    """Transcribe a (possibly encrypted, image-only) PDF with honkoku-ocr.

    ``pages`` is a 1-based spec like ``"3-8,12"``; each selected page is OCRed
    via ``--frame`` so encrypted PDFs never need pypdf splitting. Returns
    Markdown with ``<!-- p.N -->`` markers, or "" on failure/unconfigured.
    """
    cmd = honkoku_command()
    if cmd is None:
        logger.warning(INSTALL_HINT)
        return ""

    frames: list[int] | None = None
    if pages:
        from convmd.parsers.pdf_pages import parse_page_spec

        total = _pdf_page_count(pdf_path)
        if total is None:
            return ""
        try:
            frames = [p - 1 for p in parse_page_spec(pages, total)]
        except ValueError as e:
            logger.error(f"Invalid --pages for honkoku OCR: {e}")
            return ""

    with tempfile.TemporaryDirectory() as td:
        out_dir = Path(td) / "out"
        runs: list[list[str]] = []
        if frames is None:
            runs.append([*cmd, str(pdf_path), "-o", str(out_dir), "--resume"])
        else:
            runs = [
                [*cmd, str(pdf_path), "--frame", str(f), "-o", str(out_dir), "--resume"]
                for f in frames
            ]
        for run in runs:
            logger.info(f"Running honkoku-ocr on {pdf_path.name} (local, no API)...")
            proc = subprocess.run(run, capture_output=True, text=True)
            if proc.returncode != 0:
                logger.error(f"honkoku-ocr failed: {proc.stderr.strip()[-500:]}")
                return ""
        parts: list[str] = []
        for txt in sorted(out_dir.glob("*.txt")):
            m = _PAGE_TXT_RE.search(txt.name)
            page_no = int(m.group(1)) if m else len(parts) + 1
            body = txt.read_text(encoding="utf-8").strip()
            parts.append(f"<!-- p.{page_no} -->\n\n{body}" if body else f"<!-- p.{page_no} -->")
        return "\n\n".join(parts).strip()


def transcribe_image_honkoku(image_path: Path) -> str:
    """Transcribe one page image (e.g. a IIIF canvas) with honkoku-ocr.

    Returns the plain transcription text, or "" on failure/unconfigured.
    Never falls back to Gemini or another engine.
    """
    cmd = honkoku_command()
    if cmd is None:
        logger.warning(INSTALL_HINT)
        return ""
    with tempfile.TemporaryDirectory() as td:
        out_dir = Path(td) / "out"
        run = [*cmd, str(image_path), "-o", str(out_dir), "--resume"]
        logger.info(f"Running honkoku-ocr on {image_path.name} (local, no API)...")
        proc = subprocess.run(run, capture_output=True, text=True)
        if proc.returncode != 0:
            logger.error(f"honkoku-ocr failed: {proc.stderr.strip()[-500:]}")
            return ""
        parts = [
            txt.read_text(encoding="utf-8").strip()
            for txt in sorted(out_dir.glob("*.txt"))
        ]
        return "\n\n".join(p for p in parts if p).strip()


def _pdf_page_count(pdf_path: Path) -> int | None:
    try:
        import pypdfium2 as pdfium  # type: ignore[import-untyped]

        return len(pdfium.PdfDocument(str(pdf_path)))
    except Exception as e:  # pypdfium2 raises PdfiumError and friends
        logger.error(f"Cannot open PDF for honkoku OCR page count: {e}")
        return None
