"""Mixed PDFs: find the pages that have no text layer (scans inside a text PDF).

The text engines silently skip such pages, and the whole-document OCR fallback only runs
when *no* text at all could be extracted, so they would otherwise go missing.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Fewer non-space characters than this counts as "no text" (page numbers, stamps).
_MIN_PAGE_CHARS = 20


def _draws_objects(page: Any) -> bool:
    """True when the page uses an image or form object (a scan does; a blank page does not)."""
    resources = page.get("/Resources")
    if resources is None:
        return False
    return bool(resources.get_object().get("/XObject"))


def find_textless_pages(pdf_path: Path, pages: str | None = None) -> list[int]:
    """1-based numbers of the pages (within ``pages``) that draw something but carry no text.

    Returns [] when the PDF cannot be read (encrypted, damaged).
    """
    try:
        from pypdf import PdfReader

        from convmd.parsers.pdf_pages import parse_page_spec

        reader = PdfReader(str(pdf_path))
        total = len(reader.pages)
        numbers = parse_page_spec(pages, total) if pages else range(1, total + 1)
        found = []
        for number in numbers:
            page = reader.pages[number - 1]
            text = "".join((page.extract_text() or "").split())
            if len(text) < _MIN_PAGE_CHARS and _draws_objects(page):
                found.append(number)
        return found
    except Exception as e:  # pypdf raises many types on damaged/encrypted PDFs
        logger.info(f"Cannot check {pdf_path.name} for pages without text: {e}")
        return []
