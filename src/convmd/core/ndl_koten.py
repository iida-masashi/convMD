"""Local classical-Japanese OCR via NDL古典籍OCR-Lite, no Gemini/API key.

Optional feature: nothing here is installed by default. Install the runtime
dependencies with ``pip install "convmd-cli[ndl-koten]"`` (onnxruntime, numpy,
pillow, lxml, networkx, tqdm, pypdfium2), or point
``$CONVMD_NDL_KOTEN_PYTHON`` at the python of a dedicated venv that has them.

NDL古典籍OCR-Lite itself is not on PyPI: it is the application repository
https://github.com/ndl-lab/ndlkotenocr-lite (CC BY 4.0, models included,
~82MB of ONNX). On first use convMD downloads a pinned commit tarball into
``~/.cache/convmd/``; set ``$CONVMD_NDL_KOTEN_HOME`` to an existing checkout
(repository root or its ``src/``) to skip the download. Output is unreviewed
OCR transcription; callers must label it as such.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

logger = logging.getLogger(__name__)

# Pinned upstream commit (2026-12-17) so first-use downloads are reproducible.
NDL_KOTEN_COMMIT = "8293e0e33b24bba66e187badf2b0de97ca5f6487"
_TARBALL_URL = (
    "https://codeload.github.com/ndl-lab/ndlkotenocr-lite/tar.gz/" + NDL_KOTEN_COMMIT
)
_REQUIRED_MODULES = ("onnxruntime", "numpy", "PIL", "lxml", "networkx", "tqdm", "yaml")

INSTALL_HINT = (
    "NDL古典籍OCR-Lite is not available; install the optional extra "
    'convmd-cli[ndl-koten] (e.g. `uv sync --extra ndl-koten`) or set '
    "CONVMD_NDL_KOTEN_PYTHON to a python that has its dependencies"
)


def _python() -> str:
    return os.environ.get("CONVMD_NDL_KOTEN_PYTHON") or sys.executable


def missing_dependencies() -> list[str]:
    """Runtime modules missing from this interpreter ([] when env python is set)."""
    if os.environ.get("CONVMD_NDL_KOTEN_PYTHON"):
        return []
    import importlib.util

    return [m for m in _REQUIRED_MODULES if importlib.util.find_spec(m) is None]


def is_configured() -> bool:
    return not missing_dependencies()


def _src_dir(root: Path) -> Path | None:
    for cand in (root, root / "src"):
        if (cand / "ocr.py").is_file() and (cand / "model").is_dir():
            return cand
    return None


def _cache_root() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "convmd" / f"ndlkotenocr-lite-{NDL_KOTEN_COMMIT[:12]}"


def ensure_checkout() -> Path | None:
    """Return the upstream ``src/`` dir, downloading the pinned tarball once."""
    env_home = os.environ.get("CONVMD_NDL_KOTEN_HOME")
    if env_home:
        src = _src_dir(Path(env_home).expanduser())
        if src is None:
            logger.error(
                f"CONVMD_NDL_KOTEN_HOME={env_home} has no src/ocr.py + src/model; "
                "point it at a ndlkotenocr-lite checkout"
            )
        return src

    root = _cache_root()
    src = _src_dir(root)
    if src is not None:
        return src

    logger.info(
        "Downloading NDL古典籍OCR-Lite (pinned commit, ~77MB, CC BY 4.0) "
        f"to {root} (first use only)..."
    )
    root.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(dir=root.parent))
    try:
        tarball = tmp / "ndlkotenocr-lite.tar.gz"
        urllib.request.urlretrieve(_TARBALL_URL, tarball)
        with tarfile.open(tarball) as tf:
            members = []
            for m in tf.getmembers():
                parts = Path(m.name).parts
                # Keep only <repo>/src/** and strip the top-level directory.
                if len(parts) > 2 and parts[1] == "src" and ".." not in parts:
                    m.name = str(Path(*parts[1:]))
                    members.append(m)
            tf.extractall(tmp / "extract", members=members, filter="data")
        if root.exists():
            shutil.rmtree(root)
        (tmp / "extract").rename(root)
    except Exception as e:
        logger.error(f"Cannot download NDL古典籍OCR-Lite: {e}")
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return _src_dir(root)


def transcribe_image_ndl_koten(image_path: Path) -> str:
    """Transcribe one page image; "" when unconfigured or on failure."""
    missing = missing_dependencies()
    if missing:
        logger.warning(f"{INSTALL_HINT} (missing: {', '.join(missing)})")
        return ""
    src = ensure_checkout()
    if src is None:
        return ""
    with tempfile.TemporaryDirectory() as td:
        out_dir = Path(td) / "out"
        out_dir.mkdir()
        run = [
            _python(),
            str(src / "ocr.py"),
            "--sourceimg",
            str(image_path.resolve()),
            "--output",
            str(out_dir),
        ]
        logger.info(f"Running NDL古典籍OCR-Lite on {image_path.name} (local, no API)...")
        proc = subprocess.run(run, capture_output=True, text=True, cwd=src)
        if proc.returncode != 0:
            logger.error(f"NDL古典籍OCR-Lite failed: {proc.stderr.strip()[-500:]}")
            return ""
        txt = out_dir / f"{image_path.stem}.txt"
        if not txt.is_file():
            logger.error("NDL古典籍OCR-Lite produced no .txt output")
            return ""
        return txt.read_text(encoding="utf-8").strip()


def transcribe_pdf_ndl_koten(pdf_path: Path, pages: str | None = None) -> str:
    """Transcribe an image PDF page by page with ``<!-- p.N -->`` markers."""
    if not is_configured():
        logger.warning(INSTALL_HINT)
        return ""
    from convmd.core.pdf_render import render_pdf_pages

    with tempfile.TemporaryDirectory() as td:
        rendered = render_pdf_pages(pdf_path, Path(td) / "pages", pages=pages, python=_python())
        if rendered is None:
            return ""
        parts: list[str] = []
        for page_no, png in rendered:
            body = transcribe_image_ndl_koten(png)
            parts.append(f"<!-- p.{page_no} -->\n\n{body}" if body else f"<!-- p.{page_no} -->")
        return "\n\n".join(parts).strip()
