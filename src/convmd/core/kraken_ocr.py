"""Local historical-script OCR via Kraken, no Gemini/API key.

Optional feature: nothing here is installed by default. Install with
``pip install "convmd-cli[kraken]"`` (pulls torch etc.), or point
``$CONVMD_KRAKEN_CMD`` at a ``kraken`` executable from a dedicated venv.

A recognition model must be chosen explicitly (``--ocr-model``); models are
downloaded on first use only, never at install time:

- ``catmus-medieval``: CATMuS Medieval, medieval Latin-script manuscripts
  (Zenodo 10.5281/zenodo.15030337, CC BY 4.0)
- ``german_print`` (alias ``german-print``): printed German/Latin incl.
  Fraktur (Zenodo 10.5281/zenodo.10519596, CC0-1.0)
- a Zenodo DOI (``10.5281/zenodo.<id>``), a path to a ``.mlmodel`` file, or a
  model filename already in Kraken's model directory

Abbreviations are not expanded by CATMuS Medieval (graphematic output).
Output is unreviewed OCR transcription; callers must label it as such.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

logger = logging.getLogger(__name__)

MODEL_ALIASES: dict[str, str] = {
    "catmus-medieval": "10.5281/zenodo.15030337",
    "german_print": "10.5281/zenodo.10519596",
    "german-print": "10.5281/zenodo.10519596",
}
_DOI_RE = re.compile(r"^10\.5281/zenodo\.(\d+)$")

INSTALL_HINT = (
    "Kraken is not available; install the optional extra convmd-cli[kraken] "
    "(e.g. `uv sync --extra kraken`) or set CONVMD_KRAKEN_CMD to a kraken "
    "executable, and choose a model with --ocr-model "
    "(catmus-medieval / german_print / DOI / .mlmodel path)"
)


def kraken_command() -> list[str] | None:
    """Resolve how to invoke kraken: env override, PATH, then this venv's bin."""
    env_cmd = os.environ.get("CONVMD_KRAKEN_CMD")
    if env_cmd:
        return [env_cmd]
    found = shutil.which("kraken")
    if found:
        return [found]
    sibling = Path(sys.executable).parent / "kraken"
    if sibling.is_file():
        return [str(sibling)]
    return None


def is_configured() -> bool:
    return kraken_command() is not None


def _model_cache_dir(record_id: str) -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "convmd" / "kraken-models" / record_id


def _download_zenodo_model(record_id: str) -> Path | None:
    """Download the .mlmodel of a Zenodo record into the convMD cache (once)."""
    cache = _model_cache_dir(record_id)
    existing = sorted(cache.glob("*.mlmodel"))
    if existing:
        return existing[0]
    api = f"https://zenodo.org/api/records/{record_id}"
    try:
        with urllib.request.urlopen(api, timeout=60) as resp:
            record = json.load(resp)
        files = [
            f for f in record.get("files", []) if f.get("key", "").endswith(".mlmodel")
        ]
        if not files:
            logger.error(f"Zenodo record {record_id} has no .mlmodel file")
            return None
        entry = files[0]
        url = entry["links"]["self"]
        cache.mkdir(parents=True, exist_ok=True)
        dest = cache / Path(entry["key"]).name
        logger.info(
            f"Downloading Kraken model {dest.name} from Zenodo {record_id} "
            "(first use only)..."
        )
        tmp = dest.with_suffix(".part")
        urllib.request.urlretrieve(url, tmp)
        tmp.rename(dest)
        return dest
    except Exception as e:
        logger.error(f"Cannot download Kraken model from Zenodo {record_id}: {e}")
        return None


def resolve_model(model: str | None) -> str | None:
    """Resolve --ocr-model to a .mlmodel path / kraken model name, or None."""
    if not model:
        logger.warning(
            "Kraken OCR needs --ocr-model (catmus-medieval for medieval Latin "
            "manuscripts, german_print for Fraktur/German print, a Zenodo DOI, "
            "or a .mlmodel path)"
        )
        return None
    path = Path(model).expanduser()
    if path.is_file():
        return str(path)
    doi = MODEL_ALIASES.get(model.lower(), model)
    m = _DOI_RE.match(doi)
    if m:
        downloaded = _download_zenodo_model(m.group(1))
        return str(downloaded) if downloaded else None
    # Bare filename: let Kraken look it up in its own model directory.
    return model


def transcribe_image_kraken(image_path: Path, model: str | None = None) -> str:
    """Segment + recognize one page image; "" when unconfigured or on failure."""
    cmd = kraken_command()
    if cmd is None:
        logger.warning(INSTALL_HINT)
        return ""
    resolved = resolve_model(model)
    if resolved is None:
        return ""
    with tempfile.TemporaryDirectory() as td:
        out_txt = Path(td) / "out.txt"
        run = [
            *cmd,
            "-i",
            str(image_path.resolve()),
            str(out_txt),
            "segment",
            "-bl",
            "ocr",
            "-m",
            resolved,
        ]
        logger.info(f"Running Kraken ({model}) on {image_path.name} (local, no API)...")
        proc = subprocess.run(run, capture_output=True, text=True)
        if proc.returncode != 0:
            logger.error(f"Kraken failed: {proc.stderr.strip()[-500:]}")
            return ""
        if not out_txt.is_file():
            logger.error("Kraken produced no text output")
            return ""
        return out_txt.read_text(encoding="utf-8").strip()


def transcribe_pdf_kraken(
    pdf_path: Path, pages: str | None = None, model: str | None = None
) -> str:
    """Transcribe an image PDF page by page with ``<!-- p.N -->`` markers."""
    if not is_configured():
        logger.warning(INSTALL_HINT)
        return ""
    if resolve_model(model) is None:
        return ""
    from convmd.core.pdf_render import render_pdf_pages

    cmd = kraken_command() or []
    venv_python = str(Path(cmd[0]).parent / "python") if cmd else None
    with tempfile.TemporaryDirectory() as td:
        rendered = render_pdf_pages(
            pdf_path, Path(td) / "pages", pages=pages, python=venv_python
        )
        if rendered is None:
            return ""
        parts: list[str] = []
        for page_no, png in rendered:
            body = transcribe_image_kraken(png, model=model)
            parts.append(f"<!-- p.{page_no} -->\n\n{body}" if body else f"<!-- p.{page_no} -->")
        return "\n\n".join(parts).strip()
