import logging
import re
import tempfile
from pathlib import Path

import anydoc
from markitdown import MarkItDown

from convmd.core.ocr_compare import compare_engine, compare_report
from convmd.core.utils import generate_frontmatter, sanitize_filename, unique_output_path
from convmd.parsers.pdf_mixed import find_textless_pages

logger = logging.getLogger(__name__)

# Thresholds picked from measured separation between known-garbled PDF extractions
# (a Type1-subset-font PDF with a broken/absent ToUnicode map) and every negative set
# on hand: known-good .md outputs already in output/ (English prose, Japanese prose,
# table-heavy, formula-heavy), plus synthetic accented-Latin prose and punctuation
# (French/German/Portuguese/Spanish, incl. guillemets and German section-sign legal
# citations) that a naive range check would misflag. After excluding the symbols below,
# the garbled sample scored weird_ratio=0.037 and cid_ratio=0.717; every negative-set
# sample scored weird_ratio=0.0 and cid_ratio<=0.012. Either signal alone catches one
# engine's failure mode (anydoc emits raw glyph-substitution symbols; MarkItDown emits
# literal "(cid:N)" tokens when a PDF's embedded font has no usable ToUnicode map), so
# both are checked and either tripping counts as garbled.
_CID_TOKEN_RE = re.compile(r"\(cid:\d+\)")
_WEIRD_RATIO_THRESHOLD = 0.02
_CID_RATIO_THRESHOLD = 0.1

# Latin-1 punctuation/symbol block (U+00A0-00BF) rather than all of Latin-1 Supplement:
# accented letters (U+00C0-00FF, e.g. é/è/ü/ö/ã/ç) are excluded because French/German/
# Portuguese/etc. prose uses them at 5-15% density -- well above what a range covering
# them would tolerate. Within U+00A0-00BF, symbols with ordinary technical, financial,
# or language-specific use are excluded individually: degree/currency/math signs, the
# Spanish inverted question/exclamation marks, French/German guillemet quotation marks
# (« » — French dialogue and German block quotes run these densely), and the German
# section sign (§ — dense in legal/academic citations, e.g. "§ 823 BGB").
_WEIRD_RANGE_EXCEPTIONS = set("°£¥¢¤±ª¿¡«»§")


def _is_garbled(text: str) -> bool:
    """Heuristic check for mojibake from a PDF with a broken embedded-font ToUnicode map.

    Not a general-purpose language/encoding detector: it only targets the two failure
    signatures observed from anydoc and MarkItDown on such PDFs (see thresholds above).
    Empty text is a different failure (no text layer, i.e. a scanned image PDF) and is
    reported separately by the caller rather than folded into this check.
    """
    stripped = text.strip()
    if not stripped:
        return False

    # Character-based, not word-count-based: whitespace-poor Japanese/Chinese text can
    # have a word count near 1 (str.split() has nothing to split on), which would make
    # even a single stray "(cid:N)" token score as 100% garbled.
    cid_chars = sum(len(m) for m in _CID_TOKEN_RE.findall(stripped))
    if cid_chars / len(stripped) >= _CID_RATIO_THRESHOLD:
        return True

    weird_count = sum(
        1
        for ch in stripped
        if (0x02B0 <= ord(ch) <= 0x02FF or 0x00A0 <= ord(ch) <= 0x00BF)
        and ch not in _WEIRD_RANGE_EXCEPTIONS
    )
    weird_ratio = weird_count / len(stripped)
    return weird_ratio >= _WEIRD_RATIO_THRESHOLD


_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")
_PAGE_MARKER_RE = re.compile(r"<!-- p\.\d+ -->")
_PYPDF_CJK_MIN = 0.2
_PYPDF_PREFER_FACTOR = 0.5


def _cjk_ratio(text: str) -> float:
    chars = "".join(c for c in text if not c.isspace())
    if not chars:
        return 0.0
    return len(_CJK_RE.findall(chars)) / len(chars)


def _pypdf_markdown(file_path: Path) -> str | None:
    """Plain per-page text via pypdf, with ``<!-- p.N -->`` markers (None if no text)."""
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(file_path))
        parts: list[str] = []
        for i, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            marker = f"<!-- p.{i} -->"
            parts.append(f"{marker}\n\n{text}" if text else marker)
    except Exception as e:  # pypdf raises many types on damaged/encrypted PDFs
        logger.info(f"pypdf could not read {file_path.name}: {e}")
        return None
    joined = "\n\n".join(parts)
    if not _PAGE_MARKER_RE.sub("", joined).strip():
        return None
    return joined


def _convert_to_markdown_text(file_path: Path, pdf_engine: str = "auto") -> str | None:
    """Engine conversion plus a pypdf fallback for PDFs.

    ``pdf_engine="pypdf"`` uses pypdf first for PDFs (engines are only the fallback).

    pypdf is used when every engine failed, or when it recovered far more Japanese text
    than the engine did (EDINET filings come out as mojibake that the garbled-text
    heuristic does not catch).
    """
    is_pdf = file_path.suffix.lower() == ".pdf"
    if is_pdf and pdf_engine == "pypdf":
        forced = _pypdf_markdown(file_path)
        if forced is not None and not _is_garbled(forced):
            return forced
        logger.warning(f"pypdf gave no usable text for {file_path.name}; using the default engines")
    text = _convert_with_engines(file_path)
    if not is_pdf:
        return text
    alt = _pypdf_markdown(file_path)
    if alt is None or _is_garbled(alt):
        return text
    if text is None:
        logger.info(f"Using pypdf text for {file_path.name} (engines produced no usable text)")
        return alt
    alt_cjk = _cjk_ratio(alt)
    if alt_cjk >= _PYPDF_CJK_MIN and _cjk_ratio(text) < alt_cjk * _PYPDF_PREFER_FACTOR:
        logger.warning(f"Engine text for {file_path.name} lost Japanese text; using pypdf text")
        return alt
    return text


def _convert_with_engines(file_path: Path) -> str | None:
    """Return extracted Markdown text, or None if every engine produced mojibake or empty text.

    anydoc is faster and produces cleaner tables, but can't OCR scanned PDFs or
    handle encrypted files; MarkItDown covers those cases. Neither engine raises
    on a PDF whose embedded font has a broken/absent ToUnicode map — both silently
    return garbled text — so the result is checked with _is_garbled() after each attempt.
    """
    try:
        text = anydoc.to_markdown(str(file_path))
        if text.strip() and not _is_garbled(text):
            return text
        reason = "no text" if not text.strip() else "garbled text"
        logger.warning(f"anydoc produced {reason} for {file_path.name}; trying MarkItDown")
    except anydoc.ConvertError as e:
        logger.info(f"anydoc could not convert {file_path.name} ({e}); falling back to MarkItDown")

    md_engine = MarkItDown()
    result = md_engine.convert(str(file_path))
    text = str(result.text_content)
    if not text.strip():
        logger.error(
            f"MarkItDown returned no text for {file_path.name}; this looks like a "
            "scanned image PDF with no text layer. Text extraction cannot recover "
            "this file; OCR is required."
        )
        return None
    if _is_garbled(text):
        logger.error(
            f"MarkItDown produced garbled text for {file_path.name}; "
            "the embedded font's ToUnicode map is likely broken or missing. "
            "Text extraction cannot recover this file; OCR is required."
        )
        return None
    return text


def _xlsx_extras(path: Path) -> str:
    from convmd.parsers.xlsx_shapes import extract_mermaid_blocks

    return extract_mermaid_blocks(path)


def _pptx_extras(path: Path) -> str:
    from convmd.parsers.pptx_shapes import extract_pptx_extras

    return extract_pptx_extras(path)


def _docx_extras(path: Path) -> str:
    from convmd.parsers.docx_shapes import extract_docx_extras

    return extract_docx_extras(path)


# Shapes / charts / SmartArt / comments that anydoc and MarkItDown drop (appended after the body).
_EXTRAS_BY_SUFFIX = {
    ".xlsx": _xlsx_extras,
    ".xlsm": _xlsx_extras,
    ".pptx": _pptx_extras,
    ".docx": _docx_extras,
}


def _select_pdf_pages(
    file_path: Path, pages: str | None
) -> tuple[Path, str | None, tempfile.TemporaryDirectory | None] | None:
    """Resolve the conversion source for ``pages``.

    Returns ``(src_path, effective_pages, temp_dir)``, or None if the page subset
    could not be written (the temp dir is already cleaned up in that case).
    """
    src_path = file_path
    pages_dir: tempfile.TemporaryDirectory | None = None
    if pages:
        if file_path.suffix.lower() != ".pdf":
            logger.warning(f"--pages applies to PDF only; ignoring it for {file_path.name}")
            pages = None
        else:
            from convmd.parsers.pdf_pages import write_page_subset

            pages_dir = tempfile.TemporaryDirectory()
            try:
                src_path = write_page_subset(file_path, pages, Path(pages_dir.name))
            except Exception as e:
                logger.error(f"Cannot select pages {pages!r} from {file_path.name}: {e}")
                pages_dir.cleanup()
                return None
    return src_path, pages, pages_dir


def _is_splittable(file_path: Path) -> bool:
    """False for PDFs pypdf cannot cut into pages (encrypted, damaged)."""
    try:
        from pypdf import PdfReader

        return not PdfReader(str(file_path)).is_encrypted
    except Exception:
        return False


def _gemini_pdf_fallback(file_path: Path, src_path: Path, workers: int) -> str | None:
    """Gemini multimodal PDF transcription; None when unconfigured or blank."""
    from convmd.core import gemini

    if not gemini.is_configured():
        return None
    logger.info(f"Falling back to Gemini multimodal PDF transcription for {file_path.name}...")
    ocr_text = (
        gemini.transcribe_pdf(src_path, max_workers=workers)
        if workers != 4
        else gemini.transcribe_pdf(src_path)
    )
    if ocr_text.strip():
        return ocr_text
    return None


def _honkoku_pdf_fallback(file_path: Path, pages: str | None) -> str | None:
    """Local honkoku-ocr kuzushiji transcription; None when unconfigured or blank."""
    from convmd.core import honkoku

    if not honkoku.is_configured():
        logger.warning(
            "honkoku OCR requested but honkoku-ocr is not available; "
            "install convmd-cli[honkoku] or set CONVMD_HONKOKU_CMD"
        )
        return None
    logger.info(f"Falling back to local honkoku-ocr transcription for {file_path.name}...")
    ocr_text = honkoku.transcribe_pdf_honkoku(file_path, pages=pages)
    if ocr_text.strip():
        return ocr_text
    return None


LOCAL_OCR_ENGINES = ("ndlocr-lite", "honkoku", "ndl-koten", "kraken")


def _local_pdf_fallback(
    file_path: Path, pages: str | None, ocr_engine: str, ocr_model: str | None
) -> str | None:
    """Local (no-API) OCR transcription; None when unconfigured or blank."""
    if ocr_engine == "ndlocr-lite":
        from convmd.core import ndlocr_lite

        if not ndlocr_lite.is_configured():
            logger.warning(ndlocr_lite.INSTALL_HINT)
            return None
        logger.info(f"Falling back to local NDLOCR-Lite for {file_path.name}...")
        ocr_text = ndlocr_lite.transcribe_pdf_ndlocr(file_path, pages=pages)
        return ocr_text if ocr_text.strip() else None
    if ocr_engine == "honkoku":
        return _honkoku_pdf_fallback(file_path, pages)
    if ocr_engine == "ndl-koten":
        from convmd.core import ndl_koten

        if not ndl_koten.is_configured():
            logger.warning(ndl_koten.INSTALL_HINT)
            return None
        logger.info(f"Falling back to local NDL古典籍OCR-Lite for {file_path.name}...")
        ocr_text = ndl_koten.transcribe_pdf_ndl_koten(file_path, pages=pages)
    elif ocr_engine == "kraken":
        from convmd.core import kraken_ocr

        if not kraken_ocr.is_configured():
            logger.warning(kraken_ocr.INSTALL_HINT)
            return None
        logger.info(f"Falling back to local Kraken OCR for {file_path.name}...")
        ocr_text = kraken_ocr.transcribe_pdf_kraken(file_path, pages=pages, model=ocr_model)
    else:
        return None
    return ocr_text if ocr_text.strip() else None


_LOCAL_ENGINE_LABELS = {
    "ndlocr-lite": "NDLOCR-Lite（ローカル実行）",
    "honkoku": "honkoku-ocr（みんなで翻刻OCR、ローカル実行）",
    "ndl-koten": "NDL古典籍OCR-Lite（ローカル実行）",
    "kraken": "Kraken（ローカル実行、モデル: {model}）",
}


def _ocr_engine_label(ocr_engine: str, ocr_model: str | None) -> str:
    label = _LOCAL_ENGINE_LABELS.get(ocr_engine)
    return label.format(model=ocr_model) if label else "Gemini マルチモーダルOCR"


def _ocr_one_page(
    file_path: Path, number: int, *, ocr_engine: str, ocr_model: str | None, workers: int
) -> str:
    """OCR one page of a mixed PDF; "" when unconfigured, blank or failed."""
    try:
        if ocr_engine in LOCAL_OCR_ENGINES:
            text = _local_pdf_fallback(file_path, str(number), ocr_engine, ocr_model)
        else:
            from convmd.parsers.pdf_pages import write_page_subset

            with tempfile.TemporaryDirectory() as td:
                one_page = write_page_subset(file_path, str(number), Path(td))
                text = _gemini_pdf_fallback(file_path, one_page, workers)
    except Exception as e:  # one unreadable page must not lose the rest of the document
        logger.warning(f"OCR failed for {file_path.name} p.{number}: {e}")
        return ""
    return _PAGE_MARKER_RE.sub("", text or "").strip()


def _ocr_textless_pages(
    file_path: Path,
    numbers: list[int],
    *,
    ocr_engine: str,
    ocr_model: str | None,
    workers: int,
) -> tuple[str, list[int], list[tuple[int, str]]]:
    """Section for ``numbers``, the pages that could not be read, and the text per page."""
    logger.info(f"OCR for {len(numbers)} page(s) without text in {file_path.name}: {numbers}")
    blocks = [
        "## テキストのないページのOCR",
        "> [!warning] 要検証（OCR・未校閲）\n"
        "> 以下のページはPDFからテキストを取得できなかったため、"
        f"{_ocr_engine_label(ocr_engine, ocr_model)}で読み取りました。原典の紙面と照合してください。",
    ]
    unread: list[int] = []
    texts: list[tuple[int, str]] = []
    for number in numbers:
        text = _ocr_one_page(
            file_path, number, ocr_engine=ocr_engine, ocr_model=ocr_model, workers=workers
        )
        if not text:
            unread.append(number)
        else:
            texts.append((number, text))
        blocks.append(f"### p.{number}\n\n{text or '（読み取れませんでした）'}")
    return "\n\n".join(blocks) + "\n", unread, texts


def _split_by_page(ocr_text: str) -> list[tuple[int, str]]:
    """``<!-- p.N -->``-marked OCR output as ``[(N, text)]`` (page 1 when unmarked)."""
    parts = re.split(r"<!-- p\.(\d+) -->", ocr_text)
    if len(parts) == 1:
        return [(1, ocr_text.strip())]
    pairs = zip(parts[1::2], parts[2::2], strict=True)
    return [(int(n), text.strip()) for n, text in pairs if text.strip()]


def _cross_check(
    file_path: Path,
    texts: list[tuple[int, str]],
    *,
    ocr_engine: str,
    second: str,
    ocr_model: str | None,
    workers: int,
) -> tuple[str, float | None]:
    """Read the same pages with ``second`` and report where the two differ."""
    pages = [
        (
            f"p.{number}",
            text,
            _ocr_one_page(
                file_path, number, ocr_engine=second, ocr_model=ocr_model, workers=workers
            ),
        )
        for number, text in texts
    ]
    return compare_report(pages, ocr_engine, second)


def _extract_markdown(
    file_path: Path,
    src_path: Path,
    *,
    pdf_engine: str,
    ocr: bool,
    ai_extract: bool,
    workers: int,
    ocr_engine: str = "ndlocr-lite",
    pages: str | None = None,
    ocr_model: str | None = None,
) -> tuple[str | None, bool]:
    """Engines first, then (PDF + ocr/ai_extract) OCR. Returns ``(text, used_pdf_ocr)``.

    Local engines (``honkoku`` / ``ndl-koten`` / ``kraken``, no Gemini API)
    read the original ``file_path`` so encrypted PDFs and ``--pages`` work via
    per-page rendering. The Gemini path is unchanged.
    """
    md_content = (
        _convert_to_markdown_text(src_path, pdf_engine)
        if pdf_engine != "auto"
        else _convert_to_markdown_text(src_path)
    )
    if md_content is None and file_path.suffix.lower() == ".pdf" and (ocr or ai_extract):
        if ocr and ocr_engine in LOCAL_OCR_ENGINES:
            ocr_text = _local_pdf_fallback(file_path, pages, ocr_engine, ocr_model)
        elif (ocr and ocr_engine == "gemini") or ai_extract:
            # Gemini only on explicit opt-in: --ocr-engine gemini or --ai-extract.
            ocr_text = _gemini_pdf_fallback(file_path, src_path, workers)
        else:
            ocr_text = None
        if ocr_text is not None:
            return ocr_text, True
    return md_content, False


def _append_extras(md_content: str, file_path: Path) -> str:
    """Append shapes/charts/comments extras for the file's suffix, if any."""
    extras = _EXTRAS_BY_SUFFIX.get(file_path.suffix.lower())
    if extras is not None:
        shapes_md = extras(file_path)
        if shapes_md:
            return f"{md_content.rstrip()}\n\n{shapes_md}\n"
    return md_content


def _warn_ocr_structured(extracted_path: Path, *, partial: bool = False) -> None:
    """Insert the verification warning after the frontmatter of an AI-structured OCR note."""
    # Source was AI OCR output, not a raw text layer; warn explicitly.
    text = extracted_path.read_text(encoding="utf-8")
    reason = "原典PDFの一部のページに" if partial else "原典PDFに"
    warning = (
        "> [!warning] 要検証（スキャンPDF OCR経由のAI構造化）\n"
        f"> {reason}テキスト層が存在しないため、AI OCR出力をもとに構造化しています。"
        "数値の自動照合対象もOCR結果であるため、引用前に必ず原典PDFの紙面を確認してください。\n\n"
    )
    end_fm = text.find("\n---\n", 3)
    if end_fm != -1:
        pos = end_fm + len("\n---\n")
        text = text[:pos] + "\n" + warning + text[pos:].lstrip("\n")
        extracted_path.write_text(text, encoding="utf-8")


def _ai_extract_note(
    md_content: str,
    file_path: Path,
    output_dir: Path,
    *,
    source_url: str | None,
    schema: str | None,
    used_pdf_ocr: bool,
    ocr_pages: list[int] | None = None,
) -> Path | None:
    from convmd.core.llm_extractor import extract_with_llm

    logger.info(f"Applying AI autonomous extraction to {file_path.name} content...")
    extracted_path = extract_with_llm(
        md_content,
        output_dir,
        url=source_url or str(file_path.resolve()),
        schema=schema,
    )
    if extracted_path and (used_pdf_ocr or ocr_pages):
        _warn_ocr_structured(extracted_path, partial=not used_pdf_ocr)
    return extracted_path


def _write_markdown_output(
    md_content: str,
    file_path: Path,
    output_dir: Path,
    *,
    source_url: str | None,
    pages: str | None,
    used_pdf_ocr: bool,
    ocr_engine: str = "ndlocr-lite",
    ocr_model: str | None = None,
    ocr_pages: list[int] | None = None,
    unread_pages: list[int] | None = None,
    compare: tuple[str, float | None] | None = None,
) -> Path:
    safe_title = sanitize_filename(file_path.stem + (f"_p{pages}" if pages else ""))
    effective_source = source_url or str(file_path.resolve())
    if pages:
        effective_source = f"{effective_source}#pages={pages}"
    out_path = unique_output_path(output_dir, safe_title, effective_source)

    tags = ["web_clip" if source_url else "local_file", "office"]
    if used_pdf_ocr:
        tags.append("ocr")
        if ocr_engine in LOCAL_OCR_ENGINES:
            tags.append(f"{ocr_engine.replace('-', '_')}_ocr")
            engine_label = _ocr_engine_label(ocr_engine, ocr_model)
            ocr_notice = (
                "> [!warning] 要検証（OCR翻刻・未校閲）\n"
                f"> 原典PDFからテキスト抽出ができなかったため、{engine_label}"
                "により翻刻しています。"
                "誤読・読み順の崩れがあり得るため、数値・固有名詞は原典PDFの紙面と照合してください。\n\n"
            )
        else:
            ocr_notice = (
                "> [!warning] 要検証（AI OCR文字起こし）\n"
                "> 原典PDFからテキスト抽出ができなかったため、Gemini マルチモーダルOCRにより文字起こししています。"
                "数値・固有名詞は原典PDFの紙面と照合してください。\n\n"
            )
        md_content = ocr_notice + md_content
    from convmd.core.quality import assess_conversion

    score, flags = assess_conversion(md_content, file_path)
    extra: dict = {"evidence_type": "ai_mediated"} if used_pdf_ocr else {}
    if used_pdf_ocr:
        extra["extraction"] = "ocr"
        extra["ocr_engine"] = ocr_engine
        if ocr_engine == "gemini":
            extra["external_service"] = "gemini"
            extra["paid_service_used"] = True
        if ocr_model:
            extra["ocr_model"] = ocr_model
    if ocr_pages:
        tags.append("ocr")
        extra.update(
            evidence_type="ai_mediated",
            extraction="direct+ocr",
            ocr_engine=ocr_engine,
            ocr_pages=",".join(map(str, ocr_pages)),
        )
        if ocr_engine == "gemini":
            extra.update(external_service="gemini", paid_service_used=True)
        if ocr_model:
            extra["ocr_model"] = ocr_model
    if unread_pages:
        numbers = ", ".join(f"p.{n}" for n in unread_pages)
        flags = [*flags, f"テキストのないページが未読です（{numbers}）"]
        score = max(0, score - 20)
    if compare:
        second, agreement = compare
        extra["ocr_compare_engine"] = second
        if agreement is not None:
            extra["ocr_agreement"] = round(agreement, 3)
            if agreement < 0.9:
                flags = [*flags, f"2つのOCRの一致率が低い（{agreement:.0%}）"]
                score = max(0, score - 20)
        if second == "gemini":
            extra.update(external_service="gemini", paid_service_used=True)
    if pages:
        extra["pages"] = pages
    extra["quality_score"] = score
    if flags:
        extra["quality_flags"] = flags
    frontmatter = generate_frontmatter(
        title=file_path.name,
        url=effective_source,
        tags=tags,
        extra=extra,
    )

    out_path.write_text(frontmatter + md_content, encoding="utf-8")

    logger.info(f"Successfully converted {file_path} to {out_path}")
    return out_path


def convert_office_file(
    file_path: Path,
    output_dir: Path,
    *,
    ai_extract: bool = False,
    ocr: bool = False,
    ocr_engine: str = "ndlocr-lite",
    ocr_model: str | None = None,
    schema: str | None = None,
    source_url: str | None = None,
    pdf_engine: str = "auto",
    workers: int = 4,
    pages: str | None = None,
    ocr_compare: str | None = None,
) -> Path | None:
    """
    Converts local Office files (PPTX, XLSX, DOCX, PDF, etc.) to Markdown
    using anydoc (falling back to MarkItDown when unsupported, and Gemini
    multimodal PDF transcription when ``ocr`` or ``ai_extract`` is enabled).

    ``source_url`` is the original URL when the file was downloaded to a temp
    directory (office URLs). It is written to the frontmatter ``source:`` instead
    of the temp path, which would otherwise be unrecoverable once the temp dir is gone.

    ``pages`` (PDF only, e.g. ``"3-8,12"``) converts just those 1-based pages; the output
    is named ``<stem>_p<pages>`` and its ``source:`` gets ``#pages=<pages>`` so it never
    overwrites a full conversion of the same file.
    """
    logger.info(f"Attempting to convert {file_path}...")

    if not file_path.exists():
        logger.error(f"File not found: {file_path}")
        return None

    # Local OCR engines render pages themselves (pypdfium2), so encrypted PDFs
    # must not go through the pypdf page-subset split, which rejects them.
    local_pdf_ocr = (
        ocr and ocr_engine in LOCAL_OCR_ENGINES and file_path.suffix.lower() == ".pdf"
    )
    if local_pdf_ocr and not (pages and _is_splittable(file_path)):
        src_path, pages_dir = file_path, None
    else:
        selection = _select_pdf_pages(file_path, pages)
        if selection is None:
            return None
        src_path, pages, pages_dir = selection

    try:
        md_content, used_pdf_ocr = _extract_markdown(
            file_path,
            src_path,
            pdf_engine=pdf_engine,
            ocr=ocr,
            ai_extract=ai_extract,
            workers=workers,
            ocr_engine=ocr_engine,
            pages=pages,
            ocr_model=ocr_model,
        )

        if md_content is None:
            # _convert_to_markdown_text already logged the reason (garbled output
            # from every available engine, likely a broken embedded-font ToUnicode map).
            return None

        md_content = _append_extras(md_content, file_path)

        ocr_pages: list[int] = []
        unread_pages: list[int] = []
        second = compare_engine(ocr, ocr_engine, ocr_compare)
        compare: tuple[str, float | None] | None = None
        checked: list[tuple[int, str]] = []  # OCRed pages a second engine can re-read
        check_path = file_path
        if used_pdf_ocr:
            checked = _split_by_page(md_content)
            # Gemini read the page subset, so its page numbers are relative to that file.
            check_path = file_path if ocr_engine in LOCAL_OCR_ENGINES else src_path
        if not used_pdf_ocr and file_path.suffix.lower() == ".pdf":
            textless = find_textless_pages(file_path, pages)
            if textless and ocr:
                section, unread_pages, checked = _ocr_textless_pages(
                    file_path,
                    textless,
                    ocr_engine=ocr_engine,
                    ocr_model=ocr_model,
                    workers=workers,
                )
                ocr_pages = [n for n in textless if n not in unread_pages]
                md_content = f"{md_content.rstrip()}\n\n{section}"
            elif textless:
                unread_pages = textless
                logger.warning(
                    f"{file_path.name}: {len(textless)} page(s) have no text and were not read "
                    f"({textless}); add --ocr to read them"
                )

        if second and checked:
            section, agreement = _cross_check(
                check_path,
                checked,
                ocr_engine=ocr_engine,
                second=second,
                ocr_model=ocr_model,
                workers=workers,
            )
            md_content = f"{md_content.rstrip()}\n\n{section}"
            compare = (second, agreement)

        if ai_extract and (not used_pdf_ocr or schema is not None):
            return _ai_extract_note(
                md_content,
                file_path,
                output_dir,
                source_url=source_url,
                schema=schema,
                used_pdf_ocr=used_pdf_ocr,
                ocr_pages=ocr_pages,
            )

        return _write_markdown_output(
            md_content,
            file_path,
            output_dir,
            source_url=source_url,
            pages=pages,
            used_pdf_ocr=used_pdf_ocr,
            ocr_engine=ocr_engine,
            ocr_model=ocr_model,
            ocr_pages=ocr_pages,
            unread_pages=unread_pages,
            compare=compare,
        )
    except Exception as e:
        logger.error(f"Failed to convert {file_path}: {e}")
        return None
    finally:
        if pages_dir is not None:
            pages_dir.cleanup()
