"""Shared pieces of the IIIF archive parsers (Kokusho / NDL / NAJ)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from convmd.core.ocr_compare import compare_engine, compare_report
from convmd.core.quality import assess_ocr
from convmd.core.utils import sanitize_filename, unique_output_path, unique_output_subdir

logger = logging.getLogger(__name__)

# Used by Kokusho and NAJ (classical Japanese / Chinese books).
CLASSICAL_OCR_PROMPT = (
    "これは日本の古典籍（和古書や漢籍）の画像です。"
    "画像に書かれているテキストを正確に文字起こし（翻刻）してください。"
    "【重要な指示】\n"
    "1. 挨拶や「翻刻しました」等の会話文は一切出力しないでください。\n"
    "2. 「【右頁】」や「（右から左へ）」のようなレイアウトの解説、"
    "または「（虫損）」のような状態の注記は絶対に書かないでください。\n"
    "3. 元の書籍に書かれている漢字（および元の割注）だけを、純粋な平文として出力してください。"
)

BILINGUAL_PROMPT = (
    "次の古典日本語/漢文の翻刻を、自然な現代日本語に訳してください。"
    "訳文のみ出力し、解説や注釈、会話文は一切付けないでください。"
)


def source_with_pages(url: str, pages: str | None) -> str:
    """A page selection gets its own source, so it never overwrites a full download."""
    return f"{url}#pages={pages}" if pages else url


def fetch_iiif_images(
    process: Callable[..., str],
    url: str,
    output_dir: Path,
    title: str,
    *,
    ocr_prompt: str,
    ocr: bool,
    bilingual: bool,
    workers: int,
    ocr_engine: str,
    ocr_model: str | None,
    pages: str | None = None,
    ocr_compare: str | None = None,
) -> tuple[Path, str, dict[str, Any]]:
    """Download (and optionally OCR/translate) the images of one item.

    ``process`` is the caller's ``process_iiif_manifest`` with the manifest URL
    already bound. Returns ``(item_dir, images_markdown, frontmatter_extra)``.
    """
    name = f"{title}_p{pages}" if pages else title
    item_dir = unique_output_subdir(output_dir, sanitize_filename(name), url)
    effective_ocr = ocr or bilingual
    logger.info(f"Fetching IIIF images for {title} (OCR enabled: {effective_ocr})...")
    second = compare_engine(effective_ocr, ocr_engine, ocr_compare)
    report: dict[str, Any] = {}
    images_markdown = process(
        image_dir=item_dir / "images",
        ocr_prompt=ocr_prompt if effective_ocr else None,
        secondary_prompt=BILINGUAL_PROMPT if bilingual else None,
        max_workers=workers,
        ocr_engine=ocr_engine,
        ocr_model=ocr_model,
        pages=pages,
        ocr_compare=second,
        report=report,
    )
    extra: dict[str, Any] = {"pages": pages} if pages else {}
    texts = report.get("texts")
    if not texts:
        return item_dir, images_markdown, extra

    engine = "gemini" if bilingual else ocr_engine
    agreement = None
    if second and report.get("compare"):
        section, agreement = compare_report(report["compare"], engine, second)
        images_markdown = f"{images_markdown}\n\n{section}"
        extra["ocr_compare_engine"] = second
        if agreement is not None:
            extra["ocr_agreement"] = round(agreement, 3)
    score, flags = assess_ocr(texts, agreement)
    extra.update(
        extraction="ocr",
        evidence_type="ai_mediated",
        ocr_engine=engine,
        quality_score=score,
        quality_flags=flags,
    )
    if "gemini" in (engine, second):
        extra.update(external_service="gemini", paid_service_used=True)
    return item_dir, images_markdown, extra


def write_item_markdown(output_dir: Path, item_dir: Path, url: str, content: str) -> Path:
    """Write next to the images when any were saved, else flat in ``output_dir``."""
    output_dir.mkdir(parents=True, exist_ok=True)
    if (item_dir / "images").exists():
        md_path = item_dir / f"{item_dir.name}.md"
    else:
        md_path = unique_output_path(output_dir, item_dir.name, url)
    md_path.write_text(content, encoding="utf-8")
    logger.info(f"Saved to {md_path}")
    return md_path
