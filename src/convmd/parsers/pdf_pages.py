"""Page-range selection for large PDFs (``--pages 3-8,12``): convert (and OCR) only those pages."""

from __future__ import annotations

import re
from pathlib import Path

_SPEC_RE = re.compile(r"^\s*\d+\s*(-\s*\d+\s*)?(,\s*\d+\s*(-\s*\d+\s*)?)*$")


def parse_page_spec(spec: str, total: int) -> list[int]:
    """``"3-8,12"`` -> [3, 4, 5, 6, 7, 8, 12] (1-based, ascending, de-duplicated).

    Raises ``ValueError`` for malformed specs, reversed ranges or pages outside ``1..total``.
    """
    if not _SPEC_RE.match(spec or ""):
        raise ValueError(f"invalid page spec: {spec!r} (expected e.g. 3-8 or 1,3,5-7)")
    pages: set[int] = set()
    for part in spec.replace(" ", "").split(","):
        lo, _, hi = part.partition("-")
        start, end = int(lo), int(hi) if hi else int(lo)
        if start > end:
            raise ValueError(f"reversed page range: {part}")
        pages.update(range(start, end + 1))
    bad = sorted(p for p in pages if p < 1 or p > total)
    if bad:
        raise ValueError(f"page {bad[0]} is outside the document (1-{total} pages)")
    return sorted(pages)


def write_page_subset(pdf_path: Path, spec: str, out_dir: Path) -> Path:
    """Write the selected pages of ``pdf_path`` to a new PDF in ``out_dir`` and return its path."""
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(str(pdf_path))
    if reader.is_encrypted:
        raise ValueError("encrypted PDFs cannot be split by page")
    pages = parse_page_spec(spec, len(reader.pages))
    writer = PdfWriter()
    for p in pages:
        writer.add_page(reader.pages[p - 1])
    out = out_dir / f"{pdf_path.stem}_pages.pdf"
    with out.open("wb") as fh:
        writer.write(fh)
    return out
