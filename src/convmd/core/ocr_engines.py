"""One-image OCR by engine name ("" when the engine is unavailable or reads nothing)."""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

ENGINES = ("ndlocr-lite", "gemini", "honkoku", "ndl-koten", "kraken")


def transcribe_image(
    engine: str, path: Path, *, model: str | None = None, prompt: str | None = None
) -> str:
    if engine == "gemini":
        from convmd.core.ocr import transcribe_image_with_gemini

        return transcribe_image_with_gemini(path, prompt=prompt)
    if engine == "ndlocr-lite":
        from convmd.core import ndlocr_lite

        return ndlocr_lite.transcribe_image_ndlocr(path)
    if engine == "honkoku":
        from convmd.core import honkoku

        return honkoku.transcribe_image_honkoku(path)
    if engine == "ndl-koten":
        from convmd.core import ndl_koten

        return ndl_koten.transcribe_image_ndl_koten(path)
    if engine == "kraken":
        from convmd.core import kraken_ocr

        return kraken_ocr.transcribe_image_kraken(path, model=model)
    logger.warning(f"Unknown OCR engine: {engine}")
    return ""


def second_reading(
    engine: str, path: Path, *, model: str | None = None, prompt: str | None = None
) -> str:
    """The cross-check reading; a failure must never cost the first engine's result."""
    try:
        return transcribe_image(engine, path, model=model, prompt=prompt)
    except Exception as e:
        logger.warning(f"Second OCR ({engine}) failed for {path.name}: {e}")
        return ""
