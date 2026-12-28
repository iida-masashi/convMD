"""Render PDF pages to PNGs for local OCR engines (optional pypdfium2).

Only used by the opt-in local OCR engines (ndl-koten / kraken); pypdfium2 is
part of those extras, not a core dependency. Rendering pages ourselves means
encrypted, image-only PDFs work without pypdf splitting.
"""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger(__name__)


def pdf_page_count(pdf_path: Path) -> int | None:
    try:
        import pypdfium2 as pdfium  # type: ignore[import-untyped]

        return len(pdfium.PdfDocument(str(pdf_path)))
    except Exception as e:  # ImportError, PdfiumError, ...
        logger.error(f"Cannot open PDF for local OCR page count: {e}")
        return None


_RENDER_SCRIPT = """
import sys
import pypdfium2 as pdfium
pdf, out_dir, dpi = sys.argv[1], sys.argv[2], int(sys.argv[3])
page_nos = [int(x) for x in sys.argv[4].split(",") if x]
doc = pdfium.PdfDocument(pdf)
for n in page_nos:
    doc[n - 1].render(scale=dpi / 72).to_pil().save(f"{out_dir}/page-{n:04d}.png")
"""


def render_pdf_pages(
    pdf_path: Path,
    out_dir: Path,
    pages: str | None = None,
    dpi: int = 300,
    python: str | None = None,
) -> list[tuple[int, Path]] | None:
    """Render selected 1-based pages to ``out_dir/page-<N>.png``.

    Returns ``[(page_no, png_path), ...]`` in page order, or None on failure
    (missing pypdfium2, unreadable PDF, invalid --pages spec). ``python``
    names an external interpreter (dedicated OCR venv) to render with when
    pypdfium2 is not installed in this environment.
    """
    try:
        import pypdfium2 as pdfium  # type: ignore[import-untyped]
    except ImportError:
        pdfium = None  # type: ignore[assignment]
        if not python or python == sys.executable:
            logger.warning(
                "pypdfium2 is not available; install the OCR extra "
                "(convmd-cli[ndl-koten] or convmd-cli[kraken]) to render PDF pages"
            )
            return None

    total = pdf_page_count(pdf_path) if pdfium is not None else None
    if total is None and pdfium is not None:
        return None
    if total is None:
        # External interpreter: ask it for the page count.
        proc = subprocess.run(
            [
                python or sys.executable,
                "-c",
                "import pypdfium2,sys;print(len(pypdfium2.PdfDocument(sys.argv[1])))",
                str(pdf_path),
            ],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            logger.error(f"Cannot open PDF for local OCR page count: {proc.stderr.strip()[-300:]}")
            return None
        total = int(proc.stdout.strip())
    if pages:
        from convmd.parsers.pdf_pages import parse_page_spec

        try:
            page_nos = parse_page_spec(pages, total)
        except ValueError as e:
            logger.error(f"Invalid --pages for local OCR: {e}")
            return None
    else:
        page_nos = list(range(1, total + 1))

    out_dir.mkdir(parents=True, exist_ok=True)
    rendered = [(n, out_dir / f"page-{n:04d}.png") for n in page_nos]
    if pdfium is None:
        proc = subprocess.run(
            [
                python or sys.executable,
                "-c",
                _RENDER_SCRIPT,
                str(pdf_path),
                str(out_dir),
                str(dpi),
                ",".join(str(n) for n in page_nos),
            ],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0 or not all(png.is_file() for _, png in rendered):
            logger.error(f"Cannot render PDF pages for local OCR: {proc.stderr.strip()[-300:]}")
            return None
        return rendered
    rendered = []
    try:
        doc = pdfium.PdfDocument(str(pdf_path))
        for page_no in page_nos:
            page = doc[page_no - 1]
            bitmap = page.render(scale=dpi / 72)
            png = out_dir / f"page-{page_no:04d}.png"
            bitmap.to_pil().save(png)
            rendered.append((page_no, png))
    except Exception as e:
        logger.error(f"Cannot render PDF pages for local OCR: {e}")
        return None
    return rendered
