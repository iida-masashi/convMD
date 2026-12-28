"""IIIF manifest processing: download canvas images and optionally OCR them."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx

from convmd.constants import DEFAULT_TIMEOUT, DOWNLOAD_TIMEOUT, USER_AGENT
from convmd.core import gemini
from convmd.core.http import _request_with_retry, get_client, get_response
from convmd.core.ocr import transcribe_image_with_gemini

logger = logging.getLogger(__name__)


def download_image(url: str, output_path: Path, client: httpx.Client) -> None:
    """Download an image from a URL to the local filesystem.

    Callers share one ``client`` across a set of images so connections are reused.
    """
    response = _request_with_retry(
        lambda: client.get(url, headers={"User-Agent": USER_AGENT}),
        url=url,
    )
    response.raise_for_status()
    output_path.write_bytes(response.content)


def process_iiif_manifest(
    manifest_url: str,
    image_dir: Path,
    ocr_prompt: str | None = None,
    *,
    secondary_prompt: str | None = None,
    max_workers: int = 4,
    ocr_engine: str = "ndlocr-lite",
    ocr_model: str | None = None,
) -> str:
    """Download all canvas images from a IIIF manifest and return Markdown.

    If a Gemini API key is configured and ``ocr_prompt`` is supplied, each image
    is also transcribed. When ``secondary_prompt`` is given (e.g. modern-language
    translation), it is appended as a second blockquote after the OCR result.
    """
    try:
        res = get_response(manifest_url, timeout=DEFAULT_TIMEOUT)
        res.raise_for_status()
        manifest_data = res.json()
    except Exception as e:
        logger.warning(f"Failed to process IIIF manifest from {manifest_url}: {e}")
        return ""

    sequences = manifest_data.get("sequences", [])
    if not sequences:
        return ""

    image_dir.mkdir(parents=True, exist_ok=True)
    canvases: list[dict[str, Any]] = sequences[0].get("canvases", [])
    logger.info(f"Found {len(canvases)} images in IIIF manifest.")

    # Gemini OCR only when explicitly selected (or bilingual translation,
    # which is itself an explicit Gemini opt-in). Local engines never
    # fall back to Gemini.
    use_gemini = ocr_engine == "gemini" or secondary_prompt is not None
    do_ocr = ocr_prompt is not None and (gemini.is_configured() if use_gemini else True)
    do_secondary = do_ocr and secondary_prompt is not None

    def _transcribe(img_path: Path) -> str:
        if use_gemini:
            return transcribe_image_with_gemini(img_path, prompt=ocr_prompt)
        if ocr_engine == "ndlocr-lite":
            from convmd.core import ndlocr_lite

            return ndlocr_lite.transcribe_image_ndlocr(img_path)
        if ocr_engine == "honkoku":
            from convmd.core import honkoku

            return honkoku.transcribe_image_honkoku(img_path)
        if ocr_engine == "ndl-koten":
            from convmd.core import ndl_koten

            return ndl_koten.transcribe_image_ndl_koten(img_path)
        if ocr_engine == "kraken":
            from convmd.core import kraken_ocr

            return kraken_ocr.transcribe_image_kraken(img_path, model=ocr_model)
        logger.warning(
            f"--ocr-engine {ocr_engine} does not read IIIF images; "
            "images are saved without transcription (no Gemini fallback)"
        )
        return ""

    def _process_canvas(item: tuple[int, dict[str, Any]], client: httpx.Client) -> str:
        i, canvas = item
        chunk = ""
        try:
            images = canvas.get("images", [])
            if not images:
                return ""

            full_img_url = images[0]["resource"]["@id"]
            img_filename = f"page_{i + 1:04d}.jpg"
            img_path = image_dir / img_filename
            download_image(full_img_url, img_path, client)

            chunk += f"![[images/{img_filename}]]\n"

            if do_ocr:
                transcription = _transcribe(img_path)
                if transcription:
                    chunk += "\n> " + transcription.replace("\n", "\n> ") + "\n\n"
                    if do_secondary and secondary_prompt is not None:
                        secondary = gemini.generate_text(
                            f"{secondary_prompt}\n\n{transcription}"
                        )
                        if secondary:
                            chunk += "> " + secondary.replace("\n", "\n> ") + "\n\n"
        except Exception as e:
            logger.warning(f"Failed to process image {i + 1}: {e}")
        return chunk

    indexed_canvases = list(enumerate(canvases))
    with get_client(timeout=DOWNLOAD_TIMEOUT) as client:
        if len(indexed_canvases) <= 1 or max_workers <= 1:
            parts = [_process_canvas(item, client) for item in indexed_canvases]
        else:
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                parts = list(
                    executor.map(lambda item: _process_canvas(item, client), indexed_canvases)
                )

    return "".join(parts)
