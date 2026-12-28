"""Local modern-Japanese OCR via NDLOCR-Lite (National Diet Library).

Optional feature: install with ``pip install "convmd-cli[ndlocr]"`` or point
``$CONVMD_NDLOCR_CMD`` at an external ``ndlocr-lite`` executable. NDLOCR-Lite
is CC BY 4.0; its bundled model also requires compliance with the DINOv3
license (see THIRD_PARTY_NOTICES.md). Models (~157 MB) are downloaded and
SHA-256 verified by ndlocr-lite itself on first OCR run. No document content
is sent to an external service. Output is unreviewed OCR transcription.
"""

from __future__ import annotations

import logging
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

INSTALL_HINT = (
    "NDLOCR-Lite is not available; install the optional extra "
    'convmd-cli[ndlocr] (e.g. `uv tool install "convmd-cli[ndlocr]"`) or set '
    "CONVMD_NDLOCR_CMD to an ndlocr-lite executable. "
    "ConvMD will not fall back to Gemini automatically; "
    "use --ocr-engine gemini to opt in explicitly."
)


def _command() -> list[str] | None:
    env_cmd = os.environ.get("CONVMD_NDLOCR_CMD")
    if env_cmd:
        # Allow a full command line, e.g. "python C:\\path\\ndlocr.py".
        parts = shlex.split(env_cmd, posix=os.name != "nt")
        if os.name == "nt":
            parts = [p.strip('"') for p in parts]
        return parts or None
    exe = shutil.which("ndlocr-lite")
    if exe:
        return [exe]
    # Installed into the same environment as convmd (extra): the console
    # script sits next to the interpreter even if that dir is not on PATH.
    for name in ("ndlocr-lite", "ndlocr-lite.exe"):
        sibling = Path(sys.executable).parent / name
        if sibling.is_file():
            return [str(sibling)]
    return None


def is_configured() -> bool:
    return _command() is not None


def transcribe_image_ndlocr(image_path: Path) -> str:
    """Transcribe one image; "" when unconfigured or on failure."""
    cmd = _command()
    if cmd is None:
        logger.warning(INSTALL_HINT)
        return ""
    with tempfile.TemporaryDirectory() as td:
        out_dir = Path(td) / "out"
        out_dir.mkdir()
        run = [*cmd, "--sourceimg", str(image_path.resolve()), "--output", str(out_dir)]
        logger.info(f"Running NDLOCR-Lite on {image_path.name} (local, no API)...")
        proc = subprocess.run(run, capture_output=True, text=True)
        if proc.returncode != 0:
            logger.error(f"NDLOCR-Lite failed: {proc.stderr.strip()[-500:]}")
            return ""
        txt = out_dir / f"{image_path.stem}.txt"
        if not txt.is_file():
            candidates = sorted(out_dir.glob("*.txt"))
            if not candidates:
                logger.error("NDLOCR-Lite produced no .txt output")
                return ""
            txt = candidates[0]
        return txt.read_text(encoding="utf-8").strip()


def transcribe_pdf_ndlocr(pdf_path: Path, pages: str | None = None) -> str:
    """Transcribe an image PDF page by page with ``<!-- p.N -->`` markers."""
    if not is_configured():
        logger.warning(INSTALL_HINT)
        return ""
    from convmd.core.pdf_render import render_pdf_pages

    with tempfile.TemporaryDirectory() as td:
        rendered = render_pdf_pages(pdf_path, Path(td) / "pages", pages=pages)
        if rendered is None:
            return ""
        parts: list[str] = []
        for page_no, png in rendered:
            text = transcribe_image_ndlocr(png)
            parts.append(f"<!-- p.{page_no} -->\n\n{text}" if text else f"<!-- p.{page_no} -->")
        return "\n\n".join(parts).strip()
