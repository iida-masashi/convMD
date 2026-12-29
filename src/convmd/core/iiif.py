"""IIIF manifest processing: download canvas images and optionally OCR them."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx

from convmd.constants import DEFAULT_TIMEOUT, DOWNLOAD_TIMEOUT, USER_AGENT
from convmd.core import gemini, ocr_engines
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


def iiif_text(value: Any) -> str:
    """Plain text of an IIIF label/value (v2 string or list, v3 language map)."""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return " ".join(filter(None, (iiif_text(v) for v in value)))
    if isinstance(value, dict):
        for key in ("@value", "ja", "none", "en"):
            if key in value and iiif_text(value[key]):
                return iiif_text(value[key])
        return next(filter(None, (iiif_text(v) for v in value.values())), "")
    return "" if value is None else str(value)


def _image_urls(manifest: dict[str, Any]) -> list[str | None]:
    """The painting image of every canvas, in order (None when a canvas has none)."""
    sequences = manifest.get("sequences") or []
    if sequences:  # Presentation v2
        urls: list[str | None] = []
        for canvas in sequences[0].get("canvases", []):
            try:
                urls.append(canvas["images"][0]["resource"]["@id"])
            except (KeyError, IndexError, TypeError):
                urls.append(None)
        return urls
    return [  # Presentation v3
        _v3_image_url(c) for c in manifest.get("items") or [] if c.get("type") == "Canvas"
    ]


def _v3_image_url(canvas: dict[str, Any]) -> str | None:
    for page in canvas.get("items") or []:
        for annotation in page.get("items") or []:
            if annotation.get("motivation") != "painting":
                continue
            body = annotation.get("body")
            if isinstance(body, list):
                body = body[0] if body else None
            if isinstance(body, dict) and body.get("type") == "Choice":
                body = (body.get("items") or [None])[0]
            if isinstance(body, dict) and body.get("type", "Image") == "Image" and body.get("id"):
                return str(body["id"])
    return None


def process_iiif_manifest(
    manifest_url: str,
    image_dir: Path,
    ocr_prompt: str | None = None,
    *,
    secondary_prompt: str | None = None,
    max_workers: int = 4,
    ocr_engine: str = "ndlocr-lite",
    ocr_model: str | None = None,
    pages: str | None = None,
    ocr_compare: str | None = None,
    report: dict[str, Any] | None = None,
) -> str:
    """Download the canvas images of a IIIF manifest (v2 or v3) and return Markdown.

    ``pages`` (e.g. ``"3-8,12"``) selects canvases by 1-based position; an invalid spec
    raises ``ValueError``. ``report`` is filled with what was transcribed per page:
    ``report["texts"]`` and, with ``ocr_compare``, ``report["compare"]``.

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

    image_urls = _image_urls(manifest_data)
    if not image_urls:
        return ""
    selected = list(enumerate(image_urls))
    if pages:
        from convmd.parsers.pdf_pages import parse_page_spec

        selected = [selected[n - 1] for n in parse_page_spec(pages, len(image_urls))]

    image_dir.mkdir(parents=True, exist_ok=True)
    logger.info(f"Found {len(image_urls)} images in IIIF manifest; reading {len(selected)}.")
    texts: dict[int, str] = {}
    second_texts: dict[int, str] = {}

    # Gemini OCR only when explicitly selected (or bilingual translation,
    # which is itself an explicit Gemini opt-in). Local engines never
    # fall back to Gemini.
    use_gemini = ocr_engine == "gemini" or secondary_prompt is not None
    do_ocr = ocr_prompt is not None and (gemini.is_configured() if use_gemini else True)
    do_secondary = do_ocr and secondary_prompt is not None

    def _transcribe(img_path: Path) -> str:
        if use_gemini:
            return transcribe_image_with_gemini(img_path, prompt=ocr_prompt)
        if ocr_engine not in ocr_engines.ENGINES:
            logger.warning(
                f"--ocr-engine {ocr_engine} does not read IIIF images; "
                "images are saved without transcription (no Gemini fallback)"
            )
            return ""
        return ocr_engines.transcribe_image(ocr_engine, img_path, model=ocr_model)

    def _process_canvas(item: tuple[int, str | None], client: httpx.Client) -> str:
        i, full_img_url = item
        chunk = ""
        try:
            if not full_img_url:
                return ""
            img_filename = f"page_{i + 1:04d}.jpg"
            img_path = image_dir / img_filename
            download_image(full_img_url, img_path, client)

            chunk += f"![[images/{img_filename}]]\n"

            if do_ocr:
                texts[i + 1] = ""
                transcription = _transcribe(img_path)
                texts[i + 1] = transcription
                if ocr_compare:
                    second_texts[i + 1] = ocr_engines.second_reading(
                        ocr_compare, img_path, model=ocr_model, prompt=ocr_prompt
                    )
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

    with get_client(timeout=DOWNLOAD_TIMEOUT) as client:
        if len(selected) <= 1 or max_workers <= 1:
            parts = [_process_canvas(item, client) for item in selected]
        else:
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                parts = list(
                    executor.map(lambda item: _process_canvas(item, client), selected)
                )

    if report is not None:
        report["texts"] = [(f"p.{n}", texts[n]) for n in sorted(texts)]
        report["compare"] = [(f"p.{n}", texts[n], second_texts[n]) for n in sorted(second_texts)]
    return "".join(parts)
